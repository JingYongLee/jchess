#!/usr/bin/env bash
set -euo pipefail

# Locate Android NDK (respects ANDROID_NDK_HOME, ANDROID_NDK_LATEST_HOME, or ANDROID_HOME/ndk/*)
if [ -z "${ANDROID_NDK_HOME:-}" ]; then
    if [ -n "${ANDROID_NDK_LATEST_HOME:-}" ] && [ -d "$ANDROID_NDK_LATEST_HOME" ]; then
        export ANDROID_NDK_HOME="$ANDROID_NDK_LATEST_HOME"
    elif [ -n "${ANDROID_HOME:-}" ] && [ -d "$ANDROID_HOME/ndk" ]; then
        ANDROID_NDK_HOME="$(find "$ANDROID_HOME/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
        export ANDROID_NDK_HOME
    elif [ -d "/nix/store/ip3lqwcm1jmpqslvncxd0jbj46aa7baw-androidsdk/libexec/android-sdk/ndk/28.2.13676358" ]; then
        export ANDROID_NDK_HOME="/nix/store/ip3lqwcm1jmpqslvncxd0jbj46aa7baw-androidsdk/libexec/android-sdk/ndk/28.2.13676358"
    else
        echo "error: ANDROID_NDK_HOME is not set and no NDK was found" >&2
        exit 1
    fi
fi

mkdir -p build/android/arm64-v8a
echo "Building android-arm64 cdylib with ANDROID_NDK_HOME=$ANDROID_NDK_HOME"
blood build app_android \
    --target android-arm64 \
    --emit cdylib \
    --emit-header build/android/jchess_android.h \
    -o build/android/arm64-v8a/libjchess.so

ls -lh build/android/arm64-v8a/libjchess.so build/android/jchess_android.h
./scripts/check_16k_alignment.sh build/android/arm64-v8a/libjchess.so
