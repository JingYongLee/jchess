# `pkg/ui_harness` — Pure-Blood Exhaustive Headless UI State Renderer & Test Harness

Ultra-fast, zero-window, deterministic UI state testing and visual contact-sheet generation for `jchess` using pure Blood `pkg/ui` APIs (`ui.Scene`, `ui.FakeShell`, `ui.OutlineText`, `ui.Window.headless`, and `ui.SurfaceMode.Headless` + `Window.read_pixels` / `Window.screenshot`).

Reuses `ui_chess.BoardApp`, `ui_chess.draw`, and `ui_chess.on` directly with zero Rune or external UI layers.

## Quick Start

### 1. Run all headless state & interaction tests
```bash
# Full native suite (FakeShell + Window.headless + pointer/key/activate interactions + GPU offscreen smoke):
blood test pkg/ui_harness/

# Pure-Blood VM-safe catalog determinism test (works even on NixOS without native clang-wrapper FFI):
blood test --engine vm pkg/ui_harness/ --skip-tag native_ui
```

### 2. Render all 24 UI states into tiled contact-sheet grids (+ individual PNGs)
```bash
# Build and run the headless GPU renderer (zero OS windows):
blood build ui_harness.main -o build/ui-harness
./build/ui-harness
```

Outputs (default directory: `vrt-out/harness/`):
- `vrt-out/harness/grid_portrait.png` — 4-column visual overview grid of all Portrait (`412×915`) and Compact (`320×568`) states
- `vrt-out/harness/grid_wide.png` — 2-column visual overview grid of all Landscape (`915×412`) and Desktop (`1120×720`) states
- `vrt-out/harness/<state_id>.png` — Individual full-resolution PNG per state (when `JCHESS_HARNESS_MODE=all`)

### Configuration via Environment Variables
| Variable | Default | Options / Description |
| --- | --- | --- |
| `JCHESS_HARNESS_OUT` | `vrt-out/harness` | Output directory for grids and PNGs |
| `JCHESS_HARNESS_MODE` | `all` | `all` (grids + individual PNGs), `grid` (grids only), `fakeshell` (no GPU, pure `FakeShell` + `Window.headless` dry-run) |
| `JCHESS_HARNESS_FILTER` | `""` | Substring filter on state `id` or `group` (e.g. `sheet_`, `portrait`, `landscape`, `light`) |
| `JCHESS_HARNESS_SCALE` | `1x` | `1x` (`BackingScale.Scale1x`, fastest) or `2x` (`BackingScale.Retina2x`) |

## State Axes Covered (24 States)
- **Themes / Surface Modes:** `BloodDark` (`.Dark`), `BloodLight` (`.Light`), `RadiantIndigo` (`.Dark`), `Walnut` (`.Dark`), `Green` (`.Dark`)
- **Viewports / Layouts:** `Portrait` (`412×915`), `Compact` (`320×568` Break-UI), `Landscape` (`915×412`), `Desktop` (`1120×720`)
- **Game & Data States:** Empty startpos (waiting for engine), live 3-line MultiPV Sicilian + best/threat arrows, branching variation tree, pawn promotion picker overlay, Syzygy endgame (≤7 pieces), computed Game Review report, flipped Black perspective
- **Tabs:** `Lines`, `Moves`, `Masters`, `Report`
- **Sheets / Modals:** `Engines`, `Appearance`, `Settings`, `CommandMenu`, `FullVariations`, `ImportExport`
- **Banners & Controls:** `ImportError` banner, `engine_paused: true`, `show_threat: true`

## How to Add a New State or Axis
1. **Add a single state:** Append a new `UiStateSpec { ... }` entry in `build_state_catalog()` in `pkg/ui_harness/src/states.blood` (all optional fields have sensible defaults).
2. **Add a new game/data preset:** Add a variant to `PositionPreset` and handle it in `build_app()` in `pkg/ui_harness/src/states.blood`.
3. **Add a new viewport/platform preset:** Add a variant to `ViewportPreset`, specify its `(w, h, LayoutMode)` in `ViewportPreset.dims()`, and add a `render_viewport_bucket(...)` call in `render_all_gpu()` (`pkg/ui_harness/src/render.blood`).
4. **Add an interaction test:** Add a `@tag("native_ui") test "..."` in `pkg/ui_harness/src/harness_tests.blood` using `click_id(mut scene, mut app, id)` or `scene.input_with(mut app, ui.Input.{Move,Down,Up,Activate,Focus,Key}, ui_chess.draw, harness_on)`.

## Performance & Allocation Notes
- **One offscreen GPU window per viewport bucket:** `render_viewport_bucket` opens a single `ui.SurfaceMode.Headless` window per `ViewportPreset` and uploads the SVG piece & toolbar icon atlases once, reusing them across every state in that bucket.
- **Warm-up frames & instant motion:** Every scene calls `scene.prefer(.Instant)` and steps 2 frames (warm-up + steady-state) so layout and text metrics settle deterministically.
- **Zero-alloc pixel readback:** Reuses a single `px_buf: Vec<u8>` across all states in a bucket via `win.read_pixels(mut px_buf)`.

## NixOS Note
On NixOS hosts, `blood`'s bundled `clang-wrapper` symlinks `resource-root/include/__stddef_header_macro.h` outside the `pkg/ui` cache directory, which causes Blood's native C dependency checker to refuse linking `pkg/ui`'s Linux C shims locally. Standard Linux (e.g. Ubuntu CI in `.github/workflows/ci.yml`), macOS, and Windows build and run the full native GPU harness (`blood test pkg/ui_harness/` and `blood build ui_harness.main`) out of the box.
