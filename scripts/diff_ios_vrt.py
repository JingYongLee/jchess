#!/usr/bin/env python3
"""Stdlib-only 4-platform L2 VRT PNG validator, manifest writer & perceptual diff gate."""

from __future__ import annotations

import argparse
import fnmatch
import json
import struct
import sys
from pathlib import Path
from typing import Any

from gen_design_site import check_non_blank_png, perceptual_compare_png, sha256_file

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
    parser = argparse.ArgumentParser(description="Validate 4-platform L2 VRT PNG captures")
    parser.add_argument("capture_dir", type=Path)
    parser.add_argument("--platform", type=str, default="ios-sim")
    parser.add_argument("--min-screens", type=int, default=1)
    parser.add_argument(
        "--expect-landscape",
        type=str,
        default="*landscape*",
        help="Glob pattern for filenames that must have width > height (empty to disable)",
    )
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--manifest-out", type=Path, default=None)
    parser.add_argument("--fail-on-diff", action="store_true")
    args = parser.parse_args(argv[1:])

    if not args.capture_dir.is_dir():
        print(f"ERROR: capture directory not found: {args.capture_dir}", file=sys.stderr)
        return 1

    pngs = sorted(args.capture_dir.glob("*.png"))
    if len(pngs) < args.min_screens:
        print(
            f"ERROR: [{args.platform}] expected >= {args.min_screens} PNG(s), found {len(pngs)}",
            file=sys.stderr,
        )
        return 1

    failures: list[str] = []
    manifest_rows: list[dict[str, Any]] = []

    for p in pngs:
        try:
            w, h, nbytes = validate_png(p)
        except ValueError as exc:
            failures.append(str(exc))
            continue

        non_blank = check_non_blank_png(p)
        if not non_blank:
            failures.append(f"{p.name}: rendered frame is blank/uniform")

        if args.expect_landscape and fnmatch.fnmatch(p.name.lower(), args.expect_landscape.lower()):
            if w <= h:
                failures.append(f"{p.name}: expected landscape (w > h), got {w}x{h}")

        row: dict[str, Any] = {
            "platform": args.platform,
            "name": p.stem,
            "file": p.name,
            "width": w,
            "height": h,
            "bytes": nbytes,
            "sha256": sha256_file(p),
            "non_blank": non_blank,
        }

        if args.baseline is not None:
            base_png = args.baseline / p.name
            if base_png.is_file():
                cmp_res = perceptual_compare_png(p, base_png, None)
                row["diff"] = cmp_res
                if args.fail_on_diff and not cmp_res.get("perceptual_match", False):
                    failures.append(
                        f"{p.name}: perceptual regression (pct={cmp_res.get('diff_pct')}, "
                        f"max_delta={cmp_res.get('max_channel_delta')})"
                    )

        manifest_rows.append(row)
        print(f"OK [{args.platform}]: {p.name} ({w}x{h}, {nbytes} bytes, non_blank={non_blank})")

    manifest_path = args.manifest_out or (args.capture_dir / "manifest.jsonl")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("w", encoding="utf-8") as f:
        for row in manifest_rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    if failures:
        for msg in failures:
            print(f"FAIL [{args.platform}]: {msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
