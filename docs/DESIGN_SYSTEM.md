# jchess Design System (`pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`)

`pkg/ui_kit` is a standalone, chess-agnostic Atomic Design UI kit written in pure **Blood (`0.0.26`)**, shared identically across Android, iOS, Linux Desktop, macOS Desktop, and the native interactive Storybook (`pkg/app_storybook`).

## Atomic Architecture

| Layer | File | Responsibility |
|---|---|---|
| **Tokens** | [`tokens.blood`](../pkg/ui_kit/src/tokens.blood) | `SizeClass`, `PointerDensity`, `Metrics` (`Touch 48dp` / `Pointer 36dp`), `ButtonKind`, 5 `ChromeTheme` presets (`Green`, `Ruby`, `Slate`, `Walnut`, `Indigo`), `ThemeTokens` (Dark + Porcelain Light semantic, presence, focus, border, scrim & desktop tokens), WCAG 2.1 (`0.04045`) AA & AAA luminance/contrast proofs |
| **Style Kit** | [`kit.blood`](../pkg/ui_kit/src/kit.blood) | Frame-local `Kit.build_with_metrics(mut v, tok, metrics)` compiling all `ui.StyleId` tokens once per frame (`btn_disabled`, `dot_online`/`warning`/`offline`, `pressed_border` focus cues, flat graphite `desk_*` & `desk_overlay*` tokens) |
| **Atoms** | [`atoms.blood`](../pkg/ui_kit/src/atoms.blood) | `hairline`, `fill_button`, `fill_button_opt` (first-class `ui.DISABLED` support), `info_button`, `loading_spinner` (`reduced_motion`-aware), `progress_bar` |
| **Molecules** | [`molecules.blood`](../pkg/ui_kit/src/molecules.blood) | `ButtonSpec` + `action_pair_spec` / `action_pair`, `menu_row`, `toggle_row`, `toggle_row_sub`, `stepper_row`, `stepper_row_disabled`, `disclosure_box`, `metric_tile_sub`, `preflight_card` |
| **6 Extracted Primitives** | [`primitives.blood`](../pkg/ui_kit/src/primitives.blood) | `TextField` (`text_field_scaffold`), `IconSlot` + `icon_button`, `SegmentedControl` (`segmented_tabs`), `Badge`/`StatusPill` (`BadgeTone` 9 tones, `status_pill`, `status_badge`, `presence_row`), `EmptyState` (`empty_state`), `OverlayShell`/`AlertDialog` (`overlay_card_style`, `alert_dialog`) |
| **Organisms** | [`organisms.blood`](../pkg/ui_kit/src/organisms.blood), [`download.blood`](../pkg/ui_kit/src/download.blood) | `sheet_header` (`40 × 4.5dp` swipe-down grab handle inside `22dp` touch zone on mobile; hidden on centered Desktop modals) & `DownloadPhase` / `download_progress_row` |
| **Overlays & Surfaces** | [`overlays.blood`](../pkg/ui_kit/src/overlays.blood), [`surfaces.blood`](../pkg/ui_kit/src/surfaces.blood) | `sheet_scrim_dismiss`, `confirm_dialog`, `SurfaceTier` (`Popover`, `Palette`, `TwoPane`, `Compact`, `MobileSheet`), `place_popover`, `fuzzy_score` |
| **i18n** | [`i18n.blood`](../pkg/ui_kit/src/i18n.blood) | Zero-allocation compile-time `Locale` (`EnUs`, `Pseudo`) + `UiText` keys |
| **Shared Story Registry** | [`ui_stories.blood`](../pkg/ui_stories/src/ui_stories.blood) | Platform-agnostic 9-story component registry (`caps: []`, zero chess/engine/storage deps) + `jchess-storybook://<story_id>` deep-link resolver |

## Launching Storybook & Reviewing the 4-Section Static Site

### 1. Native Interactive Desktop Storybook (`pkg/app_storybook`)
Provides live 1:1 hover, press, focus, touch/pointer density, theme, Dark/Light, `EnUs`/`Pseudo` locale, and reduced-motion toggles:
```bash
blood run pkg/app_storybook

# Deep-link directly to any story ID (matches links inside vrt-out/review/index.html):
JCHESS_STORYBOOK_URL=jchess-storybook://comp_overlay_game_over blood run pkg/app_storybook
```
*(On NixOS without system `/usr/include/webgpu`, use the `BLOOD_CC` wrapper from `./scripts/package_linux_desktop.sh` or open the CI `ui-review-site` artifact.)*

### 2. 4-Section Static HTML Review Site (`vrt-out/review/index.html`)
Generated from real 1:1 `SurfaceMode.Headless` GPU PNGs + same-scene `manifest.jsonl` (`Foundations`, `Components`, `Screens`, `Visual Diff` + `api/catalog.json` + `llms.txt`):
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

## Hit Targets (`Metrics.for_density`)
- `PointerDensity.Touch`: `min_target_dp = 48.0`, `row_height_dp = 48.0`, `action_height_dp = 48.0`
- `PointerDensity.Pointer`: `min_target_dp = 36.0`, `row_height_dp = 40.0`, `action_height_dp = 38.0`
