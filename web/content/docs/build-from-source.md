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

## Windows (x86-64 Preview)

1. Install Blood `0.0.30` (`blood-0.0.30-windows-x86_64.zip`), Visual Studio Build Tools (`Microsoft.VisualStudio.Component.VC.Tools.x86.x64`), and LLVM `21.1.8` (`clang.exe` + `lld-link.exe`).
2. From a Visual Studio x64 Developer PowerShell (`BLOOD_WIN_DIRECT_LLD=1`), run or package the desktop workbench:

```powershell
git clone https://github.com/JingYongLee/jchess.git
cd jchess
blood pkg fetch
blood run pkg/app_desktop
# Or build and verify the portable ZIP (D3D12 WARP smoke + PE32+ GUI check):
pwsh -NoProfile -File scripts/package_windows_desktop.ps1 -OutDir build/desktop
```

3. Bring your own Stockfish `.exe` (place it in `engines\` next to `jchess.exe`, on `PATH`, or register it under **Settings → Engines**). Core offline play, SQLite storage, and native clipboard require zero Python; install optional Python 3.11+ on `PATH` for online Lichess/Chess.com tools, sound effects, file picker, and Maia-2 (`numpy` + `onnxruntime`).
4. Note: Portable preview builds are unsigned — verify `SHA256SUMS.txt` and use SmartScreen **More info → Run anyway** on first launch. Nearby Match (Bluetooth) is not yet available on Windows.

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
