+++
title = "Build from source"
description = "Prepare the toolchain, engines and assets for your platform, then check the build."
weight = 120
+++

JChess is pinned to **Blood `0.0.30`** (`workspace.blood`). Follow the platform steps below to compile from source.

## Linux (x86-64)

1. Install Blood `0.0.30`, Vulkan runtime libraries, and optional local UCI engines (e.g., `stockfish`).
2. Clone the repository and launch the desktop workbench:

```sh
git clone https://github.com/JingYongLee/jchess.git
cd jchess
blood run pkg/app_desktop
```

## macOS (Apple Silicon)

1. Install Blood `0.0.30`, Xcode Command Line Tools, and optional local UCI engines.
2. Run the desktop app from the workspace root:

```sh
git clone https://github.com/JingYongLee/jchess.git
cd jchess
blood run pkg/app_desktop
```

## Android (arm64-v8a)

Build the native `arm64-v8a` library (and bundled UCI engines for a full package) before assembling with Gradle:

```sh
blood build --target aarch64-linux-android --emit cdylib pkg/app_android/ -o build/android/arm64-v8a/libjchess.so
cd android && ./gradlew :app:assembleDebug
```

## iOS (arm64)

Generate the Xcode project after building the iOS static library and syncing assets (`scripts/gen_ios_assets.py`):

```sh
cd ios && xcodegen generate && open JChess.xcodeproj
```

## Verification checks

```sh
blood check --frozen --all-errors
blood lint && blood lint --dead
python3 scripts/audit_invariants.py
```
