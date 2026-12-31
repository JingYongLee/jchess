# jchess

A flagship cross-platform chess analysis & play application written in pure **[Blood](https://github.com/anomalyco/blood) `0.0.28`** — sharing one retained GPU UI, chess core, analysis engine pipeline, formal state-machine proofs, and Radix-style Atomic Design system across **Android**, **iOS**, **Linux Desktop** (with bundled `wgpu-native v29.0.1.1`), and **macOS Desktop**.

| Target | Host Surface | Packaging / Artifact |
|---|---|---|
| **Android (arm64-v8a)** | Thin Kotlin + NativeActivity (`pkg/app_android`) | 16 KiB-aligned `libjchess.so` + bundled PIE engines (`app-debug.apk` / `app-release-unsigned.apk`) |
| **Linux Desktop (x86_64)** | Wayland/X11 + Vulkan (`pkg/app_desktop`) | Self-contained `jchess-linux-x86_64.tar.gz` with bundled `lib/libwgpu_native.so` (`$ORIGIN/lib`) |
| **macOS Desktop (arm64)** | Native AppKit + Metal (`pkg/app_desktop`) | Native `jchess-macos-arm64.tar.gz` |
| **iOS (arm64 / sim)** | Thin SwiftUI + MetalKit (`pkg/app_ios` + `ios/`) | `libjchess_ios.a` (MIT App Store flavor + full sideload flavor) |
| **Interactive Storybook** | Native Blood Desktop (`pkg/app_storybook`) + 4-Section HTML Review Site (`vrt-out/review/`) | Live 1:1 native runner (`blood run pkg/app_storybook`) + CI `ui-review-site` artifact |

---

## Visual Showcase

All **153 deterministic GPU VRT states** (across 9 viewport presets), the live Linux Hyprland `1576 × 950` cold-launch capture, **4-platform L2 real-app goldens**, and **live physical hardware captures** (Pixel 11 + Nothing Phone (2a)) are documented in **[docs/UI_STATES_CATALOG.md](docs/UI_STATES_CATALOG.md)** and published to the live **[Design System & VRT Review Gallery](https://jingyonglee.github.io/jchess/)**.

| Live Linux Desktop (`1576 × 950`) | Wide & Desktop Contact Sheet (153-State Matrix) |
|---|---|
| ![Live Linux Desktop](docs/ui_states/desktop/01_live_hyprland_1576x950.png) | ![Wide Contact Sheet](docs/ui_states/vrt/grid_wide.png) |

| Mobile Unified Settings (Pixel 11) | Docked Game Report v3 (Pixel 11) |
|---|---|
| ![Mobile Settings](docs/ui_states/hardware/pixel11/09_portrait_settings.png) | ![Docked Report](docs/ui_states/hardware/pixel11/08_portrait_report.png) |

---

## Key Features

- **Board-First Craft & Radix-Style Design System (`pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`):** 1:1 finger-tracked piece drag + tap-to-move, resizable board divider, 5 WCAG 2.1 AA/AAA verified `ChromeTheme` presets in Dark & Porcelain Light modes, Touch `48dp` / Pointer `36dp` density metrics, first-class `ui.DISABLED` controls, 6 unified primitives (`TextField`, `IconButton`/`IconSlot`, `SegmentedControl`, `StatusPill`/`Badge`, `EmptyState`, `OverlayShell`/`AlertDialog`), 3 SVG piece sets (`regent`, `pebble`, `vertex`), tabular `IBM Plex Mono` telemetry, `Outfit` UI typography, and full `prefers-reduced-motion` support.
- **4-Tier Responsive Desktop Workbench:** Flush `52dp` pure-SVG activity rail, collapsible `260dp` left drawer (`Ctrl+B` for Repertoire SRS, Local Reference DB, Live GM Broadcasts), flat graphite integrated inspector (`Analysis | Explorer | Report | Notes`), 2-column algebraic move table, concurrent multi-engine kibitzers, Command Palette (`Ctrl+K`), keyboard shortcuts (`?`), and right-click colored arrows/highlights + context menus.
- **Verified Chess Core & Full PGN Round-Trip (`pkg/chess`):** Perft-verified FIDE + Chess960 (`#0–959` Scharnagl) movegen, branching `MoveTree`, takeback-safe mainline PGN export, full PGN round-trip (`{comments}`, NAGs `$1–$19`, `[%cal]`, `[%csl]`, `[%clk]`, `Variant`, `TimeControl`, `Termination`), offline 3,865-entry CC0 opening book, persistent SQLite game history & active-match crash recovery, and pure-Blood PNG & animated GIF89a board export.
- **Capability-Driven 6-Engine Analysis (`pkg/engine`, `pkg/analysis`):** UI renders strictly from engine capability flags (zero hardcoded engine-name switches), monotonic generation routing (`gen`) preventing stale evals, runtime `UCI_Chess960` sync, real SEE sacrifice detection for `!! Brilliant`, null-move threat detection, docked **Game Report v3** with interactive **Retry Mistakes** drill, and animated per-engine weight download progress (`ui_kit.DownloadPhase`).
- **Explorer (`Masters | Lichess | My Games` with `Lichess | Chess.com` split):** Position-indexed Masters & Lichess Explorer, OAuth 2.0 PKCE Lichess account, opt-in anonymous Cloud Eval, on-demand Chess.com PubAPI monthly archive browsing/search/filtering, and 7-piece Lichess Tablebase.
- **Play Mode, Running P2P BLE Clocks & Formal State-Machine Safety:** 2-step Quick-Fire Play hub (`Computer | Pass & Play | Nearby`), 11 Lichess time-control presets + Fischer / Simple Delay / Bronstein bonus modes, Natural AI pacing, queue-time promotion premove (`0.0s`), FIDE Article 9.2 threefold repetition unilateral Claim Draw, hardened BLE GATT v2 protocol (`J2|...` + 5s `PING`/`PONG` heartbeat), **running clocks during disconnect** with **`No contest`** anti-ghosting protection, `RESUME`/`SYNC` clock reconciliation, live `PeerPresence` indicators, inline Game Over Rematch `Accept`/`Decline` with color swap, and single-source-of-truth `ActionCaps` proven via real-reducer `pkg/verify` model checking.

---

## Shipped 6-Engine Selector & Capabilities

| Engine | Role | License | Android | iOS App Store | iOS Sideload | Desktop | Distinctive Capabilities |
|---|---|---|---|---|---|---|---|
| **Stockfish 19** | Reference | GPLv3 | ✓ | ✗ | ✓ | ✓ | `UCI_ShowWDL`, `UCI_Elo`, `Skill Level`, static NNUE `eval`, Syzygy, `UCI_Chess960` |
| **Patricia 5.1** | Attacking | MIT | ✓ | ✓ | ✓ | ✓ | Hyper-aggressive High-EAS style, `Skill_Level` 1–21 |
| **Berserk 14** | Sharp C | GPLv3 | ✓ | ✗ | ✓ | ✓ | `Contempt`, `Normalize`, `WDL`, sharp pure-C NNUE |
| **PlentyChess 8** | Threat NNUE | GPLv3 | ✓ | ✗ | ✓ | ✓ | Threat-input NNUE, `Minimal` UCI output, Syzygy |
| **Leela (Lc0)** | Neural MCTS | GPLv3 | ✓ | ✗ | ✓ | ✓ | `VerboseMoveStats` (P/N/Q/V/D/M), policy & visit-share arrows, on-demand `~35 MB` net |
| **Maia-2** | Human Prior | MIT | ✓ | ✓ | ✓ | ✓ | `(elo_self, elo_oppo)` 1100–1900 ONNX/CoreML prior, System 1+2 *Human Trap* badges, on-demand `~42 MB` net |

---

## Workspace Architecture (16 Packages)

```text
pkg/
├── chess/          # FIDE + Chess960 movegen, FEN, SAN, branching MoveTree, full PGN round-trip
├── engine/         # Universal UCI core, generation router, catalog, typed adapters, coordinator
├── analysis/       # Move quality, SEE !! Brilliant, Only-Move, null-move threat, Maia-2 tensor math, Game Report
├── masters/        # Lichess Explorer (Masters/Lichess/Player), OAuth PKCE, Cloud Eval, rate-limit backoff
├── openings/       # Offline 3,865-entry CC0 opening name book
├── storage/        # SQLite game history, active_match recovery, reference DB, SRS repertoire cards, net manifests
├── assets_svg/     # Embedded SVG piece sets (regent/pebble/vertex) (monochrome UI icons live in pkg/ui_chess/src/snapshot.blood)
├── ui_kit/         # Chess-agnostic Atomic Design system (5 ChromeThemes, WCAG 2.1 tokens, 6 primitives, overlays, i18n)
├── ui_stories/     # Platform-agnostic component story registry (caps: [], depends only on ui + ui_kit)
├── ui_chess/       # Shared BoardApp state machine, ActionCaps, PeerPresence, mobile & 4-tier desktop workbench, proofs
├── ui_harness/     # 153-state headless GPU VRT harness, same-scene component exporter & E2E/a11y tests
├── vrt_render/     # Pure-Blood board rasterizer, PNG & animated GIF89a LZW encoder
├── app_desktop/    # Linux (Wayland/X11 + wgpu-native) & macOS (Metal) desktop host
├── app_storybook/  # Native interactive Desktop Storybook runner with live controls & deep links
├── app_android/    # Android arm64 16 KiB cdylib + JNI bridge
└── app_ios/        # iOS staticlib host (App Store MIT + Sideload flavors)
```

---

## Documentation

- **[docs/QA_FLOWS_INVENTORY.md](docs/QA_FLOWS_INVENTORY.md)** — Exhaustive repeatable QA flows & scenarios inventory (Desktop, Mobile 1-Phone, Mobile 2-Phone BLE, Engines, Storage, Design System)
- **[docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)** — `pkg/ui_kit` + `pkg/ui_stories` + `pkg/app_storybook` architecture, 5 `ChromeTheme` WCAG 2.1 proofs, 6 primitives, and Storybook launch guide
- **[docs/UI_STATES_CATALOG.md](docs/UI_STATES_CATALOG.md)** — Exhaustive 153-state GPU VRT catalog + contact sheets + live hardware gallery
- **[docs/DESKTOP_SPEC.md](docs/DESKTOP_SPEC.md)** — 4-tier responsive Desktop workbench, flat graphite inspector, keyboard shortcuts, and Linux `wgpu-native` packaging
- **[docs/MENU_SURFACES_SPEC.md](docs/MENU_SURFACES_SPEC.md)** — Menu & Settings IA, surface taxonomy (`S0–S4`), and navigation stack rules
- **[docs/SPEC.md](docs/SPEC.md)** — Product specification and vertical slice status
- **[docs/CONTEXT.md](docs/CONTEXT.md)** — Canonical domain glossary
- **[docs/DECISIONS.md](docs/DECISIONS.md)** — Architectural decision log
- **[pkg/ui_harness/README.md](pkg/ui_harness/README.md)** — Headless 153-state VRT & component exporter usage
- **[ios/README.md](ios/README.md)** — SwiftUI + MetalKit iOS host setup

---

## Development, Storybook, Packaging & Verification

Requires **Blood `0.0.28`** (pinned in [`workspace.blood`](workspace.blood)).

```bash
# Enable local pre-commit & pre-push verification hooks
git config core.hooksPath .githooks

# Full local verification gate (blood check --frozen --all-errors, 0 lint, 0 dead, ruff, mypy, unit tests, C23 ASan/UBSan, invariant audit)
./scripts/verify.sh

# Launch the native interactive Desktop Storybook (live Theme/Mode/Density/Locale/Motion controls)
blood run pkg/app_storybook
# Deep-link directly to a specific story:
JCHESS_STORYBOOK_URL=jchess-storybook://comp_overlay_game_over blood run pkg/app_storybook

# Export 1:1 GPU component specimens + generate the 4-section static HTML review site (vrt-out/review/index.html)
./scripts/verify.sh --visual

# Build, bundle wgpu-native v29.0.1.1 ($ORIGIN/lib), and run the real-renderer Mesa Vulkan smoke gate (Linux x86_64)
./scripts/package_linux_desktop.sh build/desktop

# Build Android arm64 16 KiB cdylib / iOS sim arm64 staticlib
./scripts/build_android_cdylib.sh
./scripts/build_ios_staticlib.sh

# Render all 153 headless GPU VRT states + contact sheets locally (macOS Metal / Linux Vulkan)
JCHESS_HARNESS_OUT=/tmp/jchess-vrt JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
```

---

## License & Credits

JChess's original first-party source code and piece artwork are licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE).

Any binary build or package that bundles GPL-licensed chess engines (**Stockfish**, **Berserk**, **PlentyChess**, **Lc0**, including Android builds and the iOS `SideloadFull` flavor) is additionally subject to **GPL-3.0-or-later** redistribution terms for those bundled components. Full third-party notices and attributions live in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

- **Per-Engine Licenses:** Documented in [`pkg/engine/src/catalog.blood`](pkg/engine/src/catalog.blood) (GPL-3.0 / AGPL-3.0 / MIT). The iOS App Store flavor (`AppStoreMit`) ships MIT-only local engines (`Patricia 5.1` + `Maia-2`).
- **Assets Provenance:** Piece SVG provenance in [assets/licenses/pieces-SOURCE.txt](assets/licenses/pieces-SOURCE.txt), fonts (`Outfit`, `IBM Plex Mono`) in [assets/licenses/fonts-SOURCE.txt](assets/licenses/fonts-SOURCE.txt), and CC0 opening names in [assets/openings/SOURCE.txt](assets/openings/SOURCE.txt).
