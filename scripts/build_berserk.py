#!/usr/bin/env python3
"""Build the pinned offline Berserk 14 PIE executable (16 KiB aligned) using Android NDK."""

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

SOURCES = [
    "attacks.c", "bench.c", "berserk.c", "bits.c", "board.c", "eval.c",
    "history.c", "move.c", "movegen.c", "movepick.c", "perft.c", "random.c",
    "search.c", "see.c", "tb.c", "thread.c", "transposition.c", "uci.c",
    "util.c", "zobrist.c", "nn/accumulator.c", "nn/evaluate.c", "pyrrhic/tbprobe.c",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    pins = json.loads((ROOT / "native/berserk.json").read_text())
    cache = ROOT / "build/berserk"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"berserk-{pins['version']}.tar.gz"
    net_file = cache / pins["network_name"]
    fetch_verified(pins["url"], tarball, pins["sha256"])
    fetch_verified(pins["network_url"], net_file, pins["network_sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    src_dir = src_root / "src"
    shutil.copy2(net_file, src_dir / pins["network_name"])

    abis = args.abi or ["arm64-v8a"]
    toolchain = ndk_llvm_bin(args.ndk)

    for abi in abis:
        triple = "aarch64-linux-android28" if abi == "arm64-v8a" else "x86_64-linux-android28"
        cc = toolchain / f"{triple}-clang"
        arch_flags = ["-march=armv8-a+simd"] if abi == "arm64-v8a" else ["-march=x86-64-v2"]

        out_dir = args.output.resolve() / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / "libberserk.so"

        print(f"Building Berserk {pins['version']} for {abi} -> {out_bin}", flush=True)
        subprocess.run(
            [
                str(cc),
                "-std=gnu11",
                "-O3",
                "-DNDEBUG",
                f'-DVERSION="{pins["version"]}"',
                f'-DEVALFILE="{pins["network_name"]}"',
                *arch_flags,
                "-fPIE",
                "-pie",
                "-Wl,-z,max-page-size=16384",
                "-Wl,-z,relro,-z,now,-z,noexecstack",
                *SOURCES,
                "-lm",
                "-o",
                str(out_bin),
            ],
            cwd=src_dir,
            check=True,
        )
        llvm_strip(args.ndk, out_bin)
        verify_elf_16k_alignment(out_bin)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)

    notices = args.output.resolve() / "assets/berserk"
    notices.mkdir(parents=True, exist_ok=True)
    for lic_name in ("LICENSE", "LICENSE.txt", "COPYING"):
        if (src_root / lic_name).is_file():
            shutil.copyfile(src_root / lic_name, notices / "LICENSE")
            break
    (notices / "SOURCE.txt").write_text(
        f"Berserk {pins['version']} ({pins['license']})\n"
        f"Corresponding source: {pins['url']}\n"
        f"Network: {pins['network_url']}\n"
        "Unmodified engine source. Build recipe: scripts/build_berserk.py in jchess.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
