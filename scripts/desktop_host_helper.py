#!/usr/bin/env python3
"""Stdlib-only Desktop Host Helper for jchess (Linux / macOS).

Handles Lichess Explorer (Masters / Lichess / Player), Cloud Eval, Tablebase,
Lichess Game & Study PGN import, OAuth 2.0 PKCE loopback, clipboard, SFX, and
verified weight downloads without third-party Python dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import math
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Any

USER_AGENT = "jchess-desktop/0.1.0"
CLIENT_ID = "io.github.jingyonglee.jchess"
OAUTH_PORT = 41973
REDIRECT_URI = f"http://127.0.0.1:{OAUTH_PORT}/oauth/lichess"


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "jchess"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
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
    p = config_dir() / "lichess.json"
    p.write_text(
        json.dumps({"access_token": token, "username": username}),
        encoding="utf-8",
    )
    try:
        p.chmod(0o600)
    except OSError:
        pass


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
        f"https://explorer.lichess.ovh/{endpoint}?fen={enc}&moves=5",
        token=auth.get("access_token"),
    )
    if code == 429:
        return "MASTERS_429"
    if code in (401, 403):
        return "MASTERS_401"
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
        f"https://explorer.lichess.ovh/player?player={enc_u}&color={safe_color}&fen={enc_f}&recentGames=4",
        accept="application/x-ndjson",
        token=token or None,
        timeout=15.0,
    )
    if code == 429:
        return "MASTERS_429"
    if code in (401, 403):
        return "MASTERS_401"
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


def cmd_load_game(game_id: str) -> str:
    code, body = http_get(
        f"https://lichess.org/game/export/{game_id}?clocks=true&evals=false&opening=true",
        accept="application/x-chess-pgn",
    )
    return body.strip() if code == 200 else ""


def cmd_load_study(study_id: str, chapter_id: str = "") -> str:
    auth = load_auth()
    path = f"{study_id}/{chapter_id}.pgn" if chapter_id else f"{study_id}.pgn"
    code, body = http_get(
        f"https://lichess.org/api/study/{path}?clocks=true&comments=true",
        accept="application/x-chess-pgn",
        token=auth.get("access_token"),
    )
    return body.strip() if code == 200 else ""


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
            "state": state,
        }
    )
    auth_url = f"https://lichess.org/oauth?{params}"
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("state", [""])[0] == state and "code" in qs:
                result["code"] = qs["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body><h3>jchess connected to Lichess. You may close this tab.</h3></body></html>")

        def log_message(self, format: str, *args: Any) -> None:
            return

    opener = shutil.which("xdg-open") or shutil.which("open")
    if opener:
        subprocess.Popen([opener, auth_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = http.server.HTTPServer(("127.0.0.1", OAUTH_PORT), Handler)
    server.timeout = 90.0
    server.handle_request()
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


def cmd_clip_paste() -> str:
    text = ""
    for cmd in (["wl-paste", "--no-newline"], ["xclip", "-o", "-selection", "clipboard"], ["pbpaste"]):
        if shutil.which(cmd[0]):
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode == 0 and res.stdout.strip():
                text = res.stdout.strip()
                break
    if not text:
        return ""
    m_study = re.search(r"https?://(?:www\.)?lichess\.org/study/([A-Za-z0-9]{8})(?:/([A-Za-z0-9]{8}))?", text)
    if m_study:
        return cmd_load_study(m_study.group(1), m_study.group(2) or "")
    m_game = re.search(r"https?://(?:www\.)?lichess\.org/([A-Za-z0-9]{8})(?:/|\?|$)", text)
    if m_game:
        return cmd_load_game(m_game.group(1))
    return text


def cmd_clip_copy(text: str) -> None:
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, input=text, text=True, check=False)
            return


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


def cmd_sfx(name: str) -> None:
    wav = ensure_sfx_wav(name)
    for player in ("paplay", "aplay", "afplay"):
        exe = shutil.which(player)
        if exe:
            subprocess.Popen([exe, str(wav)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return


def main(argv: list[str]) -> int:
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
    elif cmd == "clip_paste":
        sys.stdout.write(cmd_clip_paste())
    elif cmd == "clip_copy":
        cmd_clip_copy(sys.stdin.read())
    elif cmd == "sfx" and len(argv) >= 3:
        cmd_sfx(argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
