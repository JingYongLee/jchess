"""Build pinned CPU Lc0 PIE executables (16 KiB aligned) and package notices."""

import argparse
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

from engine_build_lib import fetch_verified as fetch

ROOT = Path(__file__).resolve().parents[1]


def extract(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as source:
        source.extractall(destination, filter="data")
    directories = list(destination.iterdir())
    if len(directories) != 1 or not directories[0].is_dir():
        raise ValueError(f"Expected one source directory in {archive}")
    return directories[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--abi", choices=["arm64-v8a", "x86_64"], action="append")
    parser.add_argument("--bundle-network", action="store_true", help="Also copy pinned .pb.gz into assets/lc0")
    args = parser.parse_args()
    args.output = args.output.resolve()

    pins = json.loads((ROOT / "native/lc0.json").read_text())
    cache = ROOT / "build/lc0"
    cache.mkdir(parents=True, exist_ok=True)
    downloads = {}
    for name, pin in pins["downloads"].items():
        if name == "network" and not args.bundle_network:
            continue
        target = cache / (pins["network"] if name == "network" else name + ".tar")
        fetch(pin["url"], target, pin["sha256"])
        downloads[name] = target

    host = "darwin-x86_64" if os.uname().sysname == "Darwin" else "linux-x86_64"
    tools = args.ndk.resolve() / "toolchains/llvm/prebuilt" / host / "bin"
    env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}")
    env["PKG_CONFIG_LIBDIR"] = ""
    env["PKG_CONFIG_PATH"] = ""

    for abi, cpu, triple in [
        ("arm64-v8a", "aarch64", "aarch64-linux-android"),
        ("x86_64", "x86_64", "x86_64-linux-android"),
    ]:
        if args.abi and abi not in args.abi:
            continue
        work = cache / abi
        if work.exists():
            shutil.rmtree(work)
        work.mkdir()
        source = extract(downloads["source"], work / "source")
        common = extract(downloads["common"], work / "common")
        shutil.rmtree(source / "libs/lczero-common")
        shutil.move(common, source / "libs/lczero-common")
        abseil = extract(downloads["abseil"], work / "abseil")
        shutil.copytree(source / "subprojects/packagefiles/abseil-cpp-20240722.0", abseil, dirs_exist_ok=True)
        shutil.move(abseil, source / "subprojects/abseil-cpp-20240722.0")
        eigen = extract(downloads["eigen"], work / "eigen")
        (eigen / "meson.build").write_text(
            "project('eigen', 'cpp', version: '3.4.0')\n"
            "eigen_dep = declare_dependency(include_directories: include_directories('.'))\n"
        )
        shutil.move(eigen, source / "subprojects/eigen-3.4.0")
        cross = work / "android.ini"
        cross.write_text(
            "[binaries]\n"
            f"c = '{tools / (triple + '28-clang')}'\n"
            f"cpp = '{tools / (triple + '28-clang++')}'\n"
            f"ar = '{tools / 'llvm-ar'}'\n"
            f"strip = '{tools / 'llvm-strip'}'\n"
            "pkg-config = '/nonexistent'\n"
            "[host_machine]\n"
            f"system = 'android'\ncpu_family = '{cpu}'\ncpu = '{cpu}'\nendian = 'little'\n"
            "[properties]\nneeds_exe_wrapper = true\n"
            "[built-in options]\n"
            "cpp_link_args = ['-static-libstdc++', '-Wl,-z,max-page-size=16384', '-lz']\n"
        )
        build = work / "build"
        command = [
            "meson", "setup", str(build), str(source), "--cross-file", str(cross),
            "--buildtype=release", "--wrap-mode=nodownload", "-Ddefault_library=static",
            "-Dnative_arch=false", "-Dblas=true", "-Dopenblas=false", "-Daccelerate=false",
            "-Dispc=false", "-Donnx=false", "-Dplain_cuda=false", "-Dcudnn=false",
            "-Dmetal=disabled", "-Dgtest=false", "-Dembed=false", "-Dpopcnt=false",
            "-Df16c=false", "-Db_lto=false",
        ]
        subprocess.run(command, check=True, env=env)
        (build / "build_id.h").write_text(f'#pragma once\n#define BUILD_IDENTIFIER "git.{pins["commit"][:8]}"\n')
        subprocess.run(["ninja", "-C", str(build), f"-j{min(os.cpu_count() or 2, 4)}", "lc0"], check=True, env=env)
        subprocess.run([str(tools / "llvm-strip"), str(build / "lc0")], check=True)

        out_dir = args.output / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        built_so = out_dir / "liblc0.so"
        shutil.copyfile(build / "lc0", built_so)
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(built_so)], check=True)

        notices = args.output / "assets/lc0"
        notices.mkdir(parents=True, exist_ok=True)
        if args.bundle_network:
            shutil.copyfile(downloads["network"], notices / (pins["network"] + ".bin"))
        shutil.copyfile(source / "COPYING", notices / "COPYING")
        shutil.copyfile(source / "AUTHORS", notices / "AUTHORS")
        (notices / "SOURCE.txt").write_text(
            f"Lc0 {pins['version']} ({pins['commit']})\nGPL-3.0-or-later\n"
            "Build recipe: scripts/build_lc0.py and native/lc0.json in jchess.\n"
            "Android API 28, Eigen CPU backend, static libc++, 16 KiB segment alignment.\n"
        )
        (notices / "manifest.json").write_text(json.dumps(pins, indent=2) + "\n")


if __name__ == "__main__":
    main()
