# jchess Design System (`pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`)

`pkg/ui_kit` is a standalone, chess-agnostic Atomic Design UI kit written in pure **Blood (`0.0.28`)**, shared identically across Android, iOS, Linux Desktop, macOS Desktop, and the native interactive Storybook (`pkg/app_storybook`).

## Atomic Architecture

| Layer | File | Responsibility |
|---|---|---|
| **Tokens** | [`tokens.blood`](../pkg/ui_kit/src/tokens.blood) | `SizeClass`, `PointerDensity`, `Metrics` (`Touch 48dp` / `Pointer 36dp`), `ButtonKind`, 5 `ChromeTheme` presets (`Green`, `Ruby`, `Slate`, `Walnut`, `Indigo`), `ThemeTokens` (Dark + Porcelain Light semantic, presence, focus, border, scrim & desktop tokens), WCAG 2.1 (`0.04045`) AA & AAA luminance/contrast proofs |
| **Style Kit** | [`kit.blood`](../pkg/ui_kit/src/kit.blood) | Frame-local `Kit.build_with_metrics_and_faces` / `Kit.build_with_locale` compiling all `ui.StyleId` tokens once per frame (`btn_disabled`, `dot_online`/`warning`/`offline`, `pressed_border` focus cues, `*_wrap` `TextTrim.None` styles, OKLCH-derived `desk_*` & `desk_overlay*` tokens) |
| **Atoms** | [`atoms.blood`](../pkg/ui_kit/src/atoms.blood) | `hairline`, `fill_button`, `fill_button_opt` (first-class `ui.DISABLED` support), `info_button`, `loading_spinner` (`reduced_motion`-aware), `progress_bar` |
| **Molecules** | [`molecules.blood`](../pkg/ui_kit/src/molecules.blood) | `ButtonSpec` + `action_pair_spec` / `action_pair`, `menu_row`, `toggle_row`, `toggle_row_sub`, `stepper_row`, `stepper_row_disabled`, `disclosure_box`, `metric_tile_sub`, `preflight_card` |
| **6 Extracted Primitives** | [`primitives.blood`](../pkg/ui_kit/src/primitives.blood) | `TextField` (`text_field_scaffold`), `IconSlot` + `icon_button`, `SegmentedControl` (`segmented_tabs`), `Badge`/`StatusPill` (`BadgeTone` 9 tones, `status_pill`, `status_badge`, `presence_row`), `EmptyState` (`empty_state`), `OverlayShell`/`AlertDialog` (`overlay_card_style`, `alert_dialog`) |
| **Organisms** | [`organisms.blood`](../pkg/ui_kit/src/organisms.blood), [`download.blood`](../pkg/ui_kit/src/download.blood) | `sheet_header` (`40 × 4.5dp` swipe-down grab handle inside `22dp` touch zone on mobile; hidden on centered Desktop modals) & `DownloadPhase` / `download_progress_row` |
| **Overlays & Surfaces** | [`overlays.blood`](../pkg/ui_kit/src/overlays.blood), [`surfaces.blood`](../pkg/ui_kit/src/surfaces.blood) | `sheet_scrim_dismiss`, `confirm_dialog`, `SurfaceTier` (`Popover`, `Palette`, `TwoPane`, `Compact`, `MobileSheet`), `place_popover`, `fuzzy_score` |
| **i18n** | [`pkg/i18n`](../pkg/i18n/src/i18n.blood) + [`ui_kit/src/i18n.blood`](../pkg/ui_kit/src/i18n.blood) | Pure `pkg/i18n` localization & chess notation crate (6 locales + `Pseudo`; FAN/SAN/LocalizedSAN) with `ui_kit/src/i18n.blood` legacy bridge |
| **Shared Story Registry** | [`ui_stories.blood`](../pkg/ui_stories/src/ui_stories.blood) | Platform-agnostic 9-story component registry (`caps: []`, zero chess/engine/storage deps) + `jchess-storybook://<story_id>` deep-link resolver |

## Canonical Surface Taxonomy (`S0–S4`)

Shared across [`ui_kit.SurfaceTier`](../pkg/ui_kit/src/surfaces.blood) and [`desktop_surfaces.blood`](../pkg/ui_chess/src/desktop_surfaces.blood):
- **`S0` Popover (`SurfaceTier.Popover`):** Lightweight anchored overlay (e.g. Desktop `CommandMenu`).
- **`S1` Palette (`SurfaceTier.Palette`):** Top-weighted keyboard command runner (`CommandPalette`, `Ctrl/Cmd+K`).
- **`S2` Two-Pane Modal (`SurfaceTier.TwoPane`):** Multi-category split dialog (`Settings` 9-category view, `Engines`).
- **`S3` Compact Modal (`SurfaceTier.Compact`):** Centered single-column modal dialog (`PlaySetup`, `Appearance`, `ImportExport`, `BoardEditor`, `About`, `Language`, `Shortcuts`, confirm dialogs).
- **`S4` Mobile Sheet (`SurfaceTier.MobileSheet`):** Full-width bottom/side sheet with swipe-down grab handle on `TouchMobile` (never rendered on `PointerDesktop`).

## Launching Storybook & Reviewing the 5-Section Static Site

### 1. Native Interactive Desktop Storybook (`pkg/app_storybook`)
Provides live 1:1 hover, press, focus, touch/pointer density, theme, Dark/Light, `EnUs`/`Pseudo` locale, and reduced-motion toggles:
```bash
blood run pkg/app_storybook

# Deep-link directly to any story ID (matches links inside vrt-out/review/index.html):
JCHESS_STORYBOOK_URL=jchess-storybook://comp_overlay_game_over blood run pkg/app_storybook
```
*(On NixOS without system `/usr/include/webgpu`, use the `BLOOD_CC` wrapper from `./scripts/package_linux_desktop.sh` or open the CI `ui-review-site` artifact.)*

### 2. 5-Section Static HTML Review Site (`vrt-out/review/index.html`)
Generated from real 1:1 `SurfaceMode.Headless` GPU PNGs + same-scene `manifest.jsonl` (`Foundations`, `Components`, `Screens`, `Platform Goldens`, `Visual Diff` + `api/catalog.json` + `llms.txt`):
```bash
./scripts/verify.sh --visual
# Open vrt-out/review/index.html in any browser
```
In CI, the dedicated `ui-review` job (Linux Mesa lavapipe) renders all specimens and uploads `ui-review-site` as a workflow artifact (zero component PNGs committed to git).

## Shipped 5 `ChromeTheme` Presets & WCAG 2.1 AA/AAA Matrix

All 5 `ChromeTheme` presets × Dark & Porcelain Light modes, semantic status pairs, `selected_surface`, `border_control`, `focus_ring`, and `presence_*` dots are exhaustively verified in [`ui_kit_tests.blood`](../pkg/ui_kit/src/ui_kit_tests.blood) (AA normal `>= 4.5:1`, AA UI `>= 3.0:1`, AAA primary text `>= 7.0:1`):

| Theme | Accent Hex (Dark / Light) | Focus Ring (Dark / Light) | Role |
|---|---|---|---|
| **Tournament Green** *(default)* | `#047857` | `#34D399` / `#065F46` | Neutral obsidian + classic tournament board |
| **Obsidian Ruby** | `#E11D48` / `#BE123C` | `#FB7185` / `#9F1239` | Monochrome graphite + Ruby Rose accent |
| **Midnight Slate** | `#4F46E5` / `#4338CA` | `#818CF8` / `#3730A3` | Cool obsidian + slate-blue board |
| **Warm Walnut** | `#C2410C` / `#9A3412` | `#FB923C` / `#7C2D12` | Warm charcoal + Terracotta accent |
| **Radiant Indigo** | `#6D28D9` | `#A78BFA` / `#5B21B6` | Deep indigo + electric violet accent |

## Per-ChromeTheme Desktop Surface Derivation (`ui_kit.desk_tokens_for`)

The Desktop workbench no longer hard-codes graphite. `theme_tokens_for(theme, is_light)` sources every desktop surface from `desk_tokens_for(theme, is_light)`, added in [`tokens.blood`](../pkg/ui_kit/src/tokens.blood). Both Dark and Porcelain Light carry each theme's own atmosphere (hue + chroma), while preserving the shared `L0 → L1 → L2 → L3` tonal elevation and WCAG 2.1 AA text contrast.

### Semantic Layer Map

| Role | Token(s) | Desktop meaning |
|---|---|---|
| **L0 Canvas** | `desk_canvas_rgb` | Backdrop behind rail, board, and workbench |
| **L1 Rail** | `desk_rail_rgb` | 52dp activity rail, doc tab bar, collapsible left drawer |
| **L2 Workbench** | `desk_inspector_rgb` | Flat integrated right inspector / compact workbench |
| **L3 Modal** | `desk_overlay_rgb` | S0–S3 popover, palette, two-pane, compact modal & confirm cards |
| **Modal Nav** | `desk_overlay_nav_rgb` | Recessed two-pane nav column / top pill track inside L3 |
| **Recessed Input** | `desk_input_rgb` | Command palette field, settings fields, text inputs |
| **Hairline / Border** | `desk_sep_rgb`, `desk_border_strong_rgb`, `desk_keycap_border_rgb` | 1dp UI hairline, modal/input/control outline, keycap edge |
| **Hover / Pressed** | `desk_hover_rgb`, `desk_pressed_rgb` | Neutral interactive surface states |
| **Active Tint** | `desk_active_surface_rgb`, `desk_active_surface_hover_rgb`, `desk_tab_active_rgb`, `desk_pv_best_rgb`, `desk_pv_best_hover_rgb` | Selected/current move, active icon, menu highlight, active tab, best PV card |
| **Active Ink & Accent** | `desk_active_ink_rgb`, `desk_accent_bar_rgb` | Accent-tuned icon/eval/current-move ink and 2dp accent rail bar |

### Derivation Rule (OKLCH)

Each theme supplies two seeds: a **neutral atmosphere** (`Hn`, `C0`, `L0`) and an **accent** (`Ha`, `Ca` from the shipped accent). Roles are generated in perceptual OKLCH, then converted to sRGB:

**Dark ramp** — `L1=L0+0.026`, `L2=L0+0.052`, `L3=L0+0.082`; neutral chroma scales `1.00 / 1.08 / 1.16 / 1.22` at `Hn`.
`nav=L0+0.073`, `input=L0−0.016`, `sep=L0+0.120`, `border_strong=L0+0.195`, `hover=L0+0.090`, `pressed=L0+0.115`.
Active chroma `Cact = clamp(0.26·Ca, 0.035, 0.065)` at `Ha`: `active_surface = (L0+0.086, Cact)`, `active_hover = (L0+0.108, 1.10·Cact)`, `tab_active = (L0+0.095, clamp(0.55·Cact, 0.012, 0.030))`.
`pv_best = (L0+0.072, clamp(0.13·Ca, 0.012, 0.032))`, `pv_best_hover = (L0+0.088, clamp(0.15·Ca, 0.014, 0.036))`.
`keycap = (L0+0.090, 1.22·C0)`, `keycap_border = (L0+0.165, 1.12·C0)`.
`active_ink = (0.855, clamp(0.50·Ca, 0.065, 0.120), Ha)`, `accent_bar = (0.800, clamp(0.55·Ca, 0.080, 0.145), Ha)`.

**Porcelain Light ramp** — `L1=L0+0.011`, `L2=L0+0.023`, `L3=L0+0.038`; neutral chroma scales `1.00 / 0.92 / 0.78 / 0.58` at `Hn`.
`nav=L0+0.020`, `input=L0+0.005`, `sep=L0−0.080`, `border_strong=L0−0.165`, `hover=L0+0.002`, `pressed=L0−0.025`.
Active chroma `Cact = clamp(0.16·Ca, 0.022, 0.045)` at `Ha`: `active_surface = (L0−0.022, Cact)`, `active_hover = (L0−0.038, 1.08·Cact)`, `tab_active = (L0−0.010, clamp(0.55·Cact, 0.012, 0.025))`.
`pv_best = (L0+0.004, clamp(0.055·Ca, 0.006, 0.014))`, `pv_best_hover = (L0−0.012, clamp(0.070·Ca, 0.008, 0.018))`.
`keycap = (L0−0.018, 0.95·C0)`, `keycap_border = (L0−0.110, 1.05·C0)`.
`active_ink = accent_hover` (the theme's deep AA accent), `accent_bar = accent_hover`.

### Theme Seeds

| Theme | Neutral Hue `Hn` | Active Hue `Ha` | Dark `L0` | Dark `C0` | Light `L0` | Light `C0` | Accent Chroma `Ca` |
|---|---|---|---|---|---|---|---|
| **Tournament Green** | 162° | 166° | 0.200 | 0.019 | 0.952 | 0.014 | 0.105 |
| **Obsidian Ruby** | 10° | 12° | 0.198 | 0.021 | 0.953 | 0.016 | 0.222 |
| **Midnight Slate** | 250° | 277° | 0.192 | 0.024 | 0.951 | 0.018 | 0.230 |
| **Warm Walnut** | 54° | 38° | 0.204 | 0.020 | 0.954 | 0.016 | 0.174 |
| **Radiant Indigo** | 296° | 293° | 0.196 | 0.030 | 0.952 | 0.020 | 0.241 |

### Dark Desktop Ramp

| Theme | Accent | L0 Canvas | L1 Rail | L2 Workbench | L3 Modal | Nav | Input | Sep | Active Tint | Active Ink | PV Best | Accent Bar |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Tournament Green** | #047857 | `#0E1913` | `#131F19` | `#192620` | `#202F27` | `#1D2B24` | `#0C1510` | `#293630` | `#183026` | `#A8DEC5` | `#212925` | `#8BCFB2` |
| **Obsidian Ruby** | #E11D48 | `#1E1213` | `#251719` | `#2D1E20` | `#362527` | `#322224` | `#190F10` | `#3D2E30` | `#421D22` | `#FEBBC2` | `#332123` | `#FF9EAA` |
| **Midnight Slate** | #4F46E5 | `#0C151F` | `#111B26` | `#17222E` | `#1E2A37` | `#1B2633` | `#09111A` | `#27323E` | `#212545` | `#C3CCFE` | `#212434` | `#ADB8FE` |
| **Warm Walnut** | #C2410C | `#1E150E` | `#251A13` | `#2D2119` | `#362920` | `#32251D` | `#1A110C` | `#3D3129` | `#3F231A` | `#FFBEA9` | `#322420` | `#F4A891` |
| **Radiant Indigo** | #6D28D9 | `#161221` | `#1C1828` | `#231E31` | `#2B263A` | `#282336` | `#130F1C` | `#332E41` | `#2B2345` | `#D0C7FF` | `#262334` | `#C0B0FF` |

### Porcelain Light Desktop Ramp

| Theme | Accent | L0 Canvas | L1 Rail | L2 Workbench | L3 Modal | Nav | Input | Sep | Active Tint | Active Ink | PV Best | Accent Bar |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Tournament Green** | #047857 | `#E7F2EC` | `#ECF6F0` | `#F1F9F4` | `#F7FEFA` | `#EFF8F3` | `#EAF3EE` | `#CCD8D2` | `#DBEDE4` | `#065F46` | `#EDF2EF` | `#065F46` |
| **Obsidian Ruby** | #BE123C | `#FAEBED` | `#FDEFF1` | `#FEF4F5` | `#FEFBFB` | `#FEF3F4` | `#FAEEEF` | `#E1D0D2` | `#FEE0E2` | `#9F1239` | `#F9EEEE` | `#9F1239` |
| **Midnight Slate** | #4338CA | `#E6F0FB` | `#EAF4FE` | `#F1F7FF` | `#F9FCFE` | `#EFF6FE` | `#E9F1FA` | `#CBD6E2` | `#E1E6FE` | `#3730A3` | `#EEF0F9` | `#3730A3` |
| **Warm Walnut** | #9A3412 | `#F9EDE6` | `#FCF1EA` | `#FFF5F0` | `#FEFCFA` | `#FEF4EE` | `#F9EFE9` | `#E0D3CA` | `#FAE3DB` | `#7C2D12` | `#F7EFEC` | `#7C2D12` |
| **Radiant Indigo** | #6D28D9 | `#F0EDFB` | `#F4F1FE` | `#F7F5FE` | `#FCFBFE` | `#F6F4FE` | `#F1EFFB` | `#D6D2E3` | `#E8E4FF` | `#5B21B6` | `#F0EFF9` | `#5B21B6` |

**Verified invariants** (`ui_kit_tests.blood`): `ink_primary`, `ink_secondary`, `ink_muted`, and `desk_active_ink_rgb` all satisfy `>= 4.5:1` (WCAG 2.1 AA Normal) on every desktop L0/L1/L2/L3/rail/nav/input/hover/pressed/tab-active/PV-active/keycap surface; `focus_ring` and `border_control` satisfy `>= 3.0:1` on those surfaces; relative luminance is strictly monotonic `L0 < L1 < L2 < L3` in both modes; and all 5 themes are pairwise distinct on every named desktop role in both Dark and Porcelain Light.

## Hit Targets (`Metrics.for_density`)
- `PointerDensity.Touch`: `min_target_dp = 48.0`, `row_height_dp = 48.0`, `action_height_dp = 48.0`
- `PointerDensity.Pointer`: `min_target_dp = 36.0`, `row_height_dp = 40.0`, `action_height_dp = 38.0`

---

## Web Surfaces (`/` Landing & `/vrt/` Portal)

The static GitHub Pages site (`site/` → `_site/` via `scripts/assemble_pages.py`) mirrors the pinned Blood `0.0.28` chrome tokens in `pkg/ui_kit/src/tokens.blood`:

- **Dark chrome:** Background `#0F1112`, Surface L1 `#171A1C`, Elevated `#202427`, Focus Ring `#34D399`, Control Border `#8A939E`.
- **Light chrome:** Background `#F7F6F2`, Surface L1 `#FFFFFF`, Elevated `#EFEDE7`, Focus/Link `#065F46` (7.68:1 on white), Control Border `#78736A`.
- **Primary accent:** Tournament Green `#047857` (white on green = 5.48:1); destructive fill `#DC2626`.
- **Security & Performance invariants:**
  - Strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; ...`) with zero inline `<script>`, `<style>`, or `on*=` handlers, zero external CDNs, and strictly relative `/jchess/` paths.
  - Plain `#diff` and `#foundations` routes issue **zero PNG blob requests**; bounded `IntersectionObserver` thumbnails load only on gallery tabs (`#screens`, `#components`, `#platforms`).
  - Amplified Canvas RGB comparison runs in chunked row bands yielding within ≤ 50 ms per frame and is explicitly labeled as a browser RGB estimate distinct from byte-hash equality and Python `perceptual_compare_png`.
