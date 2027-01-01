+++
title = "Engines & Maia-2"
description = "Bundled vs external UCI engines, Desktop BYO UCI trust gate, Maia-2 Human Lens, and platform engine parity."
weight = 20
+++

## Platform Engine Support

| Platform | Local UCI Engines | Maia-2 Human Lens |
|---|---|---|
| **Android (arm64-v8a)** | 5 bundled PIE engines: Stockfish 19, Patricia 5.1, Berserk 14, PlentyChess 8, Lc0 0.32.1 | On-device ONNX Runtime (downloadable weights) |
| **Linux & macOS Desktop** | External UCI binaries via `PATH` / `JCHESS_ENGINE_*` or trusted **BYO UCI** profiles | Downloadable ONNX weights via desktop host helper |
| **iOS (arm64)** | Local UCI host adapter still in progress (surfaces honest unavailable state) | Optional ONNX Runtime integration |

Core first-party JChess code and artwork are licensed under **Apache-2.0**. Distribution builds that bundle GPL engines (Stockfish, Berserk, PlentyChess, Lc0) are additionally governed by **GPL-3.0-or-later**; see `THIRD_PARTY_NOTICES.md`.

## Desktop BYO UCI Trust Flow

On Desktop (`InputModality.PointerDesktop`), you can register any local UCI engine in **Settings → Engines** without ever auto-executing untrusted binaries:

1. **Choose executable** via the native file picker.
2. **Inspect resolved path** (symlinks are canonicalized and verified).
3. **Run & Test** explicitly triggers a bounded `uci → uciok → isready → readyok` handshake (3–5 s timeout, zero search during probe).
4. **Save & Activate** stores the canonical executable path and discovered options (`Threads`, `Hash`, `MultiPV`, `UCI_Chess960`, `UCI_ShowWDL`) in SQLite.

Every `setoption` change follows a strict `stop → bestmove → setoption → isready → readyok → position → go` barrier so engines never drop options mid-search.

## Multi-Engine Kibitzers & Cloud Eval

- Desktop supports up to **3 concurrent local engines** (`+ Engine` popover in the Analysis inspector) with live disagreement badges.
- If zero local engines are installed on Desktop, JChess displays a calm empty state with direct CTAs to **Add Local Engine…** or **Enable Cloud Eval** (opt-in Lichess Cloud Eval).
