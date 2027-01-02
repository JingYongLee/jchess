#!/usr/bin/env python3
"""Automated regression guardrails for jchess (font bindings, R8 atlas, 16 KiB APK .so, icon safe-zones, OAuth)."""

from __future__ import annotations

import json
import plistlib
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from engine_build_lib import verify_elf_16k_alignment, verify_elf_hardening

ROOT = Path(__file__).resolve().parents[1]
ERRORS: list[str] = []


def fail(msg: str) -> None:
    ERRORS.append(msg)
    print(f"FAIL: {msg}", file=sys.stderr)


def check_font_face_bindings() -> None:
    used_faces: set[str] = set()
    for p in (ROOT / "pkg/ui_chess/src").glob("*.blood"):
        used_faces.update(re.findall(r"\bui\.FACE_[A-Z_]+\b", p.read_text(encoding="utf-8")))

    android_src = (ROOT / "pkg/app_android/src/app_android.blood").read_text(encoding="utf-8")
    bound_faces = set(re.findall(r"\(\s*(ui\.FACE_[A-Z_]+)(?:\s*\+\s*\d+u8)?\s*,\s*\"[^\"]+\"", android_src))
    missing = sorted(used_faces - bound_faces)
    if missing:
        fail(f"Unbound ui.FACE_* slots in pkg/app_android/src/app_android.blood: {', '.join(missing)}")
    for slot_off in (6, 7, 8, 9, 10):
        if f"ui.FACE_USER + {slot_off}u8" not in android_src:
            fail(f"Missing explicit ui.FACE_USER + {slot_off}u8 font binding in pkg/app_android/src/app_android.blood")

    # Verify every bound font asset file exists under assets/
    for rel_font in re.findall(r'\(\s*ui\.FACE_[A-Z_]+(?:\s*\+\s*\d+u8)?\s*,\s*"([^"]+)"', android_src):
        asset_path = ROOT / "assets" / rel_font
        if not asset_path.is_file() or asset_path.stat().st_size == 0:
            fail(f"Missing font asset referenced by app_android.blood: assets/{rel_font}")

    # Verify Desktop registers all 11 bundled TTFs into ui.FACE_USER + 0..10
    desktop_src = (ROOT / "pkg/app_desktop/src/app_desktop.blood").read_text(encoding="utf-8")
    desk_fonts = re.findall(r'\(\s*ui\.FACE_USER(?:\s*\+\s*\d+u8)?\s*,\s*"([^"]+)"', desktop_src)
    if len(desk_fonts) < 11:
        fail(f"Expected 11 ui.FACE_USER font bindings in pkg/app_desktop/src/app_desktop.blood, found {len(desk_fonts)}")
    for rel_font in desk_fonts:
        asset_path = ROOT / "assets" / rel_font
        if not asset_path.is_file() or asset_path.stat().st_size == 0:
            fail(f"Missing font asset referenced by app_desktop.blood: assets/{rel_font}")

    # Verify iOS registers all 11 bundled TTFs into ui.FACE_USER + 0..10
    ios_src = (ROOT / "pkg/app_ios/src/app_ios.blood").read_text(encoding="utf-8")
    ios_fonts = re.findall(r'\(\s*ui\.FACE_USER(?:\s*\+\s*\d+u8)?\s*,\s*"([^"]+)"', ios_src)
    if len(ios_fonts) < 11:
        fail(f"Expected 11 ui.FACE_USER font bindings in pkg/app_ios/src/app_ios.blood, found {len(ios_fonts)}")
    for rel_font in ios_fonts:
        asset_path = ROOT / "assets" / rel_font
        if not asset_path.is_file() or asset_path.stat().st_size == 0:
            fail(f"Missing font asset referenced by app_ios.blood: assets/{rel_font}")
    print(f"OK: font face bindings (Android: {len(bound_faces)} bound; Desktop: {len(desk_fonts)} FACE_USER; iOS: {len(ios_fonts)} FACE_USER)")


def check_package_caps_manifests() -> None:
    """Every workspace package.blood manifest must declare explicit `caps:`."""
    manifests = sorted((ROOT / "pkg").glob("*/package.blood"))
    if not manifests:
        fail("No pkg/*/package.blood manifests found")
        return
    missing = [str(m.relative_to(ROOT)) for m in manifests if not re.search(r"^\s*caps\s*:", m.read_text(encoding="utf-8"), re.MULTILINE)]
    if missing:
        fail(f"Package manifest(s) missing explicit `caps:` declaration: {', '.join(missing)}")
    else:
        print(f"OK: all {len(manifests)} workspace package.blood manifests declare explicit caps")


def check_ios_oauth_redirect_parity() -> None:
    """Android OAuth scheme is derived from Gradle applicationId; verify iOS Info.plist matches it."""
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    m = re.search(r'applicationId\s*=\s*"([^"]+)"', gradle)
    if not m:
        fail("Could not parse applicationId from android/app/build.gradle.kts")
        return
    expected_scheme = m.group(1)
    plist = (ROOT / "ios/Info.plist").read_text(encoding="utf-8")
    if f"<string>{expected_scheme}</string>" not in plist:
        fail(f"ios/Info.plist missing CFBundleURLSchemes {expected_scheme}")
    else:
        print(f"OK: iOS Info.plist OAuth scheme matches Gradle applicationId ({expected_scheme})")


def check_state_machine_invariants() -> None:
    # 1. Zero 999_999_999 magic sentinel literals across Blood sources
    for p in (ROOT / "pkg").rglob("*.blood"):
        if "999_999_999" in p.read_text(encoding="utf-8"):
            fail(f"Magic sentinel 999_999_999 found in {p.relative_to(ROOT)} (use Option<T> instead)")

    # 2. Zero pending_* single-slot side-effect fields on BoardApp
    ui_src = (ROOT / "pkg/ui_chess/src/ui_chess.blood").read_text(encoding="utf-8")
    pending_fields = re.findall(r"\bpub\s+(pending_[a-z0-9_]+)\s*:", ui_src)
    if pending_fields:
        fail(f"Single-slot pending_* fields on BoardApp (use FIFO HostEffect queue): {', '.join(pending_fields)}")

    # 3. Zero hardcoded active_engine_id == "..." UI switches in ui_chess
    for p in [ROOT / "pkg/ui_chess/src/ui_chess.blood", ROOT / "pkg/ui_chess/src/components.blood"]:
        hits = re.findall(r'active_engine_id\s*==\s*"[a-z0-9_]+"', p.read_text(encoding="utf-8"))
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
    engine_notice_map = {
        "libstockfish.so": "assets/stockfish/SOURCE.txt",
        "libberserk.so": "assets/berserk/SOURCE.txt",
        "libpatricia.so": "assets/patricia/SOURCE.txt",
        "libplentychess.so": "assets/plentychess/SOURCE.txt",
        "liblc0.so": "assets/lc0/SOURCE.txt",
    }
    checked = 0
    for apk in apks:
        is_test_apk = "androidtest" in apk.name.lower()
        apk_has_libjchess = False
        bundled_engines: set[str] = set()
        with zipfile.ZipFile(apk) as zf, tempfile.TemporaryDirectory() as td:
            names = set(zf.namelist())
            for name in sorted(names):
                if not name.endswith(".so"):
                    continue
                base = Path(name).name
                if base == "libjchess.so":
                    apk_has_libjchess = True
                if base in engine_notice_map:
                    bundled_engines.add(base)
                out = Path(td) / base
                out.write_bytes(zf.read(name))
                try:
                    verify_elf_16k_alignment(out)
                except RuntimeError as exc:
                    fail(f"{apk.name} -> {name} failed 16 KiB ELF alignment: {exc}")
                try:
                    verify_elf_hardening(out, require_bind_now=True)
                except RuntimeError as exc:
                    fail(f"{apk.name} -> {name} failed ELF hardening: {exc}")
                checked += 1
            if require_apk and not is_test_apk:
                for eng_so in sorted(bundled_engines):
                    req_notice = engine_notice_map[eng_so]
                    if req_notice not in names:
                        fail(f"{apk.name} bundles {eng_so} but is missing {req_notice}")
        if require_apk and not is_test_apk and not apk_has_libjchess:
            fail(f"--require-apk set but libjchess.so was not packaged in {apk.name}")
            return
    print(f"OK: all {checked} .so binaries inside {len(apks)} built APK(s) pass 16 KiB alignment & ELF hardening")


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
    jni_src = (ROOT / "pkg/app_android/android/host/engine_jni.c").read_text(encoding="utf-8")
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
            for s_cp, e_cp in zip(start_codes, end_codes, strict=True):
                if s_cp != 0xFFFF:
                    cps.update(range(s_cp, e_cp + 1))
    return cps


def check_ui_glyph_coverage() -> None:
    fonts = [
        ROOT / "assets/fonts/outfit_regular.ttf",
        ROOT / "assets/fonts/outfit_medium.ttf",
        ROOT / "assets/fonts/outfit_semibold.ttf",
        ROOT / "assets/fonts/outfit_bold.ttf",
        ROOT / "assets/fonts/ibm_plex_mono_regular.ttf",
        ROOT / "assets/fonts/ibm_plex_mono_bold.ttf",
        ROOT / "assets/fonts/jchess_figurine.ttf",
        ROOT / "assets/fonts/ibm_plex_sans_regular.ttf",
        ROOT / "assets/fonts/ibm_plex_sans_medium.ttf",
        ROOT / "assets/fonts/ibm_plex_sans_semibold.ttf",
        ROOT / "assets/fonts/ibm_plex_sans_bold.ttf",
    ]
    font_cps: list[tuple[str, set[int]]] = []
    for fpath in fonts:
        cps = _read_ttf_codepoints(fpath)
        if cps is None:
            fail(f"missing or invalid TTF cmap in {fpath.relative_to(ROOT)}")
            return
        font_cps.append((fpath.name, cps))

    # Outfit weights cover all Latin UI literals; IBM Plex Sans weights cover Cyrillic locales (ru, uk) & endonyms;
    # chess figurines U+2654..U+265F are covered by jchess_figurine.ttf.
    outfit_common = set.intersection(*(cps for name, cps in font_cps if name.startswith("outfit_")))
    plex_sans_common = set.intersection(*(cps for name, cps in font_cps if name.startswith("ibm_plex_sans_")))
    figurine_cps = next(cps for name, cps in font_cps if name == "jchess_figurine.ttf")
    for cp in range(0x2654, 0x2660):
        if cp not in figurine_cps:
            fail(f"assets/fonts/jchess_figurine.ttf missing chess figurine U+{cp:04X}")
            return
    ui_pkgs = ["i18n", "ui_chess", "ui_kit", "app_android", "app_desktop", "app_ios"]
    str_lit_re = re.compile(r'"((?:[^"\\]|\\.)*)"')
    missing: list[str] = []
    for pkg in ui_pkgs:
        for p in sorted((ROOT / "pkg" / pkg / "src").glob("*.blood")):
            if p.name.endswith("_tests.blood"):
                continue
            is_cyrillic_table = pkg == "i18n" and p.name in ("loc_ru.blood", "loc_uk.blood")
            for lineno, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("//", 1)[0]
                for m in str_lit_re.finditer(code):
                    for ch in m.group(1):
                        cp = ord(ch)
                        if cp < 128:
                            continue
                        if pkg == "i18n" and p.name == "notation.blood" and 0x2654 <= cp <= 0x265F:
                            continue
                        if is_cyrillic_table or (pkg == "i18n" and p.name in ("i18n.blood", "notation.blood") and 0x0400 <= cp <= 0x04FF):
                            if cp not in plex_sans_common:
                                missing.append(f"{pkg}/{p.name}:{lineno} U+{cp:04X} (missing from ibm_plex_sans)")
                            continue
                        if cp not in outfit_common:
                            missing.append(f"{pkg}/{p.name}:{lineno} U+{cp:04X}")
    if missing:
        fail(f"UI string literals use glyphs missing from bundled TTF weights (tofu box): {missing[:5]}")
        return
    print(f"OK: all UI string literals across {len(ui_pkgs)} UI packages covered by all {len(fonts)} bundled TTF fonts ({len(outfit_common)} Outfit + {len(plex_sans_common)} IBM Plex Sans glyphs)")


def check_piece_svg_assets() -> None:
    themes = ("regent", "vertex", "pebble")
    pieces = (
        "white_king.svg",
        "white_queen.svg",
        "white_rook.svg",
        "white_bishop.svg",
        "white_knight.svg",
        "white_pawn.svg",
        "black_king.svg",
        "black_queen.svg",
        "black_rook.svg",
        "black_bishop.svg",
        "black_knight.svg",
        "black_pawn.svg",
    )
    missing: list[str] = []
    for th in themes:
        for pc in pieces:
            p = ROOT / "assets/pieces" / th / pc
            if not p.is_file() or p.stat().st_size == 0:
                missing.append(f"{th}/{pc}")
    if missing:
        fail(f"missing or empty piece SVG asset(s): {missing[:6]}")
        return
    print(f"OK: all {len(themes) * len(pieces)} piece SVGs present and non-empty across {len(themes)} themes")


def check_vrt_catalog_integrity(require_goldens: bool) -> None:
    """Source-catalog integrity (unique IDs) decoupled from opt-in committed-PNG golden parity."""
    states_src = (ROOT / "pkg/ui_harness/src/states.blood").read_text(encoding="utf-8")
    cat_body = states_src[states_src.find("pub fn build_state_catalog()") :]
    state_ids = re.findall(r'id:\s*"([0-9]+_[^"]+)"', cat_body)
    if not state_ids:
        fail("pkg/ui_harness/src/states.blood: build_state_catalog() has 0 states")
        return
    dupes = sorted({sid for sid in state_ids if state_ids.count(sid) > 1})
    if dupes:
        fail(f"pkg/ui_harness/src/states.blood has duplicate state ID(s): {dupes[:5]}")
        return
    if require_goldens:
        missing_vrt = [sid for sid in state_ids if not (ROOT / f"docs/ui_states/vrt/{sid}.png").exists()]
        if missing_vrt:
            fail(f"docs/ui_states/vrt/ missing rendered PNG(s) for states.blood: {missing_vrt[:5]}")
            return
        print(f"OK: VRT catalog + golden PNG parity ({len(state_ids)} states matched in docs/ui_states/vrt/)")
    else:
        print(f"OK: VRT source catalog integrity ({len(state_ids)} unique states in states.blood)")


def check_no_glyph_only_buttons() -> None:
    """Reject raw glyph-only interactive buttons (×, •••, ‹, ›, |<, >|, <, >, i, i v)
    in ui_chess/ui_kit so all icon controls use typed IconId SVGs + a11y labels.
    Real chess NAG notation (!, ?, !!, ??, !?, ?!, =, +=, =+, +-, -+) is exempt."""
    banned = {"×", "•••", "‹", "›", "|<", ">|", "<", ">", "i", "i v"}
    btn_re = re.compile(r'v\.button_(?:styled|box)\s*\(\s*"[^"]*"\s*,\s*"([^"]+)"')
    hits: list[str] = []
    for pkg in ("ui_chess", "ui_kit"):
        for path in sorted((ROOT / "pkg" / pkg / "src").glob("*.blood")):
            if path.name.endswith("_tests.blood"):
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for m in btn_re.finditer(line):
                    lbl = m.group(1)
                    if lbl in banned:
                        hits.append(f"{path.relative_to(ROOT)}:{lineno}: {lbl!r}")
    if hits:
        fail(f"glyph-only interactive button(s) found (use draw_icon_btn + IconId): {hits[:6]}")
    else:
        print("OK: zero glyph-only interactive buttons across ui_chess and ui_kit")


def check_ios_parity() -> None:
    """Linux-runnable iOS ABI, XcodeGen folder-reference, framework, and license parity checks."""
    app_ios = (ROOT / "pkg/app_ios/src/app_ios.blood").read_text(encoding="utf-8")
    bridge = (ROOT / "ios/JChessBridge.h").read_text(encoding="utf-8")
    exports = sorted(set(re.findall(r'@export\("(jchess_ios_[a-zA-Z0-9_]+)"\)', app_ios)))
    missing_decls = [sym for sym in exports if not re.search(rf"\b{re.escape(sym)}\s*\(", bridge)]
    if missing_decls:
        fail(f"ios/JChessBridge.h missing @export declarations: {missing_decls}")
    else:
        print(f"OK: all {len(exports)} iOS @export symbols declared in ios/JChessBridge.h")

    proj = (ROOT / "ios/project.yml").read_text(encoding="utf-8")
    if "type: folder" not in proj or "../assets" not in proj:
        fail("ios/project.yml must mount ../assets with `type: folder` to avoid SVG collisions")
    req_fws = [
        "Metal.framework",
        "QuartzCore.framework",
        "CoreText.framework",
        "CoreGraphics.framework",
        "ImageIO.framework",
        "UniformTypeIdentifiers.framework",
        "CoreVideo.framework",
        "IOSurface.framework",
    ]
    missing_fws = [fw for fw in req_fws if fw not in proj]
    if missing_fws:
        fail(f"ios/project.yml missing required Apple frameworks: {missing_fws}")
    else:
        print("OK: ios/project.yml mounts ../assets as folder and links all 8 required Apple frameworks")

    pat = json.loads((ROOT / "native/patricia.json").read_text(encoding="utf-8"))
    if pat.get("license") != "MIT":
        fail(f"native/patricia.json license must be 'MIT' (got {pat.get('license')!r})")
    else:
        print("OK: native/patricia.json declares verified MIT license")

    ort = json.loads((ROOT / "native/onnxruntime_ios.json").read_text(encoding="utf-8"))
    if ort.get("license") != "MIT":
        fail(f"native/onnxruntime_ios.json license must be 'MIT' (got {ort.get('license')!r})")
    else:
        print("OK: native/onnxruntime_ios.json declares verified MIT license")

    privacy_path = ROOT / "ios/PrivacyInfo.xcprivacy"
    if not privacy_path.is_file():
        fail("ios/PrivacyInfo.xcprivacy is missing")
    else:
        try:
            privacy_plist = plistlib.loads(privacy_path.read_bytes())
        except Exception as exc:
            fail(f"ios/PrivacyInfo.xcprivacy is not valid plist XML: {exc}")
        else:
            if not isinstance(privacy_plist, dict):
                fail("ios/PrivacyInfo.xcprivacy root must be a plist dict")
            elif "PrivacyInfo.xcprivacy" not in proj:
                fail("ios/project.yml must include PrivacyInfo.xcprivacy in app sources")
            else:
                print("OK: ios/PrivacyInfo.xcprivacy is valid XML and referenced in ios/project.yml")

    # Ensure JChessAppBase and JChess-AppStoreMit reference zero GPL frameworks, zero EngineResources,
    # and zero codeSign: false, while JChess-SideloadFull owns all 4 GPL frameworks & EngineResources.
    gpl_fws = ("JChessStockfish", "JChessBerserk", "JChessPlentyChess", "JChessLc0")
    proj_targets_only = proj.split("\nschemes:", 1)[0]
    section_re = re.compile(
        r"(?ms)^  (JChessAppBase|JChess-AppStoreMit|JChess-SideloadFull):\n(.*?)(?=^  [A-Za-z0-9_-]+:|\n^[a-zA-Z]|\Z)"
    )
    sections_by_name: dict[str, str] = {}
    for match in section_re.finditer(proj_targets_only):
        sections_by_name[match.group(1)] = match.group(2)

    for sec_name in ("JChessAppBase", "JChess-AppStoreMit"):
        if sec_name not in sections_by_name:
            fail(f"ios/project.yml missing expected target section {sec_name}")
            continue
        sec_body = sections_by_name[sec_name]
        for gfw in gpl_fws:
            if gfw in sec_body:
                fail(f"ios/project.yml section {sec_name} must not reference GPL framework {gfw}")
        if "EngineResources" in sec_body or "engine-resources" in sec_body:
            fail(f"ios/project.yml section {sec_name} must not mount EngineResources")
        if re.search(r"\bcodeSign\s*:\s*false\b", sec_body):
            fail(f"ios/project.yml section {sec_name} must not set codeSign: false")

    if "JChess-SideloadFull" not in sections_by_name:
        fail("ios/project.yml missing JChess-SideloadFull target section")
    else:
        sl_body = sections_by_name["JChess-SideloadFull"]
        missing_sl_fws = [gfw for gfw in gpl_fws if gfw not in sl_body]
        if missing_sl_fws:
            fail(f"ios/project.yml JChess-SideloadFull missing GPL framework(s): {missing_sl_fws}")
        if "../build/ios/EngineResources" not in sl_body:
            fail("ios/project.yml JChess-SideloadFull must mount ../build/ios/EngineResources")
        if not missing_sl_fws and "../build/ios/EngineResources" in sl_body:
            print(
                "OK: ios/project.yml isolates 4 GPL frameworks + EngineResources strictly to JChess-SideloadFull "
                "(AppStoreMit & JChessAppBase remain 100% MIT-only)"
            )

    rel_wf = ROOT / ".github/workflows/release.yml"
    if rel_wf.is_file():
        rel_text = rel_wf.read_text(encoding="utf-8")
        if "JChess-SideloadFull" in rel_text:
            fail(".github/workflows/release.yml must not publish JChess-SideloadFull (remains AppStoreMit-only)")
        else:
            print("OK: .github/workflows/release.yml remains strictly AppStoreMit-only (zero SideloadFull publishing)")

    # Shared assets/ must never bundle engine weights or ONNX models
    forbidden_exts = (".nnue", ".nn", ".bin", ".pb.gz", ".onnx")
    bad_assets = [
        str(p.relative_to(ROOT))
        for p in sorted((ROOT / "assets").rglob("*"))
        if p.is_file() and p.name.lower().endswith(forbidden_exts)
    ]
    if bad_assets:
        fail(f"Shared assets/ must not contain engine weight/model files: {bad_assets[:5]}")
    else:
        print("OK: shared assets/ contains zero .nnue/.nn/.bin/.pb.gz/.onnx files")


def check_doc_catalog_sync() -> None:
    """Verify docs/UI_STATES_CATALOG.md, README counts, and relative markdown links never drift."""
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts/gen_ui_catalog.py"), "--check"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        fail(res.stderr.strip() or "scripts/gen_ui_catalog.py --check failed")

    from gen_ui_catalog import parse_states

    states_src = (ROOT / "pkg/ui_harness/src/states.blood").read_text(encoding="utf-8")
    catalog_entries = parse_states(states_src)
    expected_count = len(catalog_entries)
    count_re = re.compile(rf"(?:\({expected_count}\)|\b{expected_count}(?:[- ]state|\s+(?:GPU|deterministic|headless|states)))", re.IGNORECASE)
    for doc_rel in ("README.md", "pkg/ui_harness/README.md"):
        doc_text = (ROOT / doc_rel).read_text(encoding="utf-8")
        if not count_re.search(doc_text):
            fail(f"{doc_rel} does not reference current VRT state count ({expected_count}) in a state-count phrase")
    manifest_path = ROOT / "vrt-out/harness/manifest.jsonl"
    if manifest_path.is_file():
        expected_ids = {e.state_id for e in catalog_entries}
        rendered_ids: set[str] = set()
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                if "id" in obj:
                    rendered_ids.add(str(obj["id"]))
        missing_ids = sorted(expected_ids - rendered_ids)
        if missing_ids:
            fail(f"vrt-out/harness/manifest.jsonl missing {len(missing_ids)} catalog state(s): {missing_ids[:5]}")

    link_re = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    broken: list[str] = []
    md_files = [ROOT / "README.md", ROOT / "pkg/ui_harness/README.md", *sorted((ROOT / "docs").glob("*.md"))]
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        for m in link_re.finditer(text):
            raw_target = m.group(1).strip()
            if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                continue
            target_no_anchor = raw_target.split("#", 1)[0].split("?", 1)[0]
            if not target_no_anchor:
                continue
            resolved = (md.parent / target_no_anchor).resolve()
            if not resolved.exists():
                broken.append(f"{md.relative_to(ROOT)} -> {raw_target}")
    if broken:
        fail(f"Broken relative markdown link(s): {broken[:8]}")
    else:
        print(f"OK: doc catalog sync ({expected_count} states, {len(md_files)} markdown docs verified, 0 broken links)")


def check_security_and_supply_chain_invariants() -> None:
    """Verify THIRD_PARTY_NOTICES parity, native/*.json pin hygiene, Python AST safety,
    Blood least-privilege caps policy, and AndroidManifest.xml security flags."""
    # 1. THIRD_PARTY_NOTICES.md parity between repo root and bundled assets
    root_notices = ROOT / "THIRD_PARTY_NOTICES.md"
    asset_notices = ROOT / "assets/licenses/THIRD_PARTY_NOTICES.md"
    if not root_notices.is_file() or not asset_notices.is_file():
        fail("Missing THIRD_PARTY_NOTICES.md or assets/licenses/THIRD_PARTY_NOTICES.md")
    elif root_notices.read_bytes() != asset_notices.read_bytes():
        fail("assets/licenses/THIRD_PARTY_NOTICES.md is out of sync with repo root THIRD_PARTY_NOTICES.md")

    # 2. native/*.json HTTPS-only + 64-hex SHA-256 + license field
    hex64_re = re.compile(r"^[0-9a-fA-F]{64}$")

    def _walk_pin(nj_path: Path, obj: object, prefix: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, str):
                    if k.endswith("url") and not v.startswith("https://"):
                        fail(f"{nj_path.relative_to(ROOT)}:{prefix}{k} must use https:// (got {v})")
                    if k.endswith("sha256") and not hex64_re.match(v):
                        fail(f"{nj_path.relative_to(ROOT)}:{prefix}{k} must be 64-hex SHA-256 (got {v})")
                else:
                    _walk_pin(nj_path, v, f"{prefix}{k}.")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _walk_pin(nj_path, item, f"{prefix}[{idx}].")

    native_jsons = sorted((ROOT / "native").glob("*.json"))
    for nj in native_jsons:
        data = json.loads(nj.read_text(encoding="utf-8"))
        if not isinstance(data.get("license"), str) or not data["license"].strip():
            fail(f"{nj.relative_to(ROOT)} missing non-empty 'license' field")
        _walk_pin(nj, data, "")

    # 3. Python AST check banning bare tarfile.extractall() without filter= and shell=True
    import ast

    for py in sorted((ROOT / "scripts").glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and node.func.attr == "extractall":
                    kw_names = {kw.arg for kw in node.keywords}
                    if "filter" not in kw_names:
                        fail(f"{py.relative_to(ROOT)}:{node.lineno} calls extractall() without filter='data'")
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        fail(f"{py.relative_to(ROOT)}:{node.lineno} passes shell=True")

    # 4. Blood caps least-privilege policy
    ws_text = (ROOT / "workspace.blood").read_text(encoding="utf-8")
    if "caps:" in ws_text:
        fail("workspace.blood must not declare workspace-wide caps")
    for mobile_pkg in ("pkg/app_android/package.blood", "pkg/app_ios/package.blood"):
        mtext = (ROOT / mobile_pkg).read_text(encoding="utf-8")
        if ".Process" in mtext:
            fail(f"{mobile_pkg} must not request .Process capability")
    for pure_pkg in ("chess", "engine", "i18n", "masters", "openings", "assets_svg", "ui_kit", "ui_stories"):
        ptext = (ROOT / "pkg" / pure_pkg / "package.blood").read_text(encoding="utf-8")
        if not re.search(r"^\s*caps:\s*\[\s*\]", ptext, flags=re.MULTILINE):
            fail(f"pkg/{pure_pkg}/package.blood must remain pure (caps: [])")

    # 5. AndroidManifest.xml security flags
    manifest_text = (ROOT / "android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    if 'android:allowBackup="false"' not in manifest_text:
        fail("AndroidManifest.xml must set android:allowBackup=\"false\"")
    if 'android:usesCleartextTraffic="true"' in manifest_text:
        fail("AndroidManifest.xml must not enable usesCleartextTraffic")
    if 'android:name="androidx.core.content.FileProvider"' in manifest_text and 'android:exported="false"' not in manifest_text:
        fail("AndroidManifest.xml FileProvider must set android:exported=\"false\"")

    print(f"OK: security & supply-chain invariants ({len(native_jsons)} native/*.json pins, AST safety, caps, AndroidManifest)")


def check_i18n_codegen() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts/gen_i18n.py"), "--check"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        fail(res.stderr.strip() or res.stdout.strip() or "scripts/gen_i18n.py --check failed")
    else:
        print(res.stdout.strip())


def check_build_info_codegen() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts/gen_build_info.py"), "--check"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        fail(res.stderr.strip() or res.stdout.strip() or "scripts/gen_build_info.py --check failed")
    else:
        print(res.stdout.strip())


def check_diagnostic_codes_codegen() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts/gen_diagnostic_codes.py"), "--check"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        fail(res.stderr.strip() or res.stdout.strip() or "scripts/gen_diagnostic_codes.py --check failed")
    else:
        print(res.stdout.strip())


def main() -> None:
    require_apk = "--require-apk" in sys.argv[1:]
    require_goldens = "--require-goldens" in sys.argv[1:]
    check_i18n_codegen()
    check_build_info_codegen()
    check_diagnostic_codes_codegen()
    check_font_face_bindings()
    check_ui_glyph_coverage()
    check_piece_svg_assets()
    check_no_glyph_only_buttons()
    check_package_caps_manifests()
    check_ios_oauth_redirect_parity()
    check_ios_parity()
    check_state_machine_invariants()
    check_vrt_catalog_integrity(require_goldens=require_goldens)
    check_doc_catalog_sync()
    check_jni_descriptor_parity()
    check_apk_16k_alignment(require_apk=require_apk)
    check_security_and_supply_chain_invariants()
    if ERRORS:
        sys.exit(1)
    print("=== audit_invariants OK ===")


if __name__ == "__main__":
    main()
