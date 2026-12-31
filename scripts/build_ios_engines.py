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
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from engine_build_lib import extract_tar_safe, fetch_verified

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"
DEFAULT_FW_OUT = ROOT / "build/ios/frameworks"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "plentychess", "lc0"],
}

GPL_IOS_FRAMEWORK_MARKERS: tuple[str, ...] = (
    "JChessStockfish.framework",
    "JChessBerserk.framework",
    "JChessPlentyChess.framework",
    "JChessLc0.framework",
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
    """Hard-fail if an AppStoreMit IPA contains any GPL engine framework or embedded GPL NNUE."""
    if not ipa_path.is_file():
        raise RuntimeError(f"IPA not found: {ipa_path}")
    with zipfile.ZipFile(ipa_path, "r") as zf:
        names = zf.namelist()
    if flavor == "appstore_mit":
        forbidden = [
            n
            for n in names
            if any(marker in n for marker in GPL_IOS_FRAMEWORK_MARKERS)
            or n.endswith(".nnue")
            or n.endswith(".pb.gz")
            or n.endswith(".nn")
            or n.endswith(".bin")
        ]
        if forbidden:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} contains disallowed GPL engine artifacts: {forbidden[:5]}"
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


def fetch_onnxruntime_ios_xcframework(out_dir: Path) -> Path:
    """Fetch SHA-256-verified Microsoft.ML.OnnxRuntime NuGet package and extract onnxruntime.xcframework."""
    pins = json.loads((NATIVE_DIR / "onnxruntime_ios.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    fw_path = out_dir / "onnxruntime.xcframework"
    marker = fw_path / ".jchess_ort_version"
    if fw_path.is_dir() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == str(pins["version"]):
        print(f"OK: cached {fw_path} ({pins['version']})")
        return fw_path

    cache = ROOT / "build/ios/cache"
    cache.mkdir(parents=True, exist_ok=True)
    nupkg = cache / f"microsoft.ml.onnxruntime.{pins['version']}.nupkg"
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
    marker.write_text(str(pins["version"]), encoding="utf-8")
    print(f"OK: extracted {fw_path} ({pins['version']}, device + simulator slices verified)")
    return fw_path


def _write_framework_plist(plist_path: Path, name: str, bundle_id: str) -> None:
    plist_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>CFBundleDevelopmentRegion</key><string>en</string>\n"
        f"  <key>CFBundleExecutable</key><string>{name}</string>\n"
        f"  <key>CFBundleIdentifier</key><string>{bundle_id}</string>\n"
        "  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>\n"
        f"  <key>CFBundleName</key><string>{name}</string>\n"
        "  <key>CFBundlePackageType</key><string>FMWK</string>\n"
        "  <key>CFBundleShortVersionString</key><string>5.1</string>\n"
        "  <key>CFBundleVersion</key><string>1</string>\n"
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
                str(bridge_cpp),
                str(tb_obj),
                "-o",
                str(out_dylib),
            ],
            cwd=src_root,
            check=True,
        )
        _write_framework_plist(fw_dir / "Info.plist", "JChessPatricia", "io.github.jingyonglee.jchess.patricia")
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
    print(f"OK: iOS engine flavor {args.flavor} verified ({len(engines)} engines: {', '.join(engines)})")
    if args.verify_ipa is not None:
        verify_ipa_flavor_compliance(args.verify_ipa, args.flavor)
        print(f"OK: IPA {args.verify_ipa.name} passed {args.flavor} compliance audit")
    if args.check_only:
        return 0

    fetch_onnxruntime_ios_xcframework(args.output_dir)
    build_patricia_ios_xcframework(args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
