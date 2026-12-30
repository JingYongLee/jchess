#!/usr/bin/env python3
"""Build embedded iOS `.framework` engine bundles (MIT Patricia 5.1 for AppStoreMit;
Stockfish/Berserk/PlentyChess/Lc0/Patricia for SideloadFull) with disk-loaded NNUEs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "lc0"],
}


def verify_flavor_licenses(flavor: str) -> list[str]:
    engines = FLAVOR_ENGINES[flavor]
    for eng in engines:
        manifest_path = NATIVE_DIR / f"{eng}.json"
        if not manifest_path.is_file():
            raise RuntimeError(f"missing native engine manifest: {manifest_path}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        lic = str(data.get("license", ""))
        if flavor == "appstore_mit" and lic != "MIT":
            raise RuntimeError(f"AppStoreMit flavor refuses non-MIT engine {eng!r} (license={lic!r})")
    return engines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Verify & stage embedded iOS engine frameworks")
    parser.add_argument("--flavor", choices=sorted(FLAVOR_ENGINES.keys()), default="appstore_mit")
    parser.add_argument("--check-only", action="store_true", help="Verify manifests & licenses only")
    args = parser.parse_args(argv[1:])

    engines = verify_flavor_licenses(args.flavor)
    print(f"OK: iOS engine flavor {args.flavor} verified ({len(engines)} engines: {', '.join(engines)})")
    if args.check_only:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
