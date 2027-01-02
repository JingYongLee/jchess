# jchess iOS Host (SwiftUI + `CAMetalLayer`)

This directory contains the thin SwiftUI + Objective-C (`JChessSurfaceHost.m`) host generated via **XcodeGen** from [`ios/project.yml`](project.yml) linking the Blood static libraries `build/ios/sim-arm64/libjchess_ios.a` (Simulator) and `build/ios/device-arm64/libjchess_ios.a` (Device).

## Building Static Libraries & Generating the Xcode Project (macOS + Xcode)

```bash
# Build arm64 simulator and device Blood staticlibs + libblood_metal_ios.a
IOS_TARGET=ios-sim-arm64 ./scripts/build_ios_staticlib.sh
IOS_TARGET=ios-arm64 ./scripts/build_ios_staticlib.sh

# Generate iOS AppIcon + Launch assets
python3 scripts/gen_ios_assets.py

# Stage MIT iOS engine & ONNX Runtime frameworks (AppStoreMit: Patricia + ORT)
python3 scripts/build_ios_engines.py --flavor appstore_mit

# Or stage SideloadFull (MIT Patricia + ORT + 4 dynamic GPL XCFrameworks + EngineResources; requires meson & ninja)
python3 scripts/build_ios_engines.py --flavor sideload_full

# Generate JChess.xcodeproj from ios/project.yml
(cd ios && xcodegen generate)
```

## Project Configuration (`ios/project.yml`)

- **Targets & Flavors:**
  - `JChess-AppStoreMit` (MIT-only, `io.github.jingyonglee.jchess` — active release flavor verified by `build_ios_engines.py --verify-ipa --link-map`, statically linking MIT `libjchess_patricia.a` + `onnxruntime.xcframework` with zero embedded dynamic frameworks and zero GPL symbols/weights).
  - `JChess-SideloadFull` (`io.github.jingyonglee.jchess.sideload` — self-signed sideload flavor verified by CI `ios-sideload` + `JChessSideloadTests`, embedding 4 dynamic GPL frameworks `JChess{Stockfish,Berserk,PlentyChess,Lc0}.framework` + `EngineResources/` disk weights; withheld from public GitHub Releases in `release.yml`).
  - `JChessTests`, `JChessSideloadTests`, and `JChessUITests`.
- **Resources:** Mounts `../assets` as a folder reference plus `Assets.xcassets` and `PrivacyInfo.xcprivacy`.
- **Bridging & Metal Surface:** `JChessBridge.h` exposes all 20 `jchess_ios_*` Blood FFI symbols; `JChessSurfaceHost.m` hosts a `CAMetalLayer`-backed `UIView`.
- **Linked Frameworks & Packages:** `Metal`, `QuartzCore`, `CoreText`, `CoreGraphics`, `ImageIO`, `UniformTypeIdentifiers`, `CoreVideo`, `IOSurface`, `AuthenticationServices`, `Security`, `AVFoundation`, `CoreBluetooth`, plus `getsentry/sentry-cocoa` (`9.38.0`, strictly opt-in).
