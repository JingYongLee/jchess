#!/usr/bin/env python3
"""Verify & inspect embedded iOS `.framework` engine bundles (MIT Patricia 5.1 for AppStoreMit;
Stockfish/Berserk/PlentyChess/Lc0/Patricia for SideloadFull) with disk-loaded NNUEs."""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "native"

FLAVOR_ENGINES: dict[str, list[str]] = {
    "appstore_mit": ["patricia"],
    "sideload_full": ["patricia", "stockfish", "berserk", "plentychess", "lc0"],
}

GPL_IOS_FRAMEWORK_MARKERS: tuple[str, ...] = (
    "JChessStockfish.framework",
    "JChessBerserk.framework",
    "JChessPlentyChess.framework",
    "JChessLc0.framework",
)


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


def verify_ipa_flavor_compliance(ipa_path: Path, flavor: str) -> None:
    """Hard-fail if an AppStoreMit IPA contains any GPL engine framework or embedded GPL NNUE."""
    if not ipa_path.is_file():
        raise RuntimeError(f"IPA not found: {ipa_path}")
    with zipfile.ZipFile(ipa_path, "r") as zf:
        names = zf.namelist()
    if flavor == "appstore_mit":
        forbidden = [
            n
            for n in names
            if any(marker in n for marker in GPL_IOS_FRAMEWORK_MARKERS)
            or n.endswith(".nnue")
            or n.endswith(".pb.gz")
            or n.endswith(".nn")
            or n.endswith(".bin")
        ]
        if forbidden:
            raise RuntimeError(
                f"AppStoreMit IPA {ipa_path.name} contains disallowed GPL engine artifacts: {forbidden[:5]}"
            )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Verify & inspect embedded iOS engine frameworks")
    parser.add_argument("--flavor", choices=sorted(FLAVOR_ENGINES.keys()), default="appstore_mit")
    parser.add_argument("--check-only", action="store_true", help="Verify manifests & licenses only")
    parser.add_argument("--verify-ipa", type=Path, default=None, help="Verify flavor license compliance of a built IPA")
    args = parser.parse_args(argv[1:])

    engines = verify_flavor_licenses(args.flavor)
    print(f"OK: iOS engine flavor {args.flavor} verified ({len(engines)} engines: {', '.join(engines)})")
    if args.verify_ipa is not None:
        verify_ipa_flavor_compliance(args.verify_ipa, args.flavor)
        print(f"OK: IPA {args.verify_ipa.name} passed {args.flavor} compliance audit")
    if args.check_only:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
