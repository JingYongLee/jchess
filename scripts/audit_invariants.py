#!/usr/bin/env python3
"""Automated regression guardrails for jchess (font bindings, R8 atlas, 16 KiB APK .so, icon safe-zones, OAuth)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ERRORS: list[str] = []


def fail(msg: str) -> None:
    ERRORS.append(msg)
    print(f"FAIL: {msg}", file=sys.stderr)


def check_font_face_bindings() -> None:
    used_faces: set[str] = set()
    for p in (ROOT / "pkg/ui_chess/src").glob("*.blood"):
        used_faces.update(re.findall(r"\bui\.FACE_[A-Z_]+\b", p.read_text()))

    android_src = (ROOT / "pkg/app_android/src/app_android.blood").read_text()
    bound_faces = set(re.findall(r"ui\.android\.font\([^,]+,\s*(ui\.FACE_[A-Z_]+)", android_src))
    missing = sorted(used_faces - bound_faces)
    if missing:
        fail(f"Unbound ui.FACE_* slots in pkg/app_android/src/app_android.blood: {', '.join(missing)}")

    # Verify every bound font asset file exists under assets/
    for rel_font in re.findall(r'ui\.android\.font\([^,]+,\s*ui\.FACE_[A-Z_]+,\s*"([^"]+)"', android_src):
        asset_path = ROOT / "assets" / rel_font
        if not asset_path.is_file() or asset_path.stat().st_size == 0:
            fail(f"Missing font asset referenced by app_android.blood: assets/{rel_font}")
    print(f"OK: font face bindings ({len(bound_faces)} bound, covering all {len(used_faces)} used in ui_chess)")


def check_r8_text_atlas_guard() -> None:
    src = (ROOT / "pkg/app_android/android/host/text_android.c").read_text()
    if "bool color = false;" not in src:
        fail("text_android.c missing `bool color = false;` R8 mask-plane guard (prevents Pixel 11 red-on-black text bug)")
    else:
        print("OK: Android text_android.c R8 mask-plane guard present")


def check_icon_safe_zones() -> None:
    drawable = ROOT / "android/app/src/main/res/drawable"
    for xml in sorted(drawable.glob("ic_launcher_fg_*.xml")) + [
        drawable / "ic_launcher_foreground.xml",
        drawable / "ic_launcher_monochrome.xml",
    ]:
        text = xml.read_text()
        m = re.search(r'android:scaleX="([0-9.]+)"', text)
        if not m or float(m.group(1)) > 0.88:
            fail(f"{xml.name} missing circular safe-zone scale <= 0.88")
    for xml in [drawable / "ic_splash_dark.xml", drawable / "ic_splash_light.xml"]:
        text = xml.read_text()
        m = re.search(r'android:scaleX="([0-9.]+)"', text)
        if not m or float(m.group(1)) > 0.80:
            fail(f"{xml.name} missing Android 12+ splash safe-zone scale <= 0.80")
    print("OK: Android adaptive icon & splash safe-zone scales verified")


def check_gear_icon_aspect_ratio() -> None:
    snap = (ROOT / "pkg/ui_chess/src/snapshot.blood").read_text()
    m = re.search(r'<circle cx=\\"12\\" cy=\\"12\\".*?<path d=\\"([^\\"]+)\\"', snap)
    if not m:
        fail("Could not locate Settings gear SVG path in pkg/ui_chess/src/snapshot.blood")
        return
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(1))]
    xs = nums[0::2]
    ys = nums[1::2]
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    ratio = w / h if h > 0 else 0.0
    if not (0.95 <= ratio <= 1.05):
        fail(f"Settings gear SVG path is oval (W/H = {ratio:.3f}, expected 0.95..1.05)")
    else:
        print(f"OK: Settings gear SVG path aspect ratio W/H = {ratio:.4f}")


def check_oauth_redirect_parity() -> None:
    expected_scheme = "io.github.jingyonglee.jchess"
    kt = (ROOT / "android/app/src/main/java/io/github/jingyonglee/jchess/LichessOAuthHelper.kt").read_text()
    manifest = (ROOT / "android/app/src/main/AndroidManifest.xml").read_text()
    plist = (ROOT / "ios/Info.plist").read_text()

    if f'const val REDIRECT_SCHEME = "{expected_scheme}"' not in kt:
        fail(f"LichessOAuthHelper.kt missing REDIRECT_SCHEME = {expected_scheme}")
    if f'android:scheme="{expected_scheme}"' not in manifest:
        fail(f"AndroidManifest.xml missing OAuth android:scheme={expected_scheme}")
    if f"<string>{expected_scheme}</string>" not in plist:
        fail(f"ios/Info.plist missing CFBundleURLSchemes {expected_scheme}")
    print(f"OK: reverse-domain OAuth redirect URI parity ({expected_scheme}://oauth/lichess)")


def check_state_machine_invariants() -> None:
    # 1. Zero 999_999_999 magic sentinel literals across Blood sources
    for p in (ROOT / "pkg").rglob("*.blood"):
        if "999_999_999" in p.read_text():
            fail(f"Magic sentinel 999_999_999 found in {p.relative_to(ROOT)} (use Option<T> instead)")

    # 2. Zero pending_* single-slot side-effect fields on BoardApp
    ui_src = (ROOT / "pkg/ui_chess/src/ui_chess.blood").read_text()
    pending_fields = re.findall(r"\bpub\s+(pending_[a-z0-9_]+)\s*:", ui_src)
    if pending_fields:
        fail(f"Single-slot pending_* fields on BoardApp (use FIFO HostEffect queue): {', '.join(pending_fields)}")

    # 3. Zero hardcoded active_engine_id == "..." UI switches in ui_chess
    for p in [ROOT / "pkg/ui_chess/src/ui_chess.blood", ROOT / "pkg/ui_chess/src/components.blood"]:
        hits = re.findall(r'active_engine_id\s*==\s*"[a-z0-9_]+"', p.read_text())
        if hits:
            fail(f"Hardcoded engine-name UI switch in {p.relative_to(ROOT)}: {', '.join(hits)}")
    print("OK: state-machine invariants (zero magic sentinels, FIFO HostEffect, capability-driven UI)")


def check_apk_16k_alignment() -> None:
    apks = sorted((ROOT / "android/app/build/outputs/apk").rglob("*.apk"))
    if not apks:
        print("SKIP: no built APKs found for full-.so 16 KiB check")
        return
    checked = 0
    for apk in apks:
        with zipfile.ZipFile(apk) as zf, tempfile.TemporaryDirectory() as td:
            for name in sorted(zf.namelist()):
                if not name.endswith(".so"):
                    continue
                out = Path(td) / Path(name).name
                out.write_bytes(zf.read(name))
                rc = subprocess.run(
                    [str(ROOT / "scripts/check_16k_alignment.sh"), str(out)],
                    capture_output=True,
                    text=True,
                )
                checked += 1
                if rc.returncode != 0:
                    fail(f"{apk.name} -> {name} failed 16 KiB ELF alignment: {rc.stdout.strip()} {rc.stderr.strip()}")
    print(f"OK: all {checked} .so binaries inside {len(apks)} built APK(s) pass 16 KiB alignment")


def check_ui_glyph_coverage() -> None:
    import struct
    ttf_path = ROOT / "assets/fonts/outfit_regular.ttf"
    if not ttf_path.exists():
        fail("missing assets/fonts/outfit_regular.ttf")
        return
    data = ttf_path.read_bytes()
    num_tables = struct.unpack(">H", data[4:6])[0]
    cmap_off = None
    for i in range(num_tables):
        off = 12 + i * 16
        tag, _, tbl_off, _ = struct.unpack(">4sIII", data[off : off + 16])
        if tag == b"cmap":
            cmap_off = tbl_off
            break
    if cmap_off is None:
        fail("outfit_regular.ttf missing cmap table")
        return
    cps: set[int] = set()
    n_sub = struct.unpack(">H", data[cmap_off + 2 : cmap_off + 4])[0]
    for i in range(n_sub):
        rec = cmap_off + 4 + i * 8
        _, _, sub_off = struct.unpack(">HHI", data[rec : rec + 8])
        st = cmap_off + sub_off
        if struct.unpack(">H", data[st : st + 2])[0] == 4:
            seg_cnt = struct.unpack(">H", data[st + 6 : st + 8])[0] // 2
            end_codes = struct.unpack(f">{seg_cnt}H", data[st + 14 : st + 14 + 2 * seg_cnt])
            start_codes = struct.unpack(f">{seg_cnt}H", data[st + 16 + 2 * seg_cnt : st + 16 + 4 * seg_cnt])
            for s_cp, e_cp in zip(start_codes, end_codes):
                if s_cp != 0xFFFF:
                    cps.update(range(s_cp, e_cp + 1))
    missing: list[str] = []
    for p in sorted((ROOT / "pkg/ui_chess/src").glob("*.blood")):
        for lineno, line in enumerate(p.read_text().splitlines(), 1):
            if line.strip().startswith("//"):
                continue
            for ch in line:
                if ord(ch) >= 128 and ord(ch) not in cps:
                    missing.append(f"{p.name}:{lineno} U+{ord(ch):04X}")
    if missing:
        fail(f"UI text uses glyphs missing from Outfit TTF (renders as tofu box): {missing[:5]}")
        return
    print(f"OK: all UI glyphs in pkg/ui_chess covered by outfit_regular.ttf ({len(cps)} glyphs)")


def check_workspace_tab_scroll_bounds() -> None:
    """Every workspace tab body (Moves, Masters, Report) must live in a bounded v.scroll(...)
    so variable-height content can never overflow into the inline engine strip below."""
    ui_chess = (ROOT / "pkg/ui_chess/src/ui_chess.blood").read_text()
    comps = (ROOT / "pkg/ui_chess/src/components.blood").read_text()
    required = [
        ("Moves tab scroll", 'v.scroll("moves_scroll"', ui_chess),
        ("Report tab scroll", 'v.scroll("rpt_scroll"', ui_chess),
        ("Masters tab scroll", 'v.scroll("ms_scroll"', comps),
    ]
    for label, needle, src in required:
        if needle not in src:
            fail(f"{label} missing bounded scroll container ({needle})")
            return
    print("OK: all 3 workspace tabs (Moves, Masters, Report) bounded by v.scroll containers")


def check_runtime_host_and_ui_invariants() -> None:
    """Guards against recurring cross-platform UI/host freeze, layout, and IA regressions."""
    ui_chess = (ROOT / "pkg/ui_chess/src/ui_chess.blood").read_text()
    app_android = (ROOT / "pkg/app_android/src/app_android.blood").read_text()
    app_desktop = (ROOT / "pkg/app_desktop/src/app_desktop.blood").read_text()

    # 1. Reactive viewport rebuild: ui_chess.draw must read v.width() & v.height()
    #    so Blood ui sets reads_viewport=true and rebuilds on compositor EV_RESIZE.
    draw_idx = ui_chess.find("pub fn draw(")
    draw_head = ui_chess[draw_idx : draw_idx + 600] if draw_idx != -1 else ""
    if "v.width()" not in draw_head or "v.height()" not in draw_head:
        fail("ui_chess.draw must call v.width() and v.height() so EV_RESIZE triggers FrameKind.Rebuild")
        return

    # 2. Android EV_TICK animation clock + sheet dirty tracking:
    #    EV_TICK (kind == 1u32 / ui.engine.EV_TICK) must route into ui.android.route so fade_enter/enter_dy/springs advance.
    if ("kind: 1u32" not in app_android and "ui.engine.EV_TICK" not in app_android) or "prev_sheet" not in app_android:
        fail("app_android.blood must route EV_TICK to ui.android.route and track prev_sheet")
        return

    # 3. Desktop Runner .ShellChange handshake:
    #    Every .ShellChange arm must finish the probe via begin_change_probe + finish_shell_change.
    shell_change_count = app_desktop.count(".ShellChange")
    probe_count = app_desktop.count("begin_change_probe")
    finish_count = app_desktop.count("finish_shell_change")
    if shell_change_count == 0 or probe_count < shell_change_count or finish_count < shell_change_count:
        fail(
            f"app_desktop.blood .ShellChange handshake incomplete "
            f"(arms={shell_change_count}, begin_change_probe={probe_count}, finish_shell_change={finish_count})"
        )
        return

    # 4. Per-sheet scroll key isolation: never share a single static "sheet_scroll" across SheetKinds.
    if 'v.scroll("sheet_scroll",' in ui_chess:
        fail('ui_chess.blood uses un-scoped v.scroll("sheet_scroll", ...); key per SheetKind to avoid inherited scroll_y')
        return

    # 5. Cross-platform primary modifier: Linux Ctrl / macOS Cmd is ui.Mods { cmd: true }, never ctrl: true.
    if "ui.Mods { ctrl: true }" in ui_chess:
        fail("ui_chess.blood uses ui.Mods { ctrl: true }; use ui.Mods { cmd: true } (Blood MOD_PRIMARY)")
        return

    # 6. Zero cross-engine Maia-2 download leakage:
    if "caps.rating_conditioned_wdl || !s.maia2.is_ready()" in ui_chess:
        fail("Maia-2 download row leaked into non-Maia engines (remove || !s.maia2.is_ready())")
        return

    # 7. Catalog <-> states.blood parity:
    states_src = (ROOT / "pkg/ui_harness/src/states.blood").read_text()
    cat_body = states_src[states_src.find("pub fn build_state_catalog()") :]
    state_ids = re.findall(r'id:\s*"([0-9]+_[^"]+)"', cat_body)
    missing_vrt = [sid for sid in state_ids if not (ROOT / f"docs/ui_states/vrt/{sid}.png").exists()]
    if missing_vrt:
        fail(f"docs/ui_states/vrt/ missing rendered PNG(s) for states.blood: {missing_vrt[:5]}")
        return

    print(
        f"OK: runtime host & UI regression guards "
        f"(v.width/height, Android EV_TICK clock, Desktop ShellChange, per-sheet scroll, MOD_PRIMARY, {len(state_ids)} VRT PNGs)"
    )


def main() -> None:
    check_font_face_bindings()
    check_ui_glyph_coverage()
    check_r8_text_atlas_guard()
    check_icon_safe_zones()
    check_gear_icon_aspect_ratio()
    check_oauth_redirect_parity()
    check_state_machine_invariants()
    check_workspace_tab_scroll_bounds()
    check_runtime_host_and_ui_invariants()
    check_apk_16k_alignment()
    if ERRORS:
        sys.exit(1)
    print("=== audit_invariants OK ===")


if __name__ == "__main__":
    main()
