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


if __name__ == "__main__":
    unittest.main()
