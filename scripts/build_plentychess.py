#!/usr/bin/env python3
"""Build pinned PlentyChess b-v8.0.0 PIE executable (16 KiB aligned) using Android NDK."""

from __future__ import annotations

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
    resolve_ndk,
    verify_elf_16k_alignment,
)

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    pins = json.loads((ROOT / "native/plentychess.json").read_text(encoding="utf-8"))
    version = str(pins["version"])
    net_id_pin = str(pins["network_id"])

    ndk = resolve_ndk(args.ndk)
    cache = ROOT / "build/plentychess"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = fetch_verified(pins["url"], cache / f"plentychess-{version}.tar.gz", pins["sha256"])

    src_root = cache / pins["subdir"]
    if not src_root.exists():
        extract_tar_safe(tarball, cache)

    net_id = (src_root / "network.txt").read_text(encoding="utf-8").strip()
    if net_id != net_id_pin:
        raise RuntimeError(f"Expected PlentyChess network {net_id_pin}, got {net_id}")
    net_file = fetch_verified(pins["network_url"], src_root / f"{net_id_pin}.bin", pins["network_sha256"])

    toolchain = ndk_llvm_bin(ndk)
    host_cxx = shutil.which("clang++") or shutil.which("g++") or "c++"
    for abi in args.abi or ["arm64-v8a"]:
        triple = "aarch64-linux-android28" if abi == "arm64-v8a" else "x86_64-linux-android28"
        cxx = toolchain / f"{triple}-clang++"
        cc = toolchain / f"{triple}-clang"
        arch_define = "-DARCH_ARM" if abi == "arm64-v8a" else "-DARCH_X86"
        arch_flags = [arch_define, "-march=armv8-a+simd"] if abi == "arm64-v8a" else [arch_define, "-march=x86-64-v2"]
        out_dir = args.output.resolve() / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / "libplentychess.so"
        tb_obj = cache / f"tbprobe-{abi}.o"
        proc_bin = cache / f"process_net-{abi}"
        proc_net = src_root / f"processed-{abi}.bin"

        print(f"Processing PlentyChess network {net_id} for {abi} ({arch_define})...", flush=True)
        subprocess.run(
            [host_cxx, "-O3", "-std=c++17", arch_define, "tools/process_net.cpp", "-o", str(proc_bin)],
            cwd=src_root,
            check=True,
        )
        subprocess.run([str(proc_bin), "false", str(net_file), str(proc_net)], cwd=src_root, check=True)

        print(f"Building PlentyChess {version} (net {net_id}) for {abi} -> {out_bin}", flush=True)
        subprocess.run(
            [str(cc), "-O3", *arch_flags, "-fPIE", "-c", "src/fathom/src/tbprobe.c", "-o", str(tb_obj)],
            cwd=src_root,
            check=True,
        )
        cpp_files = sorted(str(p) for p in (src_root / "src").glob("*.cpp"))
        subprocess.run(
            [
                str(cxx),
                "-O3",
                "-std=c++17",
                "-DNDEBUG",
                f'-DEVALFILE="{proc_net.name}"',
                *arch_flags,
                "-fPIE",
                "-pie",
                "-static-libstdc++",
                "-Wl,-z,max-page-size=16384",
                "-Wl,-z,relro,-z,now,-z,noexecstack",
                *cpp_files,
                str(tb_obj),
                "-lm",
                "-o",
                str(out_bin),
            ],
            cwd=src_root,
            check=True,
        )
        llvm_strip(ndk, out_bin)
        verify_elf_16k_alignment(out_bin)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)

    notices = args.output.resolve() / "assets/plentychess"
    notices.mkdir(parents=True, exist_ok=True)
    for lic_name in ("LICENSE", "LICENSE.txt", "COPYING"):
        if (src_root / lic_name).is_file():
            shutil.copyfile(src_root / lic_name, notices / "LICENSE")
            break
    (notices / "SOURCE.txt").write_text(
        f"PlentyChess {version} ({pins['license']})\n"
        f"Corresponding source: {pins['url']}\n"
        f"Network: {pins['network_url']}\n"
        "Unmodified engine source. Build recipe: scripts/build_plentychess.py in jchess.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
