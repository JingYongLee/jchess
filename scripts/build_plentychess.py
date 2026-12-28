#!/usr/bin/env python3
"""Build pinned PlentyChess b-v8.0.0 PIE executable (16 KiB aligned) using Android NDK."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = "b-v8.0.0"
URL = f"https://github.com/Yoshie2000/PlentyChess/archive/refs/tags/{VERSION}.tar.gz"


def download(url: str, target: Path) -> None:
    if target.exists():
        return
    print(f"Downloading {url}", flush=True)
    tmp = target.with_suffix(".download")
    req = urllib.request.Request(url, headers={"User-Agent": "jchess-native-build/1.0"})
    with urllib.request.urlopen(req, timeout=180) as r, tmp.open("wb") as o:
        shutil.copyfileobj(r, o)
    tmp.replace(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    cache = ROOT / "build/plentychess"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"plentychess-{VERSION}.tar.gz"
    download(URL, tarball)

    src_root = cache / f"PlentyChess-{VERSION}"
    if not src_root.exists():
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(cache)

    net_id = (src_root / "network.txt").read_text().strip()
    net_file = src_root / f"{net_id}.bin"
    net_url = f"https://github.com/Yoshie2000/PlentyNetworks/releases/download/{net_id}/{net_id}.bin"
    download(net_url, net_file)

    toolchain = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    host_cxx = shutil.which("clang++") or shutil.which("g++") or "c++"
    for abi in (args.abi or ["arm64-v8a"]):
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

        # PlentyChess requires permuting/packing the NNUE weights for the target SIMD architecture
        print(f"Processing PlentyChess network {net_id} for {abi} ({arch_define})...", flush=True)
        subprocess.run(
            [host_cxx, "-O3", "-std=c++17", arch_define, "tools/process_net.cpp", "-o", str(proc_bin)],
            cwd=src_root,
            check=True,
        )
        subprocess.run([str(proc_bin), "false", str(net_file), str(proc_net)], cwd=src_root, check=True)

        print(f"Building PlentyChess {VERSION} (net {net_id}) for {abi} -> {out_bin}", flush=True)
        subprocess.run(
            [str(cc), "-O3", *arch_flags, "-fPIE", "-c", "src/fathom/src/tbprobe.c", "-o", str(tb_obj)],
            cwd=src_root,
            check=True,
        )
        cpp_files = sorted(str(p) for p in (src_root / "src").glob("*.cpp"))
        subprocess.run(
            [
                str(cxx), "-O3", "-std=c++17", "-DNDEBUG",
                f'-DEVALFILE="{proc_net.name}"',
                *arch_flags, "-fPIE", "-pie", "-static-libstdc++",
                "-Wl,-z,max-page-size=16384",
                *cpp_files, str(tb_obj), "-lm", "-o", str(out_bin),
            ],
            cwd=src_root,
            check=True,
        )
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(out_bin)], check=True)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
