#!/usr/bin/env python3
"""Build, fetch & verify embedded iOS `.xcframework` dependencies:
- MIT Patricia 5.1 (`JChessPatricia.xcframework`, dynamic, dlopen-loaded by EngineSupervisor)
- MIT Microsoft ONNX Runtime 1.30.0 (`onnxruntime.xcframework`, static, linked by Maia2OrtBridge)
- Flavor license compliance checks (`AppStoreMit` vs `SideloadFull`).
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from engine_build_lib import extract_tar_safe, fetch_verified

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"
DEFAULT_FW_OUT = ROOT / "build/ios/frameworks"
DEFAULT_ORT_INCLUDE_OUT = ROOT / "build/ios/include/onnxruntime"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "plentychess", "lc0"],
}

APPSTORE_MIT_ALLOWED_FRAMEWORKS: frozenset[str] = frozenset({"JChessPatricia.framework"})

GPL_IOS_FRAMEWORK_MARKERS: tuple[str, ...] = (
    "JChessStockfish.framework",
    "JChessBerserk.framework",
    "JChessPlentyChess.framework",
    "JChessLc0.framework",
)

DISALLOWED_APPSTORE_WEIGHT_EXTENSIONS: tuple[str, ...] = (
    ".nnue",
    ".pb.gz",
    ".nn",
    ".bin",
    ".onnx",
)

PATRICIA_EXPORTED_SYMBOLS: tuple[str, ...] = (
    "_jchess_uci_start",
    "_jchess_uci_send",
    "_jchess_uci_read",
    "_jchess_uci_stop",
)


def verify_flavor_licenses(flavor: str) -> list[str]:
    engines = FLAVOR_ENGINES[flavor]
    for eng in engines:
        manifest_path = NATIVE_DIR / f"{eng}.json"
        if not manifest_path.is_file():
            raise RuntimeError(f"missing native engine manifest: {manifest_path}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        lic = str(data.get("license", ""))
        if flavor == "appstore_mit" and lic != "MIT":
            raise RuntimeError(f"AppStoreMit flavor refuses non-MIT engine {eng!r} (license={lic!r})")
    ort_manifest = NATIVE_DIR / "onnxruntime_ios.json"
    if not ort_manifest.is_file():
        raise RuntimeError(f"missing ONNX Runtime iOS manifest: {ort_manifest}")
    ort_data = json.loads(ort_manifest.read_text(encoding="utf-8"))
    if str(ort_data.get("license", "")) != "MIT":
        raise RuntimeError(f"onnxruntime_ios.json must be MIT (got {ort_data.get('license')!r})")
    return engines


def verify_ipa_flavor_compliance(ipa_path: Path, flavor: str) -> None:
    """Hard-fail if an IPA lacks a valid PrivacyInfo.xcprivacy or if an AppStoreMit IPA
    contains any non-allowlisted framework, GPL engine marker, or bundled weight/model file."""
    if not ipa_path.is_file():
        raise RuntimeError(f"IPA not found: {ipa_path}")
    with zipfile.ZipFile(ipa_path, "r") as zf:
        names = zf.namelist()
        privacy_re = re.compile(r"^Payload/[^/]+\.app/PrivacyInfo\.xcprivacy$")
        privacy_entries = [n for n in names if privacy_re.match(n)]
        if not privacy_entries:
            raise RuntimeError(f"IPA {ipa_path.name} is missing Payload/<App>.app/PrivacyInfo.xcprivacy")
        try:
            parsed_privacy = plistlib.loads(zf.read(privacy_entries[0]))
        except Exception as exc:
            raise RuntimeError(f"IPA {ipa_path.name} has invalid PrivacyInfo.xcprivacy XML: {exc}") from exc
        if not isinstance(parsed_privacy, dict):
            raise RuntimeError(f"IPA {ipa_path.name} PrivacyInfo.xcprivacy root must be a plist dict")

    if flavor == "appstore_mit":
        fw_re = re.compile(r"^Payload/[^/]+\.app/Frameworks/([^/]+\.framework)(?:/|$)")
        embedded_frameworks = sorted({m.group(1) for n in names if (m := fw_re.match(n)) is not None})
        disallowed_frameworks = [fw for fw in embedded_frameworks if fw not in APPSTORE_MIT_ALLOWED_FRAMEWORKS]
        if disallowed_frameworks:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} embeds non-allowlisted framework(s): "
                f"{disallowed_frameworks} (allowed: {sorted(APPSTORE_MIT_ALLOWED_FRAMEWORKS)})"
            )
        forbidden = [
            n
            for n in names
            if any(marker in n for marker in GPL_IOS_FRAMEWORK_MARKERS)
            or n.lower().endswith(DISALLOWED_APPSTORE_WEIGHT_EXTENSIONS)
        ]
        if forbidden:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} contains disallowed engine/weight artifacts: {forbidden[:5]}"
            )


def _safe_extract_zip(zf: zipfile.ZipFile, dest: Path) -> None:
    dest_resolved = dest.resolve()
    for info in zf.infolist():
        target = (dest_resolved / info.filename).resolve()
        if not str(target).startswith(str(dest_resolved)):
            raise RuntimeError(f"unsafe zip path traversal entry: {info.filename}")
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, target.open("wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)


def _stage_ort_headers(
    fw_path: Path,
    include_dir: Path = DEFAULT_ORT_INCLUDE_OUT,
    nupkg_path: Path | None = None,
) -> Path:
    """Stage ONNX Runtime C/C++ headers into build/ios/include/onnxruntime/ so
    `#include <onnxruntime/onnxruntime_c_api.h>` resolves cleanly in Xcode."""
    if include_dir.exists():
        shutil.rmtree(include_dir)
    include_dir.mkdir(parents=True, exist_ok=True)

    header_candidates = (
        fw_path / "ios-arm64/onnxruntime.framework/Headers",
        fw_path / "ios-arm64_x86_64-simulator/onnxruntime.framework/Headers",
        fw_path / "ios-arm64/Headers",
        fw_path / "Headers",
    )
    copied = 0
    for src_dir in header_candidates:
        if src_dir.is_dir():
            for hdr in sorted(src_dir.glob("*.h")):
                shutil.copy2(hdr, include_dir / hdr.name)
                copied += 1
            if copied > 0:
                break

    if copied == 0 and nupkg_path is not None and nupkg_path.is_file():
        with zipfile.ZipFile(nupkg_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = info.filename.replace("\\", "/")
                if norm.startswith("build/native/include/") and norm.endswith(".h"):
                    dest = include_dir / Path(norm).name
                    with zf.open(info, "r") as src_f, dest.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    copied += 1

    c_api_hdr = include_dir / "onnxruntime_c_api.h"
    if not c_api_hdr.is_file():
        raise RuntimeError(f"failed to stage ONNX Runtime headers into {include_dir} (missing onnxruntime_c_api.h)")
    return include_dir


def fetch_onnxruntime_ios_xcframework(
    out_dir: Path,
    include_dir: Path = DEFAULT_ORT_INCLUDE_OUT,
) -> Path:
    """Fetch SHA-256-verified Microsoft.ML.OnnxRuntime NuGet package, extract onnxruntime.xcframework,
    and stage ONNX Runtime headers into build/ios/include/onnxruntime/."""
    pins = json.loads((NATIVE_DIR / "onnxruntime_ios.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    fw_path = out_dir / "onnxruntime.xcframework"
    marker = fw_path / ".jchess_ort_version"
    cache = ROOT / "build/ios/cache"
    nupkg = cache / f"microsoft.ml.onnxruntime.{pins['version']}.nupkg"
    if fw_path.is_dir() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == str(pins["version"]):
        if not (include_dir / "onnxruntime_c_api.h").is_file():
            _stage_ort_headers(fw_path, include_dir, nupkg if nupkg.is_file() else None)
        print(f"OK: cached {fw_path} ({pins['version']}, headers in {include_dir})")
        return fw_path

    cache.mkdir(parents=True, exist_ok=True)
    fetch_verified(pins["url"], nupkg, pins["sha256"])

    if fw_path.exists():
        shutil.rmtree(fw_path)
    with zipfile.ZipFile(nupkg, "r") as outer:
        xc_bytes = outer.read(pins["xcframework_entry"])
    with zipfile.ZipFile(io.BytesIO(xc_bytes), "r") as inner:
        _safe_extract_zip(inner, out_dir)

    dev_slice = fw_path / "ios-arm64/onnxruntime.framework/onnxruntime"
    sim_slice = fw_path / "ios-arm64_x86_64-simulator/onnxruntime.framework/onnxruntime"
    if not dev_slice.is_file() or not sim_slice.is_file():
        raise RuntimeError(f"extracted {fw_path} missing expected iOS slices")
    _stage_ort_headers(fw_path, include_dir, nupkg)
    marker.write_text(str(pins["version"]), encoding="utf-8")
    print(f"OK: extracted {fw_path} ({pins['version']}, device + simulator slices & headers verified)")
    return fw_path


def _write_framework_plist(plist_path: Path, name: str, bundle_id: str, version: str, sdk: str) -> None:
    if sdk == "iphoneos":
        supported_platform = "iPhoneOS"
    elif sdk == "iphonesimulator":
        supported_platform = "iPhoneSimulator"
    else:
        raise ValueError(f"unsupported iOS SDK for framework Info.plist: {sdk!r}")
    plist_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>CFBundleDevelopmentRegion</key><string>en</string>\n"
        f"  <key>CFBundleExecutable</key><string>{xml_escape(name)}</string>\n"
        f"  <key>CFBundleIdentifier</key><string>{xml_escape(bundle_id)}</string>\n"
        "  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>\n"
        f"  <key>CFBundleName</key><string>{xml_escape(name)}</string>\n"
        "  <key>CFBundlePackageType</key><string>FMWK</string>\n"
        f"  <key>CFBundleShortVersionString</key><string>{xml_escape(version)}</string>\n"
        "  <key>CFBundleVersion</key><string>1</string>\n"
        f"  <key>CFBundleSupportedPlatforms</key><array><string>{supported_platform}</string></array>\n"
        "  <key>UIDeviceFamily</key><array><integer>1</integer><integer>2</integer></array>\n"
        "  <key>MinimumOSVersion</key><string>16.0</string>\n"
        "</dict>\n"
        "</plist>\n",
        encoding="utf-8",
    )


def build_patricia_ios_xcframework(out_dir: Path) -> Path:
    """Compile Patricia 5.1 (MIT) with patricia_ios_bridge.cpp into JChessPatricia.xcframework."""
    if platform.system() != "Darwin":
        raise RuntimeError("build_patricia_ios_xcframework requires macOS with Xcode command-line tools")

    pins = json.loads((NATIVE_DIR / "patricia.json").read_text(encoding="utf-8"))
    cache = ROOT / "build/patricia"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"patricia-{pins['version']}.tar.gz"
    fetch_verified(pins["url"], tarball, pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    bridge_cpp = ROOT / "ios/Engines/patricia_ios_bridge.cpp"
    if not bridge_cpp.is_file():
        raise RuntimeError(f"missing Patricia iOS bridge: {bridge_cpp}")

    stage = ROOT / "build/ios/patricia-stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)
    exports_list = stage / "jchess_uci.exp"
    exports_list.write_text("\n".join(PATRICIA_EXPORTED_SYMBOLS) + "\n", encoding="utf-8")
    patricia_version = str(pins["version"])

    slices: list[Path] = []
    for sdk, target_triple in (
        ("iphoneos", "arm64-apple-ios16.0"),
        ("iphonesimulator", "arm64-apple-ios16.0-simulator"),
    ):
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"], text=True).strip()
        cc = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang"], text=True).strip()
        cxx = subprocess.check_output(["xcrun", "--sdk", sdk, "--find", "clang++"], text=True).strip()

        fw_dir = stage / sdk / "JChessPatricia.framework"
        fw_dir.mkdir(parents=True, exist_ok=True)
        tb_obj = stage / f"tbprobe-{sdk}.o"
        out_dylib = fw_dir / "JChessPatricia"

        print(f"Building JChessPatricia.framework ({sdk} / {target_triple})...", flush=True)
        subprocess.run(
            [
                cc,
                "-O3",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-c",
                str(src_root / "src/fathom/src/tbprobe.c"),
                "-o",
                str(tb_obj),
            ],
            cwd=src_root,
            check=True,
        )
        subprocess.run(
            [
                cxx,
                "-O3",
                "-std=c++20",
                "-fPIC",
                "-fvisibility=hidden",
                "-target",
                target_triple,
                "-isysroot",
                sdk_path,
                "-I",
                str(src_root / "src"),
                "-dynamiclib",
                "-install_name",
                "@rpath/JChessPatricia.framework/JChessPatricia",
                "-Wl,-exported_symbols_list",
                str(exports_list),
                str(bridge_cpp),
                str(tb_obj),
                "-o",
                str(out_dylib),
            ],
            cwd=src_root,
            check=True,
        )
        _write_framework_plist(
            fw_dir / "Info.plist",
            "JChessPatricia",
            "io.github.jingyonglee.jchess.patricia",
            patricia_version,
            sdk,
        )
        slices.append(fw_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    xcfw = out_dir / "JChessPatricia.xcframework"
    if xcfw.exists():
        shutil.rmtree(xcfw)
    cmd = ["xcodebuild", "-create-xcframework"]
    for s in slices:
        cmd.extend(["-framework", str(s)])
    cmd.extend(["-output", str(xcfw)])
    subprocess.run(cmd, check=True)
    print(f"OK: packaged {xcfw}")
    return xcfw


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build, fetch & verify embedded iOS xcframeworks")
    parser.add_argument("--flavor", choices=sorted(FLAVOR_ENGINES.keys()), default="appstore_mit")
    parser.add_argument("--check-only", action="store_true", help="Verify manifests & licenses only")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_FW_OUT, help="Directory for output .xcframeworks")
    parser.add_argument("--verify-ipa", type=Path, default=None, help="Verify flavor license compliance of a built IPA")
    args = parser.parse_args(argv[1:])

    engines = verify_flavor_licenses(args.flavor)
    if args.verify_ipa is not None:
        verify_ipa_flavor_compliance(args.verify_ipa, args.flavor)
        print(f"OK: IPA {args.verify_ipa.name} passed {args.flavor} compliance audit")
    if args.check_only:
        print(
            f"OK: iOS flavor {args.flavor} manifests & license policy checked "
            f"(check-only, no frameworks built; manifests: {', '.join(engines)})"
        )
        return 0

    fetch_onnxruntime_ios_xcframework(args.output_dir)
    build_patricia_ios_xcframework(args.output_dir)
    print(f"OK: staged MIT iOS frameworks for {args.flavor} (onnxruntime + patricia)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
