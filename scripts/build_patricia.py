#!/usr/bin/env python3
"""Build the pinned offline Patricia PIE executable (16 KiB aligned) using Android NDK."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fetch(url: str, target: Path, checksum: str) -> None:
    if not target.exists():
        print(f"Downloading {url}", flush=True)
        temporary = target.with_suffix(".download")
        request = urllib.request.Request(url, headers={"User-Agent": "jchess-native-build/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        temporary.replace(target)
    with target.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != checksum:
        raise ValueError(f"SHA-256 mismatch for {target}: expected {checksum}, received {actual}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    pins = json.loads((ROOT / "native/patricia.json").read_text())
    cache = ROOT / "build/patricia"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"patricia-{pins['version']}.tar.gz"
    fetch(pins["url"], tarball, pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(cache)

    abis = args.abi or ["arm64-v8a"]
    toolchain = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"

    for abi in abis:
        triple = "aarch64-linux-android28" if abi == "arm64-v8a" else "x86_64-linux-android28"
        cxx = toolchain / f"{triple}-clang++"
        cc = toolchain / f"{triple}-clang"
        arch_flags = ["-march=armv8-a+crypto"] if abi == "arm64-v8a" else ["-march=x86-64-v2"]

        out_dir = args.output.resolve() / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / "libpatricia.so"
        tb_obj = cache / f"tbprobe-{abi}.o"

        print(f"Building Patricia {pins['version']} for {abi} -> {out_bin}", flush=True)
        subprocess.run(
            [str(cc), "-O3", *arch_flags, "-fPIE", "-c", "src/fathom/src/tbprobe.c", "-o", str(tb_obj)],
            cwd=src_root,
            check=True,
        )
        subprocess.run(
            [
                str(cxx),
                "-O3",
                "-std=c++20",
                "-ffast-math",
                *arch_flags,
                "-fPIE",
                "-pie",
                "-static-libstdc++",
                "-Wl,-z,max-page-size=16384",
                "src/patricia.cpp",
                str(tb_obj),
                "-lm",
                "-o",
                str(out_bin),
            ],
            cwd=src_root,
            check=True,
        )
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(out_bin)], check=True)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
