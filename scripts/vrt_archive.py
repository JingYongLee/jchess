#!/usr/bin/env python3
"""Multi-version VRT archive builder, checkpoint restorer, and release packager.

Stdlib-only. Produces a data-only content-addressed VRT tree:
  <out>/versions.json
  <out>/v/<id>/manifest.json
  <out>/blobs/<lowercase-sha256>.png

Security invariants:
- Restores ONLY normalized JSON metadata and validated PNG blobs from prior
  trusted checkpoints (never HTML/CSS/JS/shell).
- Validates PNG magic + IHDR dimensions and exact SHA-256 digests.
- Enforces independent retention pools (max_main=8, max_releases=3) and a hard
  whole-site size budget (default 750 MiB = 786,432,000 bytes), trimming oldest
  main snapshots first while protecting latest.main and all retained releases.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
YIQ_THRESHOLD = 0.08
YIQ_MAX_DELTA = 35215.0 * YIQ_THRESHOLD * YIQ_THRESHOLD
DEFAULT_MAX_MAIN = 8
DEFAULT_MAX_RELEASES = 3
DEFAULT_MAX_SITE_BYTES = 786_432_000  # 750 MiB
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_PNG_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4096

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
MAIN_ID_RE = re.compile(r"^main-[0-9a-f]{12}$")
TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
REL_ID_RE = re.compile(r"^rel-v[0-9]+\.[0-9]+\.[0-9]+$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def canonical_json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_png_dimensions(data: bytes) -> tuple[int, int]:
    """Validate PNG signature + IHDR chunk and return (width, height)."""
    if len(data) < 24 or data[:8] != PNG_MAGIC:
        raise ValueError("invalid PNG magic header")
    ihdr_len, ihdr_tag = struct.unpack(">I4s", data[8:16])
    if ihdr_len != 13 or ihdr_tag != b"IHDR":
        raise ValueError("invalid PNG IHDR chunk")
    w, h = struct.unpack(">II", data[16:24])
    if w <= 0 or h <= 0 or w > 32768 or h > 32768:
        raise ValueError(f"out-of-range PNG dimensions: {w}x{h}")
    return w, h


def read_png_dimensions_file(path: Path) -> tuple[int, int]:
    with path.open("rb") as fh:
        head = fh.read(24)
    return read_png_dimensions(head)


def is_valid_version_id(vid: str) -> bool:
    return bool(MAIN_ID_RE.match(vid) or REL_ID_RE.match(vid))


def parse_pair_id(pair_id: str) -> tuple[str, str] | None:
    parts = pair_id.split("__")
    if len(parts) != 2:
        return None
    base_id, head_id = parts[0], parts[1]
    if base_id == head_id or not is_valid_version_id(base_id) or not is_valid_version_id(head_id):
        return None
    return base_id, head_id


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png_rgb_bytes(data: bytes) -> tuple[int, int, bytes] | None:
    """Stdlib-only PNG decoder returning (w, h, tightly packed RGB bytes) for 8-bit RGB/RGBA PNGs."""
    if len(data) < 33 or not data.startswith(PNG_MAGIC):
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


def interior_bounds(w: int, h: int, platform: str | None = None) -> tuple[int, int, int, int]:
    """Return (x0, y0, x1, y1) masked interior bounds matching gen_design_site.inspect_app_interior."""
    plat_l = (platform or "").lower()
    if any(k in plat_l for k in ("android", "ios")):
        if h >= w:
            y0, y1 = int(h * 0.07), int(h * 0.93)
            x0, x1 = int(w * 0.02), int(w * 0.98)
        else:
            y0, y1 = int(h * 0.08), int(h * 0.92)
            x0, x1 = int(w * 0.06), int(w * 0.94)
    else:
        x0, y0, x1, y1 = 0, 0, w, h
    y0 = max(0, y0)
    y1 = max(y0 + 1, min(h, y1))
    x0 = max(0, x0)
    x1 = max(x0 + 1, min(w, x1))
    return x0, y0, x1, y1


def compute_interior_sha256(w: int, h: int, rgb: bytes, platform: str | None = None) -> str:
    """Compute a full-row (no subsampling) SHA-256 digest over the masked RGB interior."""
    x0, y0, x1, y1 = interior_bounds(w, h, platform)
    hasher = hashlib.sha256()
    hasher.update(f"{x1 - x0}x{y1 - y0}\n".encode("ascii"))
    row_stride = w * 3
    x0_off = x0 * 3
    x1_off = x1 * 3
    mv = memoryview(rgb)
    for y in range(y0, y1):
        base = y * row_stride
        hasher.update(mv[base + x0_off : base + x1_off])
    return hasher.hexdigest()


def _yiq_delta(r1: int, g1: int, b1: int, r2: int, g2: int, b2: int) -> float:
    dr = r1 - r2
    dg = g1 - g2
    db = b1 - b2
    y = dr * 0.29889531 + dg * 0.58662247 + db * 0.11448223
    i = dr * 0.59597799 - dg * 0.27417610 - db * 0.32180189
    q = dr * 0.21147017 - dg * 0.52261711 + db * 0.31114694
    return 0.5053 * y * y + 0.299 * i * i + 0.1957 * q * q


def _has_many_siblings(rgb: bytes, x1: int, y1: int, w: int, h: int) -> bool:
    x_min = max(0, x1 - 1)
    y_min = max(0, y1 - 1)
    x_max = min(w - 1, x1 + 1)
    y_max = min(h - 1, y1 + 1)
    pos = (y1 * w + x1) * 3
    r0, g0, b0 = rgb[pos], rgb[pos + 1], rgb[pos + 2]
    zeroes = 1 if (x1 == x_min or x1 == x_max or y1 == y_min or y1 == y_max) else 0
    for y in range(y_min, y_max + 1):
        row_base = y * w * 3
        for x in range(x_min, x_max + 1):
            if x == x1 and y == y1:
                continue
            p = row_base + x * 3
            if rgb[p] == r0 and rgb[p + 1] == g0 and rgb[p + 2] == b0:
                zeroes += 1
                if zeroes > 2:
                    return True
    return False


def _is_antialiased(rgb1: bytes, x1: int, y1: int, w: int, h: int, rgb2: bytes) -> bool:
    x_min = max(0, x1 - 1)
    y_min = max(0, y1 - 1)
    x_max = min(w - 1, x1 + 1)
    y_max = min(h - 1, y1 + 1)
    pos = (y1 * w + x1) * 3
    r0, g0, b0 = rgb1[pos], rgb1[pos + 1], rgb1[pos + 2]
    zeroes = 1 if (x1 == x_min or x1 == x_max or y1 == y_min or y1 == y_max) else 0
    min_y = 0.0
    max_y = 0.0
    min_x = x1
    min_yy = y1
    max_x = x1
    max_yy = y1
    for y in range(y_min, y_max + 1):
        row_base = y * w * 3
        for x in range(x_min, x_max + 1):
            if x == x1 and y == y1:
                continue
            p = row_base + x * 3
            dr = rgb1[p] - r0
            dg = rgb1[p + 1] - g0
            db = rgb1[p + 2] - b0
            if dr == 0 and dg == 0 and db == 0:
                zeroes += 1
                if zeroes > 2:
                    return False
                continue
            yd = dr * 0.29889531 + dg * 0.58662247 + db * 0.11448223
            if yd < min_y:
                min_y = yd
                min_x = x
                min_yy = y
            elif yd > max_y:
                max_y = yd
                max_x = x
                max_yy = y
    if min_y == 0.0 or max_y == 0.0:
        return False
    return (
        (_has_many_siblings(rgb1, min_x, min_yy, w, h) and _has_many_siblings(rgb2, min_x, min_yy, w, h))
        or (_has_many_siblings(rgb1, max_x, max_yy, w, h) and _has_many_siblings(rgb2, max_x, max_yy, w, h))
    )


def perceptual_diff_rgb(
    w: int,
    h: int,
    rgb1: bytes,
    rgb2: bytes,
    *,
    platform: str | None = None,
    threshold: float = YIQ_THRESHOLD,
) -> dict[str, Any]:
    """Run pixelmatch-style YIQ + 3x3 AA neighbor diff over the masked RGB interior."""
    x0, y0, x1, y1 = interior_bounds(w, h, platform)
    max_delta = 35215.0 * threshold * threshold
    total_px = max(1, (x1 - x0) * (y1 - y0))
    visual_px = 0
    aa_px = 0
    max_yiq = 0.0
    row_stride = w * 3
    x0_off = x0 * 3
    x1_off = x1 * 3
    mv1 = memoryview(rgb1)
    mv2 = memoryview(rgb2)

    for y in range(y0, y1):
        base = y * row_stride
        if mv1[base + x0_off : base + x1_off] == mv2[base + x0_off : base + x1_off]:
            continue
        for x in range(x0, x1):
            p = base + x * 3
            r1, g1, b1 = rgb1[p], rgb1[p + 1], rgb1[p + 2]
            r2, g2, b2 = rgb2[p], rgb2[p + 1], rgb2[p + 2]
            if r1 == r2 and g1 == g2 and b1 == b2:
                continue
            delta = _yiq_delta(r1, g1, b1, r2, g2, b2)
            if delta > max_yiq:
                max_yiq = delta
            if delta > max_delta:
                if _is_antialiased(rgb1, x, y, w, h, rgb2) or _is_antialiased(rgb2, x, y, w, h, rgb1):
                    aa_px += 1
                else:
                    visual_px += 1
            else:
                aa_px += 1

    return {
        "verdict": "visual" if visual_px > 0 else "subpixel",
        "visual_px": visual_px,
        "aa_px": aa_px,
        "visual_pct": round((100.0 * visual_px) / total_px, 4),
        "max_yiq": round(max_yiq, 2),
    }


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        obj = json.loads(s)
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno}: expected JSON object")
        rows.append(obj)
    return rows


def _ingest_png(src: Path, blobs_dir: Path, *, platform: str | None = None) -> tuple[str, str, int, int, int]:
    """Validate PNG, copy into content-addressed blobs_dir, return (sha256, interior_sha256, w, h, nbytes)."""
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"PNG source is missing or symlink: {src}")
    data = src.read_bytes()
    if len(data) > MAX_PNG_BYTES:
        raise ValueError(f"PNG exceeds max size ({len(data)} > {MAX_PNG_BYTES}): {src}")
    w, h = read_png_dimensions(data)
    digest = sha256_bytes(data)
    dec = decode_png_rgb_bytes(data)
    interior_digest = compute_interior_sha256(dec[0], dec[1], dec[2], platform=platform) if dec is not None else digest
    dst = blobs_dir / f"{digest}.png"
    if not dst.exists():
        blobs_dir.mkdir(parents=True, exist_ok=True)
        tmp = blobs_dir / f".{digest}.tmp.{os.getpid()}"
        tmp.write_bytes(data)
        os.replace(tmp, dst)
    return digest, interior_digest, w, h, len(data)


def ingest_ui_review_site(
    review_dir: Path,
    archive_dir: Path,
    *,
    kind: str,
    commit: str,
    captured_at: str,
    run_id: int,
    run_attempt: int,
    tag: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ingest a `gen_design_site.py` output directory into `archive_dir/blobs/` and build manifest."""
    if kind not in ("main", "release"):
        raise ValueError(f"invalid kind: {kind}")
    commit_l = commit.strip().lower()
    if not COMMIT_RE.match(commit_l):
        raise ValueError(f"invalid 40-hex commit SHA: {commit!r}")
    if kind == "release":
        if not tag or not TAG_RE.match(tag):
            raise ValueError(f"release snapshot requires valid tag vX.Y.Z, got {tag!r}")
        vid = f"rel-{tag}"
    else:
        tag = None
        vid = f"main-{commit_l[:12]}"

    blobs_dir = archive_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)

    # Load snapshot's own api/catalog.json for historical labels/groups (never re-read checkout).
    catalog_path = review_dir / "api" / "catalog.json"
    if not catalog_path.is_file():
        raise ValueError(f"missing snapshot api/catalog.json in {review_dir}")
    catalog: dict[str, Any] = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(catalog, dict):
        raise ValueError("api/catalog.json must be a JSON object")

    screen_meta_by_id: dict[str, dict[str, Any]] = {}
    for row in catalog.get("screens", []):
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            screen_meta_by_id[row["id"]] = row

    comp_meta_by_id: dict[str, dict[str, Any]] = {}
    for row in catalog.get("components", []):
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            comp_meta_by_id[row["id"]] = row

    # 1. Screens (from snapshot's own screens/manifest.jsonl joined with snapshot's api/catalog.json)
    screens_out: dict[str, dict[str, Any]] = {}
    screens_manifest = review_dir / "screens" / "manifest.jsonl"
    for row in _load_jsonl(screens_manifest):
        sid = str(row.get("id", "")).strip()
        if not sid:
            continue
        if sid in screens_out:
            raise ValueError(f"duplicate screen id in manifest: {sid}")
        png_rel = str(row.get("png", "")).strip()
        png_path = (review_dir / "screens" / png_rel) if png_rel else (review_dir / "screens" / f"{sid}.png")
        if not png_path.is_file():
            png_path = review_dir / png_rel
        digest, interior_digest, w, h, nbytes = _ingest_png(png_path, blobs_dir)
        meta = screen_meta_by_id.get(sid, {})
        label = str(meta.get("label") or row.get("label") or sid)
        group = str(meta.get("group") or row.get("group") or "Screens")
        screens_out[sid] = {
            "key": f"screens:{sid}",
            "id": sid,
            "label": label,
            "group": group,
            "width": w,
            "height": h,
            "sha256": digest,
            "interior_sha256": interior_digest,
            "bytes": nbytes,
        }

    # 2. Components (from snapshot's own components/manifest.jsonl)
    components_out: dict[str, dict[str, Any]] = {}
    comps_manifest = review_dir / "components" / "manifest.jsonl"
    for row in _load_jsonl(comps_manifest):
        cid = str(row.get("id", "")).strip()
        if not cid:
            continue
        if cid in components_out:
            raise ValueError(f"duplicate component id in manifest: {cid}")
        png_rel = str(row.get("png", "")).strip()
        png_path = (review_dir / "components" / png_rel) if png_rel else (review_dir / "components" / f"{cid}.png")
        if not png_path.is_file():
            png_path = review_dir / png_rel
        digest, interior_digest, w, h, nbytes = _ingest_png(png_path, blobs_dir)
        meta = comp_meta_by_id.get(cid, {})
        label = str(meta.get("label") or row.get("label") or cid)
        group = str(meta.get("group") or row.get("group") or "Components")
        components_out[cid] = {
            "key": f"components:{cid}",
            "id": cid,
            "label": label,
            "group": group,
            "width": w,
            "height": h,
            "sha256": digest,
            "interior_sha256": interior_digest,
            "bytes": nbytes,
        }

    # 3. Platform goldens (from snapshot's own api/catalog.json platform_goldens)
    platforms_out: dict[str, dict[str, Any]] = {}
    platform_counts: dict[str, int] = {}
    pg_raw = catalog.get("platform_goldens", {})
    if isinstance(pg_raw, dict):
        for plat_name in sorted(pg_raw.keys()):
            items = pg_raw[plat_name]
            if not isinstance(items, list):
                continue
            count = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("name") or item.get("id") or "").strip()
                if not item_id:
                    continue
                rel_path = str(item.get("rel_path") or item.get("png") or "").strip()
                if not rel_path:
                    continue
                png_path = review_dir / rel_path
                if not png_path.is_file():
                    raise ValueError(f"missing platform golden PNG: {png_path}")
                digest, interior_digest, w, h, nbytes = _ingest_png(png_path, blobs_dir, platform=plat_name)
                qkey = f"{plat_name}:{item_id}"
                if qkey in platforms_out:
                    raise ValueError(f"duplicate platform golden key: {qkey}")
                platforms_out[qkey] = {
                    "key": f"platforms:{qkey}",
                    "platform": plat_name,
                    "id": item_id,
                    "label": str(item.get("label") or item_id),
                    "group": plat_name,
                    "width": w,
                    "height": h,
                    "sha256": digest,
                    "interior_sha256": interior_digest,
                    "bytes": nbytes,
                }
                count += 1
            platform_counts[plat_name] = count

    # 4. Grids (stored separately, excluded from pixel-diff comparison set)
    grids_out: dict[str, dict[str, Any]] = {}
    for gname in ("grid_wide.png", "grid_portrait.png"):
        gpath = review_dir / "screens" / gname
        if gpath.is_file():
            digest, _interior_digest, w, h, nbytes = _ingest_png(gpath, blobs_dir)
            grids_out[gname.removesuffix(".png")] = {
                "sha256": digest,
                "width": w,
                "height": h,
                "bytes": nbytes,
            }

    if not screens_out and not components_out and not platforms_out:
        raise ValueError(f"refusing to ingest empty review site: {review_dir}")

    coverage = {
        "screens": len(screens_out),
        "components": len(components_out),
        "platforms": platform_counts,
    }
    version_meta: dict[str, Any] = {
        "id": vid,
        "kind": kind,
        "commit": commit_l,
        "tag": tag,
        "captured_at": captured_at,
        "run_id": int(run_id),
        "run_attempt": int(run_attempt),
        "coverage": coverage,
    }
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "version": version_meta,
        "renderer_env": catalog.get("renderer_env", {}),
        "coverage": coverage,
        "categories": {
            "screens": screens_out,
            "components": components_out,
            "platforms": platforms_out,
        },
        "grids": grids_out,
    }
    manifest_bytes = canonical_json_bytes(manifest)
    version_entry = dict(version_meta)
    version_entry["manifest_sha256"] = sha256_bytes(manifest_bytes)
    return version_entry, manifest


def collect_referenced_blobs(manifest: dict[str, Any]) -> set[str]:
    hashes: set[str] = set()
    cats = manifest.get("categories", {})
    if isinstance(cats, dict):
        for cat_name in ("screens", "components", "platforms"):
            items = cats.get(cat_name, {})
            if isinstance(items, dict):
                for item in items.values():
                    if isinstance(item, dict):
                        h = item.get("sha256")
                        if isinstance(h, str) and SHA256_RE.match(h):
                            hashes.add(h)
    grids = manifest.get("grids", {})
    if isinstance(grids, dict):
        for item in grids.values():
            if isinstance(item, dict):
                h = item.get("sha256")
                if isinstance(h, str) and SHA256_RE.match(h):
                    hashes.add(h)
    return hashes


def validate_manifest_and_blobs(manifest: dict[str, Any], blobs_dir: Path) -> set[str]:
    """Validate manifest schema and verify every referenced blob exists with matching SHA-256 & PNG header."""
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported manifest schema_version: {manifest.get('schema_version')!r}")
    ver = manifest.get("version")
    if not isinstance(ver, dict):
        raise ValueError("manifest missing version object")
    vid = ver.get("id")
    if not isinstance(vid, str) or not is_valid_version_id(vid):
        raise ValueError(f"invalid version id in manifest: {vid!r}")
    commit = ver.get("commit")
    if not isinstance(commit, str) or not COMMIT_RE.match(commit):
        raise ValueError(f"invalid commit in manifest: {commit!r}")

    referenced: set[str] = set()
    cats = manifest.get("categories")
    if not isinstance(cats, dict):
        raise ValueError("manifest missing categories")
    for cat_name in ("screens", "components", "platforms"):
        items = cats.get(cat_name, {})
        if not isinstance(items, dict):
            raise ValueError(f"manifest category {cat_name} must be an object")
        for k, item in items.items():
            if not isinstance(item, dict):
                raise ValueError(f"manifest item {cat_name}:{k} must be an object")
            h = item.get("sha256")
            if not isinstance(h, str) or not SHA256_RE.match(h):
                raise ValueError(f"invalid sha256 on {cat_name}:{k}")
            ih = item.get("interior_sha256")
            if ih is not None and (not isinstance(ih, str) or not SHA256_RE.match(ih)):
                raise ValueError(f"invalid interior_sha256 on {cat_name}:{k}")
            referenced.add(h)
    grids = manifest.get("grids", {})
    if isinstance(grids, dict):
        for gname, item in grids.items():
            if isinstance(item, dict):
                h = item.get("sha256")
                if not isinstance(h, str) or not SHA256_RE.match(h):
                    raise ValueError(f"invalid sha256 on grid {gname}")
                referenced.add(h)

    for h in sorted(referenced):
        bpath = blobs_dir / f"{h}.png"
        if bpath.is_symlink() or not bpath.is_file():
            raise ValueError(f"missing referenced blob: {h}.png")
        actual = sha256_file(bpath)
        if actual != h:
            raise ValueError(f"blob digest mismatch for {h}.png (actual {actual})")
        read_png_dimensions_file(bpath)
    return referenced


def load_existing_archive(archive_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load and validate an existing data-only archive directory."""
    vpath = archive_dir / "versions.json"
    if not vpath.is_file():
        return [], {}
    reg = json.loads(vpath.read_text(encoding="utf-8"))
    if not isinstance(reg, dict) or reg.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"invalid versions.json schema in {archive_dir}")
    blobs_dir = archive_dir / "blobs"
    versions: list[dict[str, Any]] = []
    manifests: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    for entry in reg.get("versions", []):
        if not isinstance(entry, dict):
            raise ValueError("versions[] entry must be an object")
        vid = entry.get("id")
        if not isinstance(vid, str) or not is_valid_version_id(vid):
            raise ValueError(f"invalid version id in versions.json: {vid!r}")
        if vid in seen_ids:
            raise ValueError(f"duplicate version id in versions.json: {vid}")
        seen_ids.add(vid)
        mpath = archive_dir / "v" / vid / "manifest.json"
        if mpath.is_symlink() or not mpath.is_file():
            raise ValueError(f"missing manifest for version {vid}")
        mbytes = mpath.read_bytes()
        expected_sha = entry.get("manifest_sha256")
        if not isinstance(expected_sha, str) or sha256_bytes(mbytes) != expected_sha:
            raise ValueError(f"manifest_sha256 mismatch for {vid}")
        manifest = json.loads(mbytes.decode("utf-8"))
        validate_manifest_and_blobs(manifest, blobs_dir)
        versions.append(entry)
        manifests[vid] = manifest
    return versions, manifests


def _sort_versions(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        entries,
        key=lambda e: (str(e.get("captured_at", "")), str(e.get("id", ""))),
        reverse=True,
    )


def _flatten_manifest_items(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    cats = manifest.get("categories", {})
    if not isinstance(cats, dict):
        return out
    for cat_name in ("screens", "components", "platforms"):
        items = cats.get(cat_name, {})
        if not isinstance(items, dict):
            continue
        for k, item in items.items():
            if isinstance(item, dict):
                out[f"{cat_name}:{k}"] = item
    return out


def compute_pair_diff(
    base_id: str,
    base_manifest: dict[str, Any],
    head_id: str,
    head_manifest: dict[str, Any],
    blobs_dir: Path,
) -> dict[str, Any]:
    """Compute perceptual YIQ+AA diff metadata for items whose PNG sha256 differs between base and head."""
    map_a = _flatten_manifest_items(base_manifest)
    map_b = _flatten_manifest_items(head_manifest)
    items_out: dict[str, dict[str, Any]] = {}
    decoded_cache: dict[str, tuple[int, int, bytes] | None] = {}

    def _get_decoded(sha: str) -> tuple[int, int, bytes] | None:
        if sha not in decoded_cache:
            bpath = blobs_dir / f"{sha}.png"
            decoded_cache[sha] = decode_png_rgb_bytes(bpath.read_bytes()) if bpath.is_file() else None
        return decoded_cache[sha]

    for key in sorted(set(map_a.keys()) & set(map_b.keys())):
        a = map_a[key]
        b = map_b[key]
        sha_a = str(a.get("sha256", ""))
        sha_b = str(b.get("sha256", ""))
        if not sha_a or not sha_b or sha_a == sha_b:
            continue

        int_a = a.get("interior_sha256")
        int_b = b.get("interior_sha256")
        if isinstance(int_a, str) and isinstance(int_b, str) and int_a == int_b:
            items_out[key] = {"verdict": "chrome_only"}
            continue

        wa, ha = int(a.get("width", 0)), int(a.get("height", 0))
        wb, hb = int(b.get("width", 0)), int(b.get("height", 0))
        if wa != wb or ha != hb or wa <= 0 or ha <= 0:
            items_out[key] = {"verdict": "visual", "reason": "dim_mismatch"}
            continue

        dec_a = _get_decoded(sha_a)
        dec_b = _get_decoded(sha_b)
        if dec_a is None or dec_b is None or dec_a[0] != dec_b[0] or dec_a[1] != dec_b[1]:
            items_out[key] = {"verdict": "visual", "reason": "decode_mismatch"}
            continue

        plat = str(b.get("platform") or a.get("platform") or "") or None
        if int_a is None or int_b is None:
            # Backwards-compat: older manifest lacked interior_sha256; check exact interior match directly.
            if compute_interior_sha256(dec_a[0], dec_a[1], dec_a[2], platform=plat) == compute_interior_sha256(
                dec_b[0], dec_b[1], dec_b[2], platform=plat
            ):
                items_out[key] = {"verdict": "chrome_only"}
                continue

        items_out[key] = perceptual_diff_rgb(
            dec_a[0],
            dec_a[1],
            dec_a[2],
            dec_b[2],
            platform=plat,
            threshold=YIQ_THRESHOLD,
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "base": base_id,
        "head": head_id,
        "threshold": YIQ_THRESHOLD,
        "items": items_out,
    }


def _load_existing_pair_bytes(pairs_dir: Path, valid_ids: set[str]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not pairs_dir.is_dir():
        return out
    for p in sorted(pairs_dir.iterdir()):
        if not p.is_file() or p.is_symlink() or p.suffix != ".json":
            continue
        parsed = parse_pair_id(p.stem)
        if parsed is None:
            continue
        base_id, head_id = parsed
        if base_id in valid_ids and head_id in valid_ids:
            out[p.stem] = p.read_bytes()
    return out


def merge_and_prune_archive(
    archive_dir: Path,
    versions: list[dict[str, Any]],
    manifests: dict[str, dict[str, Any]],
    new_entry: dict[str, Any] | None = None,
    new_manifest: dict[str, Any] | None = None,
    *,
    max_main: int = DEFAULT_MAX_MAIN,
    max_releases: int = DEFAULT_MAX_RELEASES,
    max_site_bytes: int = DEFAULT_MAX_SITE_BYTES,
    overhead_bytes: int = 0,
) -> dict[str, Any]:
    """Merge an optional new snapshot, enforce independent pools + size budget, GC blobs, and write."""
    by_id: dict[str, dict[str, Any]] = {str(e["id"]): dict(e) for e in versions}
    all_manifests: dict[str, dict[str, Any]] = dict(manifests)

    if new_entry is not None and new_manifest is not None:
        nid = str(new_entry["id"])
        if nid in by_id:
            prev = by_id[nid]
            if prev.get("commit") != new_entry.get("commit"):
                raise ValueError(
                    f"version ID collision for {nid}: existing commit {prev.get('commit')} != {new_entry.get('commit')}"
                )
            if prev.get("kind") == "release" and prev.get("manifest_sha256") != new_entry.get("manifest_sha256"):
                raise ValueError(
                    f"refusing to silently overwrite released snapshot {nid} with different images"
                )
        by_id[nid] = dict(new_entry)
        all_manifests[nid] = new_manifest

    main_pool = _sort_versions([e for e in by_id.values() if e.get("kind") == "main"])
    rel_pool = _sort_versions([e for e in by_id.values() if e.get("kind") == "release"])

    main_pool = main_pool[: max(1, max_main)]
    rel_pool = rel_pool[: max(0, max_releases)]

    blobs_dir = archive_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    pairs_dir = archive_dir / "pairs"

    candidate_ids = {str(e["id"]) for e in main_pool + rel_pool}
    pair_bytes_by_id = _load_existing_pair_bytes(pairs_dir, candidate_ids)

    # Precompute adjacent-pair YIQ perceptual diffs for the newly ingested snapshot
    # against its default base (immediately preceding main) and latest release if distinct.
    if new_entry is not None and new_manifest is not None:
        head_id = str(new_entry["id"])
        if head_id in candidate_ids:
            base_targets: list[str] = []
            for m_entry in main_pool:
                mid = str(m_entry["id"])
                if mid != head_id:
                    base_targets.append(mid)
                    break
            if rel_pool:
                rid = str(rel_pool[0]["id"])
                if rid != head_id and rid not in base_targets:
                    base_targets.append(rid)
            for base_id in base_targets:
                pid = f"{base_id}__{head_id}"
                pdiff = compute_pair_diff(base_id, all_manifests[base_id], head_id, all_manifests[head_id], blobs_dir)
                pair_bytes_by_id[pid] = canonical_json_bytes(pdiff)

    def _active_pairs(ids: set[str]) -> dict[str, bytes]:
        active: dict[str, bytes] = {}
        for pid, raw in pair_bytes_by_id.items():
            parsed = parse_pair_id(pid)
            if parsed is not None and parsed[0] in ids and parsed[1] in ids:
                active[pid] = raw
        return active

    def _compute_size(m_list: list[dict[str, Any]], r_list: list[dict[str, Any]], trimmed: list[str]) -> tuple[int, set[str]]:
        refs: set[str] = set()
        meta_bytes = 0
        ids = {str(e["id"]) for e in m_list + r_list}
        for e in m_list + r_list:
            vid = str(e["id"])
            mf = all_manifests[vid]
            refs |= collect_referenced_blobs(mf)
            meta_bytes += len(canonical_json_bytes(mf))
        blob_bytes = 0
        for h in refs:
            bp = blobs_dir / f"{h}.png"
            if not bp.is_file():
                raise ValueError(f"missing blob {h}.png during budget calculation")
            blob_bytes += bp.stat().st_size
        active_pairs = _active_pairs(ids)
        pairs_bytes = sum(len(raw) for raw in active_pairs.values())
        cand_reg = {
            "schema_version": SCHEMA_VERSION,
            "latest": {
                "main": str(m_list[0]["id"]) if m_list else None,
                "release": str(r_list[0]["id"]) if r_list else None,
            },
            "retention": {
                "max_main": max_main,
                "max_releases": max_releases,
                "max_site_bytes": max_site_bytes,
                "effective_main": len(m_list),
                "effective_releases": len(r_list),
                "total_site_bytes": max_site_bytes,
                "trimmed_main_ids": trimmed,
            },
            "pairs": sorted(active_pairs.keys()),
            "versions": _sort_versions(m_list + r_list),
        }
        reg_bytes = len(canonical_json_bytes(cand_reg))
        return overhead_bytes + meta_bytes + blob_bytes + pairs_bytes + reg_bytes, refs

    trimmed_main_ids: list[str] = []
    total_bytes, referenced_blobs = _compute_size(main_pool, rel_pool, trimmed_main_ids)
    while total_bytes > max_site_bytes and len(main_pool) > 1:
        dropped = main_pool.pop()  # oldest main
        trimmed_main_ids.append(str(dropped["id"]))
        total_bytes, referenced_blobs = _compute_size(main_pool, rel_pool, trimmed_main_ids)

    if total_bytes > max_site_bytes:
        raise RuntimeError(
            f"protected VRT archive ({total_bytes} bytes) exceeds hard site budget ({max_site_bytes} bytes)"
        )

    retained = _sort_versions(main_pool + rel_pool)
    retained_ids = {str(e["id"]) for e in retained}
    retained_pairs = _active_pairs(retained_ids)

    # Write per-version manifests and remove pruned version dirs.
    v_root = archive_dir / "v"
    v_root.mkdir(parents=True, exist_ok=True)
    for child in list(v_root.iterdir()):
        if child.name not in retained_ids:
            shutil.rmtree(child)

    for e in retained:
        vid = str(e["id"])
        vdir = v_root / vid
        vdir.mkdir(parents=True, exist_ok=True)
        mbytes = canonical_json_bytes(all_manifests[vid])
        e["manifest_sha256"] = sha256_bytes(mbytes)
        (vdir / "manifest.json").write_bytes(mbytes)

    # Write retained pair diffs and prune orphaned pair files.
    pairs_dir.mkdir(parents=True, exist_ok=True)
    for pfile in list(pairs_dir.iterdir()):
        if not pfile.is_file() or pfile.suffix != ".json" or pfile.stem not in retained_pairs:
            if pfile.is_dir() and not pfile.is_symlink():
                shutil.rmtree(pfile)
            else:
                pfile.unlink(missing_ok=True)
    for pid, raw in sorted(retained_pairs.items()):
        (pairs_dir / f"{pid}.json").write_bytes(raw)

    # GC unreferenced blobs.
    for bfile in list(blobs_dir.iterdir()):
        if not bfile.is_file():
            continue
        stem = bfile.stem if bfile.suffix == ".png" else ""
        if bfile.suffix != ".png" or stem not in referenced_blobs:
            bfile.unlink()

    registry: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "latest": {
            "main": str(main_pool[0]["id"]) if main_pool else None,
            "release": str(rel_pool[0]["id"]) if rel_pool else None,
        },
        "retention": {
            "max_main": max_main,
            "max_releases": max_releases,
            "max_site_bytes": max_site_bytes,
            "effective_main": len(main_pool),
            "effective_releases": len(rel_pool),
            "total_site_bytes": total_bytes,
            "trimmed_main_ids": trimmed_main_ids,
        },
        "pairs": sorted(retained_pairs.keys()),
        "versions": retained,
    }
    (archive_dir / "versions.json").write_bytes(canonical_json_bytes(registry))
    return registry


def extract_safe_archive_zip(zip_bytes: bytes, dest_dir: Path) -> None:
    """Safely extract a data-only `vrt-archive` ZIP (ONLY versions.json, v/<id>/manifest.json, blobs/<sha>.png)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    seen_paths: set[str] = set()
    total_extracted = 0
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_MEMBERS:
            raise ValueError(f"archive exceeds member cap ({len(infos)} > {MAX_ARCHIVE_MEMBERS})")
        for info in infos:
            if info.is_dir():
                continue
            # Reject symlinks (Unix mode 0o120000 in external_attr >> 16)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ValueError(f"refusing symlink in archive: {info.filename}")
            norm = info.filename.replace("\\", "/").lstrip("./")
            if not norm or norm.startswith("/") or ".." in norm.split("/"):
                raise ValueError(f"unsafe path in archive: {info.filename}")
            if norm in seen_paths:
                raise ValueError(f"duplicate path in archive: {norm}")
            seen_paths.add(norm)

            parts = norm.split("/")
            allowed = False
            max_member = MAX_JSON_BYTES
            if norm == "versions.json":
                allowed = True
            elif len(parts) == 3 and parts[0] == "v" and is_valid_version_id(parts[1]) and parts[2] == "manifest.json":
                allowed = True
            elif len(parts) == 2 and parts[0] == "pairs" and parts[1].endswith(".json") and parse_pair_id(parts[1][:-5]) is not None:
                allowed = True
            elif len(parts) == 2 and parts[0] == "blobs" and parts[1].endswith(".png") and SHA256_RE.match(parts[1][:-4]):
                allowed = True
                max_member = MAX_PNG_BYTES

            if not allowed:
                raise ValueError(f"disallowed member in data-only vrt-archive: {norm}")
            if info.file_size > max_member:
                raise ValueError(f"archive member too large ({info.file_size}): {norm}")

            data = zf.read(info)
            if len(data) > max_member:
                raise ValueError(f"archive member actual size too large ({len(data)}): {norm}")
            total_extracted += len(data)
            if total_extracted > DEFAULT_MAX_SITE_BYTES:
                raise ValueError("archive total extracted size exceeds site budget")

            out_path = dest_dir / norm
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)


def package_release_vrt(
    review_dir: Path,
    out_tar_gz: Path,
    *,
    commit: str,
    tag: str,
    captured_at: str,
    run_id: int,
    run_attempt: int,
) -> dict[str, Any]:
    """Package a self-contained data-only `jchess-vrt.tar.gz` for a tagged GitHub Release."""
    staging = out_tar_gz.parent / f".stage-rel-vrt-{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging)
    try:
        staging.mkdir(parents=True, exist_ok=True)
        entry, manifest = ingest_ui_review_site(
            review_dir,
            staging,
            kind="release",
            commit=commit,
            captured_at=captured_at,
            run_id=run_id,
            run_attempt=run_attempt,
            tag=tag,
        )
        mbytes = canonical_json_bytes(manifest)
        entry["manifest_sha256"] = sha256_bytes(mbytes)
        (staging / "manifest.json").write_bytes(mbytes)
        (staging / "version.json").write_bytes(canonical_json_bytes(entry))

        out_tar_gz.parent.mkdir(parents=True, exist_ok=True)
        tmp_tar = out_tar_gz.parent / f".{out_tar_gz.name}.tmp.{os.getpid()}"
        with tarfile.open(tmp_tar, "w:gz") as tf:
            for rel in sorted(p.relative_to(staging) for p in staging.rglob("*") if p.is_file()):
                full = staging / rel
                ti = tarfile.TarInfo(name=rel.as_posix())
                ti.size = full.stat().st_size
                ti.mode = 0o644
                ti.mtime = 0
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                with full.open("rb") as fh:
                    tf.addfile(ti, fh)
        os.replace(tmp_tar, out_tar_gz)
        return entry
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def extract_safe_release_vrt_tar(tar_bytes: bytes, archive_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Extract and validate a data-only `jchess-vrt.tar.gz` into `archive_dir/blobs/` and return (entry, manifest)."""
    blobs_dir = archive_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    raw_manifest: bytes | None = None
    raw_version: bytes | None = None
    total_bytes = 0

    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        members = tf.getmembers()
        if len(members) > MAX_ARCHIVE_MEMBERS:
            raise ValueError("release VRT tar exceeds member cap")
        for m in members:
            if m.isdir():
                continue
            if not m.isreg():
                raise ValueError(f"disallowed non-regular tar member: {m.name}")
            norm = m.name.replace("\\", "/").lstrip("./")
            if not norm or norm.startswith("/") or ".." in norm.split("/"):
                raise ValueError(f"unsafe tar member path: {m.name}")
            if norm in seen:
                raise ValueError(f"duplicate tar member path: {norm}")
            seen.add(norm)

            parts = norm.split("/")
            fobj = tf.extractfile(m)
            if fobj is None:
                raise ValueError(f"unreadable tar member: {norm}")
            if norm == "manifest.json":
                if m.size > MAX_JSON_BYTES:
                    raise ValueError("manifest.json too large")
                raw_manifest = fobj.read(MAX_JSON_BYTES + 1)
                if len(raw_manifest) > MAX_JSON_BYTES:
                    raise ValueError("manifest.json actual size too large")
            elif norm == "version.json":
                if m.size > MAX_JSON_BYTES:
                    raise ValueError("version.json too large")
                raw_version = fobj.read(MAX_JSON_BYTES + 1)
                if len(raw_version) > MAX_JSON_BYTES:
                    raise ValueError("version.json actual size too large")
            elif len(parts) == 2 and parts[0] == "blobs" and parts[1].endswith(".png") and SHA256_RE.match(parts[1][:-4]):
                if m.size > MAX_PNG_BYTES:
                    raise ValueError(f"blob too large: {norm}")
                data = fobj.read(MAX_PNG_BYTES + 1)
                if len(data) > MAX_PNG_BYTES:
                    raise ValueError(f"blob actual size too large: {norm}")
                total_bytes += len(data)
                if total_bytes > DEFAULT_MAX_SITE_BYTES:
                    raise ValueError("release VRT tar exceeds site budget")
                expected_hash = parts[1][:-4]
                if sha256_bytes(data) != expected_hash:
                    raise ValueError(f"release blob sha256 mismatch: {norm}")
                read_png_dimensions(data)
                dst = blobs_dir / parts[1]
                if not dst.exists():
                    dst.write_bytes(data)
            else:
                raise ValueError(f"disallowed member in release VRT tar: {norm}")

    if raw_manifest is None or raw_version is None:
        raise ValueError("release VRT tar missing manifest.json or version.json")
    manifest = json.loads(raw_manifest.decode("utf-8"))
    entry = json.loads(raw_version.decode("utf-8"))
    if not isinstance(manifest, dict) or not isinstance(entry, dict):
        raise ValueError("release VRT metadata must be JSON objects")
    if entry.get("kind") != "release" or not isinstance(entry.get("tag"), str) or not TAG_RE.match(entry["tag"]):
        raise ValueError("release VRT entry must have kind='release' and valid tag")
    if sha256_bytes(raw_manifest) != entry.get("manifest_sha256"):
        raise ValueError("release VRT manifest_sha256 mismatch")
    validate_manifest_and_blobs(manifest, blobs_dir)
    return entry, manifest


class _StripAuthOnCrossHostRedirect(urllib.request.HTTPRedirectHandler):
    """Strip GitHub Authorization header when following 302 redirects to Azure Blob Storage."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and not newurl.startswith("https://api.github.com/"):
            new_req.remove_header("Authorization")
            new_req.remove_header("X-github-api-version")
            new_req.remove_header("Accept")
        return new_req


def _gh_api_get(url: str, token: str, *, accept: str = "application/vnd.github+json") -> bytes:
    opener = urllib.request.build_opener(_StripAuthOnCrossHostRedirect())
    req = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "jchess-vrt-archive/1",
        },
    )
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with opener.open(req, timeout=60) as resp:
                return bytes(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2**attempt)
                last_err = exc
                continue
            raise
        except urllib.error.URLError as exc:
            if attempt < 2:
                time.sleep(2**attempt)
                last_err = exc
                continue
            raise
    raise RuntimeError(f"GitHub API GET failed: {url}: {last_err}")


def restore_prior_checkpoint_github(
    repo: str,
    token: str,
    dest_dir: Path,
    *,
    current_run_id: int,
    artifact_name: str = "vrt-archive",
    deploy_job_name: str = "publish-review-site",
) -> bool:
    """Restore the most recent successfully deployed `vrt-archive` checkpoint on `main`."""
    repo_info = json.loads(_gh_api_get(f"https://api.github.com/repos/{repo}", token).decode("utf-8"))
    repo_id = int(repo_info["id"])

    for page in range(1, 6):
        url = f"https://api.github.com/repos/{repo}/actions/artifacts?name={artifact_name}&per_page=100&page={page}"
        payload = json.loads(_gh_api_get(url, token).decode("utf-8"))
        artifacts = payload.get("artifacts", [])
        if not artifacts:
            break
        for art in artifacts:
            if art.get("expired"):
                continue
            wrun = art.get("workflow_run") or {}
            if int(wrun.get("repository_id", -1)) != repo_id:
                continue
            if int(wrun.get("head_repository_id", -1)) != repo_id:
                continue
            if wrun.get("head_branch") != "main":
                continue
            rid = int(wrun.get("id", -1))
            if rid <= 0 or rid == current_run_id:
                continue

            # Verify run event == push and publish-review-site job concluded success
            run_data = json.loads(_gh_api_get(f"https://api.github.com/repos/{repo}/actions/runs/{rid}", token).decode("utf-8"))
            if run_data.get("event") != "push" or run_data.get("head_branch") != "main":
                continue
            jobs_data = json.loads(
                _gh_api_get(f"https://api.github.com/repos/{repo}/actions/runs/{rid}/jobs?per_page=100", token).decode("utf-8")
            )
            deployed_ok = any(
                j.get("name") == deploy_job_name and j.get("conclusion") == "success"
                for j in jobs_data.get("jobs", [])
            )
            if not deployed_ok:
                continue

            art_id = int(art["id"])
            zip_bytes = _gh_api_get(
                f"https://api.github.com/repos/{repo}/actions/artifacts/{art_id}/zip",
                token,
            )
            stage = dest_dir.parent / f".restore-stage-{os.getpid()}"
            if stage.exists():
                shutil.rmtree(stage)
            try:
                extract_safe_archive_zip(zip_bytes, stage)
                load_existing_archive(stage)
                if dest_dir.exists():
                    shutil.rmtree(dest_dir)
                shutil.move(str(stage), str(dest_dir))
                print(f"OK: restored prior vrt-archive checkpoint from run {rid} (artifact {art_id})")
                return True
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
    return False


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_update = sub.add_parser("update", help="Ingest a new ui-review-site into a VRT archive directory")
    p_update.add_argument("--review-dir", type=Path, required=True)
    p_update.add_argument("--archive-dir", type=Path, required=True)
    p_update.add_argument("--kind", choices=["main", "release"], default="main")
    p_update.add_argument("--commit", required=True)
    p_update.add_argument("--tag", default=None)
    p_update.add_argument("--captured-at", required=True)
    p_update.add_argument("--run-id", type=int, default=0)
    p_update.add_argument("--run-attempt", type=int, default=1)
    p_update.add_argument("--max-main", type=int, default=DEFAULT_MAX_MAIN)
    p_update.add_argument("--max-releases", type=int, default=DEFAULT_MAX_RELEASES)
    p_update.add_argument("--max-site-bytes", type=int, default=DEFAULT_MAX_SITE_BYTES)
    p_update.add_argument("--overhead-bytes", type=int, default=0)

    p_restore = sub.add_parser("restore", help="Restore prior deployed vrt-archive checkpoint via GitHub REST API")
    p_restore.add_argument("--repo", required=True)
    p_restore.add_argument("--dest", type=Path, required=True)
    p_restore.add_argument("--current-run-id", type=int, default=0)
    p_restore.add_argument("--allow-empty", action="store_true")

    p_rel = sub.add_parser("package-release", help="Build data-only jchess-vrt.tar.gz for a tagged release")
    p_rel.add_argument("--review-dir", type=Path, required=True)
    p_rel.add_argument("--out", type=Path, required=True)
    p_rel.add_argument("--commit", required=True)
    p_rel.add_argument("--tag", required=True)
    p_rel.add_argument("--captured-at", required=True)
    p_rel.add_argument("--run-id", type=int, default=0)
    p_rel.add_argument("--run-attempt", type=int, default=1)

    args = parser.parse_args(argv[1:])

    if args.cmd == "update":
        versions, manifests = load_existing_archive(args.archive_dir)
        new_entry, new_manifest = ingest_ui_review_site(
            args.review_dir,
            args.archive_dir,
            kind=args.kind,
            commit=args.commit,
            captured_at=args.captured_at,
            run_id=args.run_id,
            run_attempt=args.run_attempt,
            tag=args.tag,
        )
        reg = merge_and_prune_archive(
            args.archive_dir,
            versions,
            manifests,
            new_entry,
            new_manifest,
            max_main=args.max_main,
            max_releases=args.max_releases,
            max_site_bytes=args.max_site_bytes,
            overhead_bytes=args.overhead_bytes,
        )
        ret = reg["retention"]
        print(
            f"OK: updated VRT archive ({ret['effective_main']} main, {ret['effective_releases']} releases, "
            f"{ret['total_site_bytes']} bytes, latest={reg['latest']['main']})"
        )
        return 0

    if args.cmd == "restore":
        token = os.environ.get("GH_TOKEN", "").strip()
        if not token:
            raise RuntimeError("GH_TOKEN is required for restore")
        ok = restore_prior_checkpoint_github(
            args.repo,
            token,
            args.dest,
            current_run_id=args.current_run_id,
        )
        if not ok:
            if args.allow_empty:
                print("INFO: no prior deployed vrt-archive checkpoint found (bootstrapping fresh archive)")
                return 0
            raise RuntimeError("no prior deployed vrt-archive checkpoint found")
        return 0

    if args.cmd == "package-release":
        entry = package_release_vrt(
            args.review_dir,
            args.out,
            commit=args.commit,
            tag=args.tag,
            captured_at=args.captured_at,
            run_id=args.run_id,
            run_attempt=args.run_attempt,
        )
        print(f"OK: packaged {args.out} ({entry['id']}, commit={entry['commit'][:12]})")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
