# jchess Design System (`pkg/ui_kit`)

`pkg/ui_kit` is a standalone, chess-agnostic Atomic Design UI kit written in pure Blood (`0.0.24`), shared identically across Android, iOS, and Desktop.

## Atomic Architecture

| Layer | File | Responsibility |
|---|---|---|
| **Tokens** | [`tokens.blood`](../pkg/ui_kit/src/tokens.blood) | `SizeClass`, `PointerDensity`, `Metrics`, `ButtonKind`, `ThemeTokens`, WCAG 2.x luminance & AA contrast proofs |
| **Style Kit** | [`kit.blood`](../pkg/ui_kit/src/kit.blood) | Frame-local `Kit.build(mut v, tok)` compiling all `ui.StyleId` tokens once per frame |
| **Atoms** | [`atoms.blood`](../pkg/ui_kit/src/atoms.blood) | `hairline`, `fill_button`, `info_button`, `loading_spinner`, `progress_bar` |
| **Molecules** | [`molecules.blood`](../pkg/ui_kit/src/molecules.blood) | `action_pair`, `menu_row`, `toggle_row`, `toggle_row_sub`, `stepper_row`, `stepper_row_disabled`, `disclosure_box`, `metric_tile`, `metric_tile_sub` |
| **Organisms** | [`organisms.blood`](../pkg/ui_kit/src/organisms.blood) | `sheet_header` (`36×4dp` grab handle + pinned title + `Done`) |
| **Overlays** | [`overlays.blood`](../pkg/ui_kit/src/overlays.blood) | `sheet_scrim_dismiss`, `confirm_dialog` (Escape + tap-outside + equal-track `Cancel \| Verb`) |
| **i18n** | [`i18n.blood`](../pkg/ui_kit/src/i18n.blood) | Zero-allocation compile-time `Locale` (`EnUs`, `Pseudo`) + `UiText` keys |

## Tonal Elevation Ladder (`L0` → `L3`)

Every theme implements four distinct surface tiers in both **Dark** and **Porcelain Light** (`#F7F6F2` → `#FFFFFF` → `#EFEDE7`) modes, eliminating box-inside-a-box clutter:

- **L0 (`bg`):** Base viewport canvas (`#0F1112` Tournament Green Dark / `#F7F6F2` Porcelain Light)
- **L1 (`surface`):** Primary workspace panel & modal card container (`#171A1C` / `#FFFFFF`)
- **L2 (`surface_elevated`):** Grouped inset sections, floating capsule dock, KPI tiles (`#202427` / `#F3F1EB`)
- **L3 (`surface_l3`):** Hover/pressed fills & progress tracks (`#2A2F33` / `#E5E2DA`)

## Shipped Themes & WCAG-AA Contrast Contract

All 5 shipped primary accents are machine-verified in [`ui_kit_tests.blood`](../pkg/ui_kit/src/ui_kit_tests.blood) to pass **WCAG AA normal text (`>= 4.5:1`)** with `#FFFFFF` button ink:

| Theme | Accent Hex | Role |
|---|---|---|
| **Tournament Green** *(default)* | `#047857` | Neutral obsidian + classic tournament board |
| **Obsidian Ruby** | `#DC2626` | Monochrome graphite + surgical ruby accent |
| **Midnight Slate** | `#4F46E5` | Cool obsidian + slate-blue board |
| **Warm Walnut** | `#B45309` | Warm charcoal + walnut wood board |
| **Radiant Indigo** | `#6D28D9` | Deep indigo + electric violet accent |

## Typography & Touch-Target Contracts

- **UI Typography:** `Outfit` (`Regular`, `Medium`, `SemiBold`, `Bold`) with `TextTrim.Cap` for optical vertical centering.
- **Numeric / Tabular Telemetry:** `IBM Plex Mono` (`FACE_TABULAR_MONO`, `tabular_digits: true`) strictly for evaluations, clocks (`MM:SS` / `00:SS.T`), depth, ACPL, and KPI percentages so digits never jitter.
- **Hit Targets (`Metrics.for_density`):**
  - `PointerDensity.Touch`: `min_target_dp >= 48.0`, `row_height_dp = 48.0`, `action_height_dp = 44.0`
  - `PointerDensity.Pointer`: `min_target_dp >= 36.0`, `row_height_dp = 40.0`, `action_height_dp = 38.0`

## Responsive Breakpoints & Modal Geometry

- **Compact (`< 600dp`):** Single-column board-first portrait + bottom sheets with `inset_bottom` safe-area reservation.
- **Medium (`600–839dp`):** Adaptive spacing.
- **Expanded (`>= 840dp`):** Landscape/Desktop two-column split, 6-engine **Master-Detail** selector (Option 4B), 2-row time-control grid, 1-row board theme picker, and centered floating modal cards (`max_w: 640dp` / `740dp`) on Desktop (`>= 960dp`).

## Motion & Reduced-Motion Curves

- **Time-Control Adaptive Piece Tempo (`TimeControl.anim_duration_ms`):** Bullet `60ms`, Blitz `110ms`, Rapid `160ms`, Classical/Untimed `200ms`.
- **Natural AI Pacing:** Fast local computation held by a human-like think timer while the AI clock genuinely ticks (`250–450ms` forced/scramble, `400–850ms` opening, `350ms–3.8s` middlegame scaled by TC).
- **Reduced Motion:** `reduced_motion == true` collapses animations to `0ms`, skips the VS splash, and executes AI moves immediately.

## Storybook Specimens & Motion Evidence

- **VRT & Storybook Specimens:** [`docs/ui_states/vrt/`](ui_states/vrt/) (`57_storybook_play_controls_dark.png`, `58_storybook_play_controls_light.png`)
- **Motion Evidence GIFs:** [`docs/ui_states/motion/`](ui_states/motion/)
- **Full 58-State Catalog:** [`docs/UI_STATES_CATALOG.md`](UI_STATES_CATALOG.md)
