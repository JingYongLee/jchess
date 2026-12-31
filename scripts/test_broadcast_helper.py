#!/usr/bin/env python3
"""Deterministic localhost HTTP streaming & framing tests for desktop_host_helper.py.

Stdlib-only test suite proving real-time chunked broadcast streaming, multi-board routing,
keepalive handling, Retry-After >= 60s on HTTP 429, singular `round` metadata parsing,
`BC_LIST_V3` lossless round framing, and negative controls (truncated EOF rejected,
wrong board returns BOARD_NOT_FOUND instead of falling back to board 0).
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "scripts" / "desktop_host_helper.py"
sys.path.insert(0, str(ROOT / "scripts"))
import desktop_host_helper as dhh  # noqa: E402

GAME1_PGN = (
    '[Event "Tata Steel | Masters ~ 2026"]\n'
    '[Site "https://lichess.org/broadcast/tata-steel/round-9/rnd9live"]\n'
    '[GameURL "https://lichess.org/broadcast/tata-steel/round-9/rnd9live/brd1abcd"]\n'
    '[White "Carlsen, Magnus"]\n'
    '[Black "Gukesh, Dommaraju"]\n'
    '[Result "*"]\n'
    "\n"
    "1. e4 { [%eval 0.25] [%clk 1:30:00] } 1... c5 { [%eval 0.30] [%clk 1:29:45] } *"
)

GAME2_PGN = (
    '[Event "Tata Steel | Masters ~ 2026"]\n'
    '[GameURL "https://lichess.org/broadcast/tata-steel/round-9/rnd9live/brd2efgh"]\n'
    '[White "Caruana, Fabiano"]\n'
    '[Black "Praggnanandhaa, R"]\n'
    '[Result "½-½"]\n'
    "\n"
    "1. d4 { [%clk 1:25:10] } 1... Nf6 { [%clk 1:24:50] } ½-½"
)


class _StreamState:
    def __init__(self) -> None:
        self.release_second = threading.Event()


def _make_handler(state: _StreamState) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_chunk(self, payload: bytes) -> None:
            self.wfile.write(f"{len(payload):x}\r\n".encode("ascii"))
            self.wfile.write(payload)
            self.wfile.write(b"\r\n")
            self.wfile.flush()

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/api/broadcast?"):
                ndjson = json.dumps(
                    {
                        "tour": {"id": "tour1", "slug": "tata-steel", "name": "Tata | Steel ~ 2026", "tier": 5},
                        "defaultRoundId": "rnd9live",
                        "rounds": [
                            {"id": "rnd8done", "slug": "round-8", "name": "Round 8", "finished": True, "startsAt": 100},
                            {"id": "rnd9live", "slug": "round-9", "name": "Round 9 | Final", "ongoing": True, "startsAt": 200},
                        ],
                    }
                ) + "\n"
                raw = ndjson.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path == "/api/broadcast/tata-steel/round-9/rnd9live":
                obj = {
                    "round": {"id": "rnd9live", "slug": "round-9", "name": "Round 9", "ongoing": True, "startsAt": 200},
                    "games": [
                        {
                            "id": "brd1abcd",
                            "players": [
                                {"name": "Carlsen, M", "title": "GM", "rating": 2830, "clock": 540000},
                                {"name": "Gukesh, D", "title": "GM", "rating": 2783, "clock": 520000},
                            ],
                            "status": "*",
                            "fen": "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                            "thinkTime": 12,
                        }
                    ],
                }
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path == "/api/broadcast/round/rnd9live.pgn":
                raw = (GAME1_PGN + "\n\n\n" + GAME2_PGN + "\n\n\n").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-chess-pgn")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path == "/api/stream/broadcast/round/rnd9live.pgn":
                self.send_response(200)
                self.send_header("Content-Type", "application/x-chess-pgn")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                # Send keepalive whitespace + Game 1 split across chunks BEFORE releasing Game 2
                g1_bytes = (GAME1_PGN + "\n\n\n").encode("utf-8")
                self._send_chunk(b"   \n\n")
                self._send_chunk(g1_bytes[:45])
                self._send_chunk(g1_bytes[45:])
                # Wait until client proves it received Game 1 BEFORE EOF!
                state.release_second.wait(timeout=10.0)
                # Split Game 2 right through a multibyte UTF-8 sequence (`½-½`) + keepalive
                g2_bytes = (GAME2_PGN + "\n\n\n").encode("utf-8")
                half_pos = g2_bytes.find("½".encode())
                self._send_chunk(g2_bytes[: half_pos + 1])
                self._send_chunk(g2_bytes[half_pos + 1 :])
                # Truncated trailing fragment MUST be rejected at EOF
                self._send_chunk(b'[Event "Truncated"]\n[White "Foo"]\n\n1. e4 ')
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return

            if self.path == "/api/stream/broadcast/round/rnd429.pgn":
                self.send_response(429)
                self.send_header("Retry-After", "75")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


def test_framer_unit() -> None:
    framer = dhh.BroadcastPgnStreamFramer()
    raw = (GAME1_PGN.replace("\n", "\r\n") + "\r\n\r\n\r\n  \n\n" + GAME2_PGN + "\n\n\n").encode("utf-8")
    emitted: list[str] = []
    # Feed 7-byte slices to stress UTF-8 & delimiter splits
    for i in range(0, len(raw), 7):
        emitted.extend(framer.feed_bytes(raw[i : i + 7]))
    emitted.extend(framer.finish())
    assert len(emitted) == 2, f"expected 2 games, got {len(emitted)}"
    assert dhh._extract_board_id_from_pgn(emitted[0]) == "brd1abcd"
    assert dhh._extract_board_id_from_pgn(emitted[1]) == "brd2efgh"

    # Negative control: truncated EOF must NOT emit
    trunc = dhh.BroadcastPgnStreamFramer()
    assert trunc.feed_bytes(b'[Event "Half"]\n\n1. e4 e5') == []
    assert trunc.finish() == []


def test_localhost_streaming_and_endpoints() -> None:
    state = _StreamState()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    env = dict(os.environ)
    env["JCHESS_LICHESS_BASE_URL"] = f"http://127.0.0.1:{port}"
    env["JCHESS_BC_STREAM_TIMEOUT_S"] = "15.0"

    try:
        # 1. BC_LIST_V3 preserves `|`/`~` in names + multiple rounds + defaultRoundId
        out_list = subprocess.check_output(
            [sys.executable, str(HELPER), "broadcast_list"], env=env, text=True, timeout=10
        )
        assert out_list.startswith("BC_LIST_V3|"), out_list
        fields = out_list[len("BC_LIST_V3|") :].split("~")
        assert base64.b64decode(fields[2]).decode("utf-8") == "Tata | Steel ~ 2026"
        assert fields[10] == "rnd9live"
        assert "rnd8done," in fields[11] and "rnd9live," in fields[11]

        # 2. Singular `obj["round"]` in broadcast_round_meta
        out_meta = subprocess.check_output(
            [sys.executable, str(HELPER), "broadcast_round_meta", "tata-steel", "round-9", "rnd9live"],
            env=env,
            text=True,
            timeout=10,
        )
        assert out_meta.startswith("BC_ROUND_OK|R~rnd9live~round-9~Round 9~1~0~200\nB~1~brd1abcd~"), out_meta

        # 3. Negative control: wrong board returns BOARD_NOT_FOUND (never falls back to board 0)
        out_nf = subprocess.check_output(
            [sys.executable, str(HELPER), "broadcast_round_pgn", "rnd9live", "nonexist"],
            env=env,
            text=True,
            timeout=10,
        )
        assert out_nf.strip() == "BC_ERR|BOARD_NOT_FOUND", out_nf

        # 4. Real-time chunked streaming: Game 1 MUST arrive BEFORE HTTP EOF!
        proc = subprocess.Popen(
            [sys.executable, str(HELPER), "broadcast_round_stream", "rnd9live"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdout is not None
        line1 = proc.stdout.readline().strip()
        assert line1.startswith("BC_STREAM_GAME|brd1abcd|"), f"unexpected line1: {line1!r}"
        pgn1 = base64.b64decode(line1.split("|", 2)[2]).decode("utf-8")
        assert "Carlsen, Magnus" in pgn1 and "[%clk 1:30:00]" in pgn1
        # Verify stream is STILL open before we release Game 2!
        assert proc.poll() is None, "stream exited prematurely before EOF"
        state.release_second.set()

        line2 = proc.stdout.readline().strip()
        assert line2.startswith("BC_STREAM_GAME|brd2efgh|"), f"unexpected line2: {line2!r}"
        pgn2 = base64.b64decode(line2.split("|", 2)[2]).decode("utf-8")
        assert "½-½" in pgn2

        line3 = proc.stdout.readline().strip()
        assert line3 == "BC_STREAM_EOF", f"expected BC_STREAM_EOF (truncated game rejected), got {line3!r}"
        proc.wait(timeout=5)
        assert proc.returncode == 0

        # 5. HTTP 429 honors Retry-After >= 60s and never leaks PGN
        out_429 = subprocess.check_output(
            [sys.executable, str(HELPER), "broadcast_round_stream", "rnd429"],
            env=env,
            text=True,
            timeout=10,
        )
        assert out_429.strip() == "BC_STREAM_ERR|429|75", out_429
    finally:
        state.release_second.set()
        srv.shutdown()
        srv.server_close()


def test_framer_crlf_split_every_byte_and_double_nl_boundary() -> None:
    # Codex High reproduced counterexample 1: CRLF split 1 byte per call == whole chunk
    crlf_bytes = (GAME1_PGN.replace("\n", "\r\n") + "\r\n\r\n\r\n").encode("utf-8")
    f_whole = dhh.BroadcastPgnStreamFramer()
    whole = f_whole.feed_bytes(crlf_bytes) + f_whole.finish()
    assert len(whole) == 1, f"whole CRLF expected 1, got {len(whole)}"

    f_byte = dhh.BroadcastPgnStreamFramer()
    by_byte: list[str] = []
    for i in range(len(crlf_bytes)):
        by_byte.extend(f_byte.feed_bytes(crlf_bytes[i : i + 1]))
    by_byte.extend(f_byte.finish())
    assert by_byte == whole, f"byte-by-byte CRLF mismatch: {len(by_byte)} vs {len(whole)}"

    # Codex High reproduced counterexample 2: GAME1 + \n\n + GAME2 + \n\n\n in one chunk == 2 games
    two_games = (GAME1_PGN + "\n\n" + GAME2_PGN + "\n\n\n").encode("utf-8")
    f_two = dhh.BroadcastPgnStreamFramer()
    got_two = f_two.feed_bytes(two_games) + f_two.finish()
    assert len(got_two) == 2, f"expected 2 games from \\n\\n boundary, got {len(got_two)}"


def main() -> int:
    t0 = time.monotonic()
    test_framer_unit()
    test_framer_crlf_split_every_byte_and_double_nl_boundary()
    test_localhost_streaming_and_endpoints()
    dt = (time.monotonic() - t0) * 1000.0
    print(f"OK: test_broadcast_helper passed ({dt:.0f} ms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
