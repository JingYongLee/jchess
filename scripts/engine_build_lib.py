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
ET_DYN = 3
PT_LOAD = 1
PT_DYNAMIC = 2
PT_GNU_STACK = 0x6474E551
PT_GNU_RELRO = 0x6474E552
PF_X = 0x1
DT_NULL = 0
DT_STRTAB = 5
DT_RPATH = 15
DT_BIND_NOW = 24
DT_RUNPATH = 29
DT_FLAGS = 30
DT_FLAGS_1 = 0x6FFFFFFB
DF_BIND_NOW = 0x8
DF_1_NOW = 0x1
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


def _vaddr_to_offset(loads: list[tuple[int, int, int]], vaddr: int) -> int | None:
    for p_vaddr, p_offset, p_filesz in loads:
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    return None


def _read_cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\x00", offset)
    if end < 0:
        end = len(data)
    return data[offset:end].decode("utf-8", errors="replace")


def verify_elf_hardening(
    path: Path,
    *,
    require_pie: bool = True,
    require_bind_now: bool = True,
    expected_runpath: str | None = None,
) -> None:
    """Pure-Python ELF64 hardening validator (PIE, NX GNU_STACK, RELRO, BIND_NOW, no RPATH, optional RUNPATH)."""
    data = path.read_bytes()
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        raise RuntimeError(f"{path} is not a valid ELF binary")
    if data[4] != 2 or data[5] != 1:
        raise RuntimeError(f"{path} must be 64-bit little-endian ELF")
    (e_type,) = struct.unpack_from("<H", data, 16)
    (e_phoff,) = struct.unpack_from("<Q", data, 32)
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)

    if require_pie and e_type != ET_DYN:
        raise RuntimeError(f"{path}: expected PIE/ET_DYN (e_type={ET_DYN}), got e_type={e_type}")

    loads: list[tuple[int, int, int]] = []
    dyn_off: int | None = None
    dyn_size = 0
    has_relro = False
    has_nx_stack = False
    stack_seen = False

    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 56 > len(data):
            raise RuntimeError(f"{path}: truncated program header {i}")
        p_type, p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, _p_memsz, _p_align = struct.unpack_from(
            "<IIQQQQQQ", data, off
        )
        if p_type == PT_LOAD:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == PT_DYNAMIC:
            dyn_off = p_offset
            dyn_size = p_filesz
        elif p_type == PT_GNU_RELRO:
            has_relro = True
        elif p_type == PT_GNU_STACK:
            stack_seen = True
            has_nx_stack = (p_flags & PF_X) == 0

    if not stack_seen or not has_nx_stack:
        raise RuntimeError(f"{path}: missing non-executable PT_GNU_STACK (NX)")
    if not has_relro:
        raise RuntimeError(f"{path}: missing PT_GNU_RELRO (RELRO)")

    if dyn_off is None:
        if require_bind_now or expected_runpath is not None:
            raise RuntimeError(f"{path}: missing PT_DYNAMIC segment")
        return

    strtab_vaddr: int | None = None
    has_bind_now = False
    has_rpath = False
    runpath_off: int | None = None

    pos = dyn_off
    end = min(len(data), dyn_off + dyn_size)
    while pos + 16 <= end:
        d_tag, d_val = struct.unpack_from("<qQ", data, pos)
        pos += 16
        if d_tag == DT_NULL:
            break
        elif d_tag == DT_STRTAB:
            strtab_vaddr = d_val
        elif d_tag == DT_BIND_NOW:
            has_bind_now = True
        elif d_tag == DT_FLAGS and (d_val & DF_BIND_NOW):
            has_bind_now = True
        elif d_tag == DT_FLAGS_1 and (d_val & DF_1_NOW):
            has_bind_now = True
        elif d_tag == DT_RPATH:
            has_rpath = True
        elif d_tag == DT_RUNPATH:
            runpath_off = d_val

    if has_rpath:
        raise RuntimeError(f"{path}: forbidden DT_RPATH present (use DT_RUNPATH only)")
    if require_bind_now and not has_bind_now:
        raise RuntimeError(f"{path}: missing full RELRO BIND_NOW (DT_BIND_NOW / DF_BIND_NOW / DF_1_NOW)")
    if expected_runpath is not None:
        if runpath_off is None or strtab_vaddr is None:
            raise RuntimeError(f"{path}: expected DT_RUNPATH={expected_runpath!r}, but DT_RUNPATH is absent")
        strtab_file_off = _vaddr_to_offset(loads, strtab_vaddr)
        if strtab_file_off is None:
            raise RuntimeError(f"{path}: could not resolve DT_STRTAB vaddr {strtab_vaddr:#x}")
        actual_runpath = _read_cstr(data, strtab_file_off + runpath_off)
        if actual_runpath != expected_runpath:
            raise RuntimeError(f"{path}: expected DT_RUNPATH={expected_runpath!r}, got {actual_runpath!r}")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Validate ELF64 16 KiB alignment and hardening flags")
    ap.add_argument("binary", type=Path)
    ap.add_argument("--check-16k", action="store_true")
    ap.add_argument("--check-hardening", action="store_true")
    ap.add_argument("--no-bind-now", action="store_true")
    ap.add_argument("--expected-runpath", default=None)
    ns = ap.parse_args()
    if ns.check_16k:
        verify_elf_16k_alignment(ns.binary)
    if ns.check_hardening:
        verify_elf_hardening(
            ns.binary,
            require_bind_now=not ns.no_bind_now,
            expected_runpath=ns.expected_runpath,
        )
    print(f"OK: ELF checks passed for {ns.binary}")
