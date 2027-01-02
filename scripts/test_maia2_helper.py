#!/usr/bin/env python3
"""Unit tests for Maia-2 output tensor selection and validation in desktop_host_helper.py."""

from __future__ import annotations

import http.server
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop_host_helper as helper


class Maia2OutputSelectionTests(unittest.TestCase):
    def test_maia2_weight_spec_matches_verified_size(self) -> None:
        _, _, size_bytes, _ = helper.WEIGHT_SPECS["maia2"]
        self.assertEqual(size_bytes, 93_353_873)

    def test_selects_logits_maia_and_logits_value_not_side_info(self) -> None:
        avail = ["logits_maia", "logits_side_info", "logits_value"]
        self.assertEqual(helper._select_maia2_output_names(avail), ["logits_maia", "logits_value"])

    def test_missing_logits_maia_rejected(self) -> None:
        self.assertIsNone(helper._select_maia2_output_names(["logits_side_info", "logits_value"]))

    def test_formats_scalar_logits_value_and_rejects_wrong_shapes(self) -> None:
        logits = [0.0] * 1880
        out = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [logits, [0.42]])
        self.assertTrue(out.startswith("MAIA2_LOGITS|1|0.420000|"))

        # Multi-element value tensor (e.g. mistakenly passing logits_side_info) must not set has_val=1
        bad_val = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [logits, [0.1] * 2021])
        self.assertTrue(bad_val.startswith("MAIA2_LOGITS|0|0.0|"))

        # Wrong logits_maia length must return MAIA2_ERROR
        bad_logits = helper._format_maia2_logits_output(["logits_maia", "logits_value"], [[0.0] * 10, [0.42]])
        self.assertTrue(bad_logits.startswith("MAIA2_ERROR|unexpected logits_maia length"))

    def test_maia2_mode_validation_and_honest_blitz_uninstalled_message(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(helper, "_weights_dir", return_value=Path(td)):
                bad_mode = helper.cmd_maia2_infer_bits("0" * 1152, "5", "5", "bullet")
                self.assertIn("unsupported Maia-2 mode", bad_mode)
                blitz_missing = helper.cmd_maia2_infer_bits("0" * 1152, "5", "5", "blitz")
                self.assertEqual(blitz_missing, "MAIA2_ERROR|Maia-2 Blitz ONNX weights not published yet (Rapid only)")

    def test_export_maia2_onnx_verifies_official_mit_checkpoint_sha256(self) -> None:
        import tempfile

        import export_maia2_onnx as emo

        self.assertEqual(
            emo.OFFICIAL_BLITZ_PT_SHA256,
            "5090d5d0d49dc29787c08d13febbed5b2da81a18c2ddcd8a90070cd3b43c44b2",
        )
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "blitz_model.pt"
            bad.write_bytes(b"not-the-official-checkpoint")
            with self.assertRaises(ValueError):
                emo.verify_official_checkpoint(bad)


class DesktopHostCapsAndOAuthTests(unittest.TestCase):
    def test_macos_vram_parser_ioreg_and_unified_memory_fallback(self) -> None:
        # Discrete macOS GPU exposing VRAM,totalMB
        self.assertEqual(
            helper._parse_macos_vram_mb(16384, '  "VRAM,totalMB" = 8192\n'),
            8192,
        )
        # Metal recommendedMaxWorkingSetSize in bytes (10 GiB)
        ten_gib = 10 * 1024 * 1024 * 1024
        self.assertEqual(
            helper._parse_macos_vram_mb(16384, f'  "recommendedMaxWorkingSetSize" = {ten_gib}\n'),
            10240,
        )
        # Apple Silicon unified memory fallback when ioreg has no VRAM field
        self.assertEqual(helper._parse_macos_vram_mb(16384, ""), 10922)
        self.assertEqual(helper._parse_macos_vram_mb(8192, ""), 5461)
        # Tiny/invalid RAM returns 0
        self.assertEqual(helper._parse_macos_vram_mb(512, ""), 0)

    def test_oauth_returns_port_busy_when_loopback_bind_fails(self) -> None:
        with mock.patch.object(http.server.HTTPServer, "server_bind", side_effect=OSError("Address already in use")):
            self.assertEqual(helper.cmd_oauth(), "LICHESS_ERR|PORT_BUSY")


class WindowsHelperShimTests(unittest.TestCase):
    def test_windows_dirs_align_with_localappdata_and_appdata(self) -> None:
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            local_app = os.path.join(tmp, "LocalAppData")
            roam_app = os.path.join(tmp, "RoamingAppData")
            with (
                mock.patch.object(sys, "platform", "win32"),
                mock.patch.dict(os.environ, {"LOCALAPPDATA": local_app, "APPDATA": roam_app}, clear=False),
            ):
                self.assertEqual(helper._data_dir(), Path(local_app) / "jchess")
                self.assertEqual(helper.cache_dir(), Path(local_app) / "jchess" / "cache")
                self.assertEqual(helper.config_dir(), Path(roam_app) / "jchess")

    def test_open_https_url_uses_startfile_on_win32_and_blocks_non_https(self) -> None:
        import os

        calls: list[str] = []

        def fake_startfile(url: str) -> None:
            calls.append(url)

        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(os, "startfile", fake_startfile, create=True),
        ):
            helper._open_https_url("https://lichess.org/oauth?x=1")
            helper._open_https_url("http://insecure.example")
            helper._open_https_url("https://bad.example/\nnewline")
        self.assertEqual(calls, ["https://lichess.org/oauth?x=1"])

    def test_replace_with_retry_recovers_from_transient_permission_error_on_win32(self) -> None:
        import tempfile
        import time

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.tmp"
            dst = Path(tmp) / "a.txt"
            src.write_text("ok", encoding="utf-8")
            attempts = {"n": 0}
            real_replace = Path.replace

            def flaky_replace(self_p: Path, target: Path) -> Path:
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise PermissionError("AV lock")
                return real_replace(self_p, target)

            with (
                mock.patch.object(sys, "platform", "win32"),
                mock.patch.object(Path, "replace", flaky_replace),
                mock.patch.object(time, "sleep", lambda _s: None),
            ):
                helper._replace_with_retry(src, dst)
            self.assertEqual(attempts["n"], 3)
            self.assertEqual(dst.read_text(encoding="utf-8"), "ok")

    def test_sentry_allows_windows_platform(self) -> None:
        self.assertIn("windows", helper.SENTRY_ALLOWED_PLATFORMS)
        self.assertEqual(helper._normalize_sentry_platform("windows"), "windows")
        self.assertEqual(helper._normalize_sentry_platform("win32"), "windows")

    def test_win32_utf8_stdio_reconfigure(self) -> None:
        fake_in = mock.Mock()
        fake_out = mock.Mock()
        fake_err = mock.Mock()
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(sys, "stdin", fake_in),
            mock.patch.object(sys, "stdout", fake_out),
            mock.patch.object(sys, "stderr", fake_err),
        ):
            helper._ensure_win32_utf8_stdio()
        fake_in.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")
        fake_out.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")
        fake_err.reconfigure.assert_called_once_with(encoding="utf-8", errors="replace")

    def test_dxgi_vram_selector_filters_software_and_shared_memory(self) -> None:
        gib = 1024 * 1024 * 1024
        # WARP software adapter (flag 2) and Basic Render Driver must be ignored
        self.assertEqual(
            helper._dxgi_vram_mb_from_adapters([
                (2, 16 * gib, 0, "Microsoft Basic Render Driver"),
                (0, 8 * gib, 0, "Microsoft Basic Render Driver"),
            ]),
            0,
        )
        # Integrated GPU with 0 dedicated VRAM and 8 GiB shared must NOT enable Lc0 GPU mode
        self.assertEqual(
            helper._dxgi_vram_mb_from_adapters([
                (0, 0, 8 * gib, "Intel(R) Iris(R) Xe Graphics"),
            ]),
            0,
        )
        # Hybrid laptop (Intel iGPU + AMD/NVIDIA dGPU) selects max dedicated VRAM
        self.assertEqual(
            helper._dxgi_vram_mb_from_adapters([
                (0, 128 * 1024 * 1024, 8 * gib, "Intel(R) UHD Graphics"),
                (0, 4 * gib, 8 * gib, "AMD Radeon RX 6600"),
                (2, 32 * gib, 0, "Microsoft Basic Render Driver"),
            ]),
            4096,
        )
        # NVIDIA 8 GiB discrete card
        self.assertEqual(
            helper._dxgi_vram_mb_from_adapters([
                (0, 8 * gib, 8 * gib, "NVIDIA GeForce RTX 4060"),
            ]),
            8192,
        )

    def test_windows_maia2_wheels_match_native_manifest_pins(self) -> None:
        import json

        manifest_path = Path(__file__).resolve().parent.parent / "native" / "windows_python.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_wheels = tuple(
            (w["filename"], w["url"], int(w["size_bytes"]), w["sha256"])
            for w in data["maia2_wheels"]
        )
        self.assertEqual(helper.WINDOWS_MAIA2_WHEELS, manifest_wheels)

    def test_safe_extract_wheel_rejects_traversal_symlinks_and_extracts_valid(self) -> None:
        import tempfile
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_whl = root / "good.whl"
            with zipfile.ZipFile(good_whl, "w") as zf:
                zf.writestr("demo_pkg/__init__.py", "VALUE = 42\n")
            dest = root / "site-packages"
            helper._safe_extract_wheel(good_whl, dest)
            self.assertEqual((dest / "demo_pkg" / "__init__.py").read_text(encoding="utf-8"), "VALUE = 42\n")

            for bad_name in ("../escape.py", "/abs/path.py", "C:/drive/escape.py", "a/../b.py"):
                bad_whl = root / "bad.whl"
                with zipfile.ZipFile(bad_whl, "w") as zf:
                    zf.writestr(bad_name, "x")
                with self.assertRaises(RuntimeError):
                    helper._safe_extract_wheel(bad_whl, root / "out_bad")

            sym_whl = root / "sym.whl"
            with zipfile.ZipFile(sym_whl, "w") as zf:
                zi = zipfile.ZipInfo("demo_pkg/link.py")
                zi.external_attr = (0o120777 << 16)
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(RuntimeError):
                helper._safe_extract_wheel(sym_whl, root / "out_sym")

    def test_provision_windows_maia2_deps_verifies_sha256_and_extracts(self) -> None:
        import hashlib
        import tempfile
        import threading
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            whl_bytes_path = root / "fake-1.0-cp312-win_amd64.whl"
            with zipfile.ZipFile(whl_bytes_path, "w") as zf:
                zf.writestr("fake_mod/__init__.py", "OK = True\n")
            payload = whl_bytes_path.read_bytes()
            sha = hashlib.sha256(payload).hexdigest()

            class _Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self) -> None:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

                def log_message(self, _fmt: str, *_args: object) -> None:
                    return

            srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                url = f"http://127.0.0.1:{port}/fake.whl"
                sp = root / "sp"
                with mock.patch.object(helper, "_data_dir", return_value=root / "data"):
                    helper.provision_windows_maia2_deps(
                        wheels=(("fake.whl", url, len(payload), sha),),
                        dest_dir=sp,
                        allow_loopback_http=True,
                    )
                    self.assertTrue((sp / "fake_mod" / "__init__.py").is_file())
                    self.assertTrue((sp / ".maia2_deps_ready").is_file())

                    # Corrupted SHA-256 must fail and leave bad destination untouched
                    bad_sp = root / "bad_sp"
                    with self.assertRaises(RuntimeError):
                        helper.provision_windows_maia2_deps(
                            wheels=(("fake.whl", url, len(payload), "0" * 64),),
                            dest_dir=bad_sp,
                            allow_loopback_http=True,
                        )
                    self.assertFalse((bad_sp / "fake_mod").exists())
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
