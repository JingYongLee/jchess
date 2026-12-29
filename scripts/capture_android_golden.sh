#!/usr/bin/env bash
set -euo pipefail

# Repeatable real-hardware Android golden capture script (Pixel 11 / Nothing Phone 2a).
# Runs JchessGoldenVrtTest via Gradle connectedDebugAndroidTest (or adb instrument)
# and pulls the 8 fresh PNGs from device external app files into vrt-out/android-hw-<model>/.
#
# Usage:
#   ./scripts/capture_android_golden.sh [adb-serial] [output-dir]

SERIAL="${1:-}"
OUT_DIR="${2:-}"
PKG="io.github.jingyonglee.jchess"

if ! command -v adb >/dev/null 2>&1; then
  echo "FAIL: adb not found in PATH" >&2
  exit 1
fi

if [ -z "$SERIAL" ]; then
  SERIAL="$(adb devices | awk 'NR>1 && $2=="device" { print $1; exit }')"
fi
if [ -z "$SERIAL" ]; then
  echo "FAIL: no connected ADB device found (pass serial as arg 1)" >&2
  exit 1
fi

MODEL="$(adb -s "$SERIAL" shell getprop ro.product.model 2>/dev/null | tr -d '\r' | tr ' ' '_' | tr -cd 'A-Za-z0-9_-')"
MODEL="${MODEL:-device}"
OUT_DIR="${OUT_DIR:-vrt-out/android-hw-${MODEL}}"
mkdir -p "$OUT_DIR"

echo "=== Capturing 8-screen Android golden suite on ${MODEL} (${SERIAL}) -> ${OUT_DIR} ==="
(
  cd "$(dirname "$0")/../android"
  ANDROID_SERIAL="$SERIAL" ./gradlew :app:connectedDebugAndroidTest \
    -Pandroid.testInstrumentationRunnerArguments.class=io.github.jingyonglee.jchess.JchessGoldenVrtTest \
    --no-daemon
)

REMOTE_DIR="/sdcard/Android/data/${PKG}/files/vrt-android"
adb -s "$SERIAL" pull "${REMOTE_DIR}/." "$OUT_DIR/"

COUNT="$(find "$OUT_DIR" -maxdepth 1 -name '*.png' -size +10k | wc -l)"
echo "OK: pulled ${COUNT} Android hardware golden PNG(s) into ${OUT_DIR}"
if [ "$COUNT" -lt 6 ]; then
  echo "FAIL: expected at least 6 non-empty PNGs, got ${COUNT}" >&2
  exit 1
fi
