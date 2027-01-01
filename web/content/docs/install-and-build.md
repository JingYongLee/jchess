+++
title = "Availability and platform support"
description = "See which features work on your device and what you need to run the preview."
weight = 10
+++

JChess is in early preview (`pre-v0.1.0`). Running it today requires building from source; there are no public installers, Google Play downloads, or App Store downloads yet.

## Platform summary

| Platform | Current status | Local engines | Notes |
| --- | --- | --- | --- |
| **Linux (x86-64)** | Source build | Bring your own local UCI engines | Nearby Match requires the optional BlueZ bridge |
| **macOS (Apple Silicon)** | Source build | Bring your own local UCI engines | Desktop study tools included |
| **Android (arm64-v8a, API 28+)** | Source build | Full build bundles 5 UCI engines | Requires Vulkan 1.1; supports compatible foldables |
| **iOS (arm64)** | In development | Local UCI unavailable | Maia-2 support is in development and unverified end to end |
| **Windows (x86-64 Preview)** | Source build / portable `.zip` (CI WARP-verified) | Bring your own local UCI `.exe` (e.g. Stockfish) | Unsigned preview (SmartScreen "More info → Run anyway"); optional Python 3.11+ for online/Maia-2; Nearby Match unavailable |

## Feature availability by platform

- **Desktop-only today:** Game Database position search, Repertoire Trainer, Live Lichess Tournament browser, Command Palette, trusted custom UCI engine profiles, and running up to three simultaneous engines.
- **Android and Linux:** Nearby Match over Bluetooth (Linux requires the optional BlueZ bridge).
- **Online features:** Lichess Masters Explorer (requires Lichess sign-in), optional Lichess Cloud Eval, Lichess 7-piece Syzygy endgame tablebase, public Lichess link import, and Chess.com public archive browsing.

Ready to build? Follow the [Build from source](../build-from-source/index.html) guide.
