#!/usr/bin/env bash
set -euo pipefail

VISUAL=0
for arg in "$@"; do
    if [ "$arg" = "--visual" ]; then
        VISUAL=1
    fi
done

if command -v uv >/dev/null 2>&1; then
    uv run python scripts/check.py --profile pre-push
else
    python3 scripts/check.py --profile pre-push
fi

if [ "$VISUAL" -eq 1 ]; then
    echo "=== Visual Design System Export & Review Site (--visual) ==="
    JCHESS_HARNESS_MODE=components JCHESS_HARNESS_OUT=vrt-out/components blood run pkg/ui_harness
    if command -v uv >/dev/null 2>&1; then
        uv run python scripts/gen_design_site.py --components vrt-out/components --out vrt-out/review
    else
        python3 scripts/gen_design_site.py --components vrt-out/components --out vrt-out/review
    fi
fi
