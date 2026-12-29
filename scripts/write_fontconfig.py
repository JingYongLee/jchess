#!/usr/bin/env python3
"""Generate a deterministic Fontconfig XML that maps sans-serif -> Outfit and monospace -> IBM Plex Mono.

Used by Linux headless VRT (`ui-review`, `blood-verify`, `verify.sh --visual`) so rendered
specimens use JChess's bundled `assets/fonts/*.ttf` instead of host DejaVu/Liberation fallbacks.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FONTS: tuple[str, ...] = (
    "outfit_regular.ttf",
    "outfit_medium.ttf",
    "outfit_semibold.ttf",
    "outfit_bold.ttf",
    "ibm_plex_mono_regular.ttf",
    "ibm_plex_mono_bold.ttf",
)


def build_fontconfig_xml(fonts_dir: Path) -> str:
    resolved = fonts_dir.resolve()
    missing = [name for name in REQUIRED_FONTS if not (resolved / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing bundled font(s) in {resolved}: {', '.join(missing)}")

    return f"""<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir>{resolved}</dir>
  <match target="pattern">
    <test name="family" qual="any"><string>sans-serif</string></test>
    <edit name="family" mode="assign" binding="strong"><string>Outfit</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>sans</string></test>
    <edit name="family" mode="assign" binding="strong"><string>Outfit</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>system-ui</string></test>
    <edit name="family" mode="assign" binding="strong"><string>Outfit</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>ui-sans-serif</string></test>
    <edit name="family" mode="assign" binding="strong"><string>Outfit</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>monospace</string></test>
    <edit name="family" mode="assign" binding="strong"><string>IBM Plex Mono</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>mono</string></test>
    <edit name="family" mode="assign" binding="strong"><string>IBM Plex Mono</string></edit>
  </match>
  <match target="pattern">
    <test name="family" qual="any"><string>ui-monospace</string></test>
    <edit name="family" mode="assign" binding="strong"><string>IBM Plex Mono</string></edit>
  </match>
</fontconfig>
"""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output path for Fontconfig XML")
    parser.add_argument(
        "--fonts-dir",
        type=Path,
        default=ROOT / "assets/fonts",
        help="Directory containing bundled Outfit and IBM Plex Mono TTFs",
    )
    args = parser.parse_args(argv[1:])

    xml = build_fontconfig_xml(args.fonts_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(xml, encoding="utf-8")
    print(str(args.out.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
