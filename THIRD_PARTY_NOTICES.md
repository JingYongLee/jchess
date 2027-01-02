# Third-Party Notices & Open-Source Licenses

JChess's original first-party source code and piece artwork are licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE)).

Any binary build or package that bundles GPL-licensed chess engines (**Stockfish**, **Berserk**, **PlentyChess**, **Lc0**, including Android builds and the iOS `SideloadFull` flavor) is additionally subject to **GNU General Public License v3.0 or later (GPL-3.0-or-later)** redistribution terms for those bundled components. The iOS `AppStoreMit` flavor excludes all GPL/AGPL engines and targets permissive-licensed local engines (**Patricia 5.1** and optional ONNX Runtime **Maia-2**).

---

## Platform, Compiler & Runtime Libraries

- **Blood `0.0.30`** (including `std`, `bsqlite`, `ui`, `svg`, `motion`, `image`, `verify`, `color`, `gpu`, `xml`)
  - Source: <https://github.com/anomalyco/blood>
  - License: **MIT License**
- **`wgpu-native` `v29.0.1.1`** (bundled in Linux x86_64 Desktop distributions)
  - Source: <https://github.com/gfx-rs/wgpu-native>
  - License: **MIT OR Apache-2.0**
- **CPython `3.12.10` Embeddable Distribution** (bundled in Windows x86_64 Desktop distributions)
  - Source: <https://www.python.org/downloads/release/python-31210/>
  - License: **Python Software Foundation License Version 2 (PSF-2.0)**
- **NumPy `2.6.0`** (optional on-demand Windows wheel for local Maia-2 neural inference)
  - Source: <https://github.com/numpy/numpy>
  - License: **BSD-3-Clause**
- **ONNX Runtime** (used for local Maia-2 neural inference on Android via `onnxruntime-android`, Desktop Python runtime / optional Windows `1.32.0` wheel, and optional iOS ONNX Runtime Mobile)
  - Source: <https://github.com/microsoft/onnxruntime>
  - License: **MIT License**
- **AndroidX Libraries** (`core-ktx`, `activity-ktx`, `lifecycle-runtime-ktx`, `window`, `window-testing`)
  - Source: <https://developer.android.com/jetpack/androidx>
  - License: **Apache License 2.0**

---

## Bundled & Supported Chess Engines

- **Stockfish 19**
  - Source: <https://github.com/official-stockfish/Stockfish> (`edb0d9db6731067ec50ce619ff372b463bc4dd5d`)
  - License: **GPL-3.0-or-later**
- **Leela Chess Zero (Lc0 `0.32.1`)**
  - Source: <https://github.com/LeelaChessZero/lc0> (`fd71a2d921b689c5f479d3227c3806c8e272d9c5`)
  - License: **GPL-3.0-or-later**
  - Optional downloadable network (`t1-256x10-distilled-swa-2432500.pb.gz`): created by `masterkni6`, redistributed with explicit author permission (<https://github.com/orgs/LeelaChessZero/discussions/2430>).
- **Berserk 14** (`14`, `berserk-9b84c340af7e.nn`)
  - Source: <https://github.com/jhonnold/berserk>
  - License: **GPL-3.0-or-later**
- **PlentyChess 8** (`b-v8.0.0`, network `0178r`)
  - Source: <https://github.com/Yoshie2000/PlentyChess>
  - License: **GPL-3.0-or-later** (per `native/plentychess.json`)
- **Patricia 5.1** (`5.1`)
  - Source: <https://github.com/Adam-Kulju/Patricia>
  - License: **MIT License**
- **Maia-2** (optional downloadable human-like neural network `maia2_rapid.onnx`, `~89 MiB` / `93,353,873` bytes)
  - Source: <https://github.com/CSSLab/maia2>
  - Citation: Tang et al., *"Maia-2: A Unified Model for Human-AI Alignment in Chess"*, NeurIPS 2024.
  - License: **MIT License**
- **Fathom / Pyrrhic** (Syzygy endgame tablebase probing code compiled into bundled engines such as Stockfish / Berserk / PlentyChess / Patricia)
  - License: **MIT License**

---

## Fonts, Icons, Artwork & Opening Data

- **Outfit** (UI Latin sans-serif typeface), **IBM Plex Sans** (UI Cyrillic sans-serif typeface), **IBM Plex Mono** (tabular monospace telemetry typeface) & **DejaVu Sans** (subset chess figurine glyphs `U+2654..U+265F` merged into `assets/fonts/jchess_figurine.ttf`)
  - License: **SIL Open Font License 1.1 (OFL-1.1)** (Outfit, IBM Plex Sans, IBM Plex Mono) and **Bitstream Vera / DejaVu Permissive License** (DejaVu Sans chess figurines) (see `assets/licenses/fonts-SOURCE.txt`)
- **Lichess Chess Openings (`chess-openings`)**
  - Source: <https://github.com/lichess-org/chess-openings>
  - License: **CC0 1.0 Universal (Public Domain)** (see `assets/openings/SOURCE.txt`)
- **JChess Piece Artwork (`regent`, `pebble`, `vertex`)**
  - First-party artwork by Jing Yong Lee, licensed under **Apache-2.0** (see `assets/licenses/pieces-SOURCE.txt`).
- **GitHub Octicons / Invertocat Mark**
  - Source: <https://github.com/primer/octicons>
  - License: **MIT License**; used solely to link to the JChess repository on GitHub in accordance with GitHub's logo & brand guidelines.
- **Sentry Android Core (`io.sentry:sentry-android-core:8.69.1`) & Sentry Cocoa (`getsentry/sentry-cocoa:9.38.0`)**
  - Source: <https://github.com/getsentry/sentry-java> · <https://github.com/getsentry/sentry-cocoa>
  - License: **MIT License** (strictly opt-in crash & anonymous diagnostic reporting; disabled by default).

---

## External APIs & Non-Affiliation Notices

- **Lichess API** (Opening Explorer, OAuth 2.0 PKCE, Cloud Eval, 7-Piece Tablebase, Live Broadcasts): JChess is an independent open-source application and is not affiliated with or endorsed by Lichess.
- **Chess.com Public Data API** (read-only public game archives): JChess is an independent open-source application and is not affiliated with or endorsed by Chess.com.
