# jchess

A flagship cross-platform chess analysis & play application written in pure **[Blood](https://github.com/anomalyco/blood) `0.0.25`** — sharing one retained GPU UI, chess core, analysis engine pipeline, and Atomic design system across **Android**, **iOS**, **Linux Desktop** (with bundled `wgpu-native v29.0.1.1`), and **macOS Desktop**.

| Target | Host Surface | Packaging / Artifact |
|---|---|---|
| **Android (arm64-v8a)** | Thin Kotlin + NativeActivity (`pkg/app_android`) | 16 KiB-aligned `libjchess.so` + bundled PIE engines (`app-debug.apk` / `app-release-unsigned.apk`) |
| **Linux Desktop (x86_64)** | Wayland/X11 + Vulkan (`pkg/app_desktop`) | Self-contained `jchess-linux-x86_64.tar.gz` with bundled `lib/libwgpu_native.so` (`$ORIGIN/lib`) |
| **macOS Desktop (arm64)** | Native AppKit + Metal (`pkg/app_desktop`) | Native `jchess-macos-arm64.tar.gz` |
| **iOS (arm64 / sim)** | Thin SwiftUI + MetalKit (`pkg/app_ios` + `ios/`) | `libjchess_ios.a` (MIT App Store flavor + full sideload flavor) |

---

## Visual Showcase

All **101 deterministic Metal GPU VRT states** (across 8 viewport presets), the live Linux Hyprland `1576 × 950` cold-launch capture, and **24 live physical hardware captures** (Pixel 11 + Nothing Phone (2a)) are documented in **[docs/UI_STATES_CATALOG.md](docs/UI_STATES_CATALOG.md)**.

| Live Linux Desktop (`1576 × 950`) | Desktop 6-Engine Master-Detail |
|---|---|
| ![Live Linux Desktop](docs/ui_states/desktop/01_live_hyprland_1576x950.png) | ![Desktop Engines](docs/ui_states/vrt/45_desktop_sheet_engines.png) |

| Mobile Unified Lichess Settings | Docked Game Report v3 + Retry Drill |
|---|---|
| ![Mobile Settings](docs/ui_states/vrt/12_portrait_sheet_settings.png) | ![Docked Report Retry Drill](docs/ui_states/vrt/66_portrait_report_retry_drill.png) |

---

## Key Features

- **Board-First Craft & Atomic Design System (`pkg/ui_kit`):** 1:1 finger-tracked piece drag + tap-to-move, resizable board divider, 5 WCAG-AA verified themes in Dark & Porcelain Light modes, 3 SVG piece sets (`regent`, `pebble`, `vertex`), tabular `IBM Plex Mono` telemetry, `Outfit` UI typography, and full `prefers-reduced-motion` support.
- **4-Tier Responsive Desktop Workbench:** Flush `52dp` pure-SVG activity rail, collapsible `260dp` left drawer (`Ctrl+B` for Repertoire SRS, Local Reference DB, Live GM Broadcasts), flat graphite integrated inspector (`Analysis | Explorer | Report | Notes`), 2-column algebraic move table, concurrent multi-engine kibitzers, keyboard shortcuts (`?`), and right-click colored arrows/highlights.
- **Verified Chess Core & Full PGN Round-Trip (`pkg/chess`):** Perft-verified FIDE + Chess960 (`#0–959` Scharnagl) movegen, branching `MoveTree`, full PGN round-trip (`{comments}`, NAGs `$1–$19`, `[%cal]`, `[%csl]`, `[%clk]`), offline 3,865-entry CC0 opening book, SQLite auto-save, and pure-Blood PNG & animated GIF89a board export.
- **Capability-Driven 6-Engine Analysis (`pkg/engine`, `pkg/analysis`):** UI renders strictly from engine capability flags (zero hardcoded engine-name switches), monotonic generation routing (`gen`) preventing stale evals, real SEE sacrifice detection for `!! Brilliant`, null-move threat detection, docked **Game Report v3** with interactive **Retry Mistakes** drill, and animated per-engine weight download progress (`ui_kit.DownloadPhase`).
- **Unified Lichess Hub (`pkg/masters`):** Single consolidated **Lichess** card in `Settings` (OAuth 2.0 PKCE account, opt-in `Cloud eval`, 1-tap `Opening Explorer` for `Masters | Lichess | My Games`, and `Study / Broadcast URL` paste) plus on-demand 7-piece Lichess Tablebase.
- **Play Mode & Offline Nearby BLE 2-Player:** 2-step Quick-Fire Play hub (`Computer | Pass & Play | Nearby`), 11 Lichess time-control presets + Fischer / Simple Delay / Bronstein bonus modes, Natural AI pacing, Lichess-style single premove (`0.0s`), dramatic VS splash, and offline Bluetooth LE GATT matches between Android & Linux Desktop (BlueZ D-Bus).

---

## Shipped 6-Engine Selector & Capabilities

| Engine | Role | License | Android | iOS App Store | iOS Sideload | Desktop | Distinctive Capabilities |
|---|---|---|---|---|---|---|---|
| **Stockfish 19** | Reference | GPLv3 | ✓ | ✗ | ✓ | ✓ | `UCI_ShowWDL`, `UCI_Elo`, `Skill Level`, static NNUE `eval`, Syzygy |
| **Patricia 5.1** | Attacking | MIT | ✓ | ✓ | ✓ | ✓ | Hyper-aggressive High-EAS style, `Skill_Level` 1–21 |
| **Berserk 14** | Sharp C | GPLv3 | ✓ | ✗ | ✓ | ✓ | `Contempt`, `Normalize`, `WDL`, sharp pure-C NNUE |
| **PlentyChess 8** | Threat NNUE | GPLv3 | ✓ | ✗ | ✓ | ✓ | Threat-input NNUE, `Minimal` UCI output, Syzygy |
| **Leela (Lc0)** | Neural MCTS | GPLv3 | ✓ | ✗ | ✓ | ✓ | `VerboseMoveStats` (P/N/Q/V/D/M), policy & visit-share arrows, on-demand `~35 MB` net |
| **Maia-2** | Human Prior | MIT | ✓ | ✓ | ✓ | ✓ | `(elo_self, elo_oppo)` 1100–1900 ONNX/CoreML prior, System 1+2 *Human Trap* badges, on-demand `~42 MB` net |

*(Additional Desktop/Remote UCI catalog adapters for Toby 2, Reckless, and Obsidian live in `pkg/engine/src/catalog.blood`.)*

---

## Workspace Architecture

```text
pkg/
├── chess/          # FIDE + Chess960 movegen, FEN, SAN, branching MoveTree, full PGN round-trip
├── engine/         # Universal UCI core, generation router, catalog, typed adapters, coordinator
├── analysis/       # Move quality, SEE !! Brilliant, Only-Move, null-move threat, Maia-2 tensor math, Game Report
├── masters/        # Lichess Explorer (Masters/Lichess/Player), OAuth PKCE, Cloud Eval, rate-limit backoff
├── openings/       # Offline 3,865-entry CC0 opening name book
├── storage/        # SQLite game persistence, reference DB, SRS repertoire cards, net manifests
├── assets_svg/     # Embedded SVG piece sets (regent/pebble/vertex) & monochrome UI icons
├── ui_kit/         # Chess-agnostic Atomic Design system (tokens, kit, atoms, molecules, download, organisms, overlays, i18n)
├── ui_chess/       # Shared BoardApp state machine, mobile & 4-tier desktop workbench, play mode, premove, proofs
├── ui_harness/     # 101-state headless GPU VRT harness & interaction tests
├── vrt_render/     # Pure-Blood board rasterizer, PNG & animated GIF89a LZW encoder
├── app_desktop/    # Linux (Wayland/X11 + wgpu-native) & macOS (Metal) desktop host
├── app_android/    # Android arm64 16 KiB cdylib + JNI bridge
└── app_ios/        # iOS staticlib host (App Store MIT + Sideload flavors)
```

---

## Documentation

- **[docs/UI_STATES_CATALOG.md](docs/UI_STATES_CATALOG.md)** — Exhaustive 101-state GPU VRT catalog + contact sheets + live hardware gallery
- **[docs/DESKTOP_SPEC.md](docs/DESKTOP_SPEC.md)** — 4-tier responsive Desktop workbench, flat graphite inspector, keyboard shortcuts, and Linux `wgpu-native` packaging
- **[docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)** — `pkg/ui_kit` Atomic architecture, tonal elevation, WCAG-AA contrast proofs, and `DownloadPhase` microanimations
- **[docs/SPEC.md](docs/SPEC.md)** — Product specification and vertical slice status
- **[docs/CONTEXT.md](docs/CONTEXT.md)** — Canonical domain glossary
- **[docs/DECISIONS.md](docs/DECISIONS.md)** — Architectural decision log
- **[pkg/ui_harness/README.md](pkg/ui_harness/README.md)** — Headless 101-state VRT harness usage
- **[ios/README.md](ios/README.md)** — SwiftUI + MetalKit iOS host setup

---

## Development, Packaging & Verification

Requires **Blood `0.0.25`** (pinned in [`workspace.blood`](workspace.blood)).

```bash
# Enable local pre-commit & pre-push verification hooks
git config core.hooksPath .githooks

# Full local verification gate (blood check --all-errors, 0 lint, 0 dead, unit tests, 16 KiB Android cdylib, invariant audit)
./scripts/verify.sh

# Build, bundle wgpu-native v29.0.1.1 ($ORIGIN/lib), and run the real-renderer Mesa Vulkan smoke gate (Linux x86_64)
./scripts/package_linux_desktop.sh build/desktop

# Build Android arm64 16 KiB cdylib / iOS sim arm64 staticlib
./scripts/build_android_cdylib.sh
./scripts/build_ios_staticlib.sh

# Render all 101 headless GPU VRT states + contact sheets locally (macOS Metal / Linux Vulkan)
JCHESS_HARNESS_OUT=/tmp/jchess-vrt JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
```

---

## License & Credits

GNU General Public License v3.0 or later — see [LICENSE](LICENSE).

- **Per-Engine Licenses:** Documented in [`pkg/engine/src/catalog.blood`](pkg/engine/src/catalog.blood) (GPLv3 / MIT). The iOS App Store flavor ships MIT-only local engines (`Patricia` + `Maia-2`).
- **Assets Provenance:** Piece SVG provenance in [assets/licenses/pieces-SOURCE.txt](assets/licenses/pieces-SOURCE.txt), fonts (`Outfit`, `IBM Plex Mono`) in [assets/licenses/fonts-SOURCE.txt](assets/licenses/fonts-SOURCE.txt), and CC0 opening names in [assets/openings/SOURCE.txt](assets/openings/SOURCE.txt).
