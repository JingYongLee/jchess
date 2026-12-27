#!/usr/bin/env python3
"""Build pinned Obsidian v16.0 PIE executable (16 KiB aligned) using Android NDK."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = "v16.0"
URL = f"https://github.com/gab8192/Obsidian/archive/refs/tags/{VERSION}.tar.gz"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    cache = ROOT / "build/obsidian"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"obsidian-{VERSION}.tar.gz"
    if not tarball.exists():
        req = urllib.request.Request(URL, headers={"User-Agent": "jchess-native-build/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r, tarball.open("wb") as o:
            shutil.copyfileobj(r, o)

    src_root = cache / f"Obsidian-{VERSION.lstrip('v')}"
    if not src_root.exists():
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(cache)

    toolchain = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    for abi in (args.abi or ["arm64-v8a"]):
        triple = "aarch64-linux-android28" if abi == "arm64-v8a" else "x86_64-linux-android28"
        cxx = toolchain / f"{triple}-clang++"
        arch_flags = ["-march=armv8-a+simd", "-DNO_THREADS=0"] if abi == "arm64-v8a" else ["-march=x86-64-v2"]
        out_dir = args.output.resolve() / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / "libobsidian.so"

        cpp_files = sorted(str(p) for p in (src_root / "src").rglob("*.cpp"))
        print(f"Building Obsidian {VERSION} for {abi} -> {out_bin}", flush=True)
        subprocess.run(
            [
                str(cxx), "-O3", "-std=c++20", "-DNDEBUG", *arch_flags,
                "-fPIE", "-pie", "-static-libstdc++", "-Wl,-z,max-page-size=16384",
                *cpp_files, "-lm", "-o", str(out_bin),
            ],
            cwd=src_root / "src",
            check=True,
        )
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(out_bin)], check=True)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
