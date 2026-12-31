#!/usr/bin/env python3
"""Shared stdlib-only helpers for building pinned 16 KiB-aligned native chess engines."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import struct
import subprocess
import tarfile
import urllib.request
from pathlib import Path

REQUIRED_NDK_VERSION = "28.2.13676358"
ELF_MAGIC = b"\x7fELF"
PT_LOAD = 1
PAGE_SIZE_16K = 16384


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def fetch_verified(url: str, target: Path, expected_sha256: str, user_agent: str = "jchess-native-build/1.0") -> Path:
    if not url.startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS download URL: {url}")
    if not expected_sha256:
        raise ValueError(f"Refusing unpinned download without SHA-256: {url}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        actual = sha256_file(target)
        if actual.lower() == expected_sha256.lower():
            return target
        target.unlink()
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    print(f"Downloading {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
            shutil.copyfileobj(resp, out)
        actual = sha256_file(tmp)
        if actual.lower() != expected_sha256.lower():
            raise RuntimeError(f"SHA-256 mismatch for {target.name}: expected {expected_sha256}, got {actual}")
        os.replace(tmp, target)
        return target
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def extract_tar_safe(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:*") as tf:
        tf.extractall(dest, filter="data")


def resolve_ndk(explicit: Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit)
    for env_key in ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(Path(val))
    for sdk_key in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        val = os.environ.get(sdk_key, "").strip()
        if val:
            candidates.append(Path(val) / "ndk" / REQUIRED_NDK_VERSION)
    for cand in candidates:
        if (cand / "toolchains/llvm/prebuilt").is_dir():
            return cand
    raise RuntimeError(
        f"Android NDK {REQUIRED_NDK_VERSION} not found; set ANDROID_NDK_HOME or pass --ndk"
    )


def ndk_llvm_bin(ndk: Path) -> Path:
    sys_name = platform.system().lower()
    host_tag = "darwin-x86_64" if sys_name == "darwin" else "linux-x86_64"
    prebuilt = ndk / "toolchains/llvm/prebuilt" / host_tag / "bin"
    if not prebuilt.is_dir():
        raise RuntimeError(f"NDK LLVM toolchain bin not found at {prebuilt}")
    return prebuilt


def llvm_strip(ndk: Path, binary: Path) -> None:
    strip_bin = ndk_llvm_bin(ndk) / "llvm-strip"
    if strip_bin.is_file():
        subprocess.run([str(strip_bin), "--strip-unneeded", str(binary)], check=True)


def verify_elf_16k_alignment(path: Path) -> None:
    """Pure-Python ELF64 PT_LOAD p_align >= 16384 validator (zero awk/readelf dependency)."""
    data = path.read_bytes()
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        raise RuntimeError(f"{path} is not a valid ELF binary")
    ei_class = data[4]
    ei_data = data[5]
    if ei_class != 2 or ei_data != 1:
        raise RuntimeError(f"{path} must be 64-bit little-endian ELF (class={ei_class}, data={ei_data})")
    e_phoff, = struct.unpack_from("<Q", data, 32)
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    load_segments = 0
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 56 > len(data):
            raise RuntimeError(f"{path}: truncated program header {i}")
        p_type, _p_flags, _p_offset, _p_vaddr, _p_paddr, _p_filesz, _p_memsz, p_align = struct.unpack_from(
            "<IIQQQQQQ", data, off
        )
        if p_type == PT_LOAD:
            load_segments += 1
            if p_align < PAGE_SIZE_16K or (p_align % PAGE_SIZE_16K) != 0:
                raise RuntimeError(
                    f"{path}: PT_LOAD segment #{load_segments} has p_align={p_align} (< {PAGE_SIZE_16K})"
                )
    if load_segments == 0:
        raise RuntimeError(f"{path}: ELF contains 0 PT_LOAD segments")
