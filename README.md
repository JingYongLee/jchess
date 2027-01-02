# jchess

A cross-platform chess analysis & play workbench written in **[Blood](https://github.com/anomalyco/blood) `0.0.30`** — sharing one retained GPU UI, chess core, analysis pipeline, formal state-machine proofs (via the upstream `verify` Blood dependency in `package.lock`), and Radix-style Atomic Design system across **Android**, **iOS**, **Linux Desktop** (with bundled `wgpu-native v29.0.1.1`), **macOS Desktop**, and **Windows Desktop (x86-64 Preview)**.

![JChess Desktop & Mobile Workbench](docs/hero_workbench.png)

> **Project Site & Live Multi-Version Design System / VRT Portal (CI-deployed to GitHub Pages):**
> [Landing Page](https://jingyonglee.github.io/jchess/) · [VRT Portal](https://jingyonglee.github.io/jchess/vrt/) · [Foundations](https://jingyonglee.github.io/jchess/vrt/#foundations) · [Components (60)](https://jingyonglee.github.io/jchess/vrt/#components) · [Screens (183)](https://jingyonglee.github.io/jchess/vrt/#screens) · [Platform Goldens (69)](https://jingyonglee.github.io/jchess/vrt/#platforms) · [Visual Diff](https://jingyonglee.github.io/jchess/vrt/#diff) · [Full 183-State Catalog](docs/UI_STATES_CATALOG.md)
> *(The Platform Goldens gallery combines 5-platform CI captures with 28 L1 foldable/motion entries; physical-phone captures are not published on GitHub Pages.)*

| Target | Host Surface | Packaging / Artifact |
|---|---|---|
| **Android (arm64-v8a)** | Thin Kotlin + NativeActivity (`pkg/app_android`) | 16 KiB-aligned `libjchess.so` + 5 bundled PIE UCI engines (`app-debug.apk` / `app-release-unsigned.apk`) |
| **Linux Desktop (x86_64)** | Wayland/X11 + Vulkan (`pkg/app_desktop`) | Self-contained `jchess-linux-x86_64.tar.gz` with bundled `lib/libwgpu_native.so` (`$ORIGIN/lib`) |
| **macOS Desktop (arm64)** | Native AppKit + Metal (`pkg/app_desktop`) | Native `jchess-macos-arm64.tar.gz` |
| **Windows Desktop (x86_64)** | Native Win32 + Direct3D 12 (`pkg/app_desktop`) | Portable `jchess-windows-x86_64.zip` + per-user Inno Setup `jchess-<ver>-windows-x86_64-setup.exe` (bundled CPython 3.12.10, DXGI VRAM, `IFileSaveDialog`, OS locale, 7-golden L2 WARP VRT; BYO Stockfish `.exe`; Nearby Match deferred) |
| **iOS (arm64 / sim)** | Thin SwiftUI + `CAMetalLayer` (`pkg/app_ios` + `ios/`) | `libjchess_ios.a` (`JChess-AppStoreMit` MIT-only unsigned IPA in releases; `JChess-SideloadFull` with 4 dynamic GPL frameworks + disk weights CI-verified in `ios-sideload` and withheld from public releases) |
| **Interactive Storybook** | Native Blood Desktop (`pkg/app_storybook`) + 5-Section HTML Review Site (`vrt-out/review/`) | Live 1:1 native runner (`blood run pkg/app_storybook`) + CI `ui-review-site` artifact |

---

## Key Features

- **Board-First Craft & Design System (`pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`):** 1:1 finger-tracked piece drag + tap-to-move, resizable board divider, 5 WCAG 2.1 AA/AAA verified `ChromeTheme` presets in Dark & Porcelain Light modes, Board Display Options (coordinates, last-move highlight, legal-move hints, move-quality badges), 3 SVG piece sets (`regent`, `pebble`, `vertex`), tabular `IBM Plex Mono` telemetry, `Outfit` typography, and `prefers-reduced-motion` support.
- **Internationalization & Chess Notation (`pkg/i18n`):** 6 locales (`en`, `es`, `fr`, `de`, `pt-BR`, `it`) plus `Pseudo` stress locale, and 3 move notation modes (**Figurine Algebraic Notation** default, **English SAN**, and **Localized SAN**), with canonical English SAN preserved on PGN import/export.
- **Responsive Desktop & Foldable Mobile Layouts:** Hard `InputModality.PointerDesktop` firewall; 5 pointer size classes on Desktop with `52dp` SVG rail, collapsible `260dp` left drawer (`Ctrl+B` for Repertoire SRS, Local Reference DB, Live GM Broadcasts), Command Palette (`Ctrl+K`), and 9-category Settings; Jetpack WindowManager Book/Tabletop/Unfolded postures on Android foldables.
- **Verified Chess Core & Full PGN Round-Trip (`pkg/chess`):** Perft-verified FIDE + Chess960 (`#0–959` Scharnagl) movegen, branching `MoveTree`, full PGN round-trip (`{comments}`, NAGs, `[%cal]`, `[%csl]`, `[%clk]`, `Variant`, `TimeControl`, `Termination`), offline 3,865-entry CC0 opening book, persistent SQLite game history & active-match crash recovery, and pure-Blood PNG & animated GIF89a export.
- **Analysis, Explorer & Play Mode (`pkg/engine`, `pkg/analysis`, `pkg/masters`):** Capability-driven engine UI with monotonic generation routing, SEE `!! Brilliant` & null-move threat detection, docked **Game Report** with WDL expected-points and **Retry Mistakes** drill, Lichess Explorer (`Masters | Lichess | My Games` + OAuth 2.0 PKCE) & read-only Chess.com PubAPI archives, 7-piece Tablebase, BLE GATT v2 Nearby play with running clocks & `RESUME`/`SYNC`, and opt-in privacy-first crash/diagnostic reporting (off by default) + Tier 0 build info.

---

## Engine Support & Runtime Matrix

Availability is separated into **catalog eligibility**, **packaged binaries**, and **verified runtime support**:

| Engine | License | Android (Release APK) | iOS `AppStoreMit` | iOS `SideloadFull` | Desktop (Linux / macOS / Windows) | Notes |
|---|---|---|---|---|---|---|
| **Stockfish 19** | GPL-3.0-or-later | Bundled PIE (runtime verified) | Excluded (GPL) | Dynamic `JChessStockfish.framework` + disk NNUE (`ios-sideload` CI) | External binary / `JCHESS_ENGINE_PATH` | `UCI_ShowWDL`, `UCI_Elo`, `Skill Level`, `eval`, Syzygy, `UCI_Chess960` |
| **Patricia 5.1** | MIT | Bundled PIE | Static `libjchess_patricia.a` (runtime verified) | Static `libjchess_patricia.a` (runtime verified) | External binary | Aggressive High-EAS style, `Skill_Level` 1–21 |
| **Berserk 14** | GPL-3.0-or-later | Bundled PIE | Excluded (GPL) | Dynamic `JChessBerserk.framework` + disk NNUE (`ios-sideload` CI) | External binary | `Contempt`, `UCI_ShowWDL`, `UCI_Chess960` |
| **PlentyChess 8** | GPL-3.0 | Bundled PIE | Excluded (GPL) | Dynamic `JChessPlentyChess.framework` + disk ARM64 net (`ios-sideload` CI) | External binary | Threat-input NNUE, `Minimal` UCI, Syzygy |
| **Leela (Lc0)** | GPL-3.0-or-later | Bundled PIE + on-demand `~35 MB` net | Excluded (GPL) | Dynamic `JChessLc0.framework` (`eigen`) + bundled `.pb.gz` (`ios-sideload` CI) | External binary + on-demand net | `VerboseMoveStats`, policy/visit arrows |
| **Maia-2** | MIT | On-demand `~89 MiB` (`93,353,873` B) ONNX Runtime | On-demand `~89 MiB` ONNX Runtime (`Maia2Service.swift`) | On-demand `~89 MiB` ONNX Runtime (`Maia2Service.swift`) | On-demand `~89 MiB` ONNX via helper | `(elo_self, elo_oppo)` 1100–1900 prior, *Human Trap* badges |

> **iOS local engine note:** `release.yml` strictly builds and compliance-verifies `JChess-AppStoreMit` (MIT static `libjchess_patricia.a` + `onnxruntime.xcframework`, zero embedded GPL frameworks or weights). `JChess-SideloadFull` builds and tests all 4 dynamic GPL engine frameworks + `EngineResources/` in the standalone non-publishing `ios-sideload` CI job (`JChessSideloadTests`) and remains withheld from public GitHub Releases. Desktop hosts locate external UCI engine binaries on `PATH` or via `JCHESS_ENGINE_PATH`.

---

## Workspace Architecture (17 Packages)

```text
pkg/
├── chess/          # FIDE + Chess960 movegen, FEN, SAN, branching MoveTree, full PGN round-trip
├── engine/         # Universal UCI core, generation router, catalog, typed adapters, coordinator
├── analysis/       # Move quality, SEE !! Brilliant, Only-Move, null-move threat, Maia-2 tensor math, Game Report
├── masters/        # Lichess Explorer (Masters/Lichess/Player), OAuth PKCE, Cloud Eval, rate-limit backoff
├── openings/       # Offline 3,865-entry CC0 opening name book
├── storage/        # SQLite game history, active_match recovery, reference DB, SRS repertoire cards, app_prefs
├── i18n/           # Pure localization & chess notation crate (6 locales + Pseudo; FAN/SAN/LocalizedSAN)
├── assets_svg/     # Embedded SVG piece sets (regent/pebble/vertex)
├── ui_kit/         # Chess-agnostic Atomic Design system (5 ChromeThemes, WCAG 2.1 tokens, 6 primitives, overlays, legacy i18n bridge)
├── ui_stories/     # Platform-agnostic component story registry (caps: [], depends only on ui + ui_kit)
├── ui_chess/       # Shared BoardApp state machine, ActionCaps, PeerPresence, mobile/foldable & desktop workbench, verify proofs
├── ui_harness/     # 183-state headless GPU VRT harness, same-scene component exporter & E2E/a11y tests
├── vrt_render/     # Pure-Blood board rasterizer, PNG & animated GIF89a LZW encoder
├── app_desktop/    # Linux (Wayland/X11 + wgpu-native), macOS (Metal) & Windows (Win32 + D3D12) desktop host
├── app_storybook/  # Native interactive Desktop Storybook runner with live controls & deep links
├── app_android/    # Android arm64 16 KiB cdylib + JNI bridge
└── app_ios/        # iOS staticlib host (AppStoreMit + SideloadFull flavors)
```

---

## Documentation

- **[PRIVACY.md](PRIVACY.md)** — Privacy policy for strictly opt-in structured diagnostics and optional chess-network features
- **[docs/UI_STATES_CATALOG.md](docs/UI_STATES_CATALOG.md)** — Auto-generated 183-state GPU VRT catalog across 9 viewport presets
- **[docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)** — `pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`, canonical `S0–S4` surfaces, and WCAG 2.1 tokens
- **[docs/DESKTOP_SPEC.md](docs/DESKTOP_SPEC.md)** — 5-class responsive Desktop workbench, `S0–S4` desktop surface routing, shortcuts, and packaging
- **[docs/QA_FLOWS_INVENTORY.md](docs/QA_FLOWS_INVENTORY.md)** — Repeatable QA flows (Desktop, Mobile, Foldable, BLE, Engines, Storage, i18n, Design System)
- **[docs/SPEC.md](docs/SPEC.md)** — Product specification and milestone history
- **[docs/CONTEXT.md](docs/CONTEXT.md)** — Canonical domain glossary
- **[docs/DECISIONS.md](docs/DECISIONS.md)** — Architectural decision log
- **[pkg/ui_harness/README.md](pkg/ui_harness/README.md)** — Headless 183-state VRT & component exporter usage
- **[ios/README.md](ios/README.md)** — XcodeGen (`ios/project.yml`) + SwiftUI/`CAMetalLayer` iOS host setup

---

## Development, Storybook, Packaging & Verification

### Building from source

Requires **Blood `0.0.30`** (pinned in [`workspace.blood`](workspace.blood)).

```bash
# Enable local pre-commit & pre-push verification hooks
git config core.hooksPath .githooks

# Full local verification gate (blood check --frozen --all-errors, 0 lint, 0 dead, ruff, mypy, unit tests, C23 ASan/UBSan, invariant audit)
./scripts/verify.sh

# Launch the native interactive Desktop Storybook
blood run pkg/app_storybook

# Export 1:1 GPU component specimens + generate the 5-section static HTML review site (vrt-out/review/index.html)
./scripts/verify.sh --visual

# Build, bundle wgpu-native v29.0.1.1 ($ORIGIN/lib), and run the Linux desktop smoke gate
./scripts/package_linux_desktop.sh build/desktop

# Build, validate PE32+ GUI binary, and run the Windows desktop D3D12 WARP smoke gate (PowerShell on Windows)
pwsh -NoProfile -File scripts/package_windows_desktop.ps1 -OutDir build/desktop

# Build Android arm64 16 KiB cdylib / iOS sim arm64 staticlib
./scripts/build_android_cdylib.sh
./scripts/build_ios_staticlib.sh

# Render all 183 headless GPU VRT states locally (macOS Metal / Linux Vulkan)
JCHESS_HARNESS_OUT=/tmp/jchess-vrt JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
```

---

## License & Credits

JChess's original first-party source code and piece artwork are licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE).

Any binary build or package that bundles GPL-licensed chess engines (**Stockfish**, **Berserk**, **PlentyChess**, **Lc0**, including Android builds and the iOS `SideloadFull` flavor) is additionally subject to **GPL-3.0-or-later** redistribution terms for those bundled components. Full third-party notices and attributions live in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

- **Per-Engine Licenses:** Documented in [`pkg/engine/src/catalog.blood`](pkg/engine/src/catalog.blood) (GPL-3.0 / AGPL-3.0 / MIT).
- **Assets Provenance:** Piece SVG provenance in [assets/licenses/pieces-SOURCE.txt](assets/licenses/pieces-SOURCE.txt), fonts (`Outfit`, `IBM Plex Mono`) in [assets/licenses/fonts-SOURCE.txt](assets/licenses/fonts-SOURCE.txt), and CC0 opening names in [assets/openings/SOURCE.txt](assets/openings/SOURCE.txt).
