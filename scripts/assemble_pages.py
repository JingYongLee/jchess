#!/usr/bin/env python3
"""Assemble the GitHub Pages `_site/` tree from trusted source + data-only VRT archive.

Stdlib-only. Composes:
  _site/index.html
  _site/install.sh
  _site/assets/{landing.css,landing.js,og-card.png,hero_workbench.png,jchess_mark.svg}
  _site/vrt/index.html
  _site/vrt/assets/{vrt.css,vrt.js}
  _site/vrt/{versions.json,v/<id>/manifest.json,blobs/<sha256>.png}

Enforces:
- Zero symlinks anywhere in `_site/`.
- Zero origin-root `/vrt/` or `/assets/` paths in assembled HTML/CSS/JS.
- Every relative href/src in assembled HTML resolves to an existing file/dir.
- Whole-site byte budget <= 750 MiB (786,432,000 bytes).
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_SITE_BYTES = 786_432_000  # 750 MiB

ATTR_URL_RE = re.compile(r"""(?:href|src)=["']([^"']+)["']""")
ORIGIN_ROOT_RE = re.compile(r"""(?:href|src)=["']/(?:vrt|assets|install\.sh)""")


def _copy_file(src: Path, dst: Path) -> None:
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"required file missing or symlink: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _copy_dir_files(src_dir: Path, dst_dir: Path) -> None:
    if not src_dir.is_dir():
        raise ValueError(f"required directory missing: {src_dir}")
    for p in sorted(src_dir.rglob("*")):
        if p.is_symlink():
            raise ValueError(f"refusing symlink in source tree: {p}")
        if p.is_file():
            rel = p.relative_to(src_dir)
            _copy_file(p, dst_dir / rel)


def _validate_installer(path: Path) -> None:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{path}: UTF-8 BOM not allowed")
    if b"\r\n" in raw:
        raise ValueError(f"{path}: CRLF line endings not allowed")
    if not raw.startswith(b"#!/bin/sh\n"):
        raise ValueError(f"{path}: must start with #!/bin/sh")


def validate_assembled_site(site_dir: Path, *, max_site_bytes: int = MAX_SITE_BYTES) -> int:
    """Verify no symlinks, no origin-root paths, valid local links, and total size <= budget."""
    total_bytes = 0
    for p in site_dir.rglob("*"):
        if p.is_symlink():
            raise ValueError(f"symlink found in assembled site: {p}")
        if p.is_file():
            total_bytes += p.stat().st_size

    if total_bytes > max_site_bytes:
        raise ValueError(f"assembled site ({total_bytes} bytes) exceeds budget ({max_site_bytes} bytes)")

    for html_path in sorted(site_dir.rglob("*.html")):
        text = html_path.read_text(encoding="utf-8")
        if ORIGIN_ROOT_RE.search(text):
            raise ValueError(f"origin-root /vrt or /assets link found in {html_path}")
        for m in ATTR_URL_RE.finditer(text):
            url = m.group(1).strip()
            if not url or url.startswith(("#", "http://", "https://", "mailto:")):
                continue
            clean = url.split("#", 1)[0].split("?", 1)[0]
            if not clean:
                continue
            target = (html_path.parent / clean).resolve()
            if not str(target).startswith(str(site_dir.resolve())):
                raise ValueError(f"link escapes site root in {html_path}: {url}")
            if target.is_dir():
                if not (target / "index.html").is_file():
                    raise ValueError(f"directory link missing index.html in {html_path}: {url}")
            elif not target.is_file():
                raise ValueError(f"broken local link in {html_path}: {url} -> {target}")

    return total_bytes


def assemble_site(
    out_dir: Path,
    *,
    archive_dir: Path | None = None,
    review_dir: Path | None = None,
    require_installer: bool = False,
    max_site_bytes: int = MAX_SITE_BYTES,
) -> int:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Landing page & assets from trusted checkout
    _copy_file(ROOT / "site" / "index.html", out_dir / "index.html")
    _copy_dir_files(ROOT / "site" / "assets", out_dir / "assets")
    _copy_file(ROOT / "docs" / "hero_workbench.png", out_dir / "assets" / "hero_workbench.png")
    _copy_file(ROOT / "assets" / "brand" / "jchess_mark.svg", out_dir / "assets" / "jchess_mark.svg")

    # 2. Installer script from trusted checkout
    installer_src = ROOT / "scripts" / "install.sh"
    if installer_src.is_file():
        _validate_installer(installer_src)
        _copy_file(installer_src, out_dir / "install.sh")
    elif require_installer:
        raise ValueError("scripts/install.sh is required but missing")

    # 3. VRT portal shell (HTML/CSS/JS) from trusted checkout
    _copy_file(ROOT / "site" / "vrt" / "index.html", out_dir / "vrt" / "index.html")
    _copy_dir_files(ROOT / "site" / "vrt" / "assets", out_dir / "vrt" / "assets")

    # 4. Data-only VRT archive (versions.json, v/<id>/manifest.json, blobs/<sha256>.png)
    if archive_dir is not None:
        if not (archive_dir / "versions.json").is_file():
            raise ValueError(f"archive_dir missing versions.json: {archive_dir}")
        _copy_file(archive_dir / "versions.json", out_dir / "vrt" / "versions.json")
        if (archive_dir / "v").is_dir():
            _copy_dir_files(archive_dir / "v", out_dir / "vrt" / "v")
        if (archive_dir / "blobs").is_dir():
            _copy_dir_files(archive_dir / "blobs", out_dir / "vrt" / "blobs")

    # 5. Optional machine metadata from latest review_dir (api/catalog.json & llms.txt under vrt/latest/)
    if review_dir is not None:
        for rel in ("api/catalog.json", "llms.txt"):
            src = review_dir / rel
            if src.is_file():
                _copy_file(src, out_dir / "vrt" / "latest" / rel)

    total_bytes = validate_assembled_site(out_dir, max_site_bytes=max_site_bytes)
    return total_bytes


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output _site directory")
    parser.add_argument("--archive-dir", type=Path, default=None, help="Data-only VRT archive directory")
    parser.add_argument("--review-dir", type=Path, default=None, help="Optional ui-review-site dir for vrt/latest metadata")
    parser.add_argument("--require-installer", action="store_true")
    parser.add_argument("--max-site-bytes", type=int, default=MAX_SITE_BYTES)
    args = parser.parse_args(argv[1:])

    total = assemble_site(
        args.out,
        archive_dir=args.archive_dir,
        review_dir=args.review_dir,
        require_installer=args.require_installer,
        max_site_bytes=args.max_site_bytes,
    )
    print(f"OK: assembled {args.out} ({total:,} bytes / {args.max_site_bytes:,} budget)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
