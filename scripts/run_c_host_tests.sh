#!/usr/bin/env bash
set -euo pipefail

# Compile and run all 3 Android host C23 test suites with ASan + UBSan.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST_DIR="${ROOT}/pkg/app_android/android/host"

CC_BIN="${CLANG_BIN:-}"
if [ -z "$CC_BIN" ]; then
  for cand in clang-19 clang-21 clang-23 clang; do
    if command -v "$cand" >/dev/null 2>&1; then
      CC_BIN="$(command -v "$cand")"
      break
    fi
  done
fi
if [ -z "$CC_BIN" ]; then
  for cand in /nix/store/*clang-wrapper*/bin/clang; do
    if [ -x "$cand" ]; then
      CC_BIN="$cand"
    fi
  done
fi
if [ -z "$CC_BIN" ]; then
  if [ -n "${CI:-}" ]; then
    echo "FAIL: clang not found in CI for C23 host tests" >&2
    exit 1
  fi
  echo "SKIP: clang not found locally; skipping C23 host ASan/UBSan tests"
  exit 0
fi

OUT_TMP="$(mktemp -d "${TMPDIR:-/tmp}/jchess-c-tests.XXXXXX")"
trap 'rm -rf "$OUT_TMP"' EXIT

for mode in TEST_ANDROID_TEXT TEST_VK_TEXT TEST_VK_RENDERER; do
  echo "=== C23 host test: ${mode} (${CC_BIN}) ==="
  "$CC_BIN" -std=c23 -Wall -Wextra -Werror -fsanitize=address,undefined \
    -D"$mode" \
    -I"${HOST_DIR}/test_stubs" \
    -I"${ROOT}/pkg/app_android/android" \
    -I"${HOST_DIR}" \
    "${HOST_DIR}/vulkan_android_test.c" \
    -lm -o "${OUT_TMP}/${mode}"
  "${OUT_TMP}/${mode}"
done

echo "=== C23 host test: TEST_ENGINE_JNI (${CC_BIN}) ==="
"$CC_BIN" -std=c23 -Wall -Wextra -Werror -fsanitize=address,undefined \
  -DTEST_ENGINE_JNI \
  -I"${HOST_DIR}/test_stubs" \
  -I"${ROOT}/pkg/app_android/android" \
  -I"${HOST_DIR}" \
  "${HOST_DIR}/engine_jni_test.c" \
  -lpthread -o "${OUT_TMP}/TEST_ENGINE_JNI"
"${OUT_TMP}/TEST_ENGINE_JNI"

echo "=== All 4 C23 host test suites PASSED ==="
