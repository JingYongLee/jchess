#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
    echo "usage: $0 <path-to-so> [more.so ...]" >&2
    exit 2
fi

for so in "$@"; do
    if [ ! -f "$so" ]; then
        echo "FAIL: missing ELF binary: $so" >&2
        exit 1
    fi
    # Every PT_LOAD segment must have Align >= 0x4000 (16384 bytes) for Android 15+ 16 KiB pages
    bad=$(readelf -lW "$so" | awk '
        $1 == "LOAD" {
            align = $NF
            val = strtonum(align)
            if (val < 16384) {
                print $0
            }
        }
    ')
    if [ -n "$bad" ]; then
        echo "FAIL: $so has PT_LOAD segment(s) with alignment < 16 KiB (0x4000):" >&2
        echo "$bad" >&2
        exit 1
    fi
    echo "OK: $so passes 16 KiB (0x4000) PT_LOAD alignment check"
done
