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
- HTMLParser-based link/src/srcset/fragment validation with `Path.is_relative_to()`.
- Zero origin-root `/vrt/`, `/assets/`, or `/install.sh` paths.
- Whole-site byte budget <= 750 MiB (786,432,000 bytes).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_SITE_BYTES = 786_432_000  # 750 MiB
CLIENT_VRT_ROUTES = {"diff", "screens", "components", "platforms", "foundations"}
ALLOWED_DOCS_DIRS = ("docs", "changelog", "docs-assets")
CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)([^)'\"]+)\1\s*\)", re.IGNORECASE)


class _HtmlLinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.urls: list[tuple[str, str]] = []
        self.csp_violations: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ltag = tag.lower()
        attr_map = {name.lower(): (val or "").strip() for name, val in attrs}
        if ltag == "style":
            self.csp_violations.append("inline <style> element not allowed")
        elif ltag == "script" and not attr_map.get("src"):
            self.csp_violations.append("inline <script> without src not allowed")
        for name, val in attrs:
            lname = name.lower()
            if lname == "style":
                self.csp_violations.append(f"inline style= attribute on <{ltag}> not allowed")
            elif lname.startswith("on"):
                self.csp_violations.append(f"inline event handler {lname}= on <{ltag}> not allowed")
            if val is None:
                continue
            v = val.strip()
            if not v:
                continue
            if lname == "id":
                self.ids.add(v)
            elif lname in ("href", "src", "poster"):
                if v.lower().startswith("javascript:"):
                    self.csp_violations.append(f"javascript: URL in {lname}= on <{ltag}> not allowed")
                self.urls.append((lname, v))
            elif lname in ("srcset", "imagesrcset"):
                for cand in v.split(","):
                    parts = cand.strip().split()
                    if parts:
                        self.urls.append((lname, parts[0]))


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


def _filter_search_index_bytes(src: Path) -> bytes:
    """Filter Zola fuse_json search index to published /docs/ and /changelog/ entries only."""
    data = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"expected JSON array in {src}")
    kept = [
        item
        for item in data
        if isinstance(item, dict)
        and ("/docs/" in str(item.get("url", "")) or "/changelog/" in str(item.get("url", "")))
    ]
    return (json.dumps(kept, ensure_ascii=False) + "\n").encode("utf-8")


def measure_shell_overhead_bytes(review_dir: Path | None = None, docs_dist: Path | None = None) -> int:
    """Measure exact byte size of static shell assets + installer + optional latest metadata + docs."""
    total = 0
    files: list[Path] = [
        ROOT / "site" / "index.html",
        ROOT / "docs" / "hero_workbench.png",
        ROOT / "assets" / "brand" / "jchess_mark.svg",
        ROOT / "site" / "vrt" / "index.html",
    ]
    inst = ROOT / "scripts" / "install.sh"
    if inst.is_file():
        files.append(inst)
    for d in (ROOT / "site" / "assets", ROOT / "site" / "vrt" / "assets"):
        if d.is_dir():
            files.extend(p for p in d.rglob("*") if p.is_file() and not p.is_symlink())
    if review_dir is not None:
        for rel in ("api/catalog.json", "llms.txt"):
            cand = review_dir / rel
            if cand.is_file():
                files.append(cand)
    if docs_dist is not None and docs_dist.is_dir():
        for sub in ALLOWED_DOCS_DIRS:
            sub_dir = docs_dist / sub
            if sub_dir.is_dir():
                files.extend(p for p in sub_dir.rglob("*") if p.is_file() and not p.is_symlink())
        for idx_file in sorted(docs_dist.glob("search_index.*.json")):
            if idx_file.is_file() and not idx_file.is_symlink():
                total += len(_filter_search_index_bytes(idx_file))
    for f in files:
        if f.is_file():
            total += f.stat().st_size
    return total


def validate_assembled_site(site_dir: Path, *, max_site_bytes: int = MAX_SITE_BYTES) -> int:
    """Verify no symlinks, no origin-root paths, valid local links & fragments, and total size <= budget."""
    site_root = site_dir.resolve()
    total_bytes = 0
    for p in site_dir.rglob("*"):
        if p.is_symlink():
            raise ValueError(f"symlink found in assembled site: {p}")
        if p.is_file():
            total_bytes += p.stat().st_size

    if total_bytes > max_site_bytes:
        raise ValueError(f"assembled site ({total_bytes} bytes) exceeds budget ({max_site_bytes} bytes)")

    html_files = sorted(site_dir.rglob("*.html"))
    parsed_by_path: dict[Path, _HtmlLinkCollector] = {}
    for hp in html_files:
        parser = _HtmlLinkCollector()
        parser.feed(hp.read_text(encoding="utf-8"))
        parsed_by_path[hp.resolve()] = parser

    for hp in html_files:
        hp_res = hp.resolve()
        parser = parsed_by_path[hp_res]
        if parser.csp_violations:
            raise ValueError(f"CSP inline violation in {hp}: {parser.csp_violations[0]}")
        for attr, url in parser.urls:
            if url.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            if url.startswith("/"):
                raise ValueError(f"origin-root path not allowed in {hp} ({attr}={url!r})")
            path_part, _, frag_part = url.partition("#")
            clean_path = path_part.split("?", 1)[0]
            frag_id = frag_part.split("?", 1)[0]

            if not clean_path:
                target_file = hp_res
            else:
                target = (hp_res.parent / clean_path).resolve()
                if not target.is_relative_to(site_root):
                    raise ValueError(f"link escapes site root in {hp}: {url}")
                if target.is_dir():
                    target_file = target / "index.html"
                    if not target_file.is_file():
                        raise ValueError(f"directory link missing index.html in {hp}: {url}")
                elif target.is_file():
                    target_file = target
                else:
                    raise ValueError(f"broken local link in {hp}: {url} -> {target}")

            if frag_id and target_file in parsed_by_path:
                if frag_id not in CLIENT_VRT_ROUTES and frag_id not in parsed_by_path[target_file].ids:
                    raise ValueError(f"broken local fragment in {hp}: {url} (missing id={frag_id!r} in {target_file.name})")

    # Validate CSS url(...) references (font files, local images)
    for cp in sorted(site_dir.rglob("*.css")):
        cp_res = cp.resolve()
        text = cp.read_text(encoding="utf-8")
        for m in CSS_URL_RE.finditer(text):
            raw_u = m.group(2).strip()
            if not raw_u or raw_u.startswith(("http://", "https://", "data:")):
                continue
            if raw_u.startswith("/"):
                raise ValueError(f"origin-root CSS url() not allowed in {cp}: {raw_u!r}")
            clean_u = raw_u.split("#", 1)[0].split("?", 1)[0]
            if not clean_u:
                continue
            target = (cp_res.parent / clean_u).resolve()
            if not target.is_relative_to(site_root) or not target.is_file():
                raise ValueError(f"broken CSS url() in {cp}: {raw_u!r} -> {target}")

    return total_bytes


def assemble_site(
    out_dir: Path,
    *,
    archive_dir: Path | None = None,
    review_dir: Path | None = None,
    docs_dist: Path | None = None,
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

    # 4. Data-only VRT archive (versions.json, v/<id>/manifest.json, pairs/<a__b>.json, blobs/<sha256>.png)
    if archive_dir is not None:
        if not (archive_dir / "versions.json").is_file():
            raise ValueError(f"archive_dir missing versions.json: {archive_dir}")
        _copy_file(archive_dir / "versions.json", out_dir / "vrt" / "versions.json")
        if (archive_dir / "v").is_dir():
            _copy_dir_files(archive_dir / "v", out_dir / "vrt" / "v")
        if (archive_dir / "pairs").is_dir():
            for pfile in sorted((archive_dir / "pairs").iterdir()):
                if pfile.is_symlink() or not pfile.is_file() or pfile.suffix != ".json":
                    raise ValueError(f"invalid pair diff file in archive_dir/pairs: {pfile}")
                pdata = json.loads(pfile.read_text(encoding="utf-8"))
                if not isinstance(pdata, dict) or pdata.get("schema_version") != 1 or not isinstance(pdata.get("items"), dict):
                    raise ValueError(f"invalid pair diff JSON schema in {pfile}")
                _copy_file(pfile, out_dir / "vrt" / "pairs" / pfile.name)
        if (archive_dir / "blobs").is_dir():
            _copy_dir_files(archive_dir / "blobs", out_dir / "vrt" / "blobs")

    # 5. Optional machine metadata from latest review_dir (api/catalog.json & llms.txt under vrt/latest/)
    if review_dir is not None:
        for rel in ("api/catalog.json", "llms.txt"):
            src = review_dir / rel
            if src.is_file():
                _copy_file(src, out_dir / "vrt" / "latest" / rel)

    # 6. Optional Zola docs & changelog dist (strictly allowlisted subtrees ONLY; never touches /, /vrt/, /install.sh, /assets/)
    if docs_dist is not None:
        if not docs_dist.is_dir():
            raise ValueError(f"docs_dist directory missing: {docs_dist}")
        for sub in ALLOWED_DOCS_DIRS:
            sub_dir = docs_dist / sub
            if sub_dir.is_dir():
                _copy_dir_files(sub_dir, out_dir / sub)
        for idx_file in sorted(docs_dist.glob("search_index.*.json")):
            if idx_file.is_symlink() or not idx_file.is_file():
                raise ValueError(f"unsafe search index file: {idx_file}")
            dst_idx = out_dir / "docs-assets" / idx_file.name
            dst_idx.parent.mkdir(parents=True, exist_ok=True)
            dst_idx.write_bytes(_filter_search_index_bytes(idx_file))

    total_bytes = validate_assembled_site(out_dir, max_site_bytes=max_site_bytes)
    return total_bytes


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="Output _site directory")
    parser.add_argument("--archive-dir", type=Path, default=None, help="Data-only VRT archive directory")
    parser.add_argument("--review-dir", type=Path, default=None, help="Optional ui-review-site dir for vrt/latest metadata")
    parser.add_argument("--docs-dist", type=Path, default=None, help="Optional Zola build output directory (mounts docs/, changelog/, docs-assets/)")
    parser.add_argument("--require-installer", action="store_true")
    parser.add_argument("--measure-overhead", action="store_true", help="Print measured static shell + latest + docs overhead bytes and exit")
    parser.add_argument("--max-site-bytes", type=int, default=MAX_SITE_BYTES)
    args = parser.parse_args(argv[1:])

    if args.measure_overhead:
        print(measure_shell_overhead_bytes(args.review_dir, args.docs_dist))
        return 0

    if args.out is None:
        parser.error("--out is required unless --measure-overhead is passed")

    total = assemble_site(
        args.out,
        archive_dir=args.archive_dir,
        review_dir=args.review_dir,
        docs_dist=args.docs_dist,
        require_installer=args.require_installer,
        max_site_bytes=args.max_site_bytes,
    )
    print(f"OK: assembled {args.out} ({total:,} bytes / {args.max_site_bytes:,} budget)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
