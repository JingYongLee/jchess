"""Build the pinned offline Stockfish PIE executable (16 KiB aligned) using Android NDK."""

import argparse
import hashlib
import json
import os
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

    pins = json.loads((ROOT / "native/stockfish.json").read_text())
    cache = ROOT / "build/stockfish"
    cache.mkdir(parents=True, exist_ok=True)

    archive = cache / f"{pins['commit']}.tar.gz"
    fetch(
        f"https://codeload.github.com/official-stockfish/Stockfish/tar.gz/{pins['commit']}",
        archive,
        pins["source_sha256"],
    )
    network = cache / pins["network"]
    fetch(
        f"https://media.githubusercontent.com/media/official-stockfish/networks/master/{pins['network']}",
        network,
        pins["network_sha256"],
    )

    host = "darwin-x86_64" if os.uname().sysname == "Darwin" else "linux-x86_64"
    tools = args.ndk.resolve() / "toolchains/llvm/prebuilt" / host / "bin"
    env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}")

    targets = [
        ("arm64-v8a", "armv8", "aarch64-linux-android"),
        ("x86_64", "x86-64", "x86_64-linux-android"),
    ]
    for abi, arch, triple in targets:
        if args.abi and abi not in args.abi:
            continue
        work = cache / abi
        if work.exists():
            shutil.rmtree(work)
        work.mkdir()
        with tarfile.open(archive) as tar_file:
            tar_file.extractall(work, filter="data")
        checkout = work / f"Stockfish-{pins['commit']}"
        src_dir = checkout / "src"
        shutil.copyfile(network, src_dir / pins["network"])
        subprocess.run(
            [
                "make",
                "-C",
                str(src_dir),
                f"-j{min(os.cpu_count() or 2, 4)}",
                "build",
                f"ARCH={arch}",
                "COMP=ndk",
                f"COMPCXX={tools / (triple + '28-clang++')}",
                "EXE=libstockfish.so",
                f"GIT_SHA={pins['commit'][:8]}",
                "GIT_DATE=20260905",
                "GIT_DIFFINDEX=",
                "EXTRALDFLAGS=-Wl,-z,max-page-size=16384",
            ],
            check=True,
            env=env,
        )
        subprocess.run([str(tools / "llvm-strip"), str(src_dir / "libstockfish.so")], check=True)
        out_dir = args.output / "jniLibs" / abi
        out_dir.mkdir(parents=True, exist_ok=True)
        built_so = out_dir / "libstockfish.so"
        shutil.copyfile(src_dir / "libstockfish.so", built_so)

        # Verify 16 KiB ELF alignment immediately
        subprocess.run([str(ROOT / "scripts/check_16k_alignment.sh"), str(built_so)], check=True)

        notices = args.output / "assets/stockfish"
        notices.mkdir(parents=True, exist_ok=True)
        for name in ["Copying.txt", "AUTHORS"]:
            shutil.copyfile(checkout / name, notices / name)
        (notices / "SOURCE.txt").write_text(
            f"Stockfish {pins['version']}\n"
            f"https://github.com/official-stockfish/Stockfish/tree/{pins['commit']}\n"
            f"Corresponding source: https://codeload.github.com/official-stockfish/Stockfish/tar.gz/{pins['commit']}\n"
            f"Network: https://media.githubusercontent.com/media/official-stockfish/networks/master/{pins['network']}\n"
            "Unmodified engine source. Build recipe: scripts/build_stockfish.py in jchess.\n"
        )


if __name__ == "__main__":
    main()
