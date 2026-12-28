# `pkg/ui_harness` — Pure-Blood Exhaustive Headless UI State Renderer & Test Harness

Ultra-fast, zero-window, deterministic UI state testing and visual contact-sheet generation for `jchess` using pure Blood `pkg/ui` APIs (`ui.Scene`, `ui.FakeShell`, `ui.OutlineText`, `ui.Window.headless`, and `ui.SurfaceMode.Headless` + `Window.read_pixels` / `Window.screenshot`).

Reuses `ui_chess.BoardApp`, `ui_chess.draw`, and `ui_chess.on` directly across **101 curated UI states** and **8 viewport presets**.

## Quick Start

### 1. Run all headless state & interaction tests
```bash
# Full native suite (FakeShell + Window.headless + pointer/key/activate interactions + GPU offscreen smoke):
blood test pkg/ui_harness/

# Pure-Blood VM-safe catalog determinism test (works on NixOS without native clang-wrapper FFI):
blood test --engine vm pkg/ui_harness/ --skip-tag native_ui
```

### 2. Render all 101 UI states into tiled contact-sheet grids (+ individual PNGs)
```bash
# Build and run the headless GPU renderer (zero OS windows):
JCHESS_HARNESS_OUT=vrt-out/harness JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
```

Outputs (default directory: `vrt-out/harness/`):
- `vrt-out/harness/grid_portrait.png` — Visual overview grid of all Portrait (`412 × 915`) and Compact (`320 × 568`) states
- `vrt-out/harness/grid_wide.png` — Visual overview grid of all Landscape (`915 × 412`) and Desktop (`1120 × 720` / `780 × 950` / `960 × 640` / `1280 × 800` / `1576 × 950`) states
- `vrt-out/harness/<state_id>.png` — Individual full-resolution PNG per state (when `JCHESS_HARNESS_MODE=all`)

### Configuration via Environment Variables
| Variable | Default | Options / Description |
| --- | --- | --- |
| `JCHESS_HARNESS_OUT` | `vrt-out/harness` | Output directory for grids and PNGs |
| `JCHESS_HARNESS_MODE` | `all` | `all` (grids + individual PNGs), `grid` (grids only), `fakeshell` (no GPU, pure `FakeShell` + `Window.headless` dry-run) |
| `JCHESS_HARNESS_FILTER` | `""` | Substring filter on state `id` or `group` (e.g. `sheet_`, `portrait`, `landscape`, `desktop`, `light`) |
| `JCHESS_HARNESS_SCALE` | `1x` | `1x` (`BackingScale.Scale1x`, fastest) or `2x` (`BackingScale.Retina2x`) |

## State Axes Covered (101 States · 8 Viewport Presets)
- **Viewports / Layouts:** `Portrait` (`412 × 915`, 49 states), `Compact` (`320 × 568`, 8 states), `Landscape` (`915 × 412`, 17 states), `Desktop` (`1120 × 720`, 23 states), plus 4 responsive Desktop tiers (`DesktopTiled 780 × 950`, `DesktopCompact 960 × 640`, `DesktopStandard 1280 × 800`, `DesktopWide 1576 × 950`).
- **Themes / Surface Modes:** `Green`, `BloodDark` (Obsidian Ruby Rose), `BloodLight` (Porcelain Light), `MidnightSlate`, `Walnut`, `RadiantIndigo`.
- **Game, Play & Analysis States:** Empty startpos, live 3-line MultiPV + Cloud Eval, branching variation tree, pawn promotion picker, Syzygy endgame, docked Game Report v3 + Retry Mistakes drill, active Play clocks + low-time replenish + Simple Delay shield, single premove tint, VS splash, BLE draw offer, Game Over checkmate, Storybook specimens.
- **Tabs & Sheets:** `Moves`, `Explorer` (`Masters | Lichess | My Games`), `Report`, `Notes`; all modal sheets (`Engines`, `Appearance`, `Settings` with unified Lichess hub, `CommandMenu`, `FullVariations`, `ImportExport`, `BoardEditor`, `PlaySetup` Step 1/2 + disclosure + preflight cards, `NewGame`, `SavedGames`, `Tablebase`, `MoveContext`, `MoveNote`, `BoardActions`, `About`, `MaiaBreakdown`, `ConfirmDialog`).

See [`docs/UI_STATES_CATALOG.md`](../../docs/UI_STATES_CATALOG.md) for the complete 101-state table and committed visual gallery.

## How to Add a New State or Axis
1. **Add a single state:** Append a new `UiStateSpec { ... }` entry in `build_state_catalog()` in `pkg/ui_harness/src/states.blood` (all optional fields have sensible defaults).
2. **Add a new game/data preset:** Add a variant to `PositionPreset` and handle it in `build_app()` in `pkg/ui_harness/src/states.blood`.
3. **Add a new viewport/platform preset:** Add a variant to `ViewportPreset`, specify its `(w, h, LayoutMode)` in `ViewportPreset.dims()`, and add a `render_viewport_bucket(...)` call in `render_all_gpu()` (`pkg/ui_harness/src/render.blood`).
4. **Add an interaction test:** Add a `@tag("native_ui") test "..."` in `pkg/ui_harness/src/harness_tests.blood`.
