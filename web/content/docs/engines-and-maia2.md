+++
title = "Stockfish, Maia-2 and other engines"
description = "Set up a local engine, compare suggestions and add optional human move predictions."
weight = 40
+++

JChess separates **multiple candidate lines from one engine** (MultiPV) from **running up to three local engines side by side** on desktop.

## Local engines by platform

- **Linux, macOS & Windows:** Uses locally installed UCI engines (such as Stockfish `.exe` on Windows, placed in `engines\` next to `jchess.exe`, on `PATH`, or configured via `JCHESS_ENGINE_PATH`). You can also register trusted custom UCI executables under **Settings → Engines**.
- **Android:** Full builds bundle Stockfish, Patricia, Berserk, PlentyChess, and Lc0 (Lc0 requires neural weights).
- **iOS:** Local UCI engines are currently unavailable; Maia-2 support is in development and unverified end to end.

## Adding a custom UCI engine on desktop

1. Open **Settings → Engines** and click **Browse…** to select a local UCI executable.
2. Inspect the resolved executable path. Testing runs the selected program on your machine, so only test binaries you trust.
3. Click **Run & Test** to verify the UCI handshake.
4. Click **Save Profile**, then **Set as Active Engine** (or add it as a secondary engine in the analysis panel, up to three simultaneous engines including the primary).

## Optional Maia-2 human move predictions

Maia-2 predicts moves people might play in a given position, alongside engine evaluations. Download the verified **Maia-2 Rapid** ONNX model (`93,353,873` bytes) in **Settings → Engines** before using it offline. Windows builds bundle CPython 3.12.10 and auto-provision SHA-256-verified `numpy` and `onnxruntime` wheels on demand; Linux/macOS require Python 3.11+, NumPy, and ONNX Runtime.

> **Maia-2 Blitz status:** No official upstream `maia2-blitz.onnx` exists yet (CSSLab/maia2 publishes MIT PyTorch `blitz_model.pt` only). The UI honestly reports **Rapid only (Blitz ONNX pending publication)** until an immutable project-hosted ONNX export is published via `scripts/export_maia2_onnx.py`.
