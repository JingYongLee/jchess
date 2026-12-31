#!/usr/bin/env python3
"""Build the pinned offline Patricia PIE executable (16 KiB aligned) using Android NDK."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from engine_build_lib import (
    extract_tar_safe,
    fetch_verified,
    llvm_strip,
    ndk_llvm_bin,
    verify_elf_16k_alignment,
)

ROOT = Path(__file__).resolve().parents[1]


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
    fetch_verified(pins["url"], tarball, pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    abis = args.abi or ["arm64-v8a"]
    toolchain = ndk_llvm_bin(args.ndk)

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
                "-Wl,-z,relro,-z,now,-z,noexecstack",
                "src/patricia.cpp",
                str(tb_obj),
                "-lm",
                "-o",
                str(out_bin),
            ],
            cwd=src_root,
            check=True,
        )
        llvm_strip(args.ndk, out_bin)
        verify_elf_16k_alignment(out_bin)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)

    notices = args.output.resolve() / "assets/patricia"
    notices.mkdir(parents=True, exist_ok=True)
    for lic_name in ("LICENSE", "LICENSE.txt", "COPYING"):
        if (src_root / lic_name).is_file():
            shutil.copyfile(src_root / lic_name, notices / "LICENSE")
            break
    (notices / "SOURCE.txt").write_text(
        f"Patricia {pins['version']} ({pins['license']})\n"
        f"Corresponding source: {pins['url']}\n"
        "Unmodified engine source. Build recipe: scripts/build_patricia.py in jchess.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
