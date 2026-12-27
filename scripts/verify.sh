#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. blood check ==="
blood check

echo "=== 2. blood lint ==="
blood lint

echo "=== 3. blood test ==="
if [ -d "/nix/store" ] && [ -z "${CI:-}" ]; then
    echo "(NixOS host detected: running native pure-Blood suites + VM UI suite; full native_ui VRT runs in CI)"
    blood test pkg/chess pkg/openings pkg/storage pkg/engine pkg/analysis pkg/masters pkg/assets_svg pkg/vrt_render --skip-tag slow
    blood test --engine vm pkg/ui_chess pkg/app_ios --skip-tag native_ui
else
    blood test
fi

echo "=== 4. Android arm64 16 KiB cdylib (if NDK available) ==="
if [ -n "${ANDROID_NDK_HOME:-}" ] || [ -d "/nix/store/ip3lqwcm1jmpqslvncxd0jbj46aa7baw-androidsdk/libexec/android-sdk/ndk/28.2.13676358" ]; then
    ./scripts/build_android_cdylib.sh
fi

echo "=== 5. Regression invariant audit ==="
python3 scripts/audit_invariants.py

echo "=== verify OK ==="
