#!/usr/bin/env bash
set -euo pipefail

# Locate Android NDK (prefers pinned 28.2.13676358; respects ANDROID_NDK_HOME/ROOT/LATEST_HOME or SDK root)
REQUIRED_NDK="28.2.13676358"
if [ -z "${ANDROID_NDK_HOME:-}" ]; then
    if [ -n "${ANDROID_NDK_ROOT:-}" ] && [ -d "$ANDROID_NDK_ROOT" ]; then
        export ANDROID_NDK_HOME="$ANDROID_NDK_ROOT"
    elif [ -n "${ANDROID_SDK_ROOT:-}" ] && [ -d "$ANDROID_SDK_ROOT/ndk/$REQUIRED_NDK" ]; then
        export ANDROID_NDK_HOME="$ANDROID_SDK_ROOT/ndk/$REQUIRED_NDK"
    elif [ -n "${ANDROID_HOME:-}" ] && [ -d "$ANDROID_HOME/ndk/$REQUIRED_NDK" ]; then
        export ANDROID_NDK_HOME="$ANDROID_HOME/ndk/$REQUIRED_NDK"
    elif [ -n "${ANDROID_NDK_LATEST_HOME:-}" ] && [ -d "$ANDROID_NDK_LATEST_HOME" ]; then
        export ANDROID_NDK_HOME="$ANDROID_NDK_LATEST_HOME"
    elif [ -n "${ANDROID_SDK_ROOT:-}" ] && [ -d "$ANDROID_SDK_ROOT/ndk" ]; then
        ANDROID_NDK_HOME="$(find "$ANDROID_SDK_ROOT/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
        export ANDROID_NDK_HOME
    elif [ -n "${ANDROID_HOME:-}" ] && [ -d "$ANDROID_HOME/ndk" ]; then
        ANDROID_NDK_HOME="$(find "$ANDROID_HOME/ndk" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
        export ANDROID_NDK_HOME
    else
        echo "error: ANDROID_NDK_HOME is not set and Android NDK $REQUIRED_NDK was not found" >&2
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
