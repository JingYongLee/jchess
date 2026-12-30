#!/usr/bin/env bash
set -euo pipefail

cleanup_wm() {
  adb shell wm size reset >/dev/null 2>&1 || true
  adb shell wm density reset >/dev/null 2>&1 || true
}
trap cleanup_wm EXIT

mkdir -p vrt-out/android-emulator vrt-out/android-fold

set +e
(
  cd android
  ./gradlew :app:connectedDebugAndroidTest \
    -Pandroid.testInstrumentationRunnerArguments.class=io.github.jingyonglee.jchess.JchessGoldenVrtTest \
    --no-daemon
)
GOLDEN_RC=$?
set -e

adb pull /data/local/tmp/vrt-android/. vrt-out/android-emulator/ || true
adb logcat -d > vrt-out/android-emulator/logcat.txt || true

# Foldable WindowLayoutInfoPublisherRule suite (Book + Tabletop + Flat) at unfolded 712x840dp (1424x1680 @ 320dpi)
adb shell wm density 320 || true
adb shell wm size 1424x1680 || true
sleep 2

set +e
(
  cd android
  ./gradlew :app:connectedDebugAndroidTest \
    -Pandroid.testInstrumentationRunnerArguments.class=io.github.jingyonglee.jchess.JchessFoldableVrtTest \
    --no-daemon
)
FOLD_RC=$?
set -e

adb pull /data/local/tmp/vrt-android-fold/. vrt-out/android-fold/ || true
adb logcat -d > vrt-out/android-fold/logcat.txt || true

# Reset display overrides immediately
cleanup_wm

if [ "$GOLDEN_RC" -ne 0 ]; then
  exit "$GOLDEN_RC"
fi
if [ "$FOLD_RC" -ne 0 ]; then
  exit "$FOLD_RC"
fi

python3 scripts/diff_ios_vrt.py vrt-out/android-emulator --platform android-emulator --min-screens 7
python3 scripts/diff_ios_vrt.py vrt-out/android-fold --platform android-fold --min-screens 3
