#!/usr/bin/env bash
set -euo pipefail

if command -v uv >/dev/null 2>&1; then
    exec uv run python scripts/check.py --profile pre-push
else
    exec python3 scripts/check.py --profile pre-push
fi
