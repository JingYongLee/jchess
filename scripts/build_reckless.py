#!/usr/bin/env python3
"""Build pinned Reckless v0.9.0 Rust PIE executable (16 KiB aligned) using Cargo + Android NDK."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = "v0.9.0"
URL = f"https://github.com/codedeliveryservice/Reckless/archive/refs/tags/{VERSION}.tar.gz"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    args = parser.parse_args()

    cache = ROOT / "build/reckless"
    cache.mkdir(parents=True, exist_ok=True)
    tarball = cache / f"reckless-{VERSION}.tar.gz"
    if not tarball.exists():
        req = urllib.request.Request(URL, headers={"User-Agent": "jchess-native-build/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r, tarball.open("wb") as o:
            shutil.copyfileobj(r, o)

    src_root = cache / f"Reckless-{VERSION.lstrip('v')}"
    if not src_root.exists():
        with tarfile.open(tarball, "r:gz") as tf:
            tf.extractall(cache)

    toolchain = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    for abi in (args.abi or ["arm64-v8a"]):
        rust_target = "aarch64-linux-android" if abi == "arm64-v8a" else "x86_64-linux-android"
        linker = toolchain / f"{rust_target}28-clang"
        env_key = f"CARGO_TARGET_{rust_target.upper().replace('-', '_')}_LINKER"
        env = dict(os.environ)
        env[env_key] = str(linker)
        env["RUSTFLAGS"] = "-C link-arg=-Wl,-z,max-page-size=16384"

        print(f"Building Reckless {VERSION} for {abi} ({rust_target})", flush=True)
        subprocess.run(
            ["cargo", "build", "--release", "--target", rust_target],
            cwd=src_root,
            env=env,
            check=True,
        )
        built = src_root / "target" / rust_target / "release" / "reckless"
        out_dir = args.output.resolve() / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / "libreckless.so"
        shutil.copy2(built, out_bin)
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(out_bin)], check=True)
        print(f"OK: {out_bin} ({out_bin.stat().st_size / (1024 * 1024):.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
