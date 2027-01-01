#!/usr/bin/env python3
"""Regression tests for Lichess & ToS-safe Chess.com clipboard classification and HTTP fetching."""
from __future__ import annotations

import http.server
import io
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import desktop_host_helper as helper  # noqa: E402


class _StubPgnServer:
    def __init__(self, status: int = 200, body: bytes = b"", retry_after: str | None = None) -> None:
        self.status = status
        self.body = body
        self.retry_after = retry_after
        self.hits = 0
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.hits += 1
                self.send_response(outer.status)
                if outer.retry_after is not None:
                    self.send_header("Retry-After", outer.retry_after)
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}/game/export/n2n6XWUW"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _StubPgnServer:
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_lichess_game_url_variants() -> None:
    cases = [
        "https://lichess.org/game/n2n6XWUW/white",
        "https://www.lichess.org/game/n2n6XWUW/black#14",
        "https://m.lichess.org/n2n6XWUW/white?foo=bar",
        "https://lichess.org/n2n6XWUWabcd",
        "https://lichess.org/game/n2n6XWUWabcd/black",
        "https://lichess.org/game/export/n2n6XWUW.pgn",
        "https://lichess.org/game/export/n2n6XWUWabcd",
        "https://lichess.org/embed/n2n6XWUW",
        "https://lichess.org/embed/game/n2n6XWUWabcd#10",
        "Look at my game: https://lichess.org/game/n2n6XWUW/white!",
    ]
    for c in cases:
        assert helper.classify_clipboard_text(c) == ("lichess_game", "n2n6XWUW", ""), f"failed on {c}"


def test_lichess_study_url_variants_and_no_backtrack() -> None:
    assert helper.classify_clipboard_text("https://lichess.org/study/ab12CD34") == ("lichess_study", "ab12CD34", "")
    assert helper.classify_clipboard_text("https://lichess.org/study/ab12CD34/ef56GH78") == (
        "lichess_study",
        "ab12CD34",
        "ef56GH78",
    )
    assert helper.classify_clipboard_text("https://lichess.org/study/embed/ab12CD34/ef56GH78#5") == (
        "lichess_study",
        "ab12CD34",
        "ef56GH78",
    )
    # Malformed 9-char chapter MUST be rejected, never backtracked into whole-study fetch
    assert helper.classify_clipboard_text("https://lichess.org/study/abcdefgh/123456789") == (
        "invalid_link",
        "",
        "",
    )


def test_pgn_fen_first_guard_zero_http() -> None:
    lichess_pgn = '[Event "Rated"]\n[Site "https://lichess.org/game/n2n6XWUW"]\n\n1. e4 e5 1-0'
    assert helper.classify_clipboard_text(lichess_pgn)[0] == "raw"

    chesscom_pgn = '[Event "Live"]\n[Link "https://www.chess.com/game/live/12345678"]\n\n1. d4 d5 1/2-1/2'
    assert helper.classify_clipboard_text(chesscom_pgn)[0] == "raw"

    commented = "1. e4 {see https://lichess.org/game/n2n6XWUW/white} e5 *"
    assert helper.classify_clipboard_text(commented)[0] == "raw"

    fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    assert helper.classify_clipboard_text(fen) == ("raw", fen, "")


def test_reserved_routes_deceptive_hosts_and_multi_url_rejected() -> None:
    rejected = [
        "https://lichess.org/training",
        "https://lichess.org/analysis",
        "https://lichess.org/manifest.json",
        "https://lichess.org/InstantChess.com",
        "https://lichess.org/n2n6XWUW/extra/path",
        "https://lichess.org.evil.com/n2n6XWUW",
        "https://evil-lichess.org/game/n2n6XWUW/white",
        "https://lichess.org/n2n6XWUW and https://lichess.org/ab12CD34",
        "https://example.com/game/live/12345",
    ]
    for r in rejected:
        assert helper.classify_clipboard_text(r) == ("invalid_link", "", ""), f"should reject {r}"
        assert helper.resolve_clipboard_text(r) == "CLIP_ERR|INVALID"


def test_chesscom_links_tos_safe_zero_http() -> None:
    links = [
        "https://www.chess.com/game/live/1234567890",
        "https://chess.com/game/daily/987654",
        "https://m.chess.com/live/game/1234567890",
        "https://www.chess.com/daily/game/987654",
        "https://www.chess.com/analysis/game/live/1234567890",
        "https://www.chess.com/analysis/game/live/1234567890/review",
        "https://www.chess.com/game/live/1234567890/analysis?tab=review",
    ]
    for link in links:
        assert helper.classify_clipboard_text(link) == ("chesscom_link", "", ""), f"failed on {link}"
        assert helper.resolve_clipboard_text(link) == "CLIP_ERR|CHESSCOM_LINK"


def test_http_errors_429_cooldown_html_and_oversized() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = tmp
        try:
            # 1. Valid 200 PGN
            with _StubPgnServer(status=200, body=b'[Event "Test"]\n\n1. e4 e5 *') as srv:
                res = helper._fetch_lichess_pgn(srv.url)
                assert res.startswith("CLIP_IN|[Event \"Test\"]")
                assert srv.hits == 1

            # 2. HTML body rejected
            with _StubPgnServer(status=200, body=b"<!DOCTYPE html><html><body>Login</body></html>") as srv:
                assert helper._fetch_lichess_pgn(srv.url) == "CLIP_ERR|FETCH"

            # 3. Empty body rejected
            with _StubPgnServer(status=200, body=b"   \n") as srv:
                assert helper._fetch_lichess_pgn(srv.url) == "CLIP_ERR|FETCH"

            # 4. Oversized (> 2 MiB) body rejected
            with _StubPgnServer(status=200, body=b"a" * (helper._MAX_IMPORT_PGN_BYTES + 16)) as srv:
                assert helper._fetch_lichess_pgn(srv.url) == "CLIP_ERR|FETCH"

            # 5. HTTP 404 -> CLIP_ERR|FETCH
            with _StubPgnServer(status=404, body=b"Not Found") as srv:
                assert helper._fetch_lichess_pgn(srv.url) == "CLIP_ERR|FETCH"

            # 6. HTTP 429 triggers >= 60s cooldown so second call makes 0 HTTP requests
            with _StubPgnServer(status=429, body=b"Too Many Requests", retry_after="90") as srv429:
                assert helper._fetch_lichess_pgn(srv429.url) == "CLIP_ERR|RATE_LIMIT"
                assert srv429.hits == 1
                assert helper._fetch_lichess_pgn(srv429.url) == "CLIP_ERR|RATE_LIMIT"
                assert srv429.hits == 1
        finally:
            if old_xdg is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = old_xdg


def test_clipboard_empty_and_xsel_fallback() -> None:
    import shutil
    import subprocess
    from unittest import mock

    # 1. Empty clipboard emits CLIP_ERR|EMPTY
    with mock.patch.object(shutil, "which", return_value=None):
        assert helper.cmd_clip_paste() == "CLIP_ERR|EMPTY"

    # 2. Falls back to xsel when wl-paste and xclip are absent
    def fake_which(name: str) -> str | None:
        return "/usr/bin/xsel" if name == "xsel" else None

    fake_res = subprocess.CompletedProcess(
        args=["xsel", "-o", "-b"],
        returncode=0,
        stdout="1. e4 e5 *\n",
        stderr="",
    )
    with (
        mock.patch.object(shutil, "which", side_effect=fake_which),
        mock.patch.object(subprocess, "run", return_value=fake_res) as run_mock,
    ):
        assert helper.cmd_clip_paste() == "CLIP_IN|1. e4 e5 *"
        run_mock.assert_called_once()
        assert run_mock.call_args[0][0] == ["xsel", "-o", "-b"]


def test_clip_copy_fails_when_no_clipboard_tool_available() -> None:
    with tempfile.TemporaryDirectory() as td:
        old_path = os.environ.get("PATH", "")
        old_stdin = sys.stdin
        try:
            os.environ["PATH"] = td
            assert helper.cmd_clip_copy("1. e4 e5 *") is False
            sys.stdin = io.StringIO("1. e4 e5 *")
            assert helper.main(["desktop_host_helper.py", "clip_copy"]) == 1
        finally:
            os.environ["PATH"] = old_path
            sys.stdin = old_stdin


class ClipboardImportTests(unittest.TestCase):
    def test_lichess_game_url_variants(self) -> None:
        test_lichess_game_url_variants()

    def test_lichess_study_url_variants_and_no_backtrack(self) -> None:
        test_lichess_study_url_variants_and_no_backtrack()

    def test_pgn_fen_first_guard_zero_http(self) -> None:
        test_pgn_fen_first_guard_zero_http()

    def test_reserved_routes_deceptive_hosts_and_multi_url_rejected(self) -> None:
        test_reserved_routes_deceptive_hosts_and_multi_url_rejected()

    def test_chesscom_links_tos_safe_zero_http(self) -> None:
        test_chesscom_links_tos_safe_zero_http()

    def test_http_errors_429_cooldown_html_and_oversized(self) -> None:
        test_http_errors_429_cooldown_html_and_oversized()

    def test_clipboard_empty_and_xsel_fallback(self) -> None:
        test_clipboard_empty_and_xsel_fallback()

    def test_clip_copy_fails_when_no_clipboard_tool_available(self) -> None:
        test_clip_copy_fails_when_no_clipboard_tool_available()


def main() -> int:
    test_lichess_game_url_variants()
    test_lichess_study_url_variants_and_no_backtrack()
    test_pgn_fen_first_guard_zero_http()
    test_reserved_routes_deceptive_hosts_and_multi_url_rejected()
    test_chesscom_links_tos_safe_zero_http()
    test_http_errors_429_cooldown_html_and_oversized()
    test_clipboard_empty_and_xsel_fallback()
    test_clip_copy_fails_when_no_clipboard_tool_available()
    print("OK: test_clipboard_import.py passed (8/8)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
