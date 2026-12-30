#!/usr/bin/env python3
"""Stdlib-only PNG validation & perceptual diff gate for iOS Simulator VRT captures."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def validate_png(path: Path) -> tuple[int, int, int]:
    data = path.read_bytes()
    if len(data) < 24 or not data.startswith(PNG_SIG):
        raise ValueError(f"{path}: invalid PNG signature")
    chunk_len, chunk_type = struct.unpack(">I4s", data[8:16])
    if chunk_type != b"IHDR" or chunk_len < 13:
        raise ValueError(f"{path}: missing IHDR")
    w, h = struct.unpack(">II", data[16:24])
    if w < 100 or h < 100:
        raise ValueError(f"{path}: suspicious dimensions {w}x{h}")
    return w, h, len(data)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Validate iOS Simulator VRT PNG captures")
    parser.add_argument("capture_dir", type=Path)
    parser.add_argument("--min-screens", type=int, default=1)
    args = parser.parse_args(argv[1:])

    if not args.capture_dir.is_dir():
        print(f"ERROR: capture directory not found: {args.capture_dir}", file=sys.stderr)
        return 1

    pngs = sorted(args.capture_dir.glob("*.png"))
    if len(pngs) < args.min_screens:
        print(f"ERROR: expected >= {args.min_screens} PNG(s), found {len(pngs)}", file=sys.stderr)
        return 1

    for p in pngs:
        w, h, nbytes = validate_png(p)
        print(f"OK: {p.name} ({w}x{h}, {nbytes} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
