#!/usr/bin/env python3
"""Unit tests for scripts/vrt_archive.py and scripts/assemble_pages.py (stdlib-only)."""

from __future__ import annotations

import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

import assemble_pages
import vrt_archive


def _make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    import zlib

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    r, g, b = rgb
    row = bytes([0] + [r, g, b] * width)
    raw = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b"")


def _make_review_site(
    root: Path,
    *,
    screen_rgb: tuple[int, int, int] = (20, 40, 60),
    comp_rgb: tuple[int, int, int] = (80, 90, 100),
    plat_rgb: tuple[int, int, int] = (10, 120, 80),
) -> Path:
    (root / "screens").mkdir(parents=True, exist_ok=True)
    (root / "components").mkdir(parents=True, exist_ok=True)
    (root / "platforms" / "linux-desktop").mkdir(parents=True, exist_ok=True)
    (root / "api").mkdir(parents=True, exist_ok=True)

    (root / "screens" / "000_opening.png").write_bytes(_make_png(32, 24, screen_rgb))
    (root / "screens" / "grid_wide.png").write_bytes(_make_png(64, 32, (15, 17, 18)))
    (root / "screens" / "manifest.jsonl").write_text(
        json.dumps({"id": "000_opening", "png": "000_opening.png"}) + "\n",
        encoding="utf-8",
    )

    (root / "components" / "btn_primary.png").write_bytes(_make_png(24, 12, comp_rgb))
    (root / "components" / "manifest.jsonl").write_text(
        json.dumps({"id": "btn_primary", "png": "btn_primary.png"}) + "\n",
        encoding="utf-8",
    )

    (root / "platforms" / "linux-desktop" / "smoke.png").write_bytes(_make_png(40, 30, plat_rgb))
    catalog: dict[str, Any] = {
        "schema_version": 3,
        "renderer_env": {"backend": "test-gpu"},
        "screens": [{"id": "000_opening", "label": "Opening Position", "group": "Core"}],
        "components": [{"id": "btn_primary", "label": "Primary Button", "group": "Buttons"}],
        "platform_goldens": {
            "linux-desktop": [
                {"name": "smoke", "label": "Linux Smoke", "rel_path": "platforms/linux-desktop/smoke.png"}
            ]
        },
    }
    (root / "api" / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    (root / "llms.txt").write_text("JChess Design System\n", encoding="utf-8")
    return root


class VrtArchiveTests(unittest.TestCase):
    def test_ingest_dedup_pruning_and_blob_gc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            arch = base / "archive"
            r1 = _make_review_site(base / "r1", screen_rgb=(1, 2, 3))
            r2 = _make_review_site(base / "r2", screen_rgb=(4, 5, 6))
            r3 = _make_review_site(base / "r3", screen_rgb=(7, 8, 9))
            rel = _make_review_site(base / "rel", screen_rgb=(10, 11, 12))

            # Ingest 3 main + 1 release with max_main=2, max_releases=1
            for idx, (rdir, kind, commit, tag, ts) in enumerate(
                [
                    (r1, "main", "1" * 40, None, "2027-01-01T01:00:00Z"),
                    (r2, "main", "2" * 40, None, "2027-01-01T02:00:00Z"),
                    (r3, "main", "3" * 40, None, "2027-01-01T03:00:00Z"),
                    (rel, "release", "a" * 40, "v0.1.0", "2027-01-01T00:30:00Z"),
                ]
            ):
                versions, manifests = vrt_archive.load_existing_archive(arch)
                entry, mf = vrt_archive.ingest_ui_review_site(
                    rdir, arch, kind=kind, commit=commit, tag=tag, captured_at=ts, run_id=100 + idx, run_attempt=1
                )
                reg = vrt_archive.merge_and_prune_archive(
                    arch, versions, manifests, entry, mf, max_main=2, max_releases=1
                )

            self.assertEqual(reg["latest"]["main"], "main-" + "3" * 12)
            self.assertEqual(reg["latest"]["release"], "rel-v0.1.0")
            ids = [v["id"] for v in reg["versions"]]
            self.assertIn("main-" + "3" * 12, ids)
            self.assertIn("main-" + "2" * 12, ids)
            self.assertIn("rel-v0.1.0", ids)
            self.assertNotIn("main-" + "1" * 12, ids)
            # Pruned version dir & unreferenced screen blob must be GC'd
            self.assertFalse((arch / "v" / ("main-" + "1" * 12)).exists())
            r1_screen_sha = vrt_archive.sha256_file(r1 / "screens" / "000_opening.png")
            self.assertFalse((arch / "blobs" / f"{r1_screen_sha}.png").exists())
            # Shared component blob must still exist
            shared_comp_sha = vrt_archive.sha256_file(r1 / "components" / "btn_primary.png")
            self.assertTrue((arch / "blobs" / f"{shared_comp_sha}.png").exists())

    def test_size_budget_trims_oldest_main_and_protects_latest_and_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            arch = base / "archive"
            r1 = _make_review_site(base / "r1", screen_rgb=(11, 22, 33))
            r2 = _make_review_site(base / "r2", screen_rgb=(44, 55, 66))

            e1, m1 = vrt_archive.ingest_ui_review_site(
                r1, arch, kind="main", commit="1" * 40, captured_at="2027-01-01T01:00:00Z", run_id=1, run_attempt=1
            )
            reg1 = vrt_archive.merge_and_prune_archive(arch, [], {}, e1, m1)
            one_snap_size = reg1["retention"]["total_site_bytes"]

            versions, manifests = vrt_archive.load_existing_archive(arch)
            e2, m2 = vrt_archive.ingest_ui_review_site(
                r2, arch, kind="main", commit="2" * 40, captured_at="2027-01-01T02:00:00Z", run_id=2, run_attempt=1
            )
            # Budget allows 1 snapshot but not 2 -> trims oldest main
            reg2 = vrt_archive.merge_and_prune_archive(
                arch, versions, manifests, e2, m2, max_site_bytes=one_snap_size + 50
            )
            self.assertEqual(reg2["retention"]["effective_main"], 1)
            self.assertEqual(reg2["retention"]["trimmed_main_ids"], ["main-" + "1" * 12])

            # Budget smaller than protected latest main -> must fail hard
            with self.assertRaises(RuntimeError):
                vrt_archive.merge_and_prune_archive(arch, [], {}, e2, m2, max_site_bytes=100)

    def test_collision_and_release_overwrite_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            arch = base / "archive"
            r1 = _make_review_site(base / "r1", screen_rgb=(1, 1, 1))
            r2 = _make_review_site(base / "r2", screen_rgb=(2, 2, 2))

            e1, m1 = vrt_archive.ingest_ui_review_site(
                r1, arch, kind="main", commit="a" * 12 + "1" * 28, captured_at="2027-01-01T01:00:00Z", run_id=1, run_attempt=1
            )
            vrt_archive.merge_and_prune_archive(arch, [], {}, e1, m1)
            versions, manifests = vrt_archive.load_existing_archive(arch)

            # Same short12 prefix but different full commit -> collision error
            e_col, m_col = vrt_archive.ingest_ui_review_site(
                r2, arch, kind="main", commit="a" * 12 + "2" * 28, captured_at="2027-01-01T02:00:00Z", run_id=2, run_attempt=1
            )
            with self.assertRaises(ValueError):
                vrt_archive.merge_and_prune_archive(arch, versions, manifests, e_col, m_col)

            # Released snapshot cannot be overwritten with different images
            rel1, mf_rel1 = vrt_archive.ingest_ui_review_site(
                r1, arch, kind="release", commit="b" * 40, tag="v0.1.0", captured_at="2027-01-01T03:00:00Z", run_id=3, run_attempt=1
            )
            vrt_archive.merge_and_prune_archive(arch, versions, manifests, rel1, mf_rel1)
            versions, manifests = vrt_archive.load_existing_archive(arch)
            rel2, mf_rel2 = vrt_archive.ingest_ui_review_site(
                r2, arch, kind="release", commit="b" * 40, tag="v0.1.0", captured_at="2027-01-01T04:00:00Z", run_id=4, run_attempt=1
            )
            with self.assertRaises(ValueError):
                vrt_archive.merge_and_prune_archive(arch, versions, manifests, rel2, mf_rel2)

    def test_extract_safe_archive_zip_rejects_hostile_members(self) -> None:
        def _zip_of(entries: list[tuple[str, bytes, int]]) -> bytes:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                for name, data, mode in entries:
                    zi = zipfile.ZipInfo(name)
                    zi.external_attr = mode << 16
                    zf.writestr(zi, data)
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out"
            # Disallowed JS file
            with self.assertRaises(ValueError):
                vrt_archive.extract_safe_archive_zip(_zip_of([("vrt.js", b"alert(1)", 0o100644)]), dest)
            # Path traversal
            with self.assertRaises(ValueError):
                vrt_archive.extract_safe_archive_zip(_zip_of([("../evil.json", b"{}", 0o100644)]), dest)
            # Symlink
            with self.assertRaises(ValueError):
                vrt_archive.extract_safe_archive_zip(_zip_of([("versions.json", b"/etc/passwd", 0o120777)]), dest)

    def test_release_tar_roundtrip_without_actions_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            r1 = _make_review_site(base / "r1", screen_rgb=(99, 88, 77))
            tar_path = base / "jchess-vrt.tar.gz"
            entry = vrt_archive.package_release_vrt(
                r1, tar_path, commit="c" * 40, tag="v0.1.0", captured_at="2027-01-01T05:00:00Z", run_id=55, run_attempt=1
            )
            self.assertEqual(entry["id"], "rel-v0.1.0")

            fresh_arch = base / "fresh"
            e_out, m_out = vrt_archive.extract_safe_release_vrt_tar(tar_path.read_bytes(), fresh_arch)
            self.assertEqual(e_out["id"], "rel-v0.1.0")
            self.assertEqual(m_out["coverage"]["screens"], 1)
            self.assertEqual(m_out["coverage"]["components"], 1)
            self.assertEqual(m_out["coverage"]["platforms"]["linux-desktop"], 1)

    def test_assemble_pages_rejects_symlinks_and_origin_root_links(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            site_dir = Path(td) / "bad_site"
            site_dir.mkdir()
            (site_dir / "index.html").write_text('<a href="/vrt/">bad</a>', encoding="utf-8")
            with self.assertRaises(ValueError):
                assemble_pages.validate_assembled_site(site_dir)

            # Uppercase / spaced SRC and missing local fragment must also be rejected
            (site_dir / "index.html").write_text('<IMG   SRC = "./missing.png">', encoding="utf-8")
            with self.assertRaises(ValueError):
                assemble_pages.validate_assembled_site(site_dir)

            (site_dir / "index.html").write_text('<a href="#nonexistent-heading">bad</a>', encoding="utf-8")
            with self.assertRaises(ValueError):
                assemble_pages.validate_assembled_site(site_dir)

    def test_foundations_tokens_match_blood_tokens_and_full_assembly_passes(self) -> None:
        root = Path(__file__).resolve().parents[1]
        tokens_src = (root / "pkg" / "ui_kit" / "src" / "tokens.blood").read_text(encoding="utf-8")
        vrt_html = (root / "site" / "vrt" / "index.html").read_text(encoding="utf-8")
        # Verify canonical hex values displayed in Foundations exist in pinned tokens.blood
        for hex_val in ("0F1112", "171A1C", "202427", "F7F6F2", "047857", "34D399", "065F46", "DC2626"):
            self.assertIn(f"#{hex_val}", vrt_html)
            self.assertIn(f"0x{hex_val}", tokens_src)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            r1 = _make_review_site(base / "review")
            arch = base / "archive"
            # Minimal Zola-style docs_dist fixture (including root index.html which MUST be ignored)
            docs_dist = base / "docs_dist"
            (docs_dist / "docs").mkdir(parents=True)
            (docs_dist / "changelog").mkdir(parents=True)
            (docs_dist / "docs-assets").mkdir(parents=True)
            (docs_dist / "index.html").write_text("SHOULD_NOT_OVERWRITE_LANDING", encoding="utf-8")
            (docs_dist / "docs" / "index.html").write_text("<html><body><h1>Docs</h1></body></html>", encoding="utf-8")
            (docs_dist / "changelog" / "index.html").write_text("<html><body><h1>Changelog</h1></body></html>", encoding="utf-8")
            (docs_dist / "docs-assets" / "docs.css").write_text("body{}\n", encoding="utf-8")
            (docs_dist / "search_index.en.json").write_text(
                json.dumps(
                    [
                        {"url": "https://jingyonglee.github.io/jchess/docs/install/", "title": "Install"},
                        {"url": "https://jingyonglee.github.io/jchess/", "title": "RootIgnored"},
                    ]
                ),
                encoding="utf-8",
            )
            overhead = assemble_pages.measure_shell_overhead_bytes(r1, docs_dist)
            self.assertGreater(overhead, 100_000)
            e1, m1 = vrt_archive.ingest_ui_review_site(
                r1, arch, kind="main", commit="9" * 40, captured_at="2027-01-01T10:00:00Z", run_id=1, run_attempt=1
            )
            vrt_archive.merge_and_prune_archive(arch, [], {}, e1, m1, overhead_bytes=overhead)
            site_out = base / "_site"
            total = assemble_pages.assemble_site(
                site_out, archive_dir=arch, review_dir=r1, docs_dist=docs_dist, require_installer=True
            )
            self.assertGreaterEqual(total, overhead)
            self.assertNotIn("SHOULD_NOT_OVERWRITE_LANDING", (site_out / "index.html").read_text(encoding="utf-8"))
            filtered_idx = json.loads((site_out / "docs-assets" / "search_index.en.json").read_text(encoding="utf-8"))
            self.assertEqual(len(filtered_idx), 1)
            self.assertEqual(filtered_idx[0]["title"], "Install")


if __name__ == "__main__":
    unittest.main()
