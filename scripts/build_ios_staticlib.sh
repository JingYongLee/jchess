#!/usr/bin/env bash
set -euo pipefail

IOS_TARGET="${IOS_TARGET:-ios-sim-arm64}"
if [ -z "${BLOOD_IOS_SDK:-}" ]; then
    if [ "$IOS_TARGET" = "ios-arm64" ]; then
        BLOOD_IOS_SDK="$(xcrun --sdk iphoneos --show-sdk-path)"
    else
        BLOOD_IOS_SDK="$(xcrun --sdk iphonesimulator --show-sdk-path)"
    fi
    export BLOOD_IOS_SDK
fi

mkdir -p build/ios
echo "Building ${IOS_TARGET} staticlib with BLOOD_IOS_SDK=${BLOOD_IOS_SDK}"
blood build app_ios \
    --target "$IOS_TARGET" \
    --emit staticlib \
    --emit-header build/ios/jchess_ios.h \
    -o build/ios/libjchess_ios.a

ls -lh build/ios/libjchess_ios.a build/ios/jchess_ios.h
nm -gU build/ios/libjchess_ios.a | grep -E 'jchess_ios_' | head -n 10
