# `pkg/ui_harness` — Pure-Blood Headless UI State Renderer, Component Exporter & E2E Harness

Deterministic, zero-window UI state testing, same-scene component specimen exporting, and visual contact-sheet generation for `jchess` using pure Blood `pkg/ui` APIs (`ui.Scene`, `ui.FakeShell`, `ui.OutlineText`, `ui.Window.headless`, and `ui.SurfaceMode.Headless`).

Covers **178 curated screen states** across **9 viewport presets**, plus **9 curated component stories** (shared from `pkg/ui_stories`) rendered across Dark/Light × Touch/Pointer + 5-Theme strip.

## Quick Start

### 1. Run headless state, component, and E2E interaction tests
```bash
# Full native suite (FakeShell + Window.headless + pointer/key/activate + component 5-point hit/disabled gate):
blood test pkg/ui_harness/

# Pure-Blood VM-safe catalog & enum-coverage tests:
blood test --engine vm pkg/ui_harness/ --skip-tag native_ui
```

### 2. Export 1:1 GPU component specimens + same-scene `manifest.jsonl`
```bash
JCHESS_HARNESS_OUT=vrt-out/components JCHESS_HARNESS_MODE=components blood run pkg/ui_harness/
uv run python scripts/gen_design_site.py --components vrt-out/components --out vrt-out/review
```

### 3. Render all 178 UI states into tiled contact-sheet grids (+ individual PNGs)
```bash
JCHESS_HARNESS_OUT=vrt-out/harness JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
```

### Configuration via Environment Variables
| Variable | Default | Options / Description |
| --- | --- | --- |
| `JCHESS_HARNESS_OUT` | `vrt-out/harness` | Output directory for grids, PNGs, and `manifest.jsonl` |
| `JCHESS_HARNESS_MODE` | `all` | `all` (grids + PNGs), `grid` (grids only), `gpu` (strict GPU), `components` (same-scene component PNGs + `manifest.jsonl`), `fold` (24-state foldable GPU matrix), `motion` (3 genuinely animated 5-frame GPU filmstrips), `lint` (`ui.lint_layout` across all 178 states), `fakeshell` (no-GPU dry run) |
| `JCHESS_HARNESS_STRICT_GPU` | `""` | Set `1` to fail if offscreen GPU renderer is unavailable |
| `JCHESS_HARNESS_FILTER` | `""` | Substring filter on state `id` or `group` (fails if 0 states match) |
| `JCHESS_HARNESS_SCALE` | `1x` | `1x` (`BackingScale.Scale1x`) or `2x` (`BackingScale.Retina2x`) |

See [`docs/UI_STATES_CATALOG.md`](../../docs/UI_STATES_CATALOG.md) for the complete 178-state catalog and [`docs/QA_FLOWS_INVENTORY.md`](../../docs/QA_FLOWS_INVENTORY.md) for repeatable E2E QA flows.
