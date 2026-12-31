#!/usr/bin/env python3
"""Generate versioned build-time opening-edge index (`assets/openings/edges.tsv`)
from pinned upstream Lichess `chess-openings` TSVs (commit `712a58be...`, CC0-1.0).

Each row is `parent_epd\tuci` where `parent_epd` uses legal en-passant rights
(matching `chess.Position.to_epd()`). This separates continuous theory membership
from endpoint opening naming (`names.tsv`).
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "assets" / "openings" / "edges.tsv"
COMMIT = "712a58be746c143f4ab935b68acc50f4bac813eb"
BASE_URL = f"https://raw.githubusercontent.com/lichess-org/chess-openings/{COMMIT}"
FILES = ("a.tsv", "b.tsv", "c.tsv", "d.tsv", "e.tsv")
HEADER = f"# version=1 commit={COMMIT}\nparent_epd\tuci\n"

FILES_STR = "abcdefgh"
RANKS_STR = "12345678"


def sq_name(f: int, r: int) -> str:
    return FILES_STR[f] + RANKS_STR[r]


class Pos:
    def __init__(self) -> None:
        self.board: list[str] = ["."] * 64
        # rank 0 = rank 1 (White), rank 7 = rank 8 (Black)
        back_w = "RNBQKBNR"
        back_b = "rnbqkbnr"
        for f in range(8):
            self.board[0 * 8 + f] = back_w[f]
            self.board[1 * 8 + f] = "P"
            self.board[6 * 8 + f] = "p"
            self.board[7 * 8 + f] = back_b[f]
        self.white = True
        self.castling = [True, True, True, True]  # K, Q, k, q
        self.ep: tuple[int, int] | None = None

    def clone(self) -> Pos:
        p = Pos.__new__(Pos)
        p.board = self.board[:]
        p.white = self.white
        p.castling = self.castling[:]
        p.ep = self.ep
        return p

    def at(self, f: int, r: int) -> str:
        return self.board[r * 8 + f]

    def set_at(self, f: int, r: int, pc: str) -> None:
        self.board[r * 8 + f] = pc

    def is_attacked(self, tf: int, tr: int, by_white: bool) -> bool:
        # Pawn attacks
        pr = tr - 1 if by_white else tr + 1
        pawn = "P" if by_white else "p"
        if 0 <= pr < 8:
            for df in (-1, 1):
                pf = tf + df
                if 0 <= pf < 8 and self.at(pf, pr) == pawn:
                    return True
        # Knight attacks
        knight = "N" if by_white else "n"
        for df, dr in ((1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1)):
            nf, nr = tf + df, tr + dr
            if 0 <= nf < 8 and 0 <= nr < 8 and self.at(nf, nr) == knight:
                return True
        # King attacks
        king = "K" if by_white else "k"
        for df in (-1, 0, 1):
            for dr in (-1, 0, 1):
                if df == 0 and dr == 0:
                    continue
                kf, kr = tf + df, tr + dr
                if 0 <= kf < 8 and 0 <= kr < 8 and self.at(kf, kr) == king:
                    return True
        # Orthogonal sliders
        rooks = ("R", "Q") if by_white else ("r", "q")
        for df, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            cf, cr = tf + df, tr + dr
            while 0 <= cf < 8 and 0 <= cr < 8:
                pc = self.at(cf, cr)
                if pc != ".":
                    if pc in rooks:
                        return True
                    break
                cf += df
                cr += dr
        # Diagonal sliders
        bishops = ("B", "Q") if by_white else ("b", "q")
        for df, dr in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            cf, cr = tf + df, tr + dr
            while 0 <= cf < 8 and 0 <= cr < 8:
                pc = self.at(cf, cr)
                if pc != ".":
                    if pc in bishops:
                        return True
                    break
                cf += df
                cr += dr
        return False

    def in_check(self, white_king: bool) -> bool:
        target = "K" if white_king else "k"
        for r in range(8):
            for f in range(8):
                if self.at(f, r) == target:
                    return self.is_attacked(f, r, not white_king)
        return False

    def apply_move(self, ff: int, fr: int, tf: int, tr: int, promo: str = "") -> Pos:
        nxt = self.clone()
        pc = nxt.at(ff, fr)
        nxt.set_at(ff, fr, ".")
        # En passant capture
        if pc in ("P", "p") and self.ep == (tf, tr) and ff != tf and self.at(tf, tr) == ".":
            nxt.set_at(tf, fr, ".")
        # Castling rook move
        if pc == "K" and fr == 0 and ff == 4:
            if tf == 6:
                nxt.set_at(7, 0, ".")
                nxt.set_at(5, 0, "R")
            elif tf == 2:
                nxt.set_at(0, 0, ".")
                nxt.set_at(3, 0, "R")
        elif pc == "k" and fr == 7 and ff == 4:
            if tf == 6:
                nxt.set_at(7, 7, ".")
                nxt.set_at(5, 7, "r")
            elif tf == 2:
                nxt.set_at(0, 7, ".")
                nxt.set_at(3, 7, "r")
        placed = (promo.upper() if self.white else promo.lower()) if promo else pc
        nxt.set_at(tf, tr, placed)
        # Update castling rights
        if pc == "K":
            nxt.castling[0] = False
            nxt.castling[1] = False
        elif pc == "k":
            nxt.castling[2] = False
            nxt.castling[3] = False
        if (ff, fr) == (7, 0) or (tf, tr) == (7, 0):
            nxt.castling[0] = False
        if (ff, fr) == (0, 0) or (tf, tr) == (0, 0):
            nxt.castling[1] = False
        if (ff, fr) == (7, 7) or (tf, tr) == (7, 7):
            nxt.castling[2] = False
        if (ff, fr) == (0, 7) or (tf, tr) == (0, 7):
            nxt.castling[3] = False
        # Update EP square
        if pc == "P" and fr == 1 and tr == 3:
            nxt.ep = (ff, 2)
        elif pc == "p" and fr == 6 and tr == 4:
            nxt.ep = (ff, 5)
        else:
            nxt.ep = None
        nxt.white = not self.white
        return nxt

    def has_legal_ep(self) -> bool:
        if self.ep is None:
            return False
        ef, er = self.ep
        pr = er - 1 if self.white else er + 1
        pawn = "P" if self.white else "p"
        for df in (-1, 1):
            pf = ef + df
            if 0 <= pf < 8 and 0 <= pr < 8 and self.at(pf, pr) == pawn:
                nxt = self.apply_move(pf, pr, ef, er)
                if not nxt.in_check(self.white):
                    return True
        return False

    def to_epd(self) -> str:
        rows: list[str] = []
        for r in range(7, -1, -1):
            empty = 0
            s = ""
            for f in range(8):
                pc = self.at(f, r)
                if pc == ".":
                    empty += 1
                else:
                    if empty:
                        s += str(empty)
                        empty = 0
                    s += pc
            if empty:
                s += str(empty)
            rows.append(s)
        side = "w" if self.white else "b"
        c_str = "".join(ch for ch, ok in zip("KQkq", self.castling, strict=True) if ok) or "-"
        ep_str = sq_name(self.ep[0], self.ep[1]) if (self.ep is not None and self.has_legal_ep()) else "-"
        return f"{'/'.join(rows)} {side} {c_str} {ep_str}"

    def pseudo_moves(self) -> list[tuple[int, int, int, int, str]]:
        moves: list[tuple[int, int, int, int, str]] = []
        w = self.white
        for r in range(8):
            for f in range(8):
                pc = self.at(f, r)
                if pc == "." or (pc.isupper() != w):
                    continue
                up = pc.upper()
                if up == "P":
                    dr = 1 if w else -1
                    start_r = 1 if w else 6
                    promo_r = 7 if w else 0
                    nr = r + dr
                    if 0 <= nr < 8 and self.at(f, nr) == ".":
                        if nr == promo_r:
                            for pr in ("q", "r", "b", "n"):
                                moves.append((f, r, f, nr, pr))
                        else:
                            moves.append((f, r, f, nr, ""))
                            if r == start_r and self.at(f, r + 2 * dr) == ".":
                                moves.append((f, r, f, r + 2 * dr, ""))
                    for df in (-1, 1):
                        nf = f + df
                        if 0 <= nf < 8 and 0 <= nr < 8:
                            dst = self.at(nf, nr)
                            is_cap = (dst != "." and dst.isupper() != w) or self.ep == (nf, nr)
                            if is_cap:
                                if nr == promo_r:
                                    for pr in ("q", "r", "b", "n"):
                                        moves.append((f, r, nf, nr, pr))
                                else:
                                    moves.append((f, r, nf, nr, ""))
                elif up == "N":
                    for df, dr in ((1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1)):
                        nf, nr = f + df, r + dr
                        if 0 <= nf < 8 and 0 <= nr < 8:
                            dst = self.at(nf, nr)
                            if dst == "." or dst.isupper() != w:
                                moves.append((f, r, nf, nr, ""))
                elif up == "K":
                    for df in (-1, 0, 1):
                        for dr in (-1, 0, 1):
                            if df == 0 and dr == 0:
                                continue
                            nf, nr = f + df, r + dr
                            if 0 <= nf < 8 and 0 <= nr < 8:
                                dst = self.at(nf, nr)
                                if dst == "." or dst.isupper() != w:
                                    moves.append((f, r, nf, nr, ""))
                    cr = 0 if w else 7
                    if (f, r) == (4, cr) and not self.in_check(w):
                        ks = self.castling[0] if w else self.castling[2]
                        qs = self.castling[1] if w else self.castling[3]
                        if (
                            ks
                            and self.at(5, cr) == "."
                            and self.at(6, cr) == "."
                            and not self.is_attacked(5, cr, not w)
                            and not self.is_attacked(6, cr, not w)
                        ):
                            moves.append((4, cr, 6, cr, ""))
                        if (
                            qs
                            and self.at(3, cr) == "."
                            and self.at(2, cr) == "."
                            and self.at(1, cr) == "."
                            and not self.is_attacked(3, cr, not w)
                            and not self.is_attacked(2, cr, not w)
                        ):
                            moves.append((4, cr, 2, cr, ""))
                else:
                    dirs: list[tuple[int, int]] = []
                    if up in ("R", "Q"):
                        dirs.extend(((1, 0), (-1, 0), (0, 1), (0, -1)))
                    if up in ("B", "Q"):
                        dirs.extend(((1, 1), (-1, 1), (1, -1), (-1, -1)))
                    for df, dr in dirs:
                        nf, nr = f + df, r + dr
                        while 0 <= nf < 8 and 0 <= nr < 8:
                            dst = self.at(nf, nr)
                            if dst == ".":
                                moves.append((f, r, nf, nr, ""))
                            else:
                                if dst.isupper() != w:
                                    moves.append((f, r, nf, nr, ""))
                                break
                            nf += df
                            nr += dr
        return moves

    def parse_san(self, san: str) -> tuple[int, int, int, int, str]:
        s = san.rstrip("+#!?")
        if s in ("O-O", "0-0"):
            r = 0 if self.white else 7
            return (4, r, 6, r, "")
        if s in ("O-O-O", "0-0-0"):
            r = 0 if self.white else 7
            return (4, r, 2, r, "")
        promo = ""
        if "=" in s:
            s, p = s.split("=", 1)
            promo = p.lower()
        piece = "P"
        if s and s[0] in "NBRQK":
            piece = s[0]
            s = s[1:]
        s = s.replace("x", "")
        tf = FILES_STR.index(s[-2])
        tr = RANKS_STR.index(s[-1])
        disamb = s[:-2]
        df_req = FILES_STR.index(disamb[0]) if disamb and disamb[0] in FILES_STR else -1
        dr_req = RANKS_STR.index(disamb[-1]) if disamb and disamb[-1] in RANKS_STR else -1
        if len(disamb) == 1 and disamb[0] in RANKS_STR:
            df_req = -1
        for ff, fr, mtf, mtr, mp in self.pseudo_moves():
            if mtf != tf or mtr != tr or mp != promo:
                continue
            if self.at(ff, fr).upper() != piece:
                continue
            if df_req != -1 and ff != df_req:
                continue
            if dr_req != -1 and fr != dr_req:
                continue
            nxt = self.apply_move(ff, fr, mtf, mtr, mp)
            if not nxt.in_check(self.white):
                return (ff, fr, mtf, mtr, mp)
        raise ValueError(f"Could not resolve SAN {san!r} in {self.to_epd()}")


def generate_edges() -> list[tuple[str, str]]:
    edges: set[tuple[str, str]] = set()
    token_re = re.compile(r"\d+\.+")
    for fname in FILES:
        url = f"{BASE_URL}/{fname}"
        with urllib.request.urlopen(url, timeout=20) as resp:
            text = resp.read().decode("utf-8")
        for line in text.splitlines()[1:]:
            cols = line.split("\t")
            if len(cols) < 3:
                continue
            pgn = cols[2].strip()
            pos = Pos()
            for tok in pgn.split():
                if token_re.fullmatch(tok):
                    continue
                parent_epd = pos.to_epd()
                ff, fr, tf, tr, promo = pos.parse_san(tok)
                uci = sq_name(ff, fr) + sq_name(tf, tr) + promo
                edges.add((parent_epd, uci))
                pos = pos.apply_move(ff, fr, tf, tr, promo)
    return sorted(edges)


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate or verify assets/openings/edges.tsv")
    ap.add_argument("--check", action="store_true", help="Verify assets/openings/edges.tsv exists and is well-formed")
    args = ap.parse_args()
    if args.check:
        if not OUT_PATH.is_file():
            print(f"FAIL: missing {OUT_PATH.relative_to(ROOT)}", file=sys.stderr)
            return 1
        lines = OUT_PATH.read_text(encoding="utf-8").splitlines()
        if len(lines) < 5000 or not lines[0].startswith("# version=1 commit="):
            print(f"FAIL: {OUT_PATH.relative_to(ROOT)} malformed ({len(lines)} lines)", file=sys.stderr)
            return 1
        print(f"OK: {OUT_PATH.relative_to(ROOT)} valid ({len(lines) - 2} opening edges)")
        return 0

    edges = generate_edges()
    body = HEADER + "".join(f"{epd}\t{uci}\n" for epd, uci in edges)
    OUT_PATH.write_text(body, encoding="utf-8")
    print(f"Wrote {OUT_PATH.relative_to(ROOT)} ({len(edges)} opening edges)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
