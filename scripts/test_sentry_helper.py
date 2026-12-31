#!/usr/bin/env python3
"""Unit tests for the stdlib-only Desktop Sentry Envelope client in desktop_host_helper.py."""
from __future__ import annotations

import gzip
import http.server
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

import desktop_host_helper as helper


class _RecordedReq:
    def __init__(self, path: str, headers: dict[str, str], body: bytes) -> None:
        self.path = path
        self.headers = headers
        self.body = body


class _StubSentryServer:
    def __init__(
        self,
        status: int = 200,
        retry_after: str | None = None,
        rate_limits: str | None = None,
    ) -> None:
        self.status = status
        self.retry_after = retry_after
        self.rate_limits = rate_limits
        self.requests: list[_RecordedReq] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else b""
                outer.requests.append(
                    _RecordedReq(
                        path=self.path,
                        headers={k.lower(): v for k, v in self.headers.items()},
                        body=body,
                    )
                )
                self.send_response(outer.status)
                if outer.retry_after is not None:
                    self.send_header("Retry-After", outer.retry_after)
                if outer.rate_limits is not None:
                    self.send_header("X-Sentry-Rate-Limits", outer.rate_limits)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _StubSentryServer:
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_parse_sentry_dsn() -> None:
    parsed = helper.parse_sentry_dsn("https://abc123@o4512695.ingest.us.sentry.io/4512695492608000")
    assert parsed == (
        "https://o4512695.ingest.us.sentry.io/api/4512695492608000/envelope/",
        "abc123",
        "https://abc123@o4512695.ingest.us.sentry.io/4512695492608000",
    )
    # Non-HTTPS rejected in production mode
    assert helper.parse_sentry_dsn("http://abc123@127.0.0.1:9999/1") is None
    # Loopback HTTP allowed only when explicitly enabled for unit tests
    assert helper.parse_sentry_dsn("http://abc123@127.0.0.1:9999/1", allow_loopback_http=True) is not None
    # Non-loopback HTTP always rejected even when allow_loopback_http=True
    assert helper.parse_sentry_dsn("http://abc123@example.com/1", allow_loopback_http=True) is None
    # Invalid / empty DSNs, bad ports, passwords, queries, fragments, non-Sentry hosts
    assert helper.parse_sentry_dsn("") is None
    assert helper.parse_sentry_dsn("https://bad_key!@o1.ingest.sentry.io/123") is None
    assert helper.parse_sentry_dsn("https://abc123@o1.ingest.sentry.io/notanumber") is None
    assert helper.parse_sentry_dsn("https://abc123@o1.ingest.sentry.io:notaport/123") is None
    assert helper.parse_sentry_dsn("https://abc123:secret@o1.ingest.sentry.io/123") is None
    assert helper.parse_sentry_dsn("https://abc123@o1.ingest.sentry.io/123?foo=bar") is None
    assert helper.parse_sentry_dsn("https://abc123@o1.ingest.sentry.io/123#frag") is None
    assert helper.parse_sentry_dsn("https://abc123@example.com/123") is None
    assert helper.parse_sentry_dsn("https://abc123@o1.ingest.sentry.io/123/extra") is None


def test_allowlist_and_zero_pii_envelope() -> None:
    # Unknown fault code rejected
    assert (
        helper.build_sentry_envelope(
            canonical_dsn="https://k@o1.ingest.sentry.io/1",
            fault_code="arbitrary_user_text",
            engine_id="stockfish",
            platform_tag="Linux x86_64",
            app_version="0.1.0",
            build_type="release",
            move_count=12,
            error_code=1,
        )
        is None
    )
    env = helper.build_sentry_envelope(
        canonical_dsn="https://k@o1.ingest.sentry.io/1",
        fault_code="engine_transport_fault",
        engine_id="/home/alice/secret_engine",
        platform_tag="Linux x86_64",
        app_version="0.1.0",
        build_type="release",
        move_count=18,
        error_code=7,
    )
    assert env is not None
    lines = env.decode("utf-8").splitlines()
    assert len(lines) == 3
    header = json.loads(lines[0])
    item_hdr = json.loads(lines[1])
    body = json.loads(lines[2])
    assert header["sdk"]["name"] == "jchess.desktop"
    assert item_hdr["type"] == "event"
    assert body["tags"]["engine_id"] == "none"
    assert body["tags"]["fault_code"] == "engine_transport_fault"
    assert body["tags"]["platform"] == "linux"
    assert body["extra"] == {"error_code": 7, "move_count": 18}
    assert "user" not in body
    assert "alice" not in lines[2]

    # Arbitrary sentinel platform/version strings are strictly normalized
    env2 = helper.build_sentry_envelope(
        canonical_dsn="https://k@o1.ingest.sentry.io/1",
        fault_code="storage_save_failed",
        engine_id="",
        platform_tag="SENTINEL_PLAT_123",
        app_version="SENTINEL_VER_999",
        build_type="release",
        move_count=1,
        error_code=0,
    )
    assert env2 is not None
    raw2 = env2.decode("utf-8")
    assert "SENTINEL" not in raw2
    b2 = json.loads(raw2.splitlines()[2])
    assert b2["tags"]["platform"] == "desktop"
    assert b2["release"] == "jchess@0.1.0"


def test_loopback_delivery_429_backoff_and_purge() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        old_xdg = os.environ.get("XDG_DATA_HOME")
        old_dsn = os.environ.get("JCHESS_SENTRY_DSN")
        os.environ["XDG_DATA_HOME"] = tmp
        try:
            # 1. Missing DSN -> SENTRY_UNAVAILABLE & SENTRY_DISABLED, 0 network requests
            os.environ.pop("JCHESS_SENTRY_DSN", None)
            assert helper.cmd_sentry_check(tmp, allow_loopback_http=True) == "SENTRY_UNAVAILABLE"
            res_dis = helper.cmd_sentry_send(
                assets_dir=tmp,
                fault_code="storage_save_failed",
                engine_id="stockfish",
                platform_tag="Linux x86_64",
                app_version="0.1.0",
                build_type="release",
                move_count_raw="5",
                error_code_raw="1",
                allow_loopback_http=True,
            )
            assert res_dis == "SENTRY_DISABLED"

            # 2. Valid 200 delivery via assets/sentry_dsn.txt sidecar
            with _StubSentryServer(status=200) as srv:
                (Path(tmp) / "sentry_dsn.txt").write_text(
                    f"http://pub999@127.0.0.1:{srv.port}/42\n",
                    encoding="utf-8",
                )
                res_ok = helper.cmd_sentry_send(
                    assets_dir=tmp,
                    fault_code="storage_save_failed",
                    engine_id="stockfish",
                    platform_tag="Linux x86_64",
                    app_version="0.1.0",
                    build_type="release",
                    move_count_raw="10",
                    error_code_raw="2",
                    allow_loopback_http=True,
                )
                assert res_ok == "SENTRY_OK"
                assert len(srv.requests) == 1
                req = srv.requests[0]
                assert req.path == "/api/42/envelope/"
                assert req.headers.get("content-encoding") == "gzip"
                assert "sentry_key=pub999" in req.headers.get("x-sentry-auth", "")
                decoded = gzip.decompress(req.body).decode("utf-8").splitlines()
                assert len(decoded) == 3
                ev = json.loads(decoded[2])
                assert ev["message"] == "jchess:storage_save_failed"
                assert ev["tags"]["engine_id"] == "stockfish"

            # 3. HTTP 429 sets backoff so subsequent call sends 0 requests; purge clears it
            with _StubSentryServer(status=429, retry_after="120") as srv429:
                (Path(tmp) / "sentry_dsn.txt").write_text(
                    f"http://pub999@127.0.0.1:{srv429.port}/42\n",
                    encoding="utf-8",
                )
                r1 = helper.cmd_sentry_send(
                    assets_dir=tmp,
                    fault_code="manual_test_event",
                    engine_id="",
                    platform_tag="Linux x86_64",
                    app_version="0.1.0",
                    build_type="dev",
                    move_count_raw="0",
                    error_code_raw="0",
                    allow_loopback_http=True,
                )
                assert r1 == "SENTRY_429"
                assert len(srv429.requests) == 1
                r2 = helper.cmd_sentry_send(
                    assets_dir=tmp,
                    fault_code="manual_test_event",
                    engine_id="",
                    platform_tag="Linux x86_64",
                    app_version="0.1.0",
                    build_type="dev",
                    move_count_raw="0",
                    error_code_raw="0",
                    allow_loopback_http=True,
                )
                assert r2 == "SENTRY_BACKOFF"
                assert len(srv429.requests) == 1
                assert helper.cmd_sentry_purge() == "SENTRY_PURGED"
                assert not (Path(tmp) / "jchess" / "sentry_backoff.txt").exists()

            # 4. X-Sentry-Rate-Limits on HTTP 200 enforces backoff for subsequent calls
            with _StubSentryServer(status=200, rate_limits="90:error:key") as srv200_rl:
                (Path(tmp) / "sentry_dsn.txt").write_text(
                    f"http://pub999@127.0.0.1:{srv200_rl.port}/42\n",
                    encoding="utf-8",
                )
                assert helper.cmd_sentry_check(tmp, allow_loopback_http=True) == "SENTRY_READY"
                r_rl1 = helper.cmd_sentry_send(
                    assets_dir=tmp,
                    fault_code="storage_save_failed",
                    engine_id="stockfish",
                    platform_tag="Linux x86_64",
                    app_version="0.1.0",
                    build_type="release",
                    move_count_raw="1",
                    error_code_raw="1",
                    allow_loopback_http=True,
                )
                assert r_rl1 == "SENTRY_OK"
                r_rl2 = helper.cmd_sentry_send(
                    assets_dir=tmp,
                    fault_code="storage_save_failed",
                    engine_id="stockfish",
                    platform_tag="Linux x86_64",
                    app_version="0.1.0",
                    build_type="release",
                    move_count_raw="1",
                    error_code_raw="1",
                    allow_loopback_http=True,
                )
                assert r_rl2 == "SENTRY_BACKOFF"
                assert len(srv200_rl.requests) == 1
        finally:
            if old_xdg is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = old_xdg
            if old_dsn is None:
                os.environ.pop("JCHESS_SENTRY_DSN", None)
            else:
                os.environ["JCHESS_SENTRY_DSN"] = old_dsn


def main() -> int:
    test_parse_sentry_dsn()
    test_allowlist_and_zero_pii_envelope()
    test_loopback_delivery_429_backoff_and_purge()
    print("OK: test_sentry_helper.py passed (3/3)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
