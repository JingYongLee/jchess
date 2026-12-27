# jchess iOS Host (SwiftUI + MetalKit)

This directory contains the thin SwiftUI/Metal host linking the Blood static library `build/ios/arm64/libjchess_ios.a`.

## Building `libjchess_ios.a` (macOS + Xcode)
```bash
./scripts/build_ios_staticlib.sh
```
This produces `build/ios/arm64/libjchess_ios.a` and `build/ios/jchess_ios.h` (verified automatically on every push by the `ios-staticlib` GitHub Actions job on `macos-15`).

## Linking in Xcode
1. Create an iOS App target (SwiftUI) and include `ios/JChessApp.swift`, `ios/JChessBridge.h` (Objective-C bridging header), and `ios/Info.plist`.
2. Add `build/ios/arm64/libjchess_ios.a` under **Link Binary With Libraries**, plus `Metal.framework`, `MetalKit.framework`, `CoreText.framework`, and `QuartzCore.framework`.
3. Copy `assets/pieces/`, `assets/fonts/`, `assets/brand/jchess_mark.svg`, and `assets/openings/names.tsv` into the app bundle resources.
4. Generate the `AppIcon` (Tournament Green default) and `CFBundleAlternateIcons` (`AppIconRuby`, `AppIconSlate`, `AppIconWalnut`, `AppIconIndigo`, `AppIconPorcelain`) 1024×1024 PNGs from `assets/brand/jchess_mark.svg` using the 3-token palette in `assets/brand/README.md`, plus `LaunchBackground` (`#0F1112` dark / `#F7F6F2` light) and `LaunchMark` in `Assets.xcassets`.
