# jchess Design System (`pkg/ui_kit`)

`pkg/ui_kit` is a standalone, chess-agnostic Atomic Design UI kit written in pure **Blood (`0.0.25`)**, shared identically across Android, iOS, Linux Desktop, and macOS Desktop.

## Atomic Architecture

| Layer | File | Responsibility |
|---|---|---|
| **Tokens** | [`tokens.blood`](../pkg/ui_kit/src/tokens.blood) | `SizeClass`, `PointerDensity`, `Metrics`, `ButtonKind`, `ThemeTokens` (Dark + Porcelain Light semantic roles), WCAG 2.x luminance & AA contrast proofs |
| **Style Kit** | [`kit.blood`](../pkg/ui_kit/src/kit.blood) | Frame-local `Kit.build(mut v, tok)` compiling all `ui.StyleId` tokens once per frame (including dedicated flat graphite `desk_*` Desktop tokens with zero mobile regressions) |
| **Atoms** | [`atoms.blood`](../pkg/ui_kit/src/atoms.blood) | `hairline`, `fill_button`, `info_button`, `loading_spinner`, `progress_bar` |
| **Molecules** | [`molecules.blood`](../pkg/ui_kit/src/molecules.blood) | `action_pair`, `menu_row`, `toggle_row`, `toggle_row_sub`, `stepper_row`, `stepper_row_disabled`, `disclosure_box`, `metric_tile_sub`, `preflight_card` |
| **Organisms** | [`organisms.blood`](../pkg/ui_kit/src/organisms.blood), [`download.blood`](../pkg/ui_kit/src/download.blood) | `sheet_header` (`40 × 4.5dp` swipe-down grab handle inside `22dp` touch zone on mobile; hidden on centered Desktop modals) & `DownloadPhase` / `download_progress_row` (animated connecting/verifying shimmer, determinate fill + leading glow, live tabular MB / % / speed readout, Cancel / Retry / Ready) |
| **Overlays** | [`overlays.blood`](../pkg/ui_kit/src/overlays.blood) | `sheet_scrim_dismiss`, `confirm_dialog` (Escape + tap-outside + equal-track `Cancel \| Verb`) |
| **i18n** | [`i18n.blood`](../pkg/ui_kit/src/i18n.blood) | Zero-allocation compile-time `Locale` (`EnUs`, `Pseudo`) + `UiText` keys |

## Tonal Elevation Ladder (`L0` → `L3`) & Flat Graphite Desktop Shell

Every theme implements four distinct surface tiers in both **Dark** and **Porcelain Light** (`#F7F6F2` → `#FFFFFF` → `#EFEDE7`) modes, eliminating box-inside-a-box clutter:

- **Mobile L0–L3:** `bg` (`#0F1112` / `#F7F6F2`) → `surface` (`#171A1C` / `#FFFFFF`) → `surface_elevated` (`#202427` / `#F3F1EB`) → `surface_l3` (`#2A2F33` / `#E5E2DA`).
- **Desktop Flat Graphite (`desk_*`):** `desk_canvas` (`#14171B`) → `desk_rail` / `desk_docbar` (`#16191D`) → `desk_inspector` (`#191D22`) separated by `1dp` opaque `desk_sep` (`#31363E`), with full Porcelain Light parity.

## Shipped Themes & WCAG-AA Contrast Contract

All 5 shipped primary accents and all Dark/Light semantic status pairs (`success`, `warning`, `danger`, `info`) are machine-verified in [`ui_kit_tests.blood`](../pkg/ui_kit/src/ui_kit_tests.blood) to pass **WCAG AA normal text (`>= 4.5:1`)**:

| Theme | Accent Hex (Dark / Light) | Role |
|---|---|---|
| **Tournament Green** *(default)* | `#047857` | Neutral obsidian + classic tournament board |
| **Obsidian Ruby** | `#E11D48` / `#BE123C` | Monochrome graphite + Ruby Rose accent (distinct from Danger `#DC2626`) |
| **Midnight Slate** | `#4F46E5` | Cool obsidian + slate-blue board |
| **Warm Walnut** | `#C2410C` / `#9A3412` | Warm charcoal + Terracotta accent (distinct from Warning `#F59E0B`) |
| **Radiant Indigo** | `#6D28D9` | Deep indigo + electric violet accent |

## Interaction & Hierarchy Rules

- **One Primary CTA per screen/step:** Selected chips, tabs, segmented controls, and engine/opponent cards use tonal selection (`selected_surface` + `1px` `selected_border`), reserving solid Primary fill strictly for the single primary CTA.
- **Typography:** `Outfit` (`Regular`, `Medium`, `SemiBold`, `Bold`) with `TextTrim.Cap`; `IBM Plex Mono` (`FACE_TABULAR_MONO`, `tabular_digits: true`) for evals, clocks, depth, download MB/s, and KPI percentages so digits never jitter.
- **Hit Targets (`Metrics.for_density`):**
  - `PointerDensity.Touch`: `min_target_dp >= 48.0`, `row_height_dp = 48.0`, `action_height_dp = 44.0`
  - `PointerDensity.Pointer`: `min_target_dp >= 36.0`, `row_height_dp = 40.0`, `action_height_dp = 38.0`

## Motion & Reduced-Motion Curves

- **Time-Control Adaptive Piece Tempo (`TimeControl.anim_duration_ms`):** Bullet `60ms`, Blitz `110ms`, Rapid `160ms`, Classical/Untimed `200ms`.
- **Natural AI Pacing:** Fast local computation held by a human-like think timer while the AI clock genuinely ticks (`250–450ms` forced/scramble, `400–850ms` opening, `350ms–3.8s` middlegame scaled by TC).
- **Download Progress Microanimations:** Monotonic `tick_ms` animation clock driving connecting/verifying shimmer sweeps and determinate fill leading-edge pulse; collapses to static progress indicators when `reduced_motion == true`.
- **Mobile Bottom Sheets:** 1:1 vertical drag tracking with release-only dismiss (`>= 96dp`) and smooth auto-settle spring snap-back/dismissal.

## Storybook Specimens & Catalog

- **VRT & Storybook Specimens:** [`docs/ui_states/vrt/`](ui_states/vrt/) (`57_storybook_play_controls_dark.png`, `58_storybook_play_controls_light.png`)
- **Motion Evidence GIF:** [`docs/ui_states/motion/workspace_tabs_and_report.gif`](ui_states/motion/workspace_tabs_and_report.gif)
- **Full 101-State Catalog:** [`docs/UI_STATES_CATALOG.md`](UI_STATES_CATALOG.md)
