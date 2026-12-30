#!/usr/bin/env python3
"""Generate ios/Assets.xcassets (app icons + launch mark + launch color) using Python stdlib only."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
XCASSETS = ROOT / "ios" / "Assets.xcassets"

# 6 JChess themes (primary AppIcon = Obsidian Emerald, plus 5 alternate icons)
ICON_SPECS: list[tuple[str, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = [
    ("AppIcon", (13, 15, 19), (62, 138, 92), (242, 236, 224)),
    ("AppIconObsidian", (17, 20, 26), (52, 211, 153), (245, 243, 238)),
    ("AppIconWalnut", (28, 20, 15), (176, 114, 62), (246, 232, 212)),
    ("AppIconPorcelain", (240, 238, 232), (62, 118, 86), (26, 30, 36)),
    ("AppIconRuby", (24, 13, 18), (190, 56, 82), (248, 236, 240)),
    ("AppIconIndigo", (15, 18, 30), (92, 110, 224), (238, 242, 252)),
]


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _encode_rgb_png(width: int, height: int, rows: list[bytes]) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + row for row in rows)
    idat = zlib.compress(raw, level=6)
    return sig + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _render_emblem_rgb(
    size: int,
    bg: tuple[int, int, int],
    accent: tuple[int, int, int],
    fg: tuple[int, int, int],
) -> bytes:
    """Render an opaque minimalist 2x2 board + crown emblem PNG (zero alpha channel for App Store compliance)."""
    margin = size // 6
    inner = size - 2 * margin
    half = inner // 2
    cx = size // 2
    cy = size // 2
    r_outer = inner // 4
    r_inner = inner // 8
    bg_b = bytes(bg)
    acc_b = bytes(accent)
    fg_b = bytes(fg)
    rows: list[bytes] = []
    for y in range(size):
        row = bytearray(size * 3)
        dy = y - cy
        in_y = margin <= y < (size - margin)
        cell_y = 0 if y < (margin + half) else 1
        for x in range(size):
            dx = x - cx
            dist2 = dx * dx + dy * dy
            if dist2 <= r_inner * r_inner:
                px = acc_b
            elif dist2 <= r_outer * r_outer:
                px = fg_b
            elif in_y and margin <= x < (size - margin):
                cell_x = 0 if x < (margin + half) else 1
                px = acc_b if (cell_x + cell_y) % 2 == 0 else bg_b
            else:
                px = bg_b
            off = x * 3
            row[off : off + 3] = px
        rows.append(bytes(row))
    return _encode_rgb_png(size, size, rows)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    XCASSETS.mkdir(parents=True, exist_ok=True)
    _write_json(XCASSETS / "Contents.json", {"info": {"author": "xcode", "version": 1}})

    for name, bg, accent, fg in ICON_SPECS:
        icon_dir = XCASSETS / f"{name}.appiconset"
        icon_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{name}-1024.png"
        (icon_dir / fname).write_bytes(_render_emblem_rgb(1024, bg, accent, fg))
        _write_json(
            icon_dir / "Contents.json",
            {
                "images": [
                    {
                        "filename": fname,
                        "idiom": "universal",
                        "platform": "ios",
                        "size": "1024x1024",
                    }
                ],
                "info": {"author": "xcode", "version": 1},
            },
        )

    # LaunchBackground colorset (#0D0F13)
    bg_dir = XCASSETS / "LaunchBackground.colorset"
    bg_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        bg_dir / "Contents.json",
        {
            "colors": [
                {
                    "color": {
                        "color-space": "srgb",
                        "components": {
                            "alpha": "1.000",
                            "blue": "0.075",
                            "green": "0.059",
                            "red": "0.051",
                        },
                    },
                    "idiom": "universal",
                }
            ],
            "info": {"author": "xcode", "version": 1},
        },
    )

    # LaunchMark imageset (256x256 opaque emblem)
    mark_dir = XCASSETS / "LaunchMark.imageset"
    mark_dir.mkdir(parents=True, exist_ok=True)
    (mark_dir / "launch-mark-256.png").write_bytes(
        _render_emblem_rgb(256, (13, 15, 19), (62, 138, 92), (242, 236, 224))
    )
    _write_json(
        mark_dir / "Contents.json",
        {
            "images": [
                {"filename": "launch-mark-256.png", "idiom": "universal", "scale": "1x"},
                {"idiom": "universal", "scale": "2x"},
                {"idiom": "universal", "scale": "3x"},
            ],
            "info": {"author": "xcode", "version": 1},
        },
    )
    print(f"OK: generated iOS asset catalog at {XCASSETS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
