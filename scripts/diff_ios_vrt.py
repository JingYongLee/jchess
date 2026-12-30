#!/usr/bin/env python3
"""Stdlib-only 4-platform L2 VRT PNG validator, manifest writer & perceptual diff gate.

Enforces:
- Valid PNG header and minimum dimensions (>= 100x100)
- System-bar-masked non-blank app interior (>= 8 distinct RGB colors)
- Rejection of unexpected >15% pure-black letterboxing (catches iOS 320x480 legacy mode)
- Rejection of pixel-identical app interiors across distinct named presets (catches unapplied presets / missed taps)
- Landscape orientation check for `*landscape*` captures
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

from gen_design_site import encode_png_rgb, inspect_app_interior, perceptual_compare_png, sha256_file

PNG_SIG = b"\x89PNG\r\n\x1a\n"

# Intentional alias pairs that are allowed to share identical app-interior pixels
ALLOWED_DUPLICATE_NAMES: set[str] = {
    "ios_sim_launch_smoke.png",
    "06_settled_portrait.png",
    "smoke.png",
}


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


def validate_capture_dir(
    capture_dir: Path,
    platform: str,
    min_screens: int,
    expect_landscape: str = "*landscape*",
    baseline: Path | None = None,
    fail_on_diff: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    pngs = sorted(capture_dir.glob("*.png"))
    if len(pngs) < min_screens:
        return [], [f"expected >= {min_screens} PNG(s), found {len(pngs)}"]

    failures: list[str] = []
    manifest_rows: list[dict[str, Any]] = []
    seen_interiors: dict[str, str] = {}

    for p in pngs:
        try:
            w, h, nbytes = validate_png(p)
        except ValueError as exc:
            failures.append(str(exc))
            continue

        info = inspect_app_interior(p, platform)
        non_blank = bool(info["ok"])
        if not non_blank:
            failures.append(f"{p.name}: app interior check failed ({info['reason']})")

        if expect_landscape and fnmatch.fnmatch(p.name.lower(), expect_landscape.lower()):
            if w <= h:
                failures.append(f"{p.name}: expected landscape (w > h), got {w}x{h}")

        ihash = str(info["interior_sha256"])
        if ihash and p.name not in ALLOWED_DUPLICATE_NAMES:
            if ihash in seen_interiors:
                failures.append(
                    f"{p.name}: unexpected duplicate app interior matching {seen_interiors[ihash]}"
                )
            else:
                seen_interiors[ihash] = p.name

        row: dict[str, Any] = {
            "platform": platform,
            "name": p.stem,
            "file": p.name,
            "width": w,
            "height": h,
            "bytes": nbytes,
            "sha256": sha256_file(p),
            "interior_sha256": ihash,
            "distinct_colors": info["distinct_colors"],
            "letterbox_ratio": info["letterbox_ratio"],
            "non_blank": non_blank,
        }

        if baseline is not None:
            base_png = baseline / p.name
            if base_png.is_file():
                cmp_res = perceptual_compare_png(p, base_png, None)
                row["diff"] = cmp_res
                if fail_on_diff and cmp_res.get("status") == "changed":
                    failures.append(
                        f"{p.name}: perceptual regression (pct={cmp_res.get('diff_pct')}, "
                        f"max_delta={cmp_res.get('max_delta')})"
                    )

        manifest_rows.append(row)
        print(
            f"OK [{platform}]: {p.name} ({w}x{h}, {nbytes} bytes, "
            f"colors={info['distinct_colors']}, lb={info['letterbox_ratio']}, ok={non_blank})"
        )

    return manifest_rows, failures


def run_self_test() -> int:
    """Negative unit tests proving the validator rejects black interiors, letterboxing, and duplicates."""
    with tempfile.TemporaryDirectory(prefix="jchess_vrt_selftest_") as td:
        root = Path(td)
        w, h = 200, 400

        # Case 1: Colorful top status bar + solid black app interior (must REJECT)
        c1 = root / "case_black_interior"
        c1.mkdir()
        buf1 = bytearray(w * h * 3)
        for y in range(20):
            for x in range(w):
                off = (y * w + x) * 3
                buf1[off] = (x * 3) % 256
                buf1[off + 1] = 180
                buf1[off + 2] = 220
        encode_png_rgb(c1 / "01_black.png", w, h, bytes(buf1))
        _, f1 = validate_capture_dir(c1, "android-emulator", 1)
        assert any("uniform_app_interior" in m for m in f1), f"Expected uniform interior failure, got {f1}"

        # Case 2: 30% black letterbox at top/bottom with colorful middle (must REJECT)
        c2 = root / "case_letterbox"
        c2.mkdir()
        buf2 = bytearray(w * h * 3)
        for y in range(int(h * 0.25), int(h * 0.75)):
            for x in range(w):
                off = (y * w + x) * 3
                buf2[off] = (x + y) % 256
                buf2[off + 1] = (x * 2) % 256
                buf2[off + 2] = 120
        encode_png_rgb(c2 / "01_letterbox.png", w, h, bytes(buf2))
        _, f2 = validate_capture_dir(c2, "ios-sim", 1)
        assert any("black_letterbox" in m for m in f2), f"Expected letterbox failure, got {f2}"

        # Case 3: Two distinct named presets with identical app interior (must REJECT)
        c3 = root / "case_duplicate"
        c3.mkdir()
        buf3 = bytearray(w * h * 3)
        for y in range(h):
            for x in range(w):
                off = (y * w + x) * 3
                buf3[off] = (x + y) % 256
                buf3[off + 1] = (x * 3) % 256
                buf3[off + 2] = (y * 2) % 256
        encode_png_rgb(c3 / "01_analysis_dark.png", w, h, bytes(buf3))
        encode_png_rgb(c3 / "03_menu_sheet.png", w, h, bytes(buf3))
        _, f3 = validate_capture_dir(c3, "android-emulator", 2)
        assert any("unexpected duplicate app interior" in m for m in f3), f"Expected duplicate failure, got {f3}"

    print("OK: diff_ios_vrt.py --self-test passed all 3 negative regression cases")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Validate 4-platform L2 VRT PNG captures")
    parser.add_argument("capture_dir", type=Path, nargs="?", default=None)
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
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv[1:])

    if args.self_test:
        return run_self_test()

    if args.capture_dir is None or not args.capture_dir.is_dir():
        print(f"ERROR: capture directory not found: {args.capture_dir}", file=sys.stderr)
        return 1

    manifest_rows, failures = validate_capture_dir(
        args.capture_dir,
        args.platform,
        args.min_screens,
        expect_landscape=args.expect_landscape,
        baseline=args.baseline,
        fail_on_diff=args.fail_on_diff,
    )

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
