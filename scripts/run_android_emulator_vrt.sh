#!/usr/bin/env bash
set -euo pipefail

mkdir -p vrt-out/android-emulator
set +e
(
  cd android
  ./gradlew :app:connectedDebugAndroidTest \
    -Pandroid.testInstrumentationRunnerArguments.class=io.github.jingyonglee.jchess.JchessGoldenVrtTest \
    --no-daemon
)
GRADLE_RC=$?
set -e

adb pull /sdcard/Android/data/io.github.jingyonglee.jchess/files/vrt-android/. vrt-out/android-emulator/ || true
adb logcat -d > vrt-out/android-emulator/logcat.txt || true

if [ "$GRADLE_RC" -eq 0 ]; then
  python3 scripts/diff_ios_vrt.py vrt-out/android-emulator --platform android-emulator --min-screens 6
fi
exit "$GRADLE_RC"
