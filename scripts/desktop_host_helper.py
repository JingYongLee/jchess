#!/usr/bin/env python3
"""Stdlib-only Desktop Host Helper for jchess (Linux / macOS / Windows).

Handles Lichess Explorer (Masters / Lichess / Player), Cloud Eval, Tablebase,
Lichess Game & Study PGN import, OAuth 2.0 PKCE loopback, clipboard, SFX, and
verified weight downloads without third-party Python dependencies.
"""
from __future__ import annotations

import base64
import codecs
import ctypes
import gzip
import hashlib
import http.server
import importlib
import importlib.util
import json
import math
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

USER_AGENT = "jchess-desktop/0.1.0"
CHESSCOM_USER_AGENT = "JChess/0.1.0 (+https://github.com/JingYongLee/jchess)"
CLIENT_ID = "io.github.jingyonglee.jchess"
OAUTH_PORT = 41973
REDIRECT_URI = f"http://127.0.0.1:{OAUTH_PORT}/oauth/lichess"


def _ensure_win32_utf8_stdio() -> None:
    if sys.platform != "win32":
        return
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _win_no_window_flags() -> int:
    if sys.platform != "win32":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


def _replace_with_retry(src: Path, dst: Path, attempts: int = 8) -> None:
    """Atomically replaces `dst` with `src`, retrying brief transient locks on Windows."""
    if sys.platform != "win32":
        src.replace(dst)
        return
    for idx in range(attempts):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if idx + 1 >= attempts:
                raise
            time.sleep(0.02 * (idx + 1))


def config_dir() -> Path:
    if sys.platform == "win32":
        base_raw = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
        base = Path(base_raw) if base_raw else (Path.home() / "AppData" / "Roaming")
        d = base / "jchess"
        d.mkdir(parents=True, exist_ok=True)
        return d
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "jchess"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    if sys.platform == "win32":
        base_raw = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        base = Path(base_raw) if base_raw else (Path.home() / "AppData" / "Local")
        d = base / "jchess" / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    d = base / "jchess"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_auth() -> dict[str, str]:
    p = config_dir() / "lichess.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception:
        pass
    return {}


def save_auth(token: str, username: str) -> None:
    d = config_dir()
    p = d / "lichess.json"
    tmp = d / f"lichess.{os.getpid()}.tmp"
    payload = json.dumps({"access_token": token, "username": username}).encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    _replace_with_retry(tmp, p)


def clear_auth() -> None:
    p = config_dir() / "lichess.json"
    if p.exists():
        p.unlink()


def http_get(
    url: str,
    accept: str = "application/json",
    token: str | None = None,
    timeout: float = 12.0,
) -> tuple[int, str]:
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return int(e.code), e.read().decode("utf-8", errors="replace")
    except TimeoutError:
        return -2, ""
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            return -2, ""
        return -1, ""
    except Exception:
        return 0, ""


def fetch_username(token: str) -> str:
    code, body = http_get("https://lichess.org/api/account", token=token, timeout=8.0)
    if 200 <= code < 300:
        try:
            u = str(json.loads(body).get("username", "")).strip()
            if u:
                return u
        except Exception:
            pass
    return "Connected"


def format_explorer_moves(moves: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for m in moves[:5]:
        w = int(m.get("white", 0))
        d = int(m.get("draws", 0))
        b = int(m.get("black", 0))
        tot = max(1, w + d + b)
        wp = (w * 100) // tot
        dp = (d * 100) // tot
        bp = max(0, 100 - wp - dp)
        san = str(m.get("san", ""))
        uci = str(m.get("uci", ""))
        out.append(f"{san}|{uci}|{tot}|{wp}/{dp}/{bp}%|{wp}|{dp}|{bp}")
    return out


def format_explorer_games(games: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for g in games[:4]:
        gid = str(g.get("id", ""))
        if not gid:
            continue
        w_name = str((g.get("white") or {}).get("name", "White")).split(",")[0]
        b_name = str((g.get("black") or {}).get("name", "Black")).split(",")[0]
        yr_val = g.get("year")
        yr = str(yr_val) if yr_val is not None else ""
        winner = g.get("winner")
        res = "1-0" if winner == "white" else ("0-1" if winner == "black" else "1/2")
        out.append(f"G|{gid}|{w_name}|{b_name}|{yr}|{res}")
    return out


def cmd_explorer(endpoint: str, fen: str) -> str:
    auth = load_auth()
    enc = urllib.parse.quote(fen, safe="")
    code, body = http_get(
        f"https://explorer.lichess.org/{endpoint}?fen={enc}&moves=5",
        token=auth.get("access_token"),
    )
    if code == 429:
        return "MASTERS_429"
    if code == 401:
        return "MASTERS_401"
    if code == 403:
        return "MASTERS_403"
    if code == -1:
        return "MASTERS_OFFLINE"
    if not (200 <= code < 300):
        return "MASTERS_ERR"
    data = json.loads(body)
    lines = ["MASTERS_OK"]
    lines.extend(format_explorer_moves(data.get("moves") or []))
    lines.extend(format_explorer_games(data.get("topGames") or []))
    return "\n".join(lines) + "\n"


def cmd_player_explorer(username: str, color: str, fen: str) -> str:
    auth = load_auth()
    token = auth.get("access_token", "")
    if (not username or username.lower() == "connected") and token:
        username = fetch_username(token)
        if username and username.lower() != "connected":
            save_auth(token, username)
    if not username or username.lower() == "connected":
        return "USER_GAMES_OK\n"
    safe_color = "black" if color == "black" else "white"
    enc_u = urllib.parse.quote(username, safe="")
    enc_f = urllib.parse.quote(fen, safe="")
    code, body = http_get(
        f"https://explorer.lichess.org/player?player={enc_u}&color={safe_color}&fen={enc_f}&recentGames=4",
        accept="application/x-ndjson",
        token=token or None,
        timeout=15.0,
    )
    if code == 429:
        return "MASTERS_429"
    if code == 401:
        return "MASTERS_401"
    if code == 403:
        return "MASTERS_403"
    if code == -1:
        return "MASTERS_OFFLINE"
    if not (200 <= code < 300):
        return "MASTERS_ERR"
    last_json = ""
    for line in body.splitlines():
        t = line.strip()
        if t.startswith("{"):
            last_json = t
    lines = ["USER_GAMES_OK"]
    if last_json:
        data = json.loads(last_json)
        lines.extend(format_explorer_moves(data.get("moves") or []))
        lines.extend(format_explorer_games(data.get("recentGames") or []))
    return "\n".join(lines) + "\n"


def cmd_cloud_eval(fen: str) -> str:
    enc = urllib.parse.quote(fen, safe="")
    code, body = http_get(f"https://lichess.org/api/cloud-eval?fen={enc}&multiPv=1", timeout=6.0)
    if code != 200:
        return ""
    data = json.loads(body)
    depth = int(data.get("depth", 30))
    pvs = data.get("pvs") or []
    if not pvs:
        return ""
    pv0 = pvs[0]
    if "cp" in pv0:
        cp = int(pv0["cp"])
    else:
        cp = 9999 if int(pv0.get("mate", 0)) > 0 else -9999
    moves = str(pv0.get("moves", "")).strip()
    return f"CLOUD_EVAL_OK|{depth}|{cp}|{moves}" if moves else ""


def cmd_tablebase(fen: str) -> str:
    enc = urllib.parse.quote(fen, safe="")
    code, body = http_get(f"https://tablebase.lichess.org/standard?fen={enc}&dtc=never")
    if code == -1:
        return "TB_ERR_OFFLINE"
    if code != 200:
        return "TB_ERR"
    data = json.loads(body)
    cat = str(data.get("category", "unknown"))
    dtz = int(data.get("dtz", 0) or 0)
    rows: list[str] = []
    for m in (data.get("moves") or [])[:8]:
        san = str(m.get("san", ""))
        uci = str(m.get("uci", ""))
        mc = str(m.get("category", ""))
        md = int(m.get("dtz", 0) or 0)
        if san and uci:
            rows.append(f"{san}:{uci}:{mc}:{md}")
    return f"TB_OK|{cat}|{dtz}|{','.join(rows)}"


_LICHESS_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_LICHESS_8_RE = re.compile(r"^[A-Za-z0-9]{8}$")
_LICHESS_8_OR_12_RE = re.compile(r"^[A-Za-z0-9]{8}(?:[A-Za-z0-9]{4})?$")
_URL_TOKEN_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_PGN_HEADER_RE = re.compile(r"^\s*\[[A-Za-z0-9_]+\s+\"", re.MULTILINE)
_PGN_MOVETEXT_RE = re.compile(r"(?:^|\s)1\.\s*(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8])")
_FEN_RE = re.compile(r"^(?:[rnbqkpRNBQKP1-8]+/){7}[rnbqkpRNBQKP1-8]+\s+[wb]\s+(?:-|[KQkqA-Ha-h]+)\s+(?:-|[a-h][36])(?:\s+\d+\s+\d+)?$")
_LICHESS_HOSTS = frozenset({"lichess.org", "www.lichess.org", "m.lichess.org"})
_CHESSCOM_HOSTS = frozenset({"chess.com", "www.chess.com", "m.chess.com"})
_LICHESS_RESERVED_ROOTS = frozenset({
    "analysis", "training", "practice", "features", "insights", "streamer",
    "timeline", "password", "bookmark", "markdown", "manifest", "settings",
    "sponsors", "security", "verified", "register", "callback", "download",
    "explorer", "standing", "broadcast", "tournaments", "puzzles", "coaches",
    "studies", "account", "inbox", "forum", "teams", "swiss", "learn",
    "video", "blog", "patron", "contact", "privacy", "terms", "source",
    "donate", "mobile", "about", "login", "signup", "logout", "tv",
    "games", "player", "players", "simul", "racer", "storm", "streak",
})
_MAX_IMPORT_PGN_BYTES = 2 * 1024 * 1024
_ALLOWED_SFX = frozenset({"move", "capture", "check", "castle", "low_time"})


def _valid_lichess_id(raw: str) -> bool:
    return bool(_LICHESS_ID_RE.match(raw))


def _lichess_cooldown_path() -> Path:
    return _data_dir() / "lichess_429_until.txt"


def _is_lichess_rate_limited(now: float | None = None) -> bool:
    cur = time.time() if now is None else now
    p = _lichess_cooldown_path()
    try:
        if p.is_file():
            return cur < float(p.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return False


def _record_lichess_429(retry_after: str | None = None, now: float | None = None) -> None:
    cur = time.time() if now is None else now
    wait_s = 60.0
    if retry_after and retry_after.strip().isdigit():
        wait_s = max(60.0, min(float(int(retry_after.strip())), 3600.0))
    try:
        _lichess_cooldown_path().write_text(f"{cur + wait_s:.3f}", encoding="utf-8")
    except OSError:
        pass


def classify_clipboard_text(text: str) -> tuple[str, str, str]:
    """Classifies clipboard text without performing any network I/O.

    Returns one of:
    - ("raw", trimmed_text, "")
    - ("lichess_game", id8, "")
    - ("lichess_study", study_id8, chapter_id8_or_empty)
    - ("chesscom_link", "", "")
    - ("invalid_link", "", "")
    """
    trimmed = text.strip()
    if not trimmed:
        return ("raw", "", "")
    # PGN/FEN-first guard: full PGNs (with [Site "https://lichess.org/game/..."] or [Link "..."])
    # and FENs ALWAYS import locally with 0 HTTP requests.
    if _PGN_HEADER_RE.search(trimmed) or _PGN_MOVETEXT_RE.search(trimmed) or _FEN_RE.match(trimmed):
        return ("raw", trimmed, "")
    urls = _URL_TOKEN_RE.findall(trimmed)
    if not urls:
        return ("raw", trimmed, "")
    if len(urls) > 1:
        return ("invalid_link", "", "")
    raw_url = urls[0].rstrip(".,;:!?)\"']>")
    parsed = urllib.parse.urlparse(raw_url)
    host = (parsed.hostname or "").lower()
    segs = [s for s in parsed.path.split("/") if s]
    if host in _CHESSCOM_HOSTS:
        # Strip optional trailing /review or /analysis
        norm = list(segs)
        if len(norm) >= 4 and norm[-1].lower() in {"review", "analysis"}:
            norm = norm[:-1]
        if (
            (len(norm) == 3 and norm[0].lower() == "game" and norm[1].lower() in {"live", "daily"} and norm[2].isdigit())
            or (len(norm) == 3 and norm[0].lower() in {"live", "daily"} and norm[1].lower() == "game" and norm[2].isdigit())
            or (len(norm) == 4 and norm[0].lower() == "analysis" and norm[1].lower() == "game" and norm[2].lower() in {"live", "daily"} and norm[3].isdigit())
        ):
            return ("chesscom_link", "", "")
        return ("invalid_link", "", "")
    if host in _LICHESS_HOSTS:
        if not segs:
            return ("invalid_link", "", "")
        first = segs[0].lower()
        # Lichess Study: /study/<id8>[/<id8>] or /study/embed/<id8>/<id8>
        if first == "study":
            if len(segs) == 2 and _LICHESS_8_RE.match(segs[1]):
                return ("lichess_study", segs[1], "")
            if len(segs) == 3 and _LICHESS_8_RE.match(segs[1]) and _LICHESS_8_RE.match(segs[2]):
                return ("lichess_study", segs[1], segs[2])
            if (
                len(segs) == 4
                and segs[1].lower() == "embed"
                and _LICHESS_8_RE.match(segs[2])
                and _LICHESS_8_RE.match(segs[3])
            ):
                return ("lichess_study", segs[2], segs[3])
            return ("invalid_link", "", "")
        # Lichess Game: /game/<id8|12>[/white|/black], /game/export/<id8|12>[.pgn], /embed[/game]/<id8|12>, /<id8|12>[/white|/black]
        cand_id = ""
        if first == "game":
            if len(segs) == 2:
                cand_id = segs[1]
            elif len(segs) == 3 and segs[2].lower() in {"white", "black"}:
                cand_id = segs[1]
            elif len(segs) == 3 and segs[1].lower() == "export":
                raw_exp = segs[2]
                cand_id = raw_exp[:-4] if raw_exp.lower().endswith(".pgn") else raw_exp
            else:
                return ("invalid_link", "", "")
        elif first == "embed":
            if len(segs) == 2:
                cand_id = segs[1]
            elif len(segs) == 3 and segs[1].lower() == "game":
                cand_id = segs[2]
            else:
                return ("invalid_link", "", "")
        else:
            if len(segs) in {1, 2}:
                if len(segs) == 2 and segs[1].lower() not in {"white", "black"}:
                    return ("invalid_link", "", "")
                if "." in segs[0] or first in _LICHESS_RESERVED_ROOTS:
                    return ("invalid_link", "", "")
                cand_id = segs[0]
            else:
                return ("invalid_link", "", "")
        if _LICHESS_8_OR_12_RE.match(cand_id):
            # Discard 4-char player secret before export; never forward/log secret
            return ("lichess_game", cand_id[:8], "")
        return ("invalid_link", "", "")
    return ("invalid_link", "", "")


def _is_valid_pgn_body(body: str) -> bool:
    t = body.strip()
    if not t:
        return False
    low = t[:64].lower()
    if low.startswith("<!doctype") or low.startswith("<html") or low.startswith("<?xml"):
        return False
    return True


def _fetch_lichess_pgn(url: str, *, token: str | None = None, timeout: float = 12.0) -> str:
    if _is_lichess_rate_limited():
        return "CLIP_ERR|RATE_LIMIT"
    headers = {
        "User-Agent": CHESSCOM_USER_AGENT,
        "Accept": "application/x-chess-pgn",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(_MAX_IMPORT_PGN_BYTES + 1)
            if len(raw) > _MAX_IMPORT_PGN_BYTES:
                return "CLIP_ERR|FETCH"
            text = raw.decode("utf-8", errors="replace").strip()
            if not _is_valid_pgn_body(text):
                return "CLIP_ERR|FETCH"
            return f"CLIP_IN|{text}"
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            ra = exc.headers.get("Retry-After") if exc.headers else None
            _record_lichess_429(ra)
            return "CLIP_ERR|RATE_LIMIT"
        return "CLIP_ERR|FETCH"
    except (urllib.error.URLError, TimeoutError, OSError):
        return "CLIP_ERR|FETCH"


def _open_https_url(url: str) -> None:
    if not url.startswith("https://") or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return
    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if callable(startfile):
            try:
                startfile(url)
            except OSError:
                pass
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    exe = shutil.which(opener)
    if not exe:
        return
    try:
        subprocess.Popen(
            [exe, url],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def cmd_load_game(game_id: str) -> str:
    if not _LICHESS_8_RE.match(game_id):
        return ""
    res = _fetch_lichess_pgn(
        f"https://lichess.org/game/export/{game_id}?clocks=true&evals=false&opening=true",
    )
    return res[len("CLIP_IN|"):] if res.startswith("CLIP_IN|") else ""


def cmd_load_study(study_id: str, chapter_id: str = "") -> str:
    if not _LICHESS_8_RE.match(study_id) or (chapter_id and not _LICHESS_8_RE.match(chapter_id)):
        return "CLIP_ERR|INVALID"
    auth = load_auth()
    path = f"{study_id}/{chapter_id}.pgn" if chapter_id else f"{study_id}.pgn"
    return _fetch_lichess_pgn(
        f"https://lichess.org/api/study/{path}?clocks=true&comments=true",
        token=auth.get("access_token") or None,
    )


def _clean_bc_field(text: str) -> str:
    return text.replace("|", " ").replace("~", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ").strip()


def _safe_slug(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isalnum() or ch in "-_")


def _lichess_base_url() -> str:
    return os.environ.get("JCHESS_LICHESS_BASE_URL", "https://lichess.org").rstrip("/")


def _parse_retry_after(raw: str | None, floor_s: int = 60) -> int:
    if not raw:
        return floor_s
    try:
        v = int(float(raw.strip()))
        return max(floor_s, v)
    except Exception:
        return floor_s


MAX_BC_HTTP_BYTES = 4 * 1024 * 1024


def _bc_http_get_with_retry(url: str, accept: str, timeout: float = 12.0) -> tuple[int, str, int]:
    tok = load_auth().get("access_token", "").strip()
    tokens: list[str | None] = [tok, None] if tok else [None]
    last_code = 0
    last_body = ""
    last_retry = 0
    for use_tok in tokens:
        headers = {"Accept": accept, "User-Agent": USER_AGENT}
        if use_tok:
            headers["Authorization"] = f"Bearer {use_tok}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(MAX_BC_HTTP_BYTES + 1)
                if len(raw) > MAX_BC_HTTP_BYTES:
                    raw = raw[:MAX_BC_HTTP_BYTES]
                return int(resp.status), raw.decode("utf-8", errors="replace"), 0
        except urllib.error.HTTPError as e:
            code = int(e.code)
            body = e.read(65536).decode("utf-8", errors="replace")
            retry_s = _parse_retry_after(e.headers.get("Retry-After") if e.headers else None, 60) if code == 429 else 0
            last_code, last_body, last_retry = code, body, retry_s
            if use_tok and code in (401, 403):
                continue
            return code, body, retry_s
        except TimeoutError:
            return -2, "", 0
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                return -2, "", 0
            return -1, "", 0
        except Exception:
            return 0, "", 0
    return last_code, last_body, last_retry


def _bc_http_get(url: str, accept: str) -> tuple[int, str]:
    code, body, _ = _bc_http_get_with_retry(url, accept)
    return code, body


def _b64_utf8(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _is_complete_pgn_game(block: str) -> bool:
    """Returns True only if `block` has PGN headers, a blank-line separator, and a terminated movetext/result."""
    norm = block.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not norm or not norm.startswith("["):
        return False
    if "\n\n" not in norm:
        return False
    hdr_part, move_part = norm.split("\n\n", 1)
    if "[" not in hdr_part or "]" not in hdr_part:
        return False
    mt = move_part.strip()
    if not mt:
        return False
    return mt.endswith("*") or mt.endswith("1-0") or mt.endswith("0-1") or mt.endswith("1/2-1/2") or mt.endswith("½-½")


class BroadcastPgnStreamFramer:
    """Incremental chunk-boundary-independent PGN framer for Lichess broadcast streams.

    Handles `\n\n\n` game separators, `\n\n` header/movetext boundaries, CRLF normalization,
    whitespace keepalives (every 60s on Lichess), fragmented UTF-8 sequences, multiple games
    per read, and rejects truncated EOF fragments.
    """

    MAX_PGN_BYTES = 1_048_576

    def __init__(self) -> None:
        self._dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._buf = ""
        self._pending_cr = False

    def _append_normalized(self, text: str) -> None:
        if not text:
            return
        if self._pending_cr:
            self._pending_cr = False
            if text.startswith("\n"):
                # Previous chunk ended in \r and this starts with \n -> single \n already emitted
                text = text[1:]
        if not text:
            return
        if text.endswith("\r"):
            self._pending_cr = True
            text = text[:-1]
            norm = text.replace("\r\n", "\n").replace("\r", "\n") + "\n"
        else:
            norm = text.replace("\r\n", "\n").replace("\r", "\n")
        self._buf += norm
        while len(self._buf) > self.MAX_PGN_BYTES:
            # Drop oversized corrupt prefix cleanly to next double newline
            cut = self._buf.find("\n\n")
            if cut == -1:
                self._buf = ""
                break
            self._buf = self._buf[cut + 2 :]

    def feed_bytes(self, chunk: bytes) -> list[str]:
        if not chunk:
            return []
        text = self._dec.decode(chunk, final=False)
        if not text:
            return []
        self._append_normalized(text)
        return self._drain_complete()

    def finish(self) -> list[str]:
        tail = self._dec.decode(b"", final=True)
        if tail:
            self._append_normalized(tail)
        self._pending_cr = False
        out = self._drain_complete()
        rem = self._buf.strip()
        self._buf = ""
        if rem and _is_complete_pgn_game(rem):
            out.append(rem)
        return out

    def _drain_complete(self) -> list[str]:
        out: list[str] = []
        while True:
            # Strip leading whitespace keepalives when not mid-game
            stripped = self._buf.lstrip(" \t\n")
            if len(stripped) != len(self._buf) and not self._buf.startswith("["):
                self._buf = stripped
            if not self._buf:
                break
            sep_idx = self._buf.find("\n\n\n")
            # Also detect a new game starting after `\n\n[` (when preceding text already has `\n\n`)
            hdr_idx = -1
            search_from = 0
            while True:
                cand_hdr = self._buf.find("\n\n[", search_from)
                if cand_hdr == -1:
                    break
                if "\n\n" in self._buf[:cand_hdr]:
                    hdr_idx = cand_hdr
                    break
                search_from = cand_hdr + 2
            # Always consume the EARLIEST valid boundary so `\n\n`-separated games never merge!
            if sep_idx != -1 and (hdr_idx == -1 or sep_idx <= hdr_idx):
                cand = self._buf[:sep_idx].strip()
                self._buf = self._buf[sep_idx + 3 :]
                if cand and _is_complete_pgn_game(cand):
                    out.append(cand)
                continue
            if hdr_idx != -1:
                cand = self._buf[:hdr_idx].strip()
                self._buf = self._buf[hdr_idx + 2 :]
                if cand and _is_complete_pgn_game(cand):
                    out.append(cand)
                continue
            # Emit immediately if the current single game already ends with a result + double newline
            if self._buf.endswith("\n\n") and _is_complete_pgn_game(self._buf):
                cand = self._buf.strip()
                self._buf = ""
                out.append(cand)
                continue
            break
        return out


def cmd_broadcast_round_stream(round_id: str) -> int:
    """Long-lived streaming worker for `GET /api/stream/broadcast/round/{round_id}.pgn`.

    Uses a >60s read timeout (75s default) because Lichess sends whitespace keepalives every 60s.
    Emits ASCII line-delimited frames immediately:
      - `BC_STREAM_GAME|<board_id>|<b64_pgn>`
      - `BC_STREAM_ERR|<code>|<retry_after>`
      - `BC_STREAM_EOF`
    """
    safe_id = _safe_slug(round_id)
    if not safe_id:
        sys.stdout.write("BC_STREAM_ERR|400|0\n")
        sys.stdout.flush()
        return 0
    try:
        timeout_s = float(os.environ.get("JCHESS_BC_STREAM_TIMEOUT_S", "75.0"))
    except Exception:
        timeout_s = 75.0
    if timeout_s <= 0.0:
        timeout_s = 75.0
    url = f"{_lichess_base_url()}/api/stream/broadcast/round/{safe_id}.pgn"
    tok = load_auth().get("access_token", "").strip()
    headers = {"Accept": "application/x-chess-pgn", "User-Agent": USER_AGENT}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout_s)
    except urllib.error.HTTPError as e:
        code = int(e.code)
        retry_s = _parse_retry_after(e.headers.get("Retry-After") if e.headers else None, 60) if code == 429 else 0
        sys.stdout.write(f"BC_STREAM_ERR|{code}|{retry_s}\n")
        sys.stdout.flush()
        return 0
    except TimeoutError:
        sys.stdout.write("BC_STREAM_ERR|TIMEOUT|0\n")
        sys.stdout.flush()
        return 0
    except urllib.error.URLError as e:
        code_s = "TIMEOUT" if isinstance(e.reason, TimeoutError) else "OFFLINE"
        sys.stdout.write(f"BC_STREAM_ERR|{code_s}|0\n")
        sys.stdout.flush()
        return 0
    except Exception:
        sys.stdout.write("BC_STREAM_ERR|NET|0\n")
        sys.stdout.flush()
        return 0

    framer = BroadcastPgnStreamFramer()
    try:
        with resp:
            while True:
                read_fn = getattr(resp, "read1", None)
                chunk = read_fn(4096) if callable(read_fn) else resp.read(4096)
                if not chunk:
                    break
                for game_pgn in framer.feed_bytes(chunk):
                    bid = _extract_board_id_from_pgn(game_pgn)
                    sys.stdout.write(f"BC_STREAM_GAME|{bid}|{_b64_utf8(game_pgn)}\n")
                    sys.stdout.flush()
            for game_pgn in framer.finish():
                bid = _extract_board_id_from_pgn(game_pgn)
                sys.stdout.write(f"BC_STREAM_GAME|{bid}|{_b64_utf8(game_pgn)}\n")
                sys.stdout.flush()
        sys.stdout.write("BC_STREAM_EOF\n")
        sys.stdout.flush()
    except TimeoutError:
        sys.stdout.write("BC_STREAM_ERR|TIMEOUT|0\n")
        sys.stdout.flush()
    except Exception:
        sys.stdout.write("BC_STREAM_ERR|NET|0\n")
        sys.stdout.flush()
    return 0


def _split_pgn_games(raw_pgn: str) -> list[str]:
    """Header-aware multi-game PGN splitter (never relies on naive triple-newline assumptions)."""
    games: list[str] = []
    cur: list[str] = []
    saw_moves = False
    for line in raw_pgn.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]") and saw_moves and cur:
            block = "\n".join(cur).strip()
            if block:
                games.append(block)
            cur = [line]
            saw_moves = False
        else:
            if stripped and not stripped.startswith("["):
                saw_moves = True
            cur.append(line)
    if cur:
        block = "\n".join(cur).strip()
        if block:
            games.append(block)
    return games


def _extract_board_id_from_pgn(game_pgn: str) -> str:
    """Extracts the 8-char Lichess broadcast study/game ID from [GameURL "..."] or [Site "..."]."""
    for header in ('[GameURL "', '[Site "'):
        for line in game_pgn.splitlines():
            s = line.strip()
            if s.startswith(header) and s.endswith('"]'):
                url = s[len(header) : -2].strip().rstrip("/")
                parts = [p for p in url.split("/") if p]
                if parts:
                    tail = parts[-1]
                    if tail.isalnum() and 4 <= len(tail) <= 16:
                        return tail
    return ""


def cmd_broadcast_list() -> str:
    code, body, retry_s = _bc_http_get_with_retry(
        f"{_lichess_base_url()}/api/broadcast?nb=24",
        accept="application/x-ndjson",
    )
    if code == 429:
        return f"BC_ERR|429|{retry_s}"
    if code == -1:
        return "BC_ERR|OFFLINE"
    if code != 200 or not body.strip():
        return "BC_ERR|NET"
    rows: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        tour = obj.get("tour")
        rounds = obj.get("rounds")
        if not isinstance(tour, dict) or not isinstance(rounds, list) or not rounds:
            continue
        tour_id = _safe_slug(str(tour.get("id", "")))
        tour_slug = _safe_slug(str(tour.get("slug", ""))) or tour_id
        tour_name = str(tour.get("name", "")).strip()
        tier = int(tour.get("tier", 0) or 0)
        default_round_id = _safe_slug(str(obj.get("defaultRoundId", "")))
        picked = rounds[0]
        for r in rounds:
            if isinstance(r, dict) and default_round_id and _safe_slug(str(r.get("id", ""))) == default_round_id:
                picked = r
                break
        if not (isinstance(picked, dict) and picked.get("ongoing")):
            for r in rounds:
                if isinstance(r, dict) and r.get("ongoing"):
                    picked = r
                    break
        if not isinstance(picked, dict):
            continue
        rid = _safe_slug(str(picked.get("id", "")))
        rslug = _safe_slug(str(picked.get("slug", ""))) or rid
        rname = str(picked.get("name", "")).strip()
        starts_at = int(picked.get("startsAt", 0) or 0)
        finished_at = int(picked.get("finishedAt", 0) or 0)
        if picked.get("ongoing"):
            status = "live"
        elif picked.get("finished") or finished_at > 0:
            status = "finished"
        else:
            status = "upcoming"
        if not default_round_id:
            default_round_id = rid
        round_entries: list[str] = []
        for r in rounds:
            if not isinstance(r, dict):
                continue
            r_id = _safe_slug(str(r.get("id", "")))
            if not r_id:
                continue
            r_slug = _safe_slug(str(r.get("slug", ""))) or r_id
            r_name_b64 = _b64_utf8(str(r.get("name", "")).strip())
            r_on = "1" if r.get("ongoing") else "0"
            r_fin = "1" if (r.get("finished") or int(r.get("finishedAt", 0) or 0) > 0) else "0"
            r_st = int(r.get("startsAt", 0) or 0)
            round_entries.append(f"{r_id},{r_slug},{r_name_b64},{r_on},{r_fin},{r_st}")
        if rid and tour_name:
            rows.append(
                f"{tour_id}~{tour_slug}~{_b64_utf8(tour_name)}~{rid}~{rslug}~{_b64_utf8(rname)}~{status}~{starts_at}~{finished_at}~{tier}~{default_round_id}~{';'.join(round_entries)}"
            )
        if len(rows) >= 24:
            break
    return f"BC_LIST_V3|{'|'.join(rows)}" if rows else ""


def cmd_broadcast_round_meta(tour_slug: str, round_slug: str, round_id: str) -> str:
    safe_tour = _safe_slug(tour_slug) or "broadcast"
    safe_round = _safe_slug(round_slug) or "round"
    safe_id = _safe_slug(round_id)
    if not safe_id:
        return ""
    code, body, retry_s = _bc_http_get_with_retry(
        f"{_lichess_base_url()}/api/broadcast/{safe_tour}/{safe_round}/{safe_id}",
        accept="application/json",
    )
    if code == 429:
        return f"BC_ERR|429|{retry_s}"
    if code == -1:
        return "BC_ERR|OFFLINE"
    if code != 200 or not body.strip():
        return "BC_ERR|NET"
    try:
        obj = json.loads(body)
    except Exception:
        return "BC_ERR|NET"
    if not isinstance(obj, dict):
        return "BC_ERR|NET"

    round_rows: list[str] = []
    seen_round_ids: set[str] = set()
    raw_rounds = obj.get("rounds")
    if isinstance(raw_rounds, list):
        for r in raw_rounds:
            if not isinstance(r, dict):
                continue
            rid = _safe_slug(str(r.get("id", "")))
            if not rid or rid in seen_round_ids:
                continue
            seen_round_ids.add(rid)
            rslug = _safe_slug(str(r.get("slug", ""))) or rid
            rname = _clean_bc_field(str(r.get("name", "")))
            ongoing = "1" if r.get("ongoing") else "0"
            finished = "1" if (r.get("finished") or int(r.get("finishedAt", 0) or 0) > 0) else "0"
            starts_at = int(r.get("startsAt", 0) or 0)
            round_rows.append(f"R~{rid}~{rslug}~{rname}~{ongoing}~{finished}~{starts_at}")
    # Lichess `/api/broadcast/{tour}/{round}/{id}` returns singular `obj["round"]` (not `rounds`)
    single_round = obj.get("round")
    if isinstance(single_round, dict):
        rid = _safe_slug(str(single_round.get("id", "")))
        if rid and rid not in seen_round_ids:
            seen_round_ids.add(rid)
            rslug = _safe_slug(str(single_round.get("slug", ""))) or rid
            rname = _clean_bc_field(str(single_round.get("name", "")))
            ongoing = "1" if single_round.get("ongoing") else "0"
            finished = "1" if (single_round.get("finished") or int(single_round.get("finishedAt", 0) or 0) > 0) else "0"
            starts_at = int(single_round.get("startsAt", 0) or 0)
            round_rows.append(f"R~{rid}~{rslug}~{rname}~{ongoing}~{finished}~{starts_at}")

    board_rows: list[str] = []
    raw_games = obj.get("games")
    if isinstance(raw_games, list):
        for idx, g in enumerate(raw_games, start=1):
            if not isinstance(g, dict):
                continue
            bid = _safe_slug(str(g.get("id", ""))) or str(idx)
            players = g.get("players")
            wp = players[0] if isinstance(players, list) and len(players) >= 1 and isinstance(players[0], dict) else {}
            bp = players[1] if isinstance(players, list) and len(players) >= 2 and isinstance(players[1], dict) else {}
            w_name = _clean_bc_field(str(wp.get("name", "White"))) or "White"
            w_title = _clean_bc_field(str(wp.get("title", "")))
            w_elo = int(wp.get("rating", 0) or 0)
            w_clk = int(wp.get("clock", -1)) if wp.get("clock") is not None else -1
            b_name = _clean_bc_field(str(bp.get("name", "Black"))) or "Black"
            b_title = _clean_bc_field(str(bp.get("title", "")))
            b_elo = int(bp.get("rating", 0) or 0)
            b_clk = int(bp.get("clock", -1)) if bp.get("clock") is not None else -1
            status = _clean_bc_field(str(g.get("status", "*"))) or "*"
            fen = str(g.get("fen", ""))
            fen_parts = fen.split()
            w_to_move = "0" if (len(fen_parts) >= 2 and fen_parts[1] == "b") else "1"
            think_s = int(g.get("thinkTime", 0) or 0)
            board_rows.append(
                f"B~{idx}~{bid}~{w_name}~{w_title}~{w_elo}~{w_clk}~{b_name}~{b_title}~{b_elo}~{b_clk}~{status}~{w_to_move}~{think_s}"
            )
    return f"BC_ROUND_OK|{'|'.join(round_rows)}\n{'|'.join(board_rows)}"


def cmd_broadcast_round_pgn(round_id: str, board_id: str = "") -> str:
    safe_id = _safe_slug(round_id)
    safe_board = _safe_slug(board_id)
    if not safe_id:
        return ""
    # Slice A: prefer bounded single-board study/chapter PGN read over downloading the entire round PGN
    if safe_board:
        s_code, s_body, s_retry = _bc_http_get_with_retry(
            f"{_lichess_base_url()}/api/study/{safe_id}/{safe_board}.pgn?clocks=true&comments=true",
            accept="application/x-chess-pgn",
        )
        if s_code == 429:
            return f"BC_ERR|429|{s_retry}"
        if s_code == -1:
            return "BC_ERR|OFFLINE"
        if s_code == 200 and s_body.strip():
            s_trimmed = s_body.strip()
            s_games = _split_pgn_games(s_trimmed)
            if s_games and s_games[0].lstrip().startswith("["):
                return s_games[0]
            if s_trimmed.startswith("[") and "\n\n" in s_trimmed.replace("\r\n", "\n"):
                return s_trimmed
    code, body, retry_s = _bc_http_get_with_retry(
        f"{_lichess_base_url()}/api/broadcast/round/{safe_id}.pgn",
        accept="application/x-chess-pgn",
    )
    if code == 429:
        return f"BC_ERR|429|{retry_s}"
    if code == -1:
        return "BC_ERR|OFFLINE"
    if code != 200 or not body.strip():
        return "BC_ERR|NET"
    games = _split_pgn_games(body)
    if not games:
        return body.strip()
    if safe_board:
        for g in games:
            if _extract_board_id_from_pgn(g) == safe_board:
                return g
        return "BC_ERR|BOARD_NOT_FOUND"
    return games[0]


def cmd_oauth() -> str:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode("ascii")
        .rstrip("=")
    )
    state = base64.urlsafe_b64encode(secrets.token_bytes(16)).decode("ascii").rstrip("=")
    params = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "scope": "study:read",
            "state": state,
        }
    )
    auth_url = f"https://lichess.org/oauth?{params}"
    result: dict[str, str] = {}

    class ReusableHTTPServer(http.server.HTTPServer):
        allow_reuse_address = sys.platform != "win32"

        def server_bind(self) -> None:
            if sys.platform == "win32":
                excl = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
                if excl is not None:
                    self.socket.setsockopt(socket.SOL_SOCKET, excl, 1)
            super().server_bind()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/oauth/lichess":
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("state", [""])[0] == state and "code" in qs:
                result["code"] = qs["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    b"<html><body><h3>jchess connected to Lichess. You may close this tab.</h3></body></html>"
                )
            else:
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"Invalid OAuth callback state.")

        def log_message(self, format: str, *args: Any) -> None:
            return

    # Bind loopback listener BEFORE launching the browser so the callback can never race.
    try:
        server = ReusableHTTPServer(("127.0.0.1", OAUTH_PORT), Handler)
    except OSError:
        return "LICHESS_ERR|PORT_BUSY"
    try:
        _open_https_url(auth_url)
        deadline = time.monotonic() + 90.0
        while "code" not in result:
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                break
            server.timeout = min(remaining, 2.0)
            server.handle_request()
    finally:
        server.server_close()
    code = result.get("code", "")
    if not code:
        return "LICHESS_SIGNED_OUT"
    form = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://lichess.org/api/token",
        data=form,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            tok = str(json.loads(resp.read().decode("utf-8")).get("access_token", ""))
    except Exception:
        return "LICHESS_SIGNED_OUT"
    if not tok:
        return "LICHESS_SIGNED_OUT"
    user = fetch_username(tok)
    save_auth(tok, user)
    return f"LICHESS_AUTH|{user}"


def resolve_clipboard_text(text: str) -> str:
    kind, a, b = classify_clipboard_text(text)
    if kind == "raw":
        return f"CLIP_IN|{a}" if a else ""
    if kind == "chesscom_link":
        return "CLIP_ERR|CHESSCOM_LINK"
    if kind == "invalid_link":
        return "CLIP_ERR|INVALID"
    if kind == "lichess_study":
        return cmd_load_study(a, b)
    if kind == "lichess_game":
        return _fetch_lichess_pgn(
            f"https://lichess.org/game/export/{a}?clocks=true&evals=false&opening=true",
        )
    return "CLIP_ERR|INVALID"


def cmd_clip_paste() -> str:
    text = ""
    for cmd in (
        ["wl-paste", "--no-newline"],
        ["xclip", "-o", "-selection", "clipboard"],
        ["xsel", "-o", "-b"],
        ["pbpaste"],
    ):
        if shutil.which(cmd[0]):
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode == 0 and res.stdout.strip():
                text = res.stdout.strip()
                break
    if not text:
        return "CLIP_ERR|EMPTY"
    return resolve_clipboard_text(text)


def cmd_clip_copy(text: str) -> bool:
    candidates: tuple[list[str], ...] = (
        (["clip"],)
        if os.name == "nt"
        else (
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "-i", "-b"],
            ["pbcopy"],
        )
    )
    for cmd in candidates:
        if shutil.which(cmd[0]):
            res = subprocess.run(cmd, input=text, text=True, check=False, creationflags=_win_no_window_flags())
            if res.returncode == 0:
                return True
    return False


def ensure_sfx_wav(name: str) -> Path:
    sfx_dir = cache_dir() / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    path = sfx_dir / f"{name}.wav"
    if path.exists() and path.stat().st_size > 100:
        return path
    sr = 48000
    freq = {"move": 320.0, "capture": 240.0, "check": 660.0, "castle": 410.0, "low_time": 880.0}.get(name, 340.0)
    dur = 0.055 if name != "check" else 0.09
    n_samples = int(sr * dur)
    frames = bytearray()
    for i in range(n_samples):
        t = i / sr
        env = math.exp(-t * 48.0)
        val = int(max(-1.0, min(1.0, math.sin(2.0 * math.pi * freq * t) * env * 0.65)) * 32767)
        frames.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


WEIGHT_SPECS: dict[str, tuple[str, str, int, str]] = {
    "maia2": (
        "maia2_rapid.onnx",
        "https://huggingface.co/renatospc/maia2-rapid/resolve/main/maia2-rapid.onnx",
        93_353_873,
        "0586eb4c157f10087789d0d94c595e07bbb4063646ea70aa5bfaf48f29f94326",
    ),
    "lc0": (
        "t1-256x10-distilled-swa-2432500.pb.gz",
        "https://storage.lczero.org/files/networks-contrib/t1-256x10-distilled-swa-2432500.pb.gz",
        36_700_160,
        "bc27a6cae8ad36f2b9a80a6ad9dabb0d6fda25b1e7f481a79bc359e14f563406",
    ),
}

# Pinned CPython 3.12 win_amd64 Maia-2 wheels — kept in sync with native/windows_python.json
WINDOWS_MAIA2_WHEELS: tuple[tuple[str, str, int, str], ...] = (
    (
        "numpy-2.6.0-cp312-cp312-win_amd64.whl",
        "https://files.pythonhosted.org/packages/ae/11/23aa5d640f133b5927b5a013c2b1f05952e12b9ecd35ddc10026864119c9/numpy-2.6.0-cp312-cp312-win_amd64.whl",
        14_049_458,
        "ab5d5c7f89194f1d0dc7c3595ec2394e47e3ff2633d954393bf2a2de84e209e4",
    ),
    (
        "onnxruntime-1.32.0-cp312-cp312-win_amd64.whl",
        "https://files.pythonhosted.org/packages/a9/3e/27039badc39a1b01628b6b40b1ff1bf4a886e6dfb2f311c483606b7c86f7/onnxruntime-1.32.0-cp312-cp312-win_amd64.whl",
        16_698_767,
        "efe7456952c243a05a53d5b8732953625144642c2f3989094277f6217f0c0c40",
    ),
)


def _maia2_site_packages_dir() -> Path:
    return _data_dir() / "python" / "site-packages"


def _attach_local_site_packages() -> None:
    """Prepends JChess-provisioned Windows site-packages to sys.path when present."""
    sp = _maia2_site_packages_dir()
    if not sp.is_dir():
        return
    sp_str = str(sp)
    if sp_str not in sys.path:
        sys.path.insert(0, sp_str)
    if sys.platform == "win32":
        add_dll_dir = getattr(os, "add_dll_directory", None)
        if callable(add_dll_dir):
            for extra in (sp / "numpy.libs", sp / "onnxruntime" / "capi"):
                if extra.is_dir():
                    try:
                        add_dll_dir(str(extra))
                    except OSError:
                        pass


def _safe_extract_wheel(wheel_path: Path, dest_dir: Path, *, max_total_bytes: int = 256 * 1024 * 1024) -> None:
    """Safely extracts a wheel ZIP using per-member validation (no extractall, no traversal/symlinks)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    total_written = 0
    with zipfile.ZipFile(wheel_path, "r") as zf:
        for info in zf.infolist():
            raw_name = info.filename
            if not raw_name or raw_name.startswith(("/", "\\")):
                raise RuntimeError(f"Unsafe absolute wheel entry: {raw_name!r}")
            norm_name = raw_name.replace("\\", "/")
            parts = [p for p in norm_name.split("/") if p]
            if not parts:
                continue
            if ":" in parts[0] or any(p in (".", "..") for p in parts):
                raise RuntimeError(f"Unsafe traversal wheel entry: {raw_name!r}")
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise RuntimeError(f"Refusing symlink wheel entry: {raw_name!r}")
            target = (dest_resolved.joinpath(*parts)).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError as exc:
                raise RuntimeError(f"Wheel entry escapes destination: {raw_name!r}") from exc
            if info.is_dir() or raw_name.endswith(("/", "\\")):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_out = target.parent / f".{target.name}.{os.getpid()}.tmp"
            try:
                with zf.open(info, "r") as src, open(tmp_out, "wb") as dst:
                    while chunk := src.read(65536):
                        total_written += len(chunk)
                        if total_written > max_total_bytes:
                            raise RuntimeError("Wheel extraction exceeds maximum allowed size")
                        dst.write(chunk)
                _replace_with_retry(tmp_out, target)
            except Exception:
                if tmp_out.exists():
                    try:
                        tmp_out.unlink()
                    except OSError:
                        pass
                raise


def _has_maia2_python_deps() -> bool:
    _attach_local_site_packages()
    return importlib.util.find_spec("numpy") is not None and importlib.util.find_spec("onnxruntime") is not None


def provision_windows_maia2_deps(
    *,
    wheels: tuple[tuple[str, str, int, str], ...] = WINDOWS_MAIA2_WHEELS,
    dest_dir: Path | None = None,
    allow_loopback_http: bool = False,
    cancel_flag: Path | None = None,
    progress_cb: Any = None,
) -> Path:
    """Downloads, SHA-256-verifies, and safely extracts pinned Windows Maia-2 wheels."""
    sp = dest_dir if dest_dir is not None else _maia2_site_packages_dir()
    sp.mkdir(parents=True, exist_ok=True)
    wheel_cache = _downloads_dir() / "wheels"
    wheel_cache.mkdir(parents=True, exist_ok=True)
    total_all = sum(w[2] for w in wheels)
    done_before = 0
    for filename, url, est_size, expected_sha in wheels:
        parsed = urllib.parse.urlparse(url)
        is_loopback = allow_loopback_http and parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
        if parsed.scheme != "https" and not is_loopback:
            raise RuntimeError(f"Refusing non-HTTPS wheel URL: {url}")
        tmp_whl = wheel_cache / f"{filename}.{os.getpid()}.tmp"
        max_bytes = max(est_size * 2, 64 * 1024 * 1024)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:
                downloaded = 0
                hasher = hashlib.sha256()
                t_start = time.monotonic()
                t_last = t_start
                with open(tmp_whl, "wb") as out:
                    while True:
                        if cancel_flag is not None and cancel_flag.exists():
                            raise RuntimeError("CANCELLED")
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        downloaded += len(chunk)
                        if downloaded > max_bytes:
                            raise RuntimeError(f"Wheel {filename} exceeds maximum allowed size")
                        out.write(chunk)
                        hasher.update(chunk)
                        now = time.monotonic()
                        if progress_cb is not None and now - t_last >= 0.12:
                            dt = max(0.001, now - t_start)
                            progress_cb(done_before + downloaded, max(total_all, done_before + downloaded), int(downloaded / dt))
                            t_last = now
                actual_sha = hasher.hexdigest()
                if actual_sha.lower() != expected_sha.lower():
                    raise RuntimeError(f"Wheel {filename} SHA-256 mismatch ({actual_sha[:12]} != {expected_sha[:12]})")
            _safe_extract_wheel(tmp_whl, sp)
            done_before += max(est_size, downloaded)
        finally:
            if tmp_whl.exists():
                try:
                    tmp_whl.unlink()
                except OSError:
                    pass
    marker = sp / ".maia2_deps_ready"
    marker.write_text("numpy-2.6.0\nonnxruntime-1.32.0\n", encoding="utf-8")
    _attach_local_site_packages()
    return sp


def cmd_provision_maia2_deps() -> str:
    if _has_maia2_python_deps():
        return "MAIA2_DEPS_READY"
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
        return "MAIA2_DEPS_UNSUPPORTED|On-demand wheel provisioning targets bundled Windows Python 3.12"
    try:
        provision_windows_maia2_deps()
        return "MAIA2_DEPS_READY"
    except Exception as exc:
        reason = str(exc).replace("|", " ").replace("\n", " ").strip()[:100]
        return f"MAIA2_DEPS_ERR|{reason or 'Failed to provision Maia-2 runtime wheels'}"


def _data_dir() -> Path:
    if sys.platform == "win32":
        base_raw = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        base = Path(base_raw) if base_raw else (Path.home() / "AppData" / "Local")
        d = base / "jchess"
        d.mkdir(parents=True, exist_ok=True)
        return d
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / "jchess"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _weights_dir() -> Path:
    d = _data_dir() / "weights"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _downloads_dir() -> Path:
    d = _data_dir() / "downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_dl_status(dl_id: str, line: str) -> None:
    st_path = _downloads_dir() / f"{dl_id}.status"
    tmp_path = _downloads_dir() / f"{dl_id}.status.tmp"
    tmp_path.write_text(line, encoding="utf-8")
    _replace_with_retry(tmp_path, st_path)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def cmd_download_status(dl_id: str) -> str:
    spec = WEIGHT_SPECS.get(dl_id)
    if spec is None:
        return "NONE"
    filename, _url, _est, expected_sha = spec
    target = _weights_dir() / filename
    st_path = _downloads_dir() / f"{dl_id}.status"
    if st_path.exists():
        text = st_path.read_text(encoding="utf-8").strip()
        if text:
            if text.startswith("READY|"):
                if not target.is_file() or _sha256_file(target).lower() != expected_sha.lower():
                    try:
                        if target.is_file():
                            target.unlink()
                    except OSError:
                        pass
                    _write_dl_status(dl_id, "FAILED|0|0|0|Cached weight SHA-256 mismatch")
                    return "FAILED|0|0|0|Cached weight SHA-256 mismatch"
            return text
    if target.exists() and target.stat().st_size > 0:
        if _sha256_file(target).lower() == expected_sha.lower():
            return f"READY|{target}|{target.stat().st_size}|0|"
        try:
            target.unlink()
        except OSError:
            pass
    return "NONE"


def cmd_download_cancel(dl_id: str) -> str:
    if dl_id not in WEIGHT_SPECS:
        return "NONE"
    cancel_flag = _downloads_dir() / f"{dl_id}.cancel"
    cancel_flag.write_text("1", encoding="utf-8")
    _write_dl_status(dl_id, "CANCELLED|0|0|0|")
    return "CANCELLED|0|0|0|"


def cmd_download_start(dl_id: str) -> str:
    if dl_id not in WEIGHT_SPECS:
        return "FAILED|0|0|0|Unknown weight id"
    cancel_flag = _downloads_dir() / f"{dl_id}.cancel"
    if cancel_flag.exists():
        cancel_flag.unlink()
    _write_dl_status(dl_id, "CONNECTING|0|0|0|")
    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = _win_no_window_flags()
    else:
        popen_kwargs["start_new_session"] = True
    subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "download_worker", dl_id],
        **popen_kwargs,
    )
    return "CONNECTING|0|0|0|"


def cmd_download_worker(dl_id: str) -> None:
    spec = WEIGHT_SPECS.get(dl_id)
    if spec is None:
        return
    filename, url, est_size, expected_sha = spec
    target = _weights_dir() / filename
    tmp = _weights_dir() / f"{filename}.{os.getpid()}.tmp"
    cancel_flag = _downloads_dir() / f"{dl_id}.cancel"
    try:
        if not url.startswith("https://"):
            raise RuntimeError("Refusing non-HTTPS weight URL")
        max_bytes = max(est_size * 2, 128 * 1024 * 1024)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=25) as resp:
            cl = resp.headers.get("Content-Length")
            total = int(cl) if cl and cl.isdigit() and int(cl) > 0 else est_size
            if total > max_bytes:
                raise RuntimeError("Download exceeds maximum allowed weight size")
            downloaded = 0
            hasher = hashlib.sha256()
            t_start = time.monotonic()
            t_last = t_start
            ema_bps = 0.0
            with open(tmp, "wb") as out:
                while True:
                    if cancel_flag.exists():
                        out.close()
                        if tmp.exists():
                            tmp.unlink()
                        _write_dl_status(dl_id, "CANCELLED|0|0|0|")
                        return
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise RuntimeError("Download exceeded maximum allowed weight size")
                    out.write(chunk)
                    hasher.update(chunk)
                    now = time.monotonic()
                    if now - t_last >= 0.12:
                        dt = max(0.001, now - t_start)
                        inst_bps = downloaded / dt
                        ema_bps = inst_bps if ema_bps <= 0.0 else (0.3 * inst_bps + 0.7 * ema_bps)
                        _write_dl_status(
                            dl_id,
                            f"DOWNLOADING|{downloaded}|{total}|{int(ema_bps)}|",
                        )
                        t_last = now
            _write_dl_status(dl_id, f"VERIFYING|{downloaded}|{total}|0|")
            if downloaded <= 0:
                raise RuntimeError("Empty download response")
            actual_sha = hasher.hexdigest()
            if actual_sha.lower() != expected_sha.lower():
                raise RuntimeError(f"SHA-256 mismatch ({actual_sha[:12]} != {expected_sha[:12]})")
            _replace_with_retry(tmp, target)
            if dl_id == "maia2" and sys.platform == "win32" and sys.version_info[:2] == (3, 12) and not _has_maia2_python_deps():
                def _on_wheel_prog(cur_b: int, tot_b: int, bps: int) -> None:
                    _write_dl_status(dl_id, f"DOWNLOADING|{downloaded + cur_b}|{total + tot_b}|{bps}|")
                try:
                    provision_windows_maia2_deps(cancel_flag=cancel_flag, progress_cb=_on_wheel_prog)
                except RuntimeError as wexc:
                    if str(wexc) == "CANCELLED":
                        _write_dl_status(dl_id, "CANCELLED|0|0|0|")
                        return
                    raise
            _write_dl_status(dl_id, f"READY|{target}|{downloaded}|0|")
    except Exception as exc:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        reason = str(exc).replace("|", " ").replace("\n", " ").strip()[:80] or "Network error"
        _write_dl_status(dl_id, f"FAILED|0|0|0|{reason}")


def cmd_sfx(name: str) -> None:
    if name not in _ALLOWED_SFX:
        return
    wav = ensure_sfx_wav(name)
    if sys.platform == "win32":
        try:
            winsound = importlib.import_module("winsound")
            flags = winsound.SND_FILENAME | winsound.SND_NODEFAULT | winsound.SND_SYNC
            winsound.PlaySound(str(wav), flags)
        except Exception:
            pass
        return
    for player in ("paplay", "aplay", "afplay"):
        exe = shutil.which(player)
        if exe:
            subprocess.Popen([exe, str(wav)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return


def _chesscom_cache_dir() -> Path:
    d = cache_dir() / "chesscom"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _chesscom_get_json(url: str) -> tuple[int, dict[str, Any] | None]:
    """GET Chess.com PubAPI JSON with ETag / Last-Modified conditional caching."""
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cdir = _chesscom_cache_dir()
    meta_path = cdir / f"{key}.meta.json"
    body_path = cdir / f"{key}.json"
    headers: dict[str, str] = {
        "User-Agent": CHESSCOM_USER_AGENT,
        "Accept": "application/json",
    }
    meta: dict[str, str] = {}
    if meta_path.exists() and body_path.exists():
        try:
            loaded_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded_meta, dict):
                meta = {str(k): str(v) for k, v in loaded_meta.items()}
                if meta.get("etag"):
                    headers["If-None-Match"] = meta["etag"]
                if meta.get("last_modified"):
                    headers["If-Modified-Since"] = meta["last_modified"]
        except (OSError, json.JSONDecodeError):
            pass
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not isinstance(data, dict):
                return (502, None)
            new_meta: dict[str, str] = {}
            etag = resp.headers.get("ETag")
            lm = resp.headers.get("Last-Modified")
            if etag:
                new_meta["etag"] = etag
            if lm:
                new_meta["last_modified"] = lm
            try:
                body_path.write_text(raw, encoding="utf-8")
                meta_path.write_text(json.dumps(new_meta), encoding="utf-8")
            except OSError:
                pass
            return (200, data)
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and body_path.exists():
            try:
                cached = json.loads(body_path.read_text(encoding="utf-8"))
                if isinstance(cached, dict):
                    return (200, cached)
            except (OSError, json.JSONDecodeError):
                pass
        return (int(exc.code), None)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return (0, None)


def _chesscom_err(code: int) -> str:
    if code == 404:
        return "CHESSCOM_ERR|404|Player not found on Chess.com."
    if code == 410:
        return "CHESSCOM_ERR|410|This Chess.com account is unavailable."
    if code == 429:
        return "CHESSCOM_ERR|429|Chess.com rate limit reached. Please wait a moment."
    return "CHESSCOM_ERR|NET|Could not reach Chess.com. Check your connection."


def _normalize_chesscom_username(raw: str) -> str:
    cleaned = raw.strip().lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9_-]{3,32}", cleaned):
        return ""
    return cleaned


def cmd_chesscom_archives(raw_username: str) -> str:
    username = _normalize_chesscom_username(raw_username)
    if not username:
        return "CHESSCOM_ERR|404|Enter a valid public Chess.com username."
    q_user = urllib.parse.quote(username, safe="")
    p_code, p_data = _chesscom_get_json(f"https://api.chess.com/pub/player/{q_user}")
    if p_code != 200 or p_data is None:
        return _chesscom_err(p_code)
    canonical = str(p_data.get("username") or username).strip() or username
    a_code, a_data = _chesscom_get_json(f"https://api.chess.com/pub/player/{q_user}/games/archives")
    if a_code != 200 or a_data is None:
        return _chesscom_err(a_code)
    raw_archives = a_data.get("archives")
    months: list[str] = []
    if isinstance(raw_archives, list):
        for item in reversed(raw_archives):
            s = str(item).rstrip("/")
            parts = s.split("/")
            if len(parts) >= 2 and parts[-2].isdigit() and parts[-1].isdigit():
                months.append(f"{parts[-2]}/{parts[-1]}")
                if len(months) >= 24:
                    break
    return f"CHESSCOM_ARCHIVES|{canonical}|{','.join(months)}"


def _chesscom_result(game: dict[str, Any]) -> str:
    white = game.get("white")
    black = game.get("black")
    w_res = str(white.get("result", "")) if isinstance(white, dict) else ""
    b_res = str(black.get("result", "")) if isinstance(black, dict) else ""
    if w_res == "win":
        return "1-0"
    if b_res == "win":
        return "0-1"
    draws = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
    if w_res in draws or b_res in draws:
        return "1/2-1/2"
    return "*"


def _clean_field(s: str) -> str:
    return s.replace("\t", " ").replace("\n", " ").replace("\r", "")


def cmd_chesscom_games(raw_username: str, year_month: str) -> str:
    username = _normalize_chesscom_username(raw_username)
    ym = year_month.strip()
    if not username or not re.fullmatch(r"\d{4}/\d{2}", ym):
        return "CHESSCOM_ERR|404|Invalid Chess.com archive month."
    q_user = urllib.parse.quote(username, safe="")
    code, data = _chesscom_get_json(f"https://api.chess.com/pub/player/{q_user}/games/{ym}")
    if code != 200 or data is None:
        return _chesscom_err(code)
    raw_games = data.get("games")
    lines: list[str] = [f"CHESSCOM_GAMES|{ym}"]
    if isinstance(raw_games, list):
        sorted_games = sorted(
            (g for g in raw_games if isinstance(g, dict)),
            key=lambda g: int(g.get("end_time", 0) or 0),
            reverse=True,
        )
        for g in sorted_games[:40]:
            pgn = str(g.get("pgn") or "").strip()
            rules = str(g.get("rules") or "chess").strip()
            if not pgn and rules == "chess":
                continue
            ext_id = str(g.get("url") or g.get("uuid") or "").strip()
            white = g.get("white")
            black = g.get("black")
            w_name = str(white.get("username", "White")) if isinstance(white, dict) else "White"
            b_name = str(black.get("username", "Black")) if isinstance(black, dict) else "Black"
            w_elo = str(white.get("rating", "")) if isinstance(white, dict) else ""
            b_elo = str(black.get("rating", "")) if isinstance(black, dict) else ""
            res = _chesscom_result(g)
            tc = str(g.get("time_class") or "").strip()
            end_ts = int(g.get("end_time", 0) or 0)
            end_date = time.strftime("%Y-%m-%d", time.gmtime(end_ts)) if end_ts > 0 else ym.replace("/", "-")
            esc_pgn = pgn.replace("\r", "").replace("\t", " ").replace("\n", "\\n")
            lines.append(
                "\t".join([
                    _clean_field(ext_id),
                    _clean_field(w_name),
                    _clean_field(w_elo),
                    _clean_field(b_name),
                    _clean_field(b_elo),
                    _clean_field(res),
                    _clean_field(tc),
                    _clean_field(rules),
                    _clean_field(end_date),
                    esc_pgn,
                ])
            )
    return "\n".join(lines)


def cmd_maia2_infer_bits(bits: str, elo_self_bin: str, elo_oppo_bin: str, mode: str = "rapid") -> str:
    """Runs Maia-2 ONNX human-move prediction on CPUExecutionProvider from a 1152-bit 18x8x8 tensor."""
    _attach_local_site_packages()
    norm_mode = mode.strip().lower()
    if norm_mode not in ("rapid", "blitz"):
        return f"MAIA2_ERROR|unsupported Maia-2 mode '{norm_mode}'"
    spec = WEIGHT_SPECS.get("maia2")
    if spec is None:
        return "MAIA2_ERROR|missing weight spec"
    target = _weights_dir() / spec[0]
    if norm_mode == "blitz":
        blitz_target = _weights_dir() / "maia2_blitz.onnx"
        if not blitz_target.exists() or blitz_target.stat().st_size == 0:
            return "MAIA2_ERROR|Maia-2 Blitz ONNX weights not published yet (Rapid only)"
        target = blitz_target
    if not target.exists() or target.stat().st_size == 0:
        return "MAIA2_UNAVAILABLE"
    if len(bits) != 1152:
        return "MAIA2_ERROR|invalid board tensor length"
    missing: list[str] = []
    np_mod: Any = None
    ort_mod: Any = None
    import importlib

    try:
        np_mod = importlib.import_module("numpy")
    except Exception:
        missing.append("numpy")
    try:
        ort_mod = importlib.import_module("onnxruntime")
    except Exception:
        missing.append("onnxruntime")
    if missing:
        return "MAIA2_MISSING_DEPS|" + " & ".join(missing)
    try:
        es_bin = int(elo_self_bin)
        eo_bin = int(elo_oppo_bin)
        boards = np_mod.fromiter((1.0 if ch == "1" else 0.0 for ch in bits), dtype=np_mod.float32, count=1152).reshape(
            1, 18, 8, 8
        )
        elo_self = np_mod.array([es_bin], dtype=np_mod.int64)
        elo_oppo = np_mod.array([eo_bin], dtype=np_mod.int64)
        # Enforce CPU-only EP so Lc0 retains exclusive GPU VRAM headroom
        opts = ort_mod.SessionOptions()
        opts.intra_op_num_threads = 2
        sess = ort_mod.InferenceSession(str(target), sess_options=opts, providers=["CPUExecutionProvider"])
        available_names = [o.name for o in sess.get_outputs()]
        req_names = _select_maia2_output_names(available_names)
        if req_names is None:
            return "MAIA2_ERROR|missing logits_maia output"
        outputs = sess.run(req_names, {"boards": boards, "elo_self": elo_self, "elo_oppo": elo_oppo})
        return _format_maia2_logits_output(req_names, outputs)
    except Exception as exc:
        return f"MAIA2_ERROR|{str(exc).replace('|', ' ')[:120]}"


def _select_maia2_output_names(available_names: list[str]) -> list[str] | None:
    if "logits_maia" not in available_names:
        return None
    req = ["logits_maia"]
    if "logits_value" in available_names:
        req.append("logits_value")
    return req


def _format_maia2_logits_output(req_names: list[str], outputs: list[Any]) -> str:
    by_name = dict(zip(req_names, outputs, strict=False))
    raw_logits = by_name.get("logits_maia")
    if raw_logits is None:
        return "MAIA2_ERROR|missing logits_maia output"
    logits = raw_logits.reshape(-1) if hasattr(raw_logits, "reshape") else list(raw_logits)
    if len(logits) != 1880:
        return f"MAIA2_ERROR|unexpected logits_maia length {len(logits)}"
    has_val = "0"
    val_str = "0.0"
    raw_val = by_name.get("logits_value")
    if raw_val is not None:
        v_arr = raw_val.reshape(-1) if hasattr(raw_val, "reshape") else list(raw_val)
        if len(v_arr) == 1:
            has_val = "1"
            val_str = f"{float(v_arr[0]):.6f}"
    logits_csv = ",".join(f"{float(x):.5f}" for x in logits)
    return f"MAIA2_LOGITS|{has_val}|{val_str}|{logits_csv}"


def _parse_macos_vram_mb(ram_mb: int, ioreg_output: str = "") -> int:
    """Derives macOS GPU/unified-memory VRAM budget in MiB from `ioreg` output or physical RAM."""
    best_mb = 0
    for line in ioreg_output.splitlines():
        m_mb = re.search(r'"VRAM,totalMB"\s*=\s*(\d+)', line)
        if m_mb:
            best_mb = max(best_mb, int(m_mb.group(1)))
            continue
        m_bytes = re.search(r'"(?:VRAM,totalsize|recommendedMaxWorkingSetSize)"\s*=\s*(\d+)', line)
        if m_bytes:
            val = int(m_bytes.group(1))
            if val >= 1024 * 1024:
                best_mb = max(best_mb, val // (1024 * 1024))
    if best_mb > 0:
        return best_mb
    if ram_mb >= 1024:
        return max(512, (ram_mb * 2) // 3)
    return 0


def _windows_total_ram_mb() -> int | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_uint32),
            ("dwMemoryLoad", ctypes.c_uint32),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    try:
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        if windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_mb = int(stat.ullTotalPhys // (1024 * 1024))
            if total_mb >= 512:
                return total_mb
    except Exception:
        return None
    return None


def _dxgi_vram_mb_from_adapters(adapters: list[tuple[int, int, int, str]]) -> int:
    """Selects max dedicated GPU VRAM in MiB from DXGI adapter records `(flags, dedicated_bytes, shared_bytes, desc)`.

    Skips software/WARP adapters (`flags & 2`, Microsoft Basic Render Driver) and ignores
    `shared_bytes` so integrated GPUs without dedicated VRAM do not trigger Lc0 GPU mode.
    """
    best_mb = 0
    for flags, dedicated_bytes, _shared_bytes, desc in adapters:
        if flags & 2:
            continue
        if "microsoft basic render driver" in desc.strip().lower():
            continue
        if dedicated_bytes > 0:
            best_mb = max(best_mb, dedicated_bytes // (1024 * 1024))
    return best_mb


def _windows_dxgi_vram_mb() -> int:
    """Probes dedicated GPU VRAM in MiB on Windows via stdlib ctypes DXGI 1.1 (no subprocess/WMI)."""
    if sys.platform != "win32":
        return 0
    win_dll_cls = getattr(ctypes, "WinDLL", None)
    win_func_cls = getattr(ctypes, "WINFUNCTYPE", None)
    if win_dll_cls is None or win_func_cls is None:
        return 0

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]

    class DXGI_ADAPTER_DESC1(ctypes.Structure):
        _fields_ = [
            ("Description", ctypes.c_uint16 * 128),
            ("VendorId", ctypes.c_uint32),
            ("DeviceId", ctypes.c_uint32),
            ("SubSysId", ctypes.c_uint32),
            ("Revision", ctypes.c_uint32),
            ("DedicatedVideoMemory", ctypes.c_size_t),
            ("DedicatedSystemMemory", ctypes.c_size_t),
            ("SharedSystemMemory", ctypes.c_size_t),
            ("AdapterLuid", LUID),
            ("Flags", ctypes.c_uint32),
        ]

    dxgi_error_not_found = 0x887A0002
    iid_factory1 = GUID(
        0x770AAE78,
        0xF26F,
        0x4DBA,
        (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
    )
    factory = ctypes.c_void_p()
    records: list[tuple[int, int, int, str]] = []
    try:
        dxgi = win_dll_cls("dxgi", use_last_error=True)
        create_factory = dxgi.CreateDXGIFactory1
        create_factory.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        create_factory.restype = ctypes.c_long
        hr = int(create_factory(ctypes.byref(iid_factory1), ctypes.byref(factory)))
        if hr != 0 or not factory.value:
            return 0
        factory_vtbl = ctypes.cast(factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        enum_adapters1 = win_func_cls(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
        )(factory_vtbl[12])
        release_factory = win_func_cls(ctypes.c_ulong, ctypes.c_void_p)(factory_vtbl[2])
        try:
            for idx in range(32):
                adapter = ctypes.c_void_p()
                ahr = int(enum_adapters1(factory, idx, ctypes.byref(adapter)))
                if (ahr & 0xFFFFFFFF) == dxgi_error_not_found or ahr != 0 or not adapter.value:
                    break
                adapter_vtbl = ctypes.cast(adapter, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                get_desc1 = win_func_cls(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(DXGI_ADAPTER_DESC1)
                )(adapter_vtbl[10])
                release_adapter = win_func_cls(ctypes.c_ulong, ctypes.c_void_p)(adapter_vtbl[2])
                try:
                    desc = DXGI_ADAPTER_DESC1()
                    if int(get_desc1(adapter, ctypes.byref(desc))) == 0:
                        raw_units = bytes(desc.Description)
                        desc_str = raw_units.decode("utf-16-le", errors="ignore").split("\x00", 1)[0]
                        records.append((
                            int(desc.Flags),
                            int(desc.DedicatedVideoMemory),
                            int(desc.SharedSystemMemory),
                            desc_str,
                        ))
                finally:
                    release_adapter(adapter)
        finally:
            release_factory(factory)
    except Exception:
        return 0
    return _dxgi_vram_mb_from_adapters(records)


def cmd_sys_caps() -> str:
    cpus = max(1, int(os.cpu_count() or 4))
    ram_mb = 8192
    if sys.platform == "win32":
        win_ram = _windows_total_ram_mb()
        if win_ram is not None:
            ram_mb = win_ram
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            try:
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].isdigit():
                            ram_mb = max(512, int(parts[1]) // 1024)
                        break
            except Exception:
                pass
        elif sys.platform == "darwin" and shutil.which("sysctl"):
            res = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=False)
            if res.returncode == 0 and res.stdout.strip().isdigit():
                ram_mb = max(512, int(res.stdout.strip()) // (1024 * 1024))

    vram_mb = 0
    if sys.platform == "win32":
        vram_mb = _windows_dxgi_vram_mb()
    drm = Path("/sys/class/drm")
    if drm.exists():
        try:
            for p in drm.glob("card*/device/mem_info_vram_total"):
                raw = p.read_text(encoding="utf-8", errors="ignore").strip()
                if raw.isdigit():
                    vram_mb = max(vram_mb, int(raw) // (1024 * 1024))
        except Exception:
            pass
    if vram_mb == 0 and shutil.which("nvidia-smi"):
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=False,
            creationflags=_win_no_window_flags(),
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                s = line.strip()
                if s.isdigit():
                    vram_mb = max(vram_mb, int(s))
    if vram_mb == 0 and sys.platform == "darwin":
        ioreg_out = ""
        if shutil.which("ioreg"):
            res = subprocess.run(
                ["ioreg", "-rc", "IOAccelerator"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                ioreg_out = res.stdout
        vram_mb = _parse_macos_vram_mb(ram_mb, ioreg_out)
    return f"{cpus}|{ram_mb}|{vram_mb}"


def main(argv: list[str]) -> int:
    _ensure_win32_utf8_stdio()
    _attach_local_site_packages()
    if len(argv) < 2:
        return 1
    cmd = argv[1]
    if cmd == "masters" and len(argv) >= 3:
        sys.stdout.write(cmd_explorer("masters", argv[2]))
    elif cmd == "lichess" and len(argv) >= 3:
        sys.stdout.write(cmd_explorer("lichess", argv[2]))
    elif cmd == "player" and len(argv) >= 5:
        sys.stdout.write(cmd_player_explorer(argv[2], argv[3], argv[4]))
    elif cmd == "cloud_eval" and len(argv) >= 3:
        sys.stdout.write(cmd_cloud_eval(argv[2]))
    elif cmd == "tablebase" and len(argv) >= 3:
        sys.stdout.write(cmd_tablebase(argv[2]))
    elif cmd == "load_game" and len(argv) >= 3:
        sys.stdout.write(cmd_load_game(argv[2]))
    elif cmd == "broadcast_list":
        sys.stdout.write(cmd_broadcast_list())
    elif cmd == "broadcast_round_meta" and len(argv) >= 5:
        sys.stdout.write(cmd_broadcast_round_meta(argv[2], argv[3], argv[4]))
    elif cmd == "broadcast_round_pgn" and len(argv) >= 3:
        sys.stdout.write(cmd_broadcast_round_pgn(argv[2], argv[3] if len(argv) >= 4 else ""))
    elif cmd == "broadcast_round_stream" and len(argv) >= 3:
        return cmd_broadcast_round_stream(argv[2])
    elif cmd == "chesscom_archives" and len(argv) >= 3:
        sys.stdout.write(cmd_chesscom_archives(argv[2]))
    elif cmd == "chesscom_games" and len(argv) >= 4:
        sys.stdout.write(cmd_chesscom_games(argv[2], argv[3]))
    elif cmd == "oauth":
        sys.stdout.write(cmd_oauth())
    elif cmd == "auth_status":
        auth = load_auth()
        tok = auth.get("access_token", "")
        if tok:
            u = auth.get("username", "").strip()
            if not u or u.lower() == "connected":
                u = fetch_username(tok)
                if u and u.lower() != "connected":
                    save_auth(tok, u)
            sys.stdout.write(f"LICHESS_AUTH|{u or 'Connected'}")
    elif cmd == "disconnect":
        clear_auth()
        sys.stdout.write("LICHESS_SIGNED_OUT")
    elif cmd == "open_github":
        cmd_open_github()
    elif cmd == "pick_executable":
        print(cmd_pick_executable())
    elif cmd == "clip_paste":
        sys.stdout.write(cmd_clip_paste())
    elif cmd == "clip_resolve":
        raw_clip = argv[2] if len(argv) >= 3 else sys.stdin.read()
        sys.stdout.write(resolve_clipboard_text(raw_clip))
    elif cmd == "clip_copy":
        if not cmd_clip_copy(sys.stdin.read()):
            return 1
    elif cmd == "sfx" and len(argv) >= 3:
        cmd_sfx(argv[2])
    elif cmd == "download_start" and len(argv) >= 3:
        sys.stdout.write(cmd_download_start(argv[2]))
    elif cmd == "download_status" and len(argv) >= 3:
        sys.stdout.write(cmd_download_status(argv[2]))
    elif cmd == "download_cancel" and len(argv) >= 3:
        sys.stdout.write(cmd_download_cancel(argv[2]))
    elif cmd == "download_worker" and len(argv) >= 3:
        cmd_download_worker(argv[2])
    elif cmd == "sys_caps":
        sys.stdout.write(cmd_sys_caps())
    elif cmd == "provision_maia2_deps":
        sys.stdout.write(cmd_provision_maia2_deps())
    elif cmd == "maia2_infer_bits" and len(argv) >= 5:
        maia_mode = argv[5] if len(argv) >= 6 else "rapid"
        sys.stdout.write(cmd_maia2_infer_bits(argv[2], argv[3], argv[4], maia_mode))
    elif cmd == "sentry_check" and len(argv) >= 3:
        sys.stdout.write(cmd_sentry_check(argv[2]))
    elif cmd == "sentry_send" and len(argv) >= 10:
        sys.stdout.write(
            cmd_sentry_send(
                assets_dir=argv[2],
                fault_code=argv[3],
                engine_id=argv[4],
                platform_tag=argv[5],
                app_version=argv[6],
                build_type=argv[7],
                move_count_raw=argv[8],
                error_code_raw=argv[9],
            )
        )
    elif cmd == "sentry_purge":
        sys.stdout.write(cmd_sentry_purge())
    return 0


SENTRY_ALLOWED_FAULTS = frozenset({
    "storage_save_failed",
    "engine_transport_fault",
    "engine_start_failed",
    "maia2_load_failed",
    "ble_protocol_error",
    "manual_test_event",
    "tree_cursor_oob",
    "game_tab_oob",
    "review_idx_oob",
    "sheet_stack_overflow",
    "broadcast_live_head_oob",
})
SENTRY_ALLOWED_ENGINES = frozenset({
    "",
    "stockfish",
    "patricia",
    "berserk",
    "plentychess",
    "lc0",
    "maia2",
})
SENTRY_ALLOWED_BUILD_TYPES = frozenset({"release", "debug", "dev"})
SENTRY_ALLOWED_PLATFORMS = frozenset({"desktop", "linux", "macos", "windows", "android", "ios"})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def parse_sentry_dsn(dsn: str, *, allow_loopback_http: bool = False) -> tuple[str, str, str] | None:
    """Parses a Sentry DSN into `(envelope_url, public_key, canonical_dsn)` or None if invalid.

    Production mode strictly requires HTTPS on `*.sentry.io` with no password, query, or fragment;
    `allow_loopback_http` is only for local unit tests.
    """
    raw = dsn.strip()
    if not raw or len(raw) > 512:
        return None
    parsed = urllib.parse.urlparse(raw)
    if parsed.password is not None or parsed.query or parsed.fragment or parsed.params:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    if scheme == "https" and (host == "sentry.io" or host.endswith(".sentry.io")):
        pass
    elif allow_loopback_http and scheme == "http" and host in {"127.0.0.1", "localhost"}:
        pass
    else:
        return None
    public_key = (parsed.username or "").strip()
    if not public_key or not re.fullmatch(r"[A-Za-z0-9]+", public_key):
        return None
    path_parts = [seg for seg in parsed.path.split("/") if seg]
    if len(path_parts) != 1 or not path_parts[0].isdigit():
        return None
    project_id = path_parts[0]
    netloc = f"{host}:{port}" if port else host
    envelope_url = f"{scheme}://{netloc}/api/{project_id}/envelope/"
    canonical_dsn = f"{scheme}://{public_key}@{netloc}/{project_id}"
    return envelope_url, public_key, canonical_dsn


def cmd_sentry_check(assets_dir: str, *, allow_loopback_http: bool = False) -> str:
    """Local readiness check (zero network traffic): validates configured Sentry DSN."""
    dsn_raw = resolve_sentry_dsn(assets_dir)
    if parse_sentry_dsn(dsn_raw, allow_loopback_http=allow_loopback_http) is None:
        return "SENTRY_UNAVAILABLE"
    return "SENTRY_READY"


def resolve_sentry_dsn(assets_dir: str) -> str:
    env_dsn = os.environ.get("JCHESS_SENTRY_DSN", "").strip()
    if env_dsn:
        return env_dsn
    if assets_dir:
        sidecar = Path(assets_dir) / "sentry_dsn.txt"
        try:
            if sidecar.is_file():
                return sidecar.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def _sentry_backoff_path() -> Path:
    return _data_dir() / "sentry_backoff.txt"


def _read_sentry_backoff_until() -> float:
    p = _sentry_backoff_path()
    try:
        if p.is_file():
            return float(p.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0.0
    return 0.0


def _write_sentry_backoff_until(until_ts: float) -> None:
    p = _sentry_backoff_path()
    try:
        p.write_text(f"{until_ts:.3f}", encoding="utf-8")
    except OSError:
        pass


def cmd_sentry_purge() -> str:
    p = _sentry_backoff_path()
    try:
        if p.exists():
            p.unlink()
    except OSError:
        pass
    return "SENTRY_PURGED"


def _normalize_sentry_platform(val: str) -> str:
    low = val.strip().lower()
    if low in SENTRY_ALLOWED_PLATFORMS:
        return low
    if low.startswith("linux"):
        return "linux"
    if low.startswith("macos") or low.startswith("darwin"):
        return "macos"
    if low.startswith("win"):
        return "windows"
    return "desktop"


def _normalize_sentry_version(val: str) -> str:
    t = val.strip()
    if re.fullmatch(r"\d+\.\d+\.\d+", t):
        return t
    return "0.1.0"


def _parse_sentry_rate_limit_s(headers: Any, status_code: int) -> float:
    """Parses Sentry `X-Sentry-Rate-Limits` (all responses) and `Retry-After` (429 fallback)."""
    if headers is None:
        return 60.0 if status_code == 429 else 0.0
    max_wait = 0.0
    rl_hdr = headers.get("X-Sentry-Rate-Limits")
    if rl_hdr:
        for entry in str(rl_hdr).split(","):
            parts = [p.strip() for p in entry.split(":")]
            if not parts or not parts[0]:
                continue
            try:
                secs = float(parts[0])
            except ValueError:
                continue
            cats = {c.strip().lower() for c in parts[1].split(";") if c.strip()} if len(parts) > 1 and parts[1] else set()
            # Empty category set applies globally; otherwise check `error` / `default`
            if not cats or "error" in cats or "default" in cats:
                max_wait = max(max_wait, secs)
    if max_wait > 0.0:
        return max(1.0, min(max_wait, 3600.0))
    if status_code == 429:
        ra = headers.get("Retry-After")
        if ra and str(ra).strip().isdigit():
            return max(1.0, min(float(int(str(ra).strip())), 3600.0))
        return 60.0
    return 0.0


def build_sentry_envelope(
    *,
    canonical_dsn: str,
    fault_code: str,
    engine_id: str,
    platform_tag: str,
    app_version: str,
    build_type: str,
    move_count: int,
    error_code: int,
) -> bytes | None:
    """Constructs a strictly allowlisted, zero-PII Sentry Envelope payload."""
    if fault_code not in SENTRY_ALLOWED_FAULTS:
        return None
    safe_engine = engine_id if engine_id in SENTRY_ALLOWED_ENGINES else ""
    safe_bt = build_type if build_type in SENTRY_ALLOWED_BUILD_TYPES else "release"
    safe_ver = _normalize_sentry_version(app_version)
    safe_plat = _normalize_sentry_platform(platform_tag)
    safe_moves = max(0, min(int(move_count), 100000))
    safe_err = max(-1000000, min(int(error_code), 1000000))
    event_id = uuid.uuid4().hex
    sent_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    env_header = {
        "event_id": event_id,
        "sent_at": sent_at,
        "dsn": canonical_dsn,
        "sdk": {"name": "jchess.desktop", "version": safe_ver},
    }
    event_body: dict[str, Any] = {
        "event_id": event_id,
        "timestamp": sent_at,
        "level": "error",
        "platform": "other",
        "release": f"jchess@{safe_ver}",
        "environment": safe_bt,
        "message": f"jchess:{fault_code}",
        "tags": {
            "platform": safe_plat,
            "build_type": safe_bt,
            "fault_code": fault_code,
            "engine_id": safe_engine or "none",
        },
        "extra": {
            "move_count": safe_moves,
            "error_code": safe_err,
        },
    }
    payload_bytes = json.dumps(event_body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    item_header = json.dumps(
        {"type": "event", "content_type": "application/json", "length": len(payload_bytes)},
        separators=(",", ":"),
    ).encode("utf-8")
    header_bytes = json.dumps(env_header, separators=(",", ":")).encode("utf-8")
    return header_bytes + b"\n" + item_header + b"\n" + payload_bytes + b"\n"


def cmd_sentry_send(
    *,
    assets_dir: str,
    fault_code: str,
    engine_id: str,
    platform_tag: str,
    app_version: str,
    build_type: str,
    move_count_raw: str,
    error_code_raw: str,
    allow_loopback_http: bool = False,
) -> str:
    dsn_raw = resolve_sentry_dsn(assets_dir)
    parsed = parse_sentry_dsn(dsn_raw, allow_loopback_http=allow_loopback_http)
    if parsed is None:
        return "SENTRY_DISABLED"
    now = time.time()
    if now < _read_sentry_backoff_until():
        return "SENTRY_BACKOFF"
    try:
        mc = int(move_count_raw)
    except ValueError:
        mc = 0
    try:
        ec = int(error_code_raw)
    except ValueError:
        ec = 0
    envelope_url, public_key, canonical_dsn = parsed
    envelope = build_sentry_envelope(
        canonical_dsn=canonical_dsn,
        fault_code=fault_code,
        engine_id=engine_id,
        platform_tag=platform_tag,
        app_version=app_version,
        build_type=build_type,
        move_count=mc,
        error_code=ec,
    )
    if envelope is None:
        return "SENTRY_REJECTED"
    gz_body = gzip.compress(envelope, compresslevel=6)
    safe_ver = _normalize_sentry_version(app_version)
    headers = {
        "Content-Type": "application/x-sentry-envelope",
        "Content-Encoding": "gzip",
        "User-Agent": USER_AGENT,
        "X-Sentry-Auth": (
            f"Sentry sentry_version=7, sentry_client=jchess.desktop/{safe_ver}, "
            f"sentry_key={public_key}"
        ),
    }
    opener = urllib.request.build_opener(_NoRedirectHandler())
    req = urllib.request.Request(envelope_url, data=gz_body, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=4) as resp:
            code = getattr(resp, "status", 200)
            wait_s = _parse_sentry_rate_limit_s(getattr(resp, "headers", None), code)
            if wait_s > 0.0:
                _write_sentry_backoff_until(now + wait_s)
            if 200 <= code < 300:
                return "SENTRY_OK"
            return f"SENTRY_HTTP_{code}"
    except urllib.error.HTTPError as exc:
        wait_s = _parse_sentry_rate_limit_s(exc.headers, exc.code)
        if wait_s > 0.0:
            _write_sentry_backoff_until(now + wait_s)
        if exc.code == 429:
            return "SENTRY_429"
        return f"SENTRY_HTTP_{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return "SENTRY_ERR"


def cmd_open_github() -> None:
    _open_https_url("https://github.com/JingYongLee/jchess")


def _pick_executable_win32() -> str:
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return "PICK_UNAVAILABLE"

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", ctypes.c_uint32),
            ("hwndOwner", ctypes.c_void_p),
            ("hInstance", ctypes.c_void_p),
            ("lpstrFilter", ctypes.c_wchar_p),
            ("lpstrCustomFilter", ctypes.c_wchar_p),
            ("nMaxCustFilter", ctypes.c_uint32),
            ("nFilterIndex", ctypes.c_uint32),
            ("lpstrFile", ctypes.c_wchar_p),
            ("nMaxFile", ctypes.c_uint32),
            ("lpstrFileTitle", ctypes.c_wchar_p),
            ("nMaxFileTitle", ctypes.c_uint32),
            ("lpstrInitialDir", ctypes.c_wchar_p),
            ("lpstrTitle", ctypes.c_wchar_p),
            ("Flags", ctypes.c_uint32),
            ("nFileOffset", ctypes.c_uint16),
            ("nFileExtension", ctypes.c_uint16),
            ("lpstrDefExt", ctypes.c_wchar_p),
            ("lCustData", ctypes.c_ssize_t),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", ctypes.c_wchar_p),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", ctypes.c_uint32),
            ("FlagsEx", ctypes.c_uint32),
        ]

    try:
        buf = ctypes.create_unicode_buffer(32768)
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(ofn)
        ofn.lpstrFilter = "Executable Files (*.exe)\0*.exe\0All Files (*.*)\0*.*\0\0"
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.cast(buf, ctypes.c_wchar_p)
        ofn.nMaxFile = len(buf)
        ofn.lpstrTitle = "Choose local UCI chess engine executable"
        # OFN_FILEMUSTEXIST (0x1000) | OFN_PATHMUSTEXIST (0x0800) | OFN_NOCHANGEDIR (0x0008)
        ofn.Flags = 0x1000 | 0x0800 | 0x0008
        ofn.lpstrDefExt = "exe"
        ok = windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
        chosen = buf.value.strip()
        if ok and chosen:
            return f"PICK_OK|{chosen}"
        return "PICK_CANCEL"
    except Exception:
        return "PICK_UNAVAILABLE"


def cmd_pick_executable() -> str:
    """Opens a native desktop file chooser to select a local UCI engine executable (no execution)."""
    if sys.platform == "win32":
        return _pick_executable_win32()
    if sys.platform == "darwin":
        script = 'POSIX path of (choose file with prompt "Choose local UCI chess engine executable")'
        try:
            res = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            chosen = res.stdout.strip()
            if res.returncode == 0 and chosen:
                return f"PICK_OK|{chosen}"
        except (OSError, subprocess.TimeoutExpired):
            pass
        return "PICK_CANCEL"

    for argv in (
        ["zenity", "--file-selection", "--title=Choose local UCI chess engine executable"],
        ["kdialog", "--getopenfilename", os.path.expanduser("~")],
    ):
        if shutil.which(argv[0]) is None:
            continue
        try:
            res = subprocess.run(argv, capture_output=True, text=True, timeout=120, check=False)
            chosen = res.stdout.strip()
            if res.returncode == 0 and chosen:
                return f"PICK_OK|{chosen}"
            return "PICK_CANCEL"
        except (OSError, subprocess.TimeoutExpired):
            return "PICK_CANCEL"
    return "PICK_UNAVAILABLE"


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
