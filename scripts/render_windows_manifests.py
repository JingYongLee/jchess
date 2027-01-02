#!/usr/bin/env python3
"""Render deterministic Windows winget & Scoop distribution manifests from release artifacts (stdlib-only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
PLACEHOLDER_RE = re.compile(r"__[A-Z0-9_]+__")


def sha256_regular_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular non-symlink file: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError(f"Refusing empty artifact file: {path}")
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().upper()


def render_manifests(
    *,
    version: str,
    installer_sha256: str,
    zip_sha256: str,
    out_dir: Path,
    template_dir: Path | None = None,
) -> dict[str, Path]:
    if not SEMVER_RE.fullmatch(version):
        raise ValueError(f"Invalid version {version!r}; expected X.Y.Z")
    if not HEX64_RE.fullmatch(installer_sha256):
        raise ValueError(f"Invalid installer SHA-256: {installer_sha256!r}")
    if not HEX64_RE.fullmatch(zip_sha256):
        raise ValueError(f"Invalid zip SHA-256: {zip_sha256!r}")

    tmpl_root = template_dir if template_dir is not None else (ROOT / "packaging" / "windows")
    inst_upper = installer_sha256.upper()
    zip_lower = zip_sha256.lower()

    replacements = {
        "__VERSION__": version,
        "__INSTALLER_SHA256__": inst_upper,
        "__ZIP_SHA256__": zip_lower,
    }

    winget_out = out_dir / "winget" / "JingYongLee" / "JChess" / version
    scoop_out = out_dir / "scoop"
    winget_out.mkdir(parents=True, exist_ok=True)
    scoop_out.mkdir(parents=True, exist_ok=True)

    written: dict[str, Path] = {}
    winget_files = (
        "JingYongLee.JChess.yaml",
        "JingYongLee.JChess.installer.yaml",
        "JingYongLee.JChess.locale.en-US.yaml",
    )
    for fname in winget_files:
        src = tmpl_root / "winget" / f"{fname}.tmpl"
        text = src.read_text(encoding="utf-8")
        for token, val in replacements.items():
            text = text.replace(token, val)
        leftover = PLACEHOLDER_RE.findall(text)
        if leftover:
            raise ValueError(f"Unreplaced placeholders in {fname}: {leftover}")
        dst = winget_out / fname
        dst.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        written[fname] = dst

    scoop_src = tmpl_root / "scoop" / "jchess.json.tmpl"
    scoop_text = scoop_src.read_text(encoding="utf-8")
    for token, val in replacements.items():
        scoop_text = scoop_text.replace(token, val)
    leftover_scoop = PLACEHOLDER_RE.findall(scoop_text)
    if leftover_scoop:
        raise ValueError(f"Unreplaced placeholders in jchess.json: {leftover_scoop}")
    parsed_scoop = json.loads(scoop_text)
    if parsed_scoop.get("version") != version:
        raise ValueError("Rendered Scoop manifest version mismatch")
    scoop_dst = scoop_out / "jchess.json"
    scoop_dst.write_text(scoop_text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    written["jchess.json"] = scoop_dst

    meta = {
        "version": version,
        "installer_sha256": inst_upper,
        "zip_sha256": zip_lower,
        "files": sorted(str(p.relative_to(out_dir)).replace("\\", "/") for p in written.values()),
    }
    meta_dst = out_dir / "manifests.json"
    meta_dst.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    written["manifests.json"] = meta_dst
    return written


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="SemVer X.Y.Z release version")
    parser.add_argument("--installer", type=Path, default=None, help="Path to setup .exe to hash")
    parser.add_argument("--zip", dest="zip_path", type=Path, default=None, help="Path to portable .zip to hash")
    parser.add_argument("--installer-sha256", default="", help="Explicit installer SHA-256 hex digest")
    parser.add_argument("--zip-sha256", default="", help="Explicit portable ZIP SHA-256 hex digest")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for rendered manifests")
    parser.add_argument("--template-dir", type=Path, default=None, help="Optional template root directory")
    args = parser.parse_args(argv[1:])

    inst_sha = args.installer_sha256.strip()
    if args.installer is not None:
        inst_sha = sha256_regular_file(args.installer)
    zip_sha = args.zip_sha256.strip()
    if args.zip_path is not None:
        zip_sha = sha256_regular_file(args.zip_path)

    written = render_manifests(
        version=args.version.strip(),
        installer_sha256=inst_sha,
        zip_sha256=zip_sha,
        out_dir=args.out,
        template_dir=args.template_dir,
    )
    print(f"OK: rendered {len(written)} Windows distribution manifest file(s) into {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
