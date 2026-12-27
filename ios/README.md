# jchess iOS Host (SwiftUI + MetalKit)

This directory contains the thin SwiftUI/Metal host linking the Blood static library `build/ios/arm64/libjchess_ios.a`.

## Building `libjchess_ios.a` (macOS + Xcode)
```bash
./scripts/build_ios_staticlib.sh
```
This produces `build/ios/arm64/libjchess_ios.a` and `build/ios/jchess_ios.h` (verified automatically on every push by the `ios-staticlib` GitHub Actions job on `macos-15`).

## Linking in Xcode
1. Create an iOS App target (SwiftUI) and include `ios/JChessApp.swift` and `ios/JChessBridge.h` as the Objective-C bridging header.
2. Add `build/ios/arm64/libjchess_ios.a` under **Link Binary With Libraries**, plus `Metal.framework`, `MetalKit.framework`, `CoreText.framework`, and `QuartzCore.framework`.
3. Copy `assets/pieces/`, `assets/fonts/`, and `assets/openings/names.tsv` into the app bundle resources.
