#!/usr/bin/env python3
"""Deterministic, stdlib-only Radix-style 5-Section Design System Review Site Generator.

Generates `vrt-out/review/`:
  - index.html      (5 sections: Foundations, Components, Screens, Platform Goldens, Visual Diff)
  - api/catalog.json (machine-readable design system, renderer env & component catalog)
  - llms.txt        (concise AI-agent design system summary)
  - diff.json / diff.html / diff/*.png (perceptual pixel diff when --baseline is supplied)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

CHROME_THEMES: list[dict[str, Any]] = [
    {"id": "green", "name": "Tournament Green", "dark_accent": "#047857", "light_accent": "#047857", "dark_bg": "#0F1112", "dark_surface": "#171A1C", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "ruby", "name": "Obsidian Ruby", "dark_accent": "#E11D48", "light_accent": "#BE123C", "dark_bg": "#0C0D10", "dark_surface": "#14161B", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "slate", "name": "Midnight Slate", "dark_accent": "#4F46E5", "light_accent": "#4338CA", "dark_bg": "#0B0E14", "dark_surface": "#131822", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "walnut", "name": "Warm Walnut", "dark_accent": "#C2410C", "light_accent": "#9A3412", "dark_bg": "#11100F", "dark_surface": "#1A1817", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "indigo", "name": "Radiant Indigo", "dark_accent": "#6D28D9", "light_accent": "#6D28D9", "dark_bg": "#0D0D14", "dark_surface": "#151521", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
]


def srgb_linear(c8: int) -> float:
    s = c8 / 255.0
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def wcag_contrast(fg_hex: str, bg_hex: str) -> float:
    def lum(hx: str) -> float:
        h = hx.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return 0.2126 * srgb_linear(r) + 0.7152 * srgb_linear(g) + 0.0722 * srgb_linear(b)

    l1, l2 = lum(fg_hex), lum(bg_hex)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png_rgb(path: Path) -> tuple[int, int, bytes] | None:
    """Stdlib-only PNG decoder returning (w, h, tightly packed RGB bytes) for 8-bit RGB/RGBA PNGs."""
    data = path.read_bytes()
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    w = h = bit_depth = color_type = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(data):
        clen, ctype = struct.unpack_from(">I4s", data, pos)
        cdata = data[pos + 8 : pos + 8 + clen]
        pos += 12 + clen
        if ctype == b"IHDR" and clen >= 13:
            w, h, bit_depth, color_type = struct.unpack_from(">IIBB", cdata, 0)
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break
    if w <= 0 or h <= 0 or bit_depth != 8 or color_type not in (2, 6):
        return None
    bpp = 4 if color_type == 6 else 3
    stride = w * bpp
    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error:
        return None
    if len(raw) < h * (stride + 1):
        return None
    prev = bytearray(stride)
    rgb = bytearray(w * h * 3)
    src = 0
    dst = 0
    for _ in range(h):
        ftype = raw[src]
        src += 1
        row = bytearray(raw[src : src + stride])
        src += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(left, up, ul)) & 0xFF
        if bpp == 3:
            rgb[dst : dst + stride] = row
            dst += stride
        else:
            row_rgb_len = w * 3
            rgb[dst : dst + row_rgb_len : 3] = row[0::4]
            rgb[dst + 1 : dst + row_rgb_len : 3] = row[1::4]
            rgb[dst + 2 : dst + row_rgb_len : 3] = row[2::4]
            dst += row_rgb_len
        prev = row
    return (w, h, bytes(rgb))


def encode_png_rgb(path: Path, w: int, h: int, rgb: bytes) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I4s", len(payload), tag) + payload + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = w * 3
    for y in range(h):
        raw_rows.append(0)
        raw_rows.extend(rgb[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw_rows), 6)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def inspect_app_interior(
    path: Path,
    platform: str = "generic",
    decoded: tuple[int, int, bytes] | None = None,
) -> dict[str, Any]:
    """Masks OS system bars/cutouts and checks app-interior color diversity, letterboxing, and hash."""
    dec = decoded if decoded is not None else decode_png_rgb(path)
    if dec is None:
        return {
            "ok": False,
            "reason": "decode_failed",
            "distinct_colors": 0,
            "letterbox_ratio": 1.0,
            "interior_sha256": "",
        }
    w, h, rgb = dec
    is_mobile = any(k in platform for k in ("android", "ios"))
    if is_mobile:
        if h >= w:
            y0, y1 = int(h * 0.07), int(h * 0.93)
            x0, x1 = int(w * 0.02), int(w * 0.98)
        else:
            y0, y1 = int(h * 0.08), int(h * 0.92)
            x0, x1 = int(w * 0.06), int(w * 0.94)
    else:
        y0, y1 = 0, h
        x0, x1 = 0, w
    y0, y1 = max(0, y0), max(y0 + 1, min(h, y1))
    x0, x1 = max(0, x0), max(x0 + 1, min(w, x1))
    iw = x1 - x0
    ih = y1 - y0

    h_sha = hashlib.sha256()
    seen: set[tuple[int, int, int]] = set()
    near_black_rows = 0
    row_stride = w * 3
    sample_x_step = max(1, iw // 64)
    sample_y_step = max(1, ih // 96)

    for y in range(y0, y1, sample_y_step):
        row_off = y * row_stride
        h_sha.update(rgb[row_off + x0 * 3 : row_off + x1 * 3])
        row_black = 0
        row_total = 0
        for x in range(x0, x1, sample_x_step):
            off = row_off + x * 3
            r, g, b = rgb[off], rgb[off + 1], rgb[off + 2]
            if len(seen) < 64:
                seen.add((r, g, b))
            if r < 6 and g < 6 and b < 6:
                row_black += 1
            row_total += 1
        if row_total > 0 and (row_black / row_total) >= 0.98:
            near_black_rows += 1

    sampled_rows = max(1, len(range(y0, y1, sample_y_step)))
    letterbox_ratio = near_black_rows / sampled_rows
    ok = len(seen) >= 8 and letterbox_ratio <= 0.15
    reason = ""
    if len(seen) < 8:
        reason = f"uniform_app_interior(colors={len(seen)})"
    elif letterbox_ratio > 0.15:
        reason = f"black_letterbox(ratio={letterbox_ratio:.2f})"
    return {
        "ok": ok,
        "reason": reason,
        "distinct_colors": len(seen),
        "letterbox_ratio": round(letterbox_ratio, 4),
        "interior_sha256": h_sha.hexdigest(),
    }


def check_non_blank_png(path: Path, decoded: tuple[int, int, bytes] | None = None) -> bool:
    """Returns True if PNG decodes and has a non-uniform, non-letterboxed app interior."""
    return bool(inspect_app_interior(path, "generic", decoded=decoded)["ok"])


def _check_manifest_png_task(item: tuple[str, str]) -> tuple[str, str]:
    """Top-level worker for checking a manifest PNG (returns ('ok'|'missing'|'blank', id))."""
    row_id, path_str = item
    p = Path(path_str)
    if not p.is_file():
        return ("missing", row_id)
    if not check_non_blank_png(p):
        return ("blank", row_id)
    return ("ok", row_id)


def _inspect_platform_png_task(item: tuple[str, str, str]) -> tuple[dict[str, Any], str | None]:
    """Top-level worker decoding each platform golden PNG once for dims, blank check, motion variation, and SHA-256."""
    plat_name, src_str, dst_str = item
    png = Path(src_str)
    dst = Path(dst_str)
    shutil.copy2(png, dst)
    decoded = decode_png_rgb(png)
    w, h = (decoded[0], decoded[1]) if decoded is not None else (0, 0)
    blank_reason: str | None = None
    if not check_non_blank_png(png, decoded=decoded):
        blank_reason = f"{plat_name}/{png.stem}"
    elif plat_name == "motion-l1-gpu" and decoded is not None and w >= 5 and h > 0:
        rgb_bytes = decoded[2]
        tile_w = w // 5
        tile_hashes: set[bytes] = set()
        for t_idx in range(5):
            x0 = t_idx * tile_w
            h_slice = hashlib.sha256()
            for y_row in range(0, h, max(1, h // 64)):
                row_off = (y_row * w + x0) * 3
                h_slice.update(rgb_bytes[row_off : row_off + tile_w * 3])
            tile_hashes.add(h_slice.digest())
        if len(tile_hashes) < 2:
            blank_reason = f"{plat_name}/{png.stem}:static_filmstrip"
    entry: dict[str, Any] = {
        "name": png.stem,
        "file": png.name,
        "rel_path": f"platforms/{plat_name}/{png.name}",
        "width": w,
        "height": h,
        "sha256": sha256_file(png),
    }
    return (entry, blank_reason)


def perceptual_compare_png(head_png: Path, base_png: Path, diff_out: Path | None) -> dict[str, Any]:
    """Per-pixel max-channel delta + changed-pixel fraction + MAE with optional amplified diff PNG."""
    h_dec = decode_png_rgb(head_png)
    b_dec = decode_png_rgb(base_png)
    if h_dec is None or b_dec is None:
        return {"status": "changed", "reason": "decode_failed", "max_delta": 255, "diff_pct": 1.0, "mae": 255.0}
    hw, hh, hrgb = h_dec
    bw, bh, brgb = b_dec
    if hw != bw or hh != bh:
        return {"status": "changed", "reason": f"dim_mismatch_{bw}x{bh}_vs_{hw}x{hh}", "max_delta": 255, "diff_pct": 1.0, "mae": 255.0}
    total_px = hw * hh
    max_delta = 0
    diff_px = 0
    abs_sum = 0
    diff_buf = bytearray(len(hrgb)) if diff_out is not None else None
    for i in range(0, len(hrgb), 3):
        dr = abs(hrgb[i] - brgb[i])
        dg = abs(hrgb[i + 1] - brgb[i + 1])
        db = abs(hrgb[i + 2] - brgb[i + 2])
        md = dr if dr >= dg and dr >= db else (dg if dg >= db else db)
        if md > max_delta:
            max_delta = md
        if md > 2:
            diff_px += 1
        abs_sum += dr + dg + db
        if diff_buf is not None:
            if md > 2:
                amp = min(255, md * 6)
                diff_buf[i] = min(255, 80 + amp)
                diff_buf[i + 1] = 20
                diff_buf[i + 2] = min(255, 60 + amp)
            else:
                diff_buf[i] = hrgb[i] >> 2
                diff_buf[i + 1] = hrgb[i + 1] >> 2
                diff_buf[i + 2] = hrgb[i + 2] >> 2
    diff_pct = (diff_px / total_px) if total_px > 0 else 0.0
    mae = (abs_sum / (total_px * 3.0)) if total_px > 0 else 0.0
    if max_delta <= 2 and diff_pct < 0.0005:
        status = "unchanged"
    elif max_delta <= 8 and diff_pct < 0.005:
        status = "minor_drift"
    else:
        status = "changed"
    if status != "unchanged" and diff_out is not None and diff_buf is not None:
        encode_png_rgb(diff_out, hw, hh, bytes(diff_buf))
    return {
        "status": status,
        "max_delta": max_delta,
        "diff_pct": round(diff_pct * 100.0, 4),
        "mae": round(mae, 3),
    }


def detect_renderer_env() -> dict[str, str]:
    def _cmd(args: list[str]) -> str:
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=3, check=False)
            return res.stdout.strip() if res.returncode == 0 else ""
        except Exception:
            return ""

    return {
        "mesa_vulkan": _cmd(["dpkg-query", "-W", "-f=${Version}", "mesa-vulkan-drivers"]),
        "freetype": _cmd(["pkg-config", "--modversion", "freetype2"]),
        "harfbuzz": _cmd(["pkg-config", "--modversion", "harfbuzz"]),
    }


def load_manifest(comp_dir: Path) -> list[dict[str, Any]]:
    mf = comp_dir / "manifest.jsonl"
    if not mf.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in mf.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item: dict[str, Any] = json.loads(line)
        png_file = comp_dir / str(item.get("png", ""))
        item["sha256"] = sha256_file(png_file) if png_file.is_file() else ""
        item["_png_path"] = str(png_file) if png_file.is_file() else ""
        rows.append(item)
    return rows


def discover_screen_states() -> list[dict[str, str]]:
    states_file = ROOT / "pkg/ui_harness/src/states.blood"
    if not states_file.is_file():
        return []
    text = states_file.read_text(encoding="utf-8")
    out: list[dict[str, str]] = []
    for m in re.finditer(r'id:\s*"([^"]+)",\s*\n\s*label:\s*"([^"]+)",\s*\n\s*group:\s*"([^"]+)"', text):
        out.append({"id": m.group(1), "label": m.group(2), "group": m.group(3)})
    return out


def compute_diff(
    head_rows: list[dict[str, Any]],
    base_rows: list[dict[str, Any]],
    diff_dir: Path | None = None,
) -> dict[str, Any]:
    base_map = {str(r["id"]): r for r in base_rows}
    head_map = {str(r["id"]): r for r in head_rows}
    changed: list[str] = []
    minor_drift: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    details: dict[str, Any] = {}
    unchanged = 0
    for sid, hrow in sorted(head_map.items()):
        if sid not in base_map:
            added.append(sid)
            continue
        brow = base_map[sid]
        if str(brow.get("sha256", "")) == str(hrow.get("sha256", "")) and hrow.get("sha256"):
            unchanged += 1
            continue
        hp = Path(str(hrow.get("_png_path", "")))
        bp = Path(str(brow.get("_png_path", "")))
        if hp.is_file() and bp.is_file():
            out_png = (diff_dir / f"{sid}.png") if diff_dir is not None else None
            metrics = perceptual_compare_png(hp, bp, out_png)
            if metrics["status"] == "unchanged":
                unchanged += 1
            elif metrics["status"] == "minor_drift":
                minor_drift.append(sid)
                details[sid] = metrics
            else:
                changed.append(sid)
                details[sid] = metrics
        else:
            changed.append(sid)
    for sid in sorted(base_map):
        if sid not in head_map:
            removed.append(sid)
    return {
        "total": len(head_map),
        "unchanged": unchanged,
        "minor_drift": minor_drift,
        "changed": changed,
        "added": added,
        "removed": removed,
        "details": details,
    }


def build_foundations_html() -> str:
    cards: list[str] = []
    for th in CHROME_THEMES:
        da = wcag_contrast("#FFFFFF", str(th["dark_accent"]))
        la = wcag_contrast("#FFFFFF", str(th["light_accent"]))
        dt = wcag_contrast("#F3F4F6", str(th["dark_surface"]))
        lt = wcag_contrast("#1C1B1A", str(th["light_surface"]))
        cards.append(
            f'<div class="card">'
            f'<h3>{html.escape(str(th["name"]))} <code>{th["id"]}</code></h3>'
            f'<div class="swatches">'
            f'<span class="sw" style="background:{th["dark_accent"]}">Dark Accent {da}:1</span>'
            f'<span class="sw" style="background:{th["light_accent"]}">Light Accent {la}:1</span>'
            f'<span class="sw" style="background:{th["dark_surface"]};color:#F3F4F6">Dark L1 {dt}:1</span>'
            f'<span class="sw" style="background:{th["light_surface"]};color:#1C1B1A;border:1px solid #d5d0c6">Light L1 {lt}:1</span>'
            f"</div></div>"
        )
    return "\n".join(cards)


def build_components_html(rows: list[dict[str, Any]], has_pngs: bool) -> str:
    if not rows:
        return '<p class="muted">No component manifest found. Run <code>./scripts/verify.sh --visual</code> to render 1:1 GPU specimens.</p>'
    cards: list[str] = []
    for r in rows:
        sid = html.escape(str(r["id"]))
        story_id = html.escape(str(r["story_id"]))
        title = html.escape(str(r["title"]))
        grp = html.escape(str(r["group"]))
        theme = html.escape(str(r["theme"]))
        mode = html.escape(str(r["mode"]))
        dens = html.escape(str(r["density"]))
        png = html.escape(str(r.get("png", "")))
        w_dp = int(r.get("w_dp", 0))
        h_dp = int(r.get("h_dp", 0))
        img_tag = (
            f'<img src="components/{png}" alt="{title}" width="{w_dp}" height="{h_dp}" loading="lazy" />'
            if has_pngs and r.get("gpu_rendered")
            else f'<div class="placeholder">{w_dp}x{h_dp} dp (metadata only)</div>'
        )
        cards.append(
            f'<article class="comp-card" data-group="{grp}" data-mode="{mode}" data-theme="{theme}" data-q="{(title + " " + sid + " " + grp + " " + theme).lower()}">'
            f'<div class="meta"><strong>{title}</strong><span>{grp} · {theme} · {mode} · {dens}</span></div>'
            f"{img_tag}"
            f'<div class="stats">quads={r.get("quads", 0)} · nodes={r.get("nodes", 0)} · a11y={r.get("a11y", 0)} · lint={r.get("lint_findings", 0)} · contrast={r.get("contrast_findings", 0)} · '
            f'<a href="jchess-storybook://{story_id}">Open Native</a></div>'
            f"</article>"
        )
    return "\n".join(cards)


def _strip_private(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]


def build_platform_goldens_html(platforms: dict[str, list[dict[str, Any]]]) -> str:
    if not platforms:
        return '<p class="muted">No live platform L2 captures attached to this build.</p>'
    blocks: list[str] = []
    for plat, items in platforms.items():
        cards: list[str] = []
        for it in items:
            rel = html.escape(str(it["rel_path"]))
            name = html.escape(str(it["name"]))
            w = int(it["width"])
            h = int(it["height"])
            cards.append(
                f'<article class="comp-card">'
                f'<div class="meta"><strong>{name}</strong><span>{w}×{h}px · {html.escape(plat)}</span></div>'
                f'<a href="{rel}"><img src="{rel}" loading="lazy" alt="{name}" /></a>'
                f"</article>"
            )
        blocks.append(
            f'<h3>{html.escape(plat)} ({len(items)} captures)</h3>'
            f'<div class="grid">{"".join(cards)}</div>'
        )
    return "\n".join(blocks)


def generate_site(
    comp_dir: Path | None,
    baseline_dir: Path | None,
    out_dir: Path,
    screens_dir: Path | None = None,
    screens_baseline_dir: Path | None = None,
    platform_dirs: dict[str, Path] | None = None,
    workers: int = 0,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "api").mkdir(parents=True, exist_ok=True)
    diff_dir = out_dir / "diff"
    eff_workers = workers if workers > 0 else min(4, os.cpu_count() or 1)

    rows = load_manifest(comp_dir) if comp_dir is not None else []
    base_rows = load_manifest(baseline_dir) if baseline_dir is not None else []
    screen_rows = load_manifest(screens_dir) if screens_dir is not None else []
    screen_base_rows = load_manifest(screens_baseline_dir) if screens_baseline_dir is not None else []
    screens = discover_screen_states()

    comp_diff = compute_diff(rows, base_rows, diff_dir)
    empty_diff: dict[str, Any] = {
        "total": 0,
        "unchanged": 0,
        "minor_drift": [],
        "changed": [],
        "added": [],
        "removed": [],
        "details": {},
    }
    screen_diff = compute_diff(screen_rows, screen_base_rows, diff_dir) if screen_rows else empty_diff

    blank_pngs: list[str] = []
    missing_pngs: list[str] = []
    manifest_tasks = [
        (str(r.get("id", Path(str(r.get("_png_path", ""))).name)), str(r.get("_png_path", "")))
        for r in rows + screen_rows
    ]
    if eff_workers > 1 and len(manifest_tasks) >= 4:
        with concurrent.futures.ProcessPoolExecutor(max_workers=eff_workers) as pool:
            check_results = list(pool.map(_check_manifest_png_task, manifest_tasks))
    else:
        check_results = [_check_manifest_png_task(t) for t in manifest_tasks]
    for status, row_id in check_results:
        if status == "missing":
            missing_pngs.append(row_id)
        elif status == "blank":
            blank_pngs.append(row_id)

    has_pngs = False
    if comp_dir is not None and comp_dir.is_dir():
        dst_comp = out_dir / "components"
        dst_comp.mkdir(parents=True, exist_ok=True)
        for p in sorted(comp_dir.glob("*.png")):
            shutil.copy2(p, dst_comp / p.name)
            has_pngs = True
        if (comp_dir / "manifest.jsonl").is_file():
            shutil.copy2(comp_dir / "manifest.jsonl", dst_comp / "manifest.jsonl")

    screen_grids: list[str] = []
    if screens_dir is not None and screens_dir.is_dir():
        dst_scr = out_dir / "screens"
        dst_scr.mkdir(parents=True, exist_ok=True)
        for p in sorted(screens_dir.glob("*.png")):
            shutil.copy2(p, dst_scr / p.name)
            if p.name in ("grid_portrait.png", "grid_wide.png"):
                screen_grids.append(p.name)
        if (screens_dir / "manifest.jsonl").is_file():
            shutil.copy2(screens_dir / "manifest.jsonl", dst_scr / "manifest.jsonl")

    platform_goldens: dict[str, list[dict[str, Any]]] = {}
    for plat_name, pdir in (platform_dirs or {}).items():
        if not pdir.is_dir():
            continue
        dst_plat = out_dir / "platforms" / plat_name
        dst_plat.mkdir(parents=True, exist_ok=True)
        plat_tasks = [
            (plat_name, str(png), str(dst_plat / png.name))
            for png in sorted(pdir.glob("*.png"))
        ]
        if eff_workers > 1 and len(plat_tasks) >= 4:
            with concurrent.futures.ProcessPoolExecutor(max_workers=eff_workers) as pool:
                plat_results = list(pool.map(_inspect_platform_png_task, plat_tasks))
        else:
            plat_results = [_inspect_platform_png_task(t) for t in plat_tasks]
        plat_items: list[dict[str, Any]] = []
        for entry, blank_reason in plat_results:
            if blank_reason is not None:
                blank_pngs.append(blank_reason)
            plat_items.append(entry)
        if plat_items:
            platform_goldens[plat_name] = plat_items

    renderer_env = detect_renderer_env()
    catalog: dict[str, Any] = {
        "schema_version": 3,
        "renderer_env": renderer_env,
        "themes": CHROME_THEMES,
        "metrics": {
            "touch": {"min_target_dp": 48, "row_height_dp": 48, "action_height_dp": 48},
            "pointer": {"min_target_dp": 36, "row_height_dp": 40, "action_height_dp": 38},
        },
        "components_count": len(rows),
        "screens_count": len(screens),
        "components": _strip_private(rows),
        "screens": screens,
        "screen_grids": screen_grids,
        "platform_goldens": platform_goldens,
        "diff": comp_diff,
        "screens_diff": screen_diff,
        "blank_pngs": blank_pngs,
        "missing_pngs": missing_pngs,
    }
    (out_dir / "api/catalog.json").write_text(json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / "diff.json").write_text(
        json.dumps({"renderer_env": renderer_env, "components": comp_diff, "screens": screen_diff, "blank_pngs": blank_pngs}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    plat_summary = ", ".join(f"{k}={len(v)}" for k, v in platform_goldens.items()) or "none"
    llms_lines = [
        "# JChess Design System (Blood 0.0.30 / ui_kit)",
        f"- Chrome Themes: {', '.join(str(t['id']) for t in CHROME_THEMES)} (Dark & Porcelain Light, WCAG 2.1 AA verified)",
        "- Touch Metrics: 48dp min target / 48dp row / 48dp action height",
        "- Pointer Metrics: 36dp min target / 40dp row / 38dp action height",
        f"- Component Specimens: {len(rows)}",
        f"- Screen States: {len(screens)} (grids: {', '.join(screen_grids) or 'none'})",
        f"- Platform Goldens (L2): {plat_summary}",
        f"- Perceptual Diff (Components): unchanged={comp_diff['unchanged']}, minor_drift={len(comp_diff['minor_drift'])}, changed={len(comp_diff['changed'])}, added={len(comp_diff['added'])}, removed={len(comp_diff['removed'])}",
        f"- Blank PNG Sanity Check: {'PASS (0 blank)' if not blank_pngs else f'FAIL ({len(blank_pngs)} blank)'}",
    ]
    if screen_diff is not None:
        llms_lines.append(
            f"- Perceptual Diff (L1 Screens): unchanged={screen_diff['unchanged']}, minor_drift={len(screen_diff['minor_drift'])}, changed={len(screen_diff['changed'])}"
        )
    (out_dir / "llms.txt").write_text("\n".join(llms_lines) + "\n", encoding="utf-8")

    grids_html = "".join(
        f'<div class="card"><strong>{html.escape(g)}</strong>'
        f'<a href="screens/{html.escape(g)}"><img src="screens/{html.escape(g)}" style="max-width:100%;height:auto;margin-top:8px;border-radius:8px" loading="lazy" /></a></div>'
        for g in screen_grids
    )
    screens_html = "\n".join(
        f'<li><code>{html.escape(s["id"])}</code> — {html.escape(s["label"])} <span class="tag">{html.escape(s["group"])}</span></li>'
        for s in screens
    )
    diff_imgs = ""
    for sid in comp_diff["changed"] + comp_diff["minor_drift"]:
        if (diff_dir / f"{sid}.png").is_file():
            det = comp_diff["details"].get(sid, {})
            diff_imgs += f'<div class="card"><strong>{html.escape(sid)}</strong> <span class="muted">max_delta={det.get("max_delta")} diff={det.get("diff_pct")}% mae={det.get("mae")}</span><img src="diff/{html.escape(sid)}.png" style="max-width:100%;height:auto;margin-top:8px;border-radius:8px" /></div>'
    scr_diff_line = ""
    if screen_diff is not None:
        scr_diff_line = (
            f"<p>L1 Screens: Total <strong>{screen_diff['total']}</strong> · Unchanged <strong>{screen_diff['unchanged']}</strong> · "
            f"Minor Drift <strong>{len(screen_diff['minor_drift'])}</strong> · Changed <strong>{len(screen_diff['changed'])}</strong></p>"
        )
    diff_html = (
        f"<p>Components: Total <strong>{comp_diff['total']}</strong> · Unchanged <strong>{comp_diff['unchanged']}</strong> · "
        f"Minor Drift <strong>{len(comp_diff['minor_drift'])}</strong> · Changed <strong>{len(comp_diff['changed'])}</strong> · "
        f"Added <strong>{len(comp_diff['added'])}</strong> · Removed <strong>{len(comp_diff['removed'])}</strong> · "
        f"Blank PNGs <strong>{len(blank_pngs)}</strong></p>"
        f"{scr_diff_line}"
        f'<div class="grid">{diff_imgs}</div>'
    )
    (out_dir / "diff.html").write_text(
        f"<!doctype html><meta charset=utf-8><title>JChess Visual Diff</title><body><h1>Visual Diff</h1>{diff_html}</body>\n",
        encoding="utf-8",
    )

    plat_count = sum(len(v) for v in platform_goldens.values())
    index_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>JChess Design System Review</title>
<style>
  :root {{ --bg:#0f1112; --surf:#171a1c; --surf2:#202427; --ink:#f3f4f6; --muted:#9ca3af; --acc:#047857; --bdr:#2e3438; }}
  body {{ margin:0; font:14px/1.5 system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--ink); }}
  header {{ position:sticky; top:0; z-index:10; background:var(--surf); border-bottom:1px solid var(--bdr); padding:12px 20px; display:flex; gap:16px; align-items:center; flex-wrap:wrap; }}
  header nav a {{ color:var(--ink); text-decoration:none; padding:6px 10px; border-radius:8px; background:var(--surf2); margin-right:6px; }}
  main {{ max-width:1280px; margin:0 auto; padding:20px; }}
  section {{ margin-bottom:40px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:16px; }}
  .card,.comp-card {{ background:var(--surf); border:1px solid var(--bdr); border-radius:12px; padding:14px; }}
  .comp-card img {{ display:block; max-width:100%; height:auto; border-radius:8px; margin:10px 0; border:1px solid var(--bdr); }}
  .swatches {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }}
  .sw {{ padding:6px 10px; border-radius:8px; font-size:12px; font-weight:600; color:#fff; }}
  .meta {{ display:flex; flex-direction:column; gap:2px; }}
  .meta span,.stats,.muted {{ color:var(--muted); font-size:12px; }}
  .stats a {{ color:#6ee7b7; text-decoration:none; }}
  .placeholder {{ padding:24px; text-align:center; background:var(--surf2); border-radius:8px; margin:10px 0; color:var(--muted); }}
  .filters {{ display:flex; gap:8px; margin-bottom:14px; flex-wrap:wrap; }}
  input,select {{ background:var(--surf2); color:var(--ink); border:1px solid var(--bdr); border-radius:8px; padding:6px 10px; }}
  .tag {{ background:var(--surf2); padding:2px 6px; border-radius:6px; font-size:11px; color:var(--muted); }}
</style>
</head>
<body>
<header>
  <strong>JChess Design System</strong>
  <nav>
    <a href="#foundations">1. Foundations</a>
    <a href="#components">2. Components ({len(rows)})</a>
    <a href="#screens">3. Screens ({len(screens)})</a>
    <a href="#platforms">4. Platform Goldens ({plat_count})</a>
    <a href="#diff">5. Visual Diff</a>
  </nav>
</header>
<main>
  <section id="foundations">
    <h2>1. Foundations (5 ChromeThemes × Dark/Light · WCAG 2.1 AA/AAA)</h2>
    <div class="grid">{build_foundations_html()}</div>
  </section>
  <section id="components">
    <h2>2. Components ({len(rows)} specimens)</h2>
    <div class="filters">
      <input id="q" type="search" placeholder="Filter components..." oninput="filterCards()" />
      <select id="mode" onchange="filterCards()"><option value="">All modes</option><option value="dark">Dark</option><option value="light">Light</option></select>
    </div>
    <div class="grid" id="comp-grid">{build_components_html(rows, has_pngs)}</div>
  </section>
  <section id="screens">
    <h2>3. Screens ({len(screens)} states)</h2>
    <div class="grid">{grids_html}</div>
    <ul>{screens_html}</ul>
  </section>
  <section id="platforms">
    <h2>4. Platform Goldens (L2 Real-App Captures · {plat_count} screens)</h2>
    {build_platform_goldens_html(platform_goldens)}
  </section>
  <section id="diff">
    <h2>5. Visual Diff</h2>
    {diff_html}
  </section>
</main>
<script>
function filterCards() {{
  const q = document.getElementById('q').value.toLowerCase();
  const m = document.getElementById('mode').value;
  for (const el of document.querySelectorAll('.comp-card')) {{
    const okQ = !q || el.dataset.q.includes(q);
    const okM = !m || el.dataset.mode === m;
    el.style.display = (okQ && okM) ? '' : 'none';
  }}
}}
</script>
</body>
</html>
"""
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    return catalog


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--components", type=Path, default=None, help="Directory containing manifest.jsonl and component PNGs")
    parser.add_argument("--baseline", type=Path, default=None, help="Optional baseline components dir for perceptual visual diff")
    parser.add_argument("--screens", type=Path, default=None, help="Optional screen VRT dir containing manifest.jsonl and PNGs")
    parser.add_argument("--screens-baseline", type=Path, default=None, help="Optional baseline screen VRT dir for perceptual diff")
    parser.add_argument(
        "--platform-goldens",
        action="append",
        default=[],
        help="Optional real-app L2 golden dir as name=path (repeatable)",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "vrt-out/review", help="Output directory for review site")
    parser.add_argument("--fail-on-diff", action="store_true", help="Exit non-zero if any perceptual 'changed' diffs or blank PNGs are found")
    parser.add_argument("--approved", action="store_true", help="Bypass --fail-on-diff (for PR label vrt-approved)")
    parser.add_argument("--require-nonempty", action="store_true", help="Exit non-zero if required component/screen manifests are missing or empty")
    parser.add_argument("--workers", type=int, default=0, help="Worker processes for PNG inspection (0=auto, max 4)")
    args = parser.parse_args(argv[1:])

    platform_dirs: dict[str, Path] = {}
    for spec in args.platform_goldens:
        if "=" in spec:
            k, v = spec.split("=", 1)
            if k.strip() and v.strip():
                platform_dirs[k.strip()] = Path(v.strip())

    cat = generate_site(
        args.components,
        args.baseline,
        args.out,
        args.screens,
        args.screens_baseline,
        platform_dirs,
        workers=args.workers,
    )
    comp_diff = cat["diff"]
    screens_diff = cat.get("screens_diff") or {"changed": [], "minor_drift": []}
    blank_pngs = cat["blank_pngs"]
    missing_pngs = cat.get("missing_pngs", [])
    print(
        f"OK: generated design review site at {args.out} "
        f"({cat['components_count']} component specimens, {cat['screens_count']} screens, "
        f"comp_changed={len(comp_diff['changed'])}, screen_changed={len(screens_diff['changed'])}, "
        f"minor_drift={len(comp_diff['minor_drift'])}, blank={len(blank_pngs)}, missing={len(missing_pngs)})"
    )
    if args.require_nonempty:
        if args.components is not None and cat["components_count"] == 0:
            print(f"FAIL: --components ({args.components}) yielded 0 specimens", file=sys.stderr)
            return 1
        if args.screens is not None and int(screens_diff.get("total", 0)) == 0:
            print(f"FAIL: --screens ({args.screens}) yielded 0 screen manifest entries", file=sys.stderr)
            return 1
    if missing_pngs:
        print(f"FAIL: manifest references missing PNG(s): {missing_pngs[:8]}", file=sys.stderr)
        return 1
    if blank_pngs:
        print(f"FAIL: blank/solid PNG(s) detected: {blank_pngs[:8]}", file=sys.stderr)
        return 1
    contrast_bad = [
        str(r.get("id", "?"))
        for r in cat.get("screens", [])
        if int(r.get("contrast_findings", 0)) > 0
    ]
    if args.fail_on_diff and not args.approved and contrast_bad:
        print(
            f"FAIL: contrast_findings > 0 on {len(contrast_bad)} screen(s): {contrast_bad[:8]}",
            file=sys.stderr,
        )
        return 1
    if args.fail_on_diff and not args.approved and (comp_diff["changed"] or screens_diff["changed"]):
        print(
            f"FAIL: perceptual visual diff detected {len(comp_diff['changed'])} changed component(s) and "
            f"{len(screens_diff['changed'])} changed screen(s) (add 'vrt-approved' label if intentional)",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
