#!/usr/bin/env python3
"""Unit tests for scripts/gen_design_site.py (P0 baseline, missing-PNG, and diff regressions)."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import gen_design_site as gds


def _write_png(path: Path, width: int, height: int, rgb_top: tuple[int, int, int], rgb_bot: tuple[int, int, int]) -> None:
    """Write a minimal multi-color RGB PNG (>= 16 distinct colors) using stdlib zlib."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            base = rgb_top if y < height // 2 else rgb_bot
            r = (base[0] + x * 11 + y * 5) & 0xFF
            g = (base[1] + x * 7 + y * 13) & 0xFF
            b = (base[2] + x * 3 + y * 9) & 0xFF
            raw.extend((r, g, b))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")
    path.write_bytes(png)


def _write_manifest(directory: Path, entries: list[dict[str, object]]) -> None:
    lines = [json.dumps(e) for e in entries]
    (directory / "manifest.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


class GenDesignSiteTests(unittest.TestCase):
    def test_no_input_exits_cleanly_without_type_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            rc = gds.main(["gen_design_site.py", "--out", str(out), "--fail-on-diff"])
            self.assertEqual(rc, 0)
            cat = json.loads((out / "api/catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(cat["schema_version"], 3)
            self.assertEqual(cat["screens_diff"]["changed"], [])
            self.assertEqual(cat["missing_pngs"], [])

    def test_components_only_without_screens_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            comp = root / "comp"
            comp.mkdir()
            _write_png(comp / "btn.png", 16, 16, (10, 40, 80), (200, 220, 240))
            _write_manifest(
                comp,
                [
                    {
                        "id": "btn",
                        "story_id": "buttons",
                        "title": "Buttons",
                        "group": "Primitives",
                        "theme": "green",
                        "mode": "dark",
                        "density": "pointer",
                        "w_dp": 320,
                        "h_dp": 180,
                        "png": "btn.png",
                    }
                ],
            )
            out = root / "out"
            rc = gds.main(["gen_design_site.py", "--components", str(comp), "--out", str(out), "--fail-on-diff"])
            self.assertEqual(rc, 0)
            self.assertTrue((out / "components/btn.png").is_file())

    def test_identical_screen_baseline_roundtrip_preserves_individual_pngs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            screens = root / "screens"
            screens.mkdir()
            _write_png(screens / "01_test.png", 16, 16, (15, 25, 35), (220, 230, 240))
            _write_png(screens / "grid_portrait.png", 16, 16, (15, 25, 35), (220, 230, 240))
            _write_manifest(screens, [{"id": "01_test", "png": "01_test.png"}])

            # Step 1: publish site -> must copy individual 01_test.png so it can serve as baseline
            published = root / "published"
            rc1 = gds.main(["gen_design_site.py", "--screens", str(screens), "--out", str(published)])
            self.assertEqual(rc1, 0)
            self.assertTrue((published / "screens/01_test.png").is_file())

            # Step 2: diff against published/screens as baseline -> 0 changed
            out2 = root / "out2"
            rc2 = gds.main(
                [
                    "gen_design_site.py",
                    "--screens",
                    str(screens),
                    "--screens-baseline",
                    str(published / "screens"),
                    "--out",
                    str(out2),
                    "--fail-on-diff",
                ]
            )
            self.assertEqual(rc2, 0)
            cat = json.loads((out2 / "api/catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(cat["screens_diff"]["unchanged"], 1)
            self.assertEqual(cat["screens_diff"]["changed"], [])

    def test_missing_png_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            screens = root / "screens"
            screens.mkdir()
            _write_manifest(screens, [{"id": "ghost", "png": "ghost.png"}])
            out = root / "out"
            rc = gds.main(["gen_design_site.py", "--screens", str(screens), "--out", str(out)])
            self.assertEqual(rc, 1)

    def test_changed_screen_png_blocks_with_fail_on_diff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cur = root / "cur"
            base = root / "base"
            cur.mkdir()
            base.mkdir()
            _write_png(base / "01_s.png", 16, 16, (10, 20, 30), (200, 210, 220))
            _write_png(cur / "01_s.png", 16, 16, (250, 10, 10), (10, 250, 10))
            _write_manifest(base, [{"id": "01_s", "png": "01_s.png"}])
            _write_manifest(cur, [{"id": "01_s", "png": "01_s.png"}])
            out = root / "out"
            rc = gds.main(
                [
                    "gen_design_site.py",
                    "--screens",
                    str(cur),
                    "--screens-baseline",
                    str(base),
                    "--out",
                    str(out),
                    "--fail-on-diff",
                ]
            )
            self.assertEqual(rc, 1)
            cat = json.loads((out / "api/catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(cat["screens_diff"]["changed"], ["01_s"])

    def test_parallel_and_serial_workers_produce_identical_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            screens = root / "screens"
            plat = root / "plat"
            screens.mkdir()
            plat.mkdir()
            entries: list[dict[str, object]] = []
            for idx in range(6):
                name = f"{idx:02d}_s.png"
                _write_png(screens / name, 16, 16, (10 + idx * 10, 20, 30), (200, 210, 220))
                _write_png(plat / name, 16, 16, (15 + idx * 10, 30, 40), (210, 220, 230))
                entries.append({"id": f"{idx:02d}_s", "png": name})
            _write_manifest(screens, entries)

            out_serial = root / "out_serial"
            out_parallel = root / "out_parallel"
            rc1 = gds.main(
                [
                    "gen_design_site.py",
                    "--screens",
                    str(screens),
                    "--platform-goldens",
                    f"linux-desktop={plat}",
                    "--out",
                    str(out_serial),
                    "--workers",
                    "1",
                ]
            )
            rc2 = gds.main(
                [
                    "gen_design_site.py",
                    "--screens",
                    str(screens),
                    "--platform-goldens",
                    f"linux-desktop={plat}",
                    "--out",
                    str(out_parallel),
                    "--workers",
                    "2",
                ]
            )
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertEqual(
                (out_serial / "api/catalog.json").read_text(encoding="utf-8"),
                (out_parallel / "api/catalog.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                (out_serial / "diff.json").read_text(encoding="utf-8"),
                (out_parallel / "diff.json").read_text(encoding="utf-8"),
            )

    def test_windows_desktop_platform_goldens_ingestion_and_blank_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            win_dir = root / "windows-desktop"
            win_dir.mkdir()
            for name in ("smoke.png", "analysis_dark.png"):
                _write_png(win_dir / name, 24, 24, (15, 25, 45), (210, 220, 230))
            out_ok = root / "out_ok"
            rc = gds.main(
                [
                    "gen_design_site.py",
                    "--platform-goldens",
                    f"windows-desktop={win_dir}",
                    "--out",
                    str(out_ok),
                ]
            )
            self.assertEqual(rc, 0)
            cat = json.loads((out_ok / "api/catalog.json").read_text(encoding="utf-8"))
            names = [entry["name"] for entry in cat["platform_goldens"]["windows-desktop"]]
            self.assertEqual(names, ["analysis_dark", "smoke"])
            self.assertTrue((out_ok / "platforms/windows-desktop/smoke.png").is_file())

            # Blank solid-color PNG must fail loudly
            blank_dir = root / "windows-blank"
            blank_dir.mkdir()
            raw = bytearray()
            for _ in range(16):
                raw.append(0)
                raw.extend(b"\x00\x00\x00" * 16)
            ihdr = struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)

            def _c(tag: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

            (blank_dir / "smoke.png").write_bytes(
                b"\x89PNG\r\n\x1a\n" + _c(b"IHDR", ihdr) + _c(b"IDAT", zlib.compress(bytes(raw))) + _c(b"IEND", b"")
            )
            rc_blank = gds.main(
                [
                    "gen_design_site.py",
                    "--platform-goldens",
                    f"windows-desktop={blank_dir}",
                    "--out",
                    str(root / "out_blank"),
                ]
            )
            self.assertEqual(rc_blank, 1)


if __name__ == "__main__":
    unittest.main()
