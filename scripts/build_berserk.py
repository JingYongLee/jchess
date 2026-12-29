#!/usr/bin/env python3
"""Build the pinned offline Berserk 14 PIE executable (16 KiB aligned) using Android NDK."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SOURCES = [
    "attacks.c", "bench.c", "berserk.c", "bits.c", "board.c", "eval.c",
    "history.c", "move.c", "movegen.c", "movepick.c", "perft.c", "random.c",
    "search.c", "see.c", "tb.c", "thread.c", "transposition.c", "uci.c",
    "util.c", "zobrist.c", "nn/accumulator.c", "nn/evaluate.c", "pyrrhic/tbprobe.c",
]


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

    pins = json.loads((ROOT / "native/berserk.json").read_text())
    cache = ROOT / "build/berserk"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"berserk-{pins['version']}.tar.gz"
    net_file = cache / pins["network_name"]
    fetch(pins["url"], tarball, pins["sha256"])
    fetch(pins["network_url"], net_file, pins["network_sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(cache)

    src_dir = src_root / "src"
    shutil.copy2(net_file, src_dir / pins["network_name"])

    abis = args.abi or ["arm64-v8a"]
    toolchain = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"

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
                *SOURCES,
                "-lm",
                "-o",
                str(out_bin),
            ],
            cwd=src_dir,
            check=True,
        )
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(out_bin)], check=True)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
