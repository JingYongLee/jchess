# jchess iOS Host (SwiftUI + `CAMetalLayer`)

This directory contains the thin SwiftUI + Objective-C (`JChessSurfaceHost.m`) host generated via **XcodeGen** from [`ios/project.yml`](project.yml) linking the Blood static libraries `build/ios/sim-arm64/libjchess_ios.a` (Simulator) and `build/ios/device-arm64/libjchess_ios.a` (Device).

## Building Static Libraries & Generating the Xcode Project (macOS + Xcode)

```bash
# Build arm64 simulator and device Blood staticlibs + libblood_metal_ios.a
IOS_TARGET=ios-sim-arm64 ./scripts/build_ios_staticlib.sh
IOS_TARGET=ios-arm64 ./scripts/build_ios_staticlib.sh

# Generate iOS AppIcon + Launch assets
python3 scripts/gen_ios_assets.py

# Stage MIT iOS engine & ONNX Runtime frameworks (Patricia + ORT headers/xcframework)
python3 scripts/build_ios_engines.py --flavor appstore_mit

# Generate JChess.xcodeproj from ios/project.yml
(cd ios && xcodegen generate)
```

## Project Configuration (`ios/project.yml`)

- **Targets & Flavors:** `JChess-AppStoreMit` (MIT-only, `io.github.jingyonglee.jchess` — active release flavor verified by `build_ios_engines.py --verify-ipa`), `JChess-SideloadFull` (`io.github.jingyonglee.jchess.sideload` — reserved for future GPL iOS engine frameworks and withheld from releases until built), and `JChessUITests`.
- **Resources:** Mounts `../assets` as a folder reference plus `Assets.xcassets` and `PrivacyInfo.xcprivacy`.
- **Bridging & Metal Surface:** `JChessBridge.h` exposes all 20 `jchess_ios_*` Blood FFI symbols; `JChessSurfaceHost.m` hosts a `CAMetalLayer`-backed `UIView`.
- **Linked Frameworks & Packages:** `Metal`, `QuartzCore`, `CoreText`, `CoreGraphics`, `ImageIO`, `UniformTypeIdentifiers`, `CoreVideo`, `IOSurface`, `AuthenticationServices`, `Security`, `AVFoundation`, `CoreBluetooth`, plus `getsentry/sentry-cocoa` (`9.38.0`, strictly opt-in).
