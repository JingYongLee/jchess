#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. blood check --frozen --all-errors ==="
blood check --frozen --all-errors

echo "=== 2. blood lint + dead code gate ==="
blood lint
DEAD_OUT="$(blood lint --dead)"
echo "$DEAD_OUT"
if ! printf '%s\n' "$DEAD_OUT" | grep -q '^dead: none'; then
    echo "FAIL: dead Blood definitions detected (0 allowed)" >&2
    exit 1
fi

echo "=== 3. Python syntax & shell hygiene ==="
python3 -m py_compile scripts/*.py
if command -v ruff >/dev/null 2>&1; then
    ruff check scripts/*.py
fi
if command -v shellcheck >/dev/null 2>&1; then
    shellcheck scripts/*.sh .githooks/*
fi

echo "=== 4. blood test ==="
if [ -d "/nix/store" ] && [ -z "${CI:-}" ]; then
    echo "(NixOS host detected: running native pure-Blood suites + VM UI suite; full native_ui VRT runs in CI)"
    blood test pkg/chess pkg/openings pkg/storage pkg/engine pkg/analysis pkg/masters pkg/assets_svg pkg/vrt_render --skip-tag slow
    blood test --engine vm pkg/ui_chess pkg/app_ios --skip-tag native_ui
else
    blood test
fi

echo "=== 5. C23 Android host unit tests (ASan + UBSan) ==="
./scripts/run_c_host_tests.sh

echo "=== 6. Android arm64 16 KiB cdylib (if NDK available) ==="
if [ -n "${ANDROID_NDK_HOME:-}" ] || [ -d "/nix/store/ip3lqwcm1jmpqslvncxd0jbj46aa7baw-androidsdk/libexec/android-sdk/ndk/28.2.13676358" ]; then
    ./scripts/build_android_cdylib.sh
fi

echo "=== 7. Regression invariant audit ==="
python3 scripts/audit_invariants.py

echo "=== verify OK ==="
