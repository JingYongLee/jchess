# jchess Exhaustive UI States Catalog

Single source of truth for every deterministic UI state rendered by [`pkg/ui_harness`](../pkg/ui_harness/src/states.blood) (**101 GPU-rendered states** across **8 viewport presets**: **49 Portrait**, **8 Compact**, **17 Landscape**, and **27 Desktop**), plus live Linux Hyprland desktop and dual-phone physical hardware captures (**Pixel 11** + **Nothing Phone (2a)**).

> **Freshness:** All **101** individual GPU PNGs and **2** contact sheets under [`docs/ui_states/vrt/`](ui_states/vrt/) were refreshed from CI Run [`52336738524`](https://github.com/JingYongLee/jchess/actions/runs/52336738524) (`8de54c2`, macOS Metal GPU), alongside the live Linux Wayland/Hyprland cold-launch capture at [`docs/ui_states/desktop/01_live_hyprland_1576x950.png`](ui_states/desktop/01_live_hyprland_1576x950.png).

## Viewport Presets (8 Presets · 101 States)

| Preset | Logical Size (dp) | Layout Mode | SizeClass | States | Primary Target |
|---|---:|---|---|---:|---|
| **Portrait** | `412 × 915` | `Portrait` | `Compact` | 49 | Modern 6.3–6.7" Android / iOS phones |
| **Compact** | `320 × 568` | `Portrait` | `Compact` | 8 | Small-phone Break-UI stress test |
| **Landscape** | `915 × 412` | `Landscape` | `Expanded` | 17 | Rotated phones & compact tablets |
| **Desktop** | `1120 × 720` | `Desktop` | `Expanded` | 23 | Standard 16:10 / laptop desktop window |
| **DesktopTiled** | `780 × 950` | `Portrait` | `Medium` | 1 | Tier 1 — Tiled half-screen desktop (stacked) |
| **DesktopCompact** | `960 × 640` | `Landscape` | `Expanded` | 1 | Tier 2 — Compact split desktop |
| **DesktopStandard** | `1280 × 800` | `Desktop` | `Expanded` | 1 | Tier 3 — Standard desktop (52dp SVG rail + split) |
| **DesktopWide** | `1576 × 950` | `Desktop` | `Expanded` | 1 | Tier 4 — Wide desktop (52dp rail + 260dp drawer + 816dp board) |
| **Total** | — | — | — | **101** | Full cross-platform mobile + desktop coverage |

## Committed Visual Gallery & Contact Sheets

- **GPU VRT Contact Sheets (101 states):**
  - [`docs/ui_states/vrt/grid_portrait.png`](ui_states/vrt/grid_portrait.png) — Portrait (`412 × 915`) & Compact (`320 × 568`) contact sheet
  - [`docs/ui_states/vrt/grid_wide.png`](ui_states/vrt/grid_wide.png) — Landscape (`915 × 412`) & Desktop (`1120 × 720` / `780 × 950` / `960 × 640` / `1280 × 800` / `1576 × 950`) contact sheet
- **Individual GPU VRT Renders (101 PNGs):** [`docs/ui_states/vrt/`](ui_states/vrt/) (`01_portrait_empty_dark.png` … `101_desktop_wide_1576x950_drawer.png`)
- **Desktop Gallery (28 PNGs):** [`docs/ui_states/desktop/`](ui_states/desktop/) — all 27 Desktop GPU renders + live Hyprland Wayland `1576 × 950` cold launch (`01_live_hyprland_1576x950.png`)
- **Motion Evidence GIF:** [`docs/ui_states/motion/workspace_tabs_and_report.gif`](ui_states/motion/workspace_tabs_and_report.gif)
- **Live Physical Hardware Captures (24 PNGs, System UI Demo Mode — zero notification icons):**
  - **Google Pixel 11 (`1080 × 2424`):** [`docs/ui_states/hardware/pixel11/`](ui_states/hardware/pixel11/) (`01_portrait_main.png` … `12_landscape_engines.png`)
  - **Nothing Phone (2a) (`1084 × 2412`):** [`docs/ui_states/hardware/nothing2a/`](ui_states/hardware/nothing2a/) (`01_portrait_main.png` … `12_landscape_engines.png`)

### Highlight Showcase (`8de54c2`)

| Live Linux Desktop (`1576 × 950`) | Desktop Unified Lichess Settings |
|---|---|
| ![Live Hyprland Desktop](ui_states/desktop/01_live_hyprland_1576x950.png) | ![Desktop Settings Unified Lichess Hub](ui_states/vrt/48_desktop_sheet_settings.png) |

| Desktop 6-Engine Master-Detail | Mobile Unified Lichess Settings |
|---|---|
| ![Desktop Engines](ui_states/vrt/45_desktop_sheet_engines.png) | ![Mobile Settings Unified Lichess Hub](ui_states/vrt/12_portrait_sheet_settings.png) |

![Portrait & Compact Contact Sheet](ui_states/vrt/grid_portrait.png)
![Landscape & Desktop Contact Sheet](ui_states/vrt/grid_wide.png)

## How to Regenerate & Verify

- **Download latest CI GPU VRT artifacts (macOS Metal + Ubuntu Lavapipe — all 101 states + contact sheets):**
  ```bash
  ./scripts/fetch_ci_vrt.sh
  ```
- **Run local pure-Blood harness tests (VM-safe on NixOS & Linux):**
  ```bash
  blood test --engine vm pkg/ui_harness/ --skip-tag native_ui
  ```
- **Render all 101 states + contact sheets locally on GPU (macOS Metal / Linux Vulkan with wgpu-native v29):**
  ```bash
  JCHESS_HARNESS_OUT=/tmp/jchess-vrt JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
  ```

---

## Exhaustive Deterministic VRT Matrix (101 States)

### 1. Mobile Portrait (`412 × 915` — 49 States)

| # | State ID | Viewport | Theme / Surface | Description |
|---:|---|---|---|---|
| 01 | [`01_portrait_empty_dark`](ui_states/vrt/01_portrait_empty_dark.png) | `Portrait` (412 × 915) | Green (Dark) | Start (Empty / Waiting) |
| 02 | [`02_portrait_lines_dark`](ui_states/vrt/02_portrait_lines_dark.png) | `Portrait` (412 × 915) | Green (Dark) | Sicilian Live (Blood Dark) |
| 03 | [`03_portrait_lines_light`](ui_states/vrt/03_portrait_lines_light.png) | `Portrait` (412 × 915) | Green (Dark) | Sicilian Live (Blood Light) |
| 04 | [`04_portrait_indigo_flipped`](ui_states/vrt/04_portrait_indigo_flipped.png) | `Portrait` (412 × 915) | Green (Dark) | Flipped (Radiant Indigo) |
| 05 | [`05_portrait_moves_tree`](ui_states/vrt/05_portrait_moves_tree.png) | `Portrait` (412 × 915) | Green (Dark) | Moves Tab (Variation Tree) |
| 06 | [`06_portrait_masters_tab`](ui_states/vrt/06_portrait_masters_tab.png) | `Portrait` (412 × 915) | Green (Dark) | Masters Tab (Offline) |
| 07 | [`07_portrait_report_tab`](ui_states/vrt/07_portrait_report_tab.png) | `Portrait` (412 × 915) | Green (Dark) | Docked Report Tab (0% Board Obstruction) |
| 08 | [`08_portrait_paused_endgame`](ui_states/vrt/08_portrait_paused_endgame.png) | `Portrait` (412 × 915) | Green (Dark) | Endgame Syzygy (Paused) |
| 09 | [`09_portrait_promotion`](ui_states/vrt/09_portrait_promotion.png) | `Portrait` (412 × 915) | Green (Dark) | Promotion Picker Overlay |
| 10 | [`10_portrait_sheet_engines`](ui_states/vrt/10_portrait_sheet_engines.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Engines |
| 11 | [`11_portrait_sheet_appearance`](ui_states/vrt/11_portrait_sheet_appearance.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Appearance |
| 12 | [`12_portrait_sheet_settings`](ui_states/vrt/12_portrait_sheet_settings.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Settings |
| 13 | [`13_portrait_sheet_command`](ui_states/vrt/13_portrait_sheet_command.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Command Menu |
| 14 | [`14_portrait_sheet_full_pv`](ui_states/vrt/14_portrait_sheet_full_pv.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Full PV Lines |
| 15 | [`15_portrait_sheet_import`](ui_states/vrt/15_portrait_sheet_import.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Import & Export |
| 16 | [`16_portrait_banner_error`](ui_states/vrt/16_portrait_banner_error.png) | `Portrait` (412 × 915) | Green (Dark) | Banner: Import Error |
| 25 | [`25_portrait_sheet_play_setup`](ui_states/vrt/25_portrait_sheet_play_setup.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Play Setup (12 Lichess TCs) |
| 26 | [`26_portrait_sheet_new_game_960`](ui_states/vrt/26_portrait_sheet_new_game_960.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: New Game / Chess960 |
| 27 | [`27_portrait_sheet_ble_lobby`](ui_states/vrt/27_portrait_sheet_ble_lobby.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Bluetooth 2-Player Lobby |
| 28 | [`28_portrait_sheet_saved_games`](ui_states/vrt/28_portrait_sheet_saved_games.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Saved Games |
| 29 | [`29_portrait_sheet_tablebase`](ui_states/vrt/29_portrait_sheet_tablebase.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: 7-Piece Tablebase |
| 30 | [`30_portrait_sheet_move_context`](ui_states/vrt/30_portrait_sheet_move_context.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Move Context Menu |
| 31 | [`31_portrait_sheet_board_actions`](ui_states/vrt/31_portrait_sheet_board_actions.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Board Long-Press Shortcuts |
| 32 | [`32_portrait_sheet_board_editor`](ui_states/vrt/32_portrait_sheet_board_editor.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Board Editor |
| 33 | [`33_portrait_sheet_game_review`](ui_states/vrt/33_portrait_sheet_game_review.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Completed Game Report |
| 34 | [`34_portrait_sheet_about`](ui_states/vrt/34_portrait_sheet_about.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: About & Credits |
| 35 | [`35_portrait_sheet_maia_breakdown`](ui_states/vrt/35_portrait_sheet_maia_breakdown.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Maia-2 Human Prior |
| 37 | [`37_portrait_play_clock_running`](ui_states/vrt/37_portrait_play_clock_running.png) | `Portrait` (412 × 915) | Green (Dark) | Play Mode (Live Clocks) |
| 38 | [`38_portrait_play_low_time_replenish`](ui_states/vrt/38_portrait_play_low_time_replenish.png) | `Portrait` (412 × 915) | Green (Dark) | Play Mode (Low Time + Replenish + Resign) |
| 39 | [`39_portrait_play_delay_shield`](ui_states/vrt/39_portrait_play_delay_shield.png) | `Portrait` (412 × 915) | Green (Dark) | Play Mode (Simple Delay Shield) |
| 40 | [`40_portrait_ble_vs_splash`](ui_states/vrt/40_portrait_ble_vs_splash.png) | `Portrait` (412 × 915) | Green (Dark) | BLE Dramatic VS Match Splash |
| 41 | [`41_portrait_ble_draw_offer`](ui_states/vrt/41_portrait_ble_draw_offer.png) | `Portrait` (412 × 915) | Green (Dark) | BLE Live Match (Draw Offer) |
| 42 | [`42_portrait_game_over_checkmate`](ui_states/vrt/42_portrait_game_over_checkmate.png) | `Portrait` (412 × 915) | Green (Dark) | Game Over Checkmate Card |
| 43 | [`43_portrait_confirm_dialog`](ui_states/vrt/43_portrait_confirm_dialog.png) | `Portrait` (412 × 915) | Green (Dark) | Confirm Discard Dialog |
| 44 | [`44_portrait_light_menu`](ui_states/vrt/44_portrait_light_menu.png) | `Portrait` (412 × 915) | Green (Dark) | Porcelain Light Mode Menu |
| 57 | [`57_storybook_play_controls_dark`](ui_states/vrt/57_storybook_play_controls_dark.png) | `Portrait` (412 × 915) | Green (Dark) | Storybook: Play Setup Atoms & Molecules (Dark) |
| 58 | [`58_storybook_play_controls_light`](ui_states/vrt/58_storybook_play_controls_light.png) | `Portrait` (412 × 915) | Green (Dark) | Storybook: Play Setup Atoms & Molecules (Light) |
| 59 | [`59_portrait_play_step2_disclosure`](ui_states/vrt/59_portrait_play_step2_disclosure.png) | `Portrait` (412 × 915) | Green (Dark) | Play Setup Step 2 + Bonus (i) Disclosure |
| 60 | [`60_portrait_play_step2_untimed`](ui_states/vrt/60_portrait_play_step2_untimed.png) | `Portrait` (412 × 915) | Green (Dark) | Play Setup Step 2 Untimed (Off) |
| 61 | [`61_portrait_play_pass_and_play`](ui_states/vrt/61_portrait_play_pass_and_play.png) | `Portrait` (412 × 915) | Green (Dark) | Play Hub Step 1: Pass & Play |
| 62 | [`62_portrait_nearby_bt_off`](ui_states/vrt/62_portrait_nearby_bt_off.png) | `Portrait` (412 × 915) | Green (Dark) | Play Hub Nearby: Bluetooth Off Preflight |
| 63 | [`63_portrait_nearby_perm_needed`](ui_states/vrt/63_portrait_nearby_perm_needed.png) | `Portrait` (412 × 915) | Green (Dark) | Play Hub Nearby: Permission Preflight |
| 64 | [`64_portrait_explorer_masters_loaded`](ui_states/vrt/64_portrait_explorer_masters_loaded.png) | `Portrait` (412 × 915) | Green (Dark) | Explorer: Masters Moves + Top Master Games |
| 65 | [`65_portrait_explorer_my_games`](ui_states/vrt/65_portrait_explorer_my_games.png) | `Portrait` (412 × 915) | Green (Dark) | Explorer: My Recent Lichess Games |
| 66 | [`66_portrait_report_retry_drill`](ui_states/vrt/66_portrait_report_retry_drill.png) | `Portrait` (412 × 915) | Green (Dark) | Docked Report v3 + Retry Mistakes Drill |
| 67 | [`67_portrait_engine_strip_expanded`](ui_states/vrt/67_portrait_engine_strip_expanded.png) | `Portrait` (412 × 915) | Green (Dark) | Expanded 3-Line Engine Strip + Cloud Chip |
| 68 | [`68_portrait_premove_queued`](ui_states/vrt/68_portrait_premove_queued.png) | `Portrait` (412 × 915) | Green (Dark) | Play Mode: Lichess Single Premove Tint |
| 69 | [`69_portrait_engines_lc0`](ui_states/vrt/69_portrait_engines_lc0.png) | `Portrait` (412 × 915) | Green (Dark) | Sheet: Engines (Leela Lc0 Capabilities) |
| 70 | [`70_portrait_ruby_rose_dark`](ui_states/vrt/70_portrait_ruby_rose_dark.png) | `Portrait` (412 × 915) | Green (Dark) | Harmonized Obsidian Ruby Rose Theme |

### 2. Compact Break-UI Stress Tests (`320 × 568` — 8 States)

| # | State ID | Viewport | Theme / Surface | Description |
|---:|---|---|---|---|
| 17 | [`17_compact_lines_dark`](ui_states/vrt/17_compact_lines_dark.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Dark |
| 18 | [`18_compact_sheet_settings`](ui_states/vrt/18_compact_sheet_settings.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Settings |
| 71 | [`71_compact_play_active`](ui_states/vrt/71_compact_play_active.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Active Play + Clocks |
| 72 | [`72_compact_play_step2`](ui_states/vrt/72_compact_play_step2.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Play Setup Step 2 |
| 73 | [`73_compact_docked_report`](ui_states/vrt/73_compact_docked_report.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Docked Report Tab |
| 74 | [`74_compact_sheet_menu`](ui_states/vrt/74_compact_sheet_menu.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Command Menu |
| 75 | [`75_compact_sheet_engines`](ui_states/vrt/75_compact_sheet_engines.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Sheet: Engines |
| 76 | [`76_compact_sheet_editor`](ui_states/vrt/76_compact_sheet_editor.png) | `Compact` (320 × 568) | Green (Dark) | Compact 320x568 Board Editor |

### 3. Mobile Landscape (`915 × 412` — 17 States)

| # | State ID | Viewport | Theme / Surface | Description |
|---:|---|---|---|---|
| 19 | [`19_landscape_lines_dark`](ui_states/vrt/19_landscape_lines_dark.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Dark (Lines) |
| 20 | [`20_landscape_moves_light`](ui_states/vrt/20_landscape_moves_light.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Light (Moves) |
| 21 | [`21_landscape_report_dark`](ui_states/vrt/21_landscape_report_dark.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Dark (Docked Report Tab) |
| 22 | [`22_landscape_sheet_engines`](ui_states/vrt/22_landscape_sheet_engines.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Sheet: Engines |
| 36 | [`36_landscape_play_setup`](ui_states/vrt/36_landscape_play_setup.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Sheet: Play Setup |
| 77 | [`77_landscape_play_active`](ui_states/vrt/77_landscape_play_active.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Active Play + Clocks |
| 78 | [`78_landscape_play_low_time`](ui_states/vrt/78_landscape_play_low_time.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Low-Time + Resign? Armed |
| 79 | [`79_landscape_game_over`](ui_states/vrt/79_landscape_game_over.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Game Over Checkmate |
| 80 | [`80_landscape_promotion`](ui_states/vrt/80_landscape_promotion.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Promotion Picker |
| 81 | [`81_landscape_confirm_dialog`](ui_states/vrt/81_landscape_confirm_dialog.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Confirm Dialog |
| 82 | [`82_landscape_vs_splash`](ui_states/vrt/82_landscape_vs_splash.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape VS Match Splash |
| 83 | [`83_landscape_draw_offer`](ui_states/vrt/83_landscape_draw_offer.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Incoming Draw Offer |
| 84 | [`84_landscape_explorer_loaded`](ui_states/vrt/84_landscape_explorer_loaded.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Explorer Loaded + Games |
| 85 | [`85_landscape_retry_drill`](ui_states/vrt/85_landscape_retry_drill.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Report Retry Mistakes Drill |
| 86 | [`86_landscape_play_step2_disc`](ui_states/vrt/86_landscape_play_step2_disc.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Play Setup Step 2 + Disclosure |
| 87 | [`87_landscape_sheet_menu`](ui_states/vrt/87_landscape_sheet_menu.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Command Menu |
| 88 | [`88_landscape_sheet_editor`](ui_states/vrt/88_landscape_sheet_editor.png) | `Landscape` (915 × 412) | Green (Dark) | Landscape Board Editor |

### 4. Desktop Workbench & Responsive Tiers (`1120 × 720` / `780 × 950` / `960 × 640` / `1280 × 800` / `1576 × 950` — 27 States)

| # | State ID | Viewport | Theme / Surface | Description |
|---:|---|---|---|---|
| 23 | [`23_desktop_lines_dark`](ui_states/vrt/23_desktop_lines_dark.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Dark |
| 24 | [`24_desktop_report_light`](ui_states/vrt/24_desktop_report_light.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Light (Docked Report) |
| 45 | [`45_desktop_sheet_engines`](ui_states/vrt/45_desktop_sheet_engines.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Engines (6-in-1 Wide) |
| 46 | [`46_desktop_sheet_play_setup`](ui_states/vrt/46_desktop_sheet_play_setup.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Play Setup (Wide) |
| 47 | [`47_desktop_sheet_command_menu`](ui_states/vrt/47_desktop_sheet_command_menu.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Menu |
| 48 | [`48_desktop_sheet_settings`](ui_states/vrt/48_desktop_sheet_settings.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Settings |
| 49 | [`49_desktop_sheet_appearance`](ui_states/vrt/49_desktop_sheet_appearance.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Appearance |
| 50 | [`50_desktop_sheet_board_editor`](ui_states/vrt/50_desktop_sheet_board_editor.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Board Editor |
| 51 | [`51_desktop_sheet_new_game_960`](ui_states/vrt/51_desktop_sheet_new_game_960.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: New Game / 960 |
| 52 | [`52_desktop_sheet_saved_games`](ui_states/vrt/52_desktop_sheet_saved_games.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Sheet: Saved Games |
| 53 | [`53_desktop_play_active_clocks`](ui_states/vrt/53_desktop_play_active_clocks.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Active Play + Clocks |
| 54 | [`54_desktop_game_over_checkmate`](ui_states/vrt/54_desktop_game_over_checkmate.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Game Over Checkmate |
| 55 | [`55_desktop_confirm_dialog`](ui_states/vrt/55_desktop_confirm_dialog.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Confirm Discard Dialog |
| 56 | [`56_desktop_light_lines`](ui_states/vrt/56_desktop_light_lines.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop 1120x720 Porcelain Light Live |
| 89 | [`89_desktop_play_step2_disc`](ui_states/vrt/89_desktop_play_step2_disc.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Centered Play Setup Step 2 + Disclosure |
| 90 | [`90_desktop_nearby_preflight`](ui_states/vrt/90_desktop_nearby_preflight.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Play Hub Nearby Preflight |
| 91 | [`91_desktop_explorer_loaded`](ui_states/vrt/91_desktop_explorer_loaded.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Explorer Masters + Top Games |
| 92 | [`92_desktop_retry_drill`](ui_states/vrt/92_desktop_retry_drill.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Docked Report + Retry Drill |
| 93 | [`93_desktop_engine_strip_expanded`](ui_states/vrt/93_desktop_engine_strip_expanded.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Expanded Engine Strip + Cloud Eval |
| 94 | [`94_desktop_promotion_picker`](ui_states/vrt/94_desktop_promotion_picker.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Promotion Picker Overlay |
| 95 | [`95_desktop_vs_splash`](ui_states/vrt/95_desktop_vs_splash.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop VS Match Splash |
| 96 | [`96_desktop_full_pv_modal`](ui_states/vrt/96_desktop_full_pv_modal.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Centered Full Lines Modal |
| 97 | [`97_desktop_move_note_annotations`](ui_states/vrt/97_desktop_move_note_annotations.png) | `Desktop` (1120 × 720) | Green (Dark) | Desktop Move Note & NAG Annotations Sheet |
| 98 | [`98_desktop_tiled_780x950`](ui_states/vrt/98_desktop_tiled_780x950.png) | `DesktopTiled` (780 × 950) | Green (Dark) | Desktop Tier-1 Tiled Narrow (780x950 -> Portrait) |
| 99 | [`99_desktop_compact_960x640`](ui_states/vrt/99_desktop_compact_960x640.png) | `DesktopCompact` (960 × 640) | Green (Dark) | Desktop Tier-2 Compact Split (960x640) |
| 100 | [`100_desktop_standard_1280x800`](ui_states/vrt/100_desktop_standard_1280x800.png) | `DesktopStandard` (1280 × 800) | Green (Dark) | Desktop Tier-3 Standard Split Workbench (1280x800) |
| 101 | [`101_desktop_wide_1576x950_drawer`](ui_states/vrt/101_desktop_wide_1576x950_drawer.png) | `DesktopWide` (1576 × 950) | Green (Dark) | Desktop Tier-4 Wide Workbench + Drawer Open (1576x950) |

---

## Physical Hardware Verification Matrix (24 Captures)

Every major UI milestone is verified on real hardware via ADB in System UI Demo Mode (zero status-bar notification clutter):

- **Google Pixel 11** (`1080 × 2424`, 420 dpi, 3-button nav bar) → [`docs/ui_states/hardware/pixel11/`](ui_states/hardware/pixel11/)
- **Nothing Phone (2a)** (`1084 × 2412`, 420 dpi, 3-button nav bar) → [`docs/ui_states/hardware/nothing2a/`](ui_states/hardware/nothing2a/)

Standard 12-screen live hardware flow:
1. Portrait Main (live engine + outlined arrow)
2. Portrait Engines Sheet (6-engine capability cards, per-engine weights)
3. Portrait Command Menu (Bento Play/Report + grouped inset rows + Lichess hub link)
4. Portrait Play Setup (2-step Quick-Fire hub + pinned `Start Game` above nav bar)
5. Active Play Mode (dual clocks + hidden eval)
6. Armed `Resign?` confirmation + low-time replenish
7. Game Over card (`Analyze` / `Rematch`)
8. Docked Game Report v3 (`Book`, `!! Brilliant` SEE check, phase bars, sparkline, Retry Mistakes)
9. Settings (Unified Lichess hub, Analysis & Feedback, Storage & Tablebases, General)
10. Appearance (Porcelain Light, 5 WCAG-AA themes, 3 SVG piece sets)
11. Landscape Main (2-column board + workspace)
12. Landscape Engines Sheet (Master-Detail split)
