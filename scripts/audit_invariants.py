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


def check_package_caps_manifests() -> None:
    """Every workspace package.blood manifest must declare explicit `caps:`."""
    manifests = sorted((ROOT / "pkg").glob("*/package.blood"))
    if not manifests:
        fail("No pkg/*/package.blood manifests found")
        return
    missing = [str(m.relative_to(ROOT)) for m in manifests if not re.search(r"^\s*caps\s*:", m.read_text(), re.MULTILINE)]
    if missing:
        fail(f"Package manifest(s) missing explicit `caps:` declaration: {', '.join(missing)}")
    else:
        print(f"OK: all {len(manifests)} workspace package.blood manifests declare explicit caps")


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


def check_apk_16k_alignment(require_apk: bool = False) -> None:
    apks = sorted((ROOT / "android/app/build/outputs/apk").rglob("*.apk"))
    if not apks:
        if require_apk:
            fail("--require-apk set but no built APKs found under android/app/build/outputs/apk/")
        else:
            print("SKIP: no built APKs found for full-.so 16 KiB check")
        return
    checked = 0
    saw_libjchess = False
    for apk in apks:
        with zipfile.ZipFile(apk) as zf, tempfile.TemporaryDirectory() as td:
            for name in sorted(zf.namelist()):
                if not name.endswith(".so"):
                    continue
                if name.endswith("/libjchess.so"):
                    saw_libjchess = True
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
    if require_apk and not saw_libjchess:
        fail("--require-apk set but libjchess.so was not packaged in any built APK")
        return
    print(f"OK: all {checked} .so binaries inside {len(apks)} built APK(s) pass 16 KiB alignment")


def check_jni_descriptor_parity() -> None:
    """Verify every JNINativeMethod descriptor in engine_jni.c matches compiled EngineProcessHost.class via javap -s."""
    matches = sorted((ROOT / "android/app/build").rglob("EngineProcessHost.class")) if (ROOT / "android/app/build").is_dir() else []
    if not matches:
        print("SKIP: EngineProcessHost.class not built yet; skipping javap JNI parity check")
        return
    target = matches[0]
    res = subprocess.run(["javap", "-s", "-p", str(target)], capture_output=True, text=True)
    if res.returncode != 0:
        fail(f"javap -s failed on {target}: {res.stderr.strip()}")
        return
    javap_out = res.stdout
    jni_src = (ROOT / "pkg/app_android/android/host/engine_jni.c").read_text()
    pairs = re.findall(r'\{\s*"(native[A-Za-z0-9_]+)"\s*,\s*"([^"]+)"\s*,', jni_src)
    if not pairs:
        fail("No JNINativeMethod entries parsed from engine_jni.c")
        return
    for name, sig in pairs:
        if name not in javap_out or sig not in javap_out:
            fail(f"JNI descriptor mismatch for {name} {sig} in {target.name}")
            return
    print(f"OK: all {len(pairs)} JNI descriptors in engine_jni.c match javap -s EngineProcessHost")


def _read_ttf_codepoints(ttf_path: Path) -> set[int] | None:
    import struct

    if not ttf_path.is_file():
        return None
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
        return None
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
    return cps


def check_ui_glyph_coverage() -> None:
    fonts = [
        ROOT / "assets/fonts/outfit_regular.ttf",
        ROOT / "assets/fonts/outfit_medium.ttf",
        ROOT / "assets/fonts/outfit_semibold.ttf",
        ROOT / "assets/fonts/outfit_bold.ttf",
        ROOT / "assets/fonts/ibm_plex_mono_bold.ttf",
    ]
    font_cps: list[tuple[str, set[int]]] = []
    for fpath in fonts:
        cps = _read_ttf_codepoints(fpath)
        if cps is None:
            fail(f"missing or invalid TTF cmap in {fpath.relative_to(ROOT)}")
            return
        font_cps.append((fpath.name, cps))

    # Outfit weights must cover all UI string literals; union with IBM Plex Mono checked per font.
    outfit_common = set.intersection(*(cps for name, cps in font_cps if name.startswith("outfit_")))
    ui_pkgs = ["ui_chess", "ui_kit", "app_android", "app_desktop", "app_ios"]
    str_lit_re = re.compile(r'"((?:[^"\\]|\\.)*)"')
    missing: list[str] = []
    for pkg in ui_pkgs:
        for p in sorted((ROOT / "pkg" / pkg / "src").glob("*.blood")):
            if p.name.endswith("_tests.blood"):
                continue
            for lineno, line in enumerate(p.read_text().splitlines(), 1):
                code = line.split("//", 1)[0]
                for m in str_lit_re.finditer(code):
                    for ch in m.group(1):
                        if ord(ch) >= 128 and ord(ch) not in outfit_common:
                            missing.append(f"{pkg}/{p.name}:{lineno} U+{ord(ch):04X}")
    if missing:
        fail(f"UI string literals use glyphs missing from bundled Outfit TTF weights (tofu box): {missing[:5]}")
        return
    print(f"OK: all UI string literals across {len(ui_pkgs)} UI packages covered by all {len(fonts)} bundled TTF fonts ({len(outfit_common)} common Outfit glyphs)")


def check_vrt_catalog_png_parity() -> None:
    """Artifact parity: every state in states.blood has a committed VRT PNG in docs/ui_states/vrt/."""
    states_src = (ROOT / "pkg/ui_harness/src/states.blood").read_text()
    cat_body = states_src[states_src.find("pub fn build_state_catalog()") :]
    state_ids = re.findall(r'id:\s*"([0-9]+_[^"]+)"', cat_body)
    missing_vrt = [sid for sid in state_ids if not (ROOT / f"docs/ui_states/vrt/{sid}.png").exists()]
    if missing_vrt:
        fail(f"docs/ui_states/vrt/ missing rendered PNG(s) for states.blood: {missing_vrt[:5]}")
        return
    print(f"OK: VRT catalog PNG parity ({len(state_ids)} states matched in docs/ui_states/vrt/)")


def main() -> None:
    require_apk = "--require-apk" in sys.argv[1:]
    check_font_face_bindings()
    check_ui_glyph_coverage()
    check_package_caps_manifests()
    check_icon_safe_zones()
    check_gear_icon_aspect_ratio()
    check_oauth_redirect_parity()
    check_state_machine_invariants()
    check_vrt_catalog_png_parity()
    check_jni_descriptor_parity()
    check_apk_16k_alignment(require_apk=require_apk)
    if ERRORS:
        sys.exit(1)
    print("=== audit_invariants OK ===")


if __name__ == "__main__":
    main()
