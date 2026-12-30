#!/usr/bin/env bash
set -euo pipefail

IOS_TARGET="${IOS_TARGET:-ios-sim-arm64}"
if [ "$IOS_TARGET" = "ios-arm64" ]; then
    IOS_SUBDIR="device-arm64"
    CLANG_TARGET="arm64-apple-ios16.0"
    SDK_NAME="iphoneos"
else
    IOS_SUBDIR="sim-arm64"
    CLANG_TARGET="arm64-apple-ios16.0-simulator"
    SDK_NAME="iphonesimulator"
fi

if [ -z "${BLOOD_IOS_SDK:-}" ]; then
    BLOOD_IOS_SDK="$(xcrun --sdk "$SDK_NAME" --show-sdk-path)"
    export BLOOD_IOS_SDK
fi

OUT_DIR="build/ios/${IOS_SUBDIR}"
INC_DIR="build/ios/include"
mkdir -p "$OUT_DIR" "${INC_DIR}/mac"

echo "Building ${IOS_TARGET} staticlib with BLOOD_IOS_SDK=${BLOOD_IOS_SDK}"
blood build app_ios \
    --target "$IOS_TARGET" \
    --emit staticlib \
    --emit-header "${OUT_DIR}/jchess_ios.h" \
    -o "${OUT_DIR}/libjchess_ios.a"

# Resolve Blood ui package directory from package.lock (never hardcode cache hashes)
UI_PKG_DIR="$(python3 - <<'PY'
import pathlib, re, sys
lock = pathlib.Path("package.lock").read_text(encoding="utf-8")
m = re.search(r'name:\s*"ui"\s+.*?hash:\s*"blake3:([0-9a-f]+)"', lock, re.S)
if not m:
    sys.stderr.write("ERROR: could not resolve ui package hash from package.lock\n")
    sys.exit(1)
p = pathlib.Path.home() / ".cache" / "blood" / "v1" / "pkgs" / m.group(1)
if not (p / "mac" / "metal_mac.m").is_file():
    sys.stderr.write(f"ERROR: metal_mac.m not found at {p}/mac/metal_mac.m\n")
    sys.exit(1)
print(p)
PY
)"

echo "Precompiling Blood Metal renderer from ${UI_PKG_DIR}/mac/metal_mac.m for ${CLANG_TARGET}"
install -m 0644 "${UI_PKG_DIR}/ui_host_abi.h" "${INC_DIR}/ui_host_abi.h"
install -m 0644 "${UI_PKG_DIR}/ui_host_abi_gen.h" "${INC_DIR}/ui_host_abi_gen.h"
install -m 0644 "${UI_PKG_DIR}/mac/ui_abi.h" "${INC_DIR}/mac/ui_abi.h"
install -m 0644 "${UI_PKG_DIR}/mac/ui_types.h" "${INC_DIR}/mac/ui_types.h"

xcrun clang \
    -std=c23 \
    -fobjc-arc \
    -ObjC \
    -O2 \
    -target "$CLANG_TARGET" \
    -isysroot "$BLOOD_IOS_SDK" \
    -I"${UI_PKG_DIR}/mac" \
    -c "${UI_PKG_DIR}/mac/metal_mac.m" \
    -o "${OUT_DIR}/metal_mac.o"

rm -f "${OUT_DIR}/libblood_metal_ios.a"
ar rcs "${OUT_DIR}/libblood_metal_ios.a" "${OUT_DIR}/metal_mac.o"
rm -f "${OUT_DIR}/metal_mac.o"

# Mirror latest build to top-level build/ios/ for legacy consumers
cp "${OUT_DIR}/libjchess_ios.a" build/ios/libjchess_ios.a
cp "${OUT_DIR}/jchess_ios.h" build/ios/jchess_ios.h
cp "${OUT_DIR}/libblood_metal_ios.a" build/ios/libblood_metal_ios.a

ls -lh "${OUT_DIR}/libjchess_ios.a" "${OUT_DIR}/libblood_metal_ios.a" "${OUT_DIR}/jchess_ios.h"
nm -gU "${OUT_DIR}/libjchess_ios.a" | grep -E 'jchess_ios_' | head -n 15
