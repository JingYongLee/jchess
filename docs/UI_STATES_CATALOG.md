# jchess Exhaustive UI States Catalog

This catalog documents every deterministic UI state rendered by [`pkg/ui_harness`](../pkg/ui_harness/src/states.blood) (96 GPU-rendered states across 4 viewport presets: 48 Portrait, 8 Compact, 18 Landscape, and 22 Desktop) and the live physical-hardware capture matrix (Pixel 11 + Nothing Phone 2a).

## Viewport Presets

| Preset | Logical Size (dp) | Layout Mode | SizeClass | Primary Target |
|---|---:|---|---|---|
| **Portrait** | `412 × 915` | `Portrait` | `Compact` | Modern 6.3–6.7" Android/iOS phones |
| **Compact** | `320 × 568` | `Portrait` | `Compact` | Break-UI / small phone stress test |
| **Landscape** | `915 × 412` | `Landscape` | `Expanded` | Rotated phones & small tablets |
| **Desktop** | `1120 × 720` | `Desktop` | `Expanded` | Linux / macOS / Windows desktop app |

## Committed Screenshot Gallery

All deterministic GPU VRT renders and clean notification-free physical hardware captures are checked into the repository under [`docs/ui_states/`](ui_states/):

- **GPU VRT Contact Sheets (96 states):**
  - [`docs/ui_states/vrt/grid_portrait.png`](ui_states/vrt/grid_portrait.png) — Portrait & Compact contact sheet
  - [`docs/ui_states/vrt/grid_wide.png`](ui_states/vrt/grid_wide.png) — Landscape & Desktop (`1120 × 720`) contact sheet
- **Individual GPU VRT States (96 PNGs):** [`docs/ui_states/vrt/`](ui_states/vrt/) (`01_portrait_empty_dark.png` … `96_desktop_full_pv_modal.png`)
- **Motion Evidence GIF:** [`docs/ui_states/motion/workspace_tabs_and_report.gif`](ui_states/motion/workspace_tabs_and_report.gif)
- **Live Physical Hardware Captures (24 PNGs, System UI Demo Mode — zero notification icons):**
  - **Google Pixel 11 (`1080 × 2424`):** [`docs/ui_states/hardware/pixel11/`](ui_states/hardware/pixel11/) (`01_portrait_main.png` … `12_landscape_engines.png`)
  - **Nothing Phone (2a) (`1084 × 2412`):** [`docs/ui_states/hardware/nothing2a/`](ui_states/hardware/nothing2a/) (`01_portrait_main.png` … `12_landscape_engines.png`)

![Portrait & Compact Contact Sheet](ui_states/vrt/grid_portrait.png)
![Landscape & Desktop Contact Sheet](ui_states/vrt/grid_wide.png)

## How to Capture & Review

- **CI GPU VRT (macOS Metal + Ubuntu Lavapipe — all 56 states + contact sheets):**
  ```bash
  ./scripts/fetch_ci_vrt.sh          # Downloads latest green CI artifacts to /tmp/jchess-ci-vrt/
  ```
- **Local Pure-Blood Harness Verification:**
  ```bash
  blood test --engine vm pkg/ui_harness/ --skip-tag native_ui
  ```
- **Native GPU Offscreen Run (Linux/macOS with Vulkan/Metal):**
  ```bash
  JCHESS_HARNESS_OUT=/tmp/jchess-vrt JCHESS_HARNESS_MODE=all blood run pkg/ui_harness/
  ```

---

## Deterministic VRT State Matrix (56 States)

### Group 1 — Portrait Core & Analysis States (`412 × 915`)

| # | State ID | Viewport | Theme / Surface | Position / Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 01 | `01_portrait_start_dark` | Portrait | Tournament Green (Dark) | Empty startpos | Cold launch, castling rights, empty workspace prompt |
| 02 | `02_portrait_live_lines_dark` | Portrait | Tournament Green (Dark) | Sicilian live MultiPV + Threat | Outlined best-move arrow, threat arrow, 3-line eval strip |
| 03 | `03_portrait_live_lines_light` | Portrait | Porcelain Light | Sicilian live MultiPV | Light surface contrast, chart/eval pill readability |
| 04 | `04_portrait_moves_tree_dark` | Portrait | Tournament Green (Dark) | Branching tree | Clickable move chips & variation branch navigation |
| 05 | `05_portrait_masters_dark` | Portrait | Tournament Green (Dark) | Sicilian (Masters tab) | Lichess Masters tab, OAuth connect / explorer state |
| 06 | `06_portrait_report_dark` | Portrait | Tournament Green (Dark) | Game Reviewed (Sheet) | KPI tiles, advantage sparkline, phase bars, quality table |
| 07 | `07_portrait_promotion_dark` | Portrait | Tournament Green (Dark) | Pawn Promotion | Edge-aware promotion picker overlay |
| 08 | `08_portrait_flipped_walnut` | Portrait | Warm Walnut (Dark) | Flipped board | Board flip, coordinate inversion, Warm Walnut palette |
| 09 | `09_portrait_endgame_syzygy` | Portrait | Midnight Slate (Dark) | 6-piece endgame | `TB 6p` Syzygy/Lichess tablebase chip |
| 10 | `10_portrait_paused_indigo` | Portrait | Radiant Indigo (Dark) | Paused engine | Engine pause state, brain toggle off, Indigo palette |

### Group 2 — Portrait Modal Sheets & Banners (`412 × 915`)

| # | State ID | Viewport | Theme / Surface | Overlay / Banner | What It Verifies |
|---:|---|---|---|---|---|
| 11 | `11_portrait_sheet_engines` | Portrait | Tournament Green (Dark) | `SheetKind.Engines` | 6-engine selector, Maia-2 status, Threads/Hash/MultiPV |
| 12 | `12_portrait_sheet_settings` | Portrait | Tournament Green (Dark) | `SheetKind.Settings` | Arrows, Threat arrow, Sound, Reduce motion switches |
| 13 | `13_portrait_sheet_command` | Portrait | Tournament Green (Dark) | `SheetKind.CommandMenu` | Bento Play/Report tiles + grouped inset rows + GIF frame count |
| 14 | `14_portrait_sheet_full_pv` | Portrait | Tournament Green (Dark) | `SheetKind.FullVariations` | Expanded multi-line SAN PV cards on midgame position |
| 15 | `15_portrait_sheet_editor` | Portrait | Tournament Green (Dark) | `SheetKind.BoardEditor` | 12 SVG piece brushes + Erase + Side/Chess960/Clear/Apply |
| 16 | `16_portrait_banner_429` | Portrait | Tournament Green (Dark) | `MastersRateLimited` | Honest 1-line HTTP 429 rate-limit banner |

### Group 3 — Compact Break-UI Stress Tests (`320 × 568`)

| # | State ID | Viewport | Theme / Surface | Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 17 | `17_compact_lines_dark` | Compact | Tournament Green (Dark) | Live analysis | Short-height board budget, non-collapsed workspace card |
| 18 | `18_compact_sheet_settings` | Compact | Porcelain Light | `SheetKind.Settings` | Scrollable bounded modal sheet without clipping |

### Group 4 — Mobile Landscape (`915 × 412`)

| # | State ID | Viewport | Theme / Surface | Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 19 | `19_landscape_lines_dark` | Landscape | Tournament Green (Dark) | Live analysis | Two-column split (board left, workspace + dock right) |
| 20 | `20_landscape_moves_light` | Landscape | Porcelain Light | Branching tree | Light landscape contrast & move tree density |
| 21 | `21_landscape_report_dark` | Landscape | Tournament Green (Dark) | `SheetKind.GameReview` | Landscape scrollable Game Report sheet |
| 22 | `22_landscape_sheet_engines` | Landscape | Obsidian Ruby (Dark) | `SheetKind.Engines` | Expanded single-row 6-engine picker |

### Group 5 — Desktop Base (`1120 × 720`)

| # | State ID | Viewport | Theme / Surface | Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 23 | `23_desktop_lines_dark` | Desktop | Obsidian Ruby (Dark) | Live MultiPV + Threat | Desktop two-column analysis layout |
| 24 | `24_desktop_report_light` | Desktop | Porcelain Light | `SheetKind.GameReview` | Desktop light Game Report |

### Group 6 — Play Mode, Clocks, BLE, Chess960 & Cinematic FX (`412 × 915`)

| # | State ID | Viewport | Theme / Surface | Position / Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 25 | `25_portrait_sheet_play_setup` | Portrait | Tournament Green (Dark) | `SheetKind.PlaySetup` | 5 opponents, 12 Lichess TCs, pinned `Start Game` CTA |
| 26 | `26_portrait_sheet_new_game_960` | Portrait | Tournament Green (Dark) | `SheetKind.NewGame` | Standard / Chess960 #0–959 stepper + dice |
| 27 | `27_portrait_sheet_ble_lobby` | Portrait | Tournament Green (Dark) | `SheetKind.BluetoothPlay` | Offline BLE GATT host/scan lobby |
| 28 | `28_portrait_sheet_saved_games` | Portrait | Tournament Green (Dark) | `SheetKind.SavedGames` | SQLite saved games list |
| 29 | `29_portrait_sheet_tablebase` | Portrait | Tournament Green (Dark) | `SheetKind.Tablebase` | 7-piece Lichess WDL + DTZ moves |
| 30 | `30_portrait_sheet_appearance` | Portrait | Tournament Green (Dark) | `SheetKind.Appearance` | Light mode toggle, 5 board themes, 3 SVG piece sets |
| 31 | `31_portrait_sheet_import_export` | Portrait | Tournament Green (Dark) | `SheetKind.ImportExport` | PGN/FEN paste, copy, GIF/PNG export |
| 32 | `32_portrait_sheet_about` | Portrait | Tournament Green (Dark) | `SheetKind.About` | Version, engine credits, GPLv3 Corresponding Source |
| 33 | `33_portrait_sheet_move_context` | Portrait | Tournament Green (Dark) | `SheetKind.MoveContext` | Long-press move chip menu (Promote / Delete / Copy FEN) |
| 34 | `34_portrait_sheet_board_actions` | Portrait | Tournament Green (Dark) | `SheetKind.BoardActions` | Long-press empty square quick actions |
| 35 | `35_portrait_sheet_maia_breakdown` | Portrait | Tournament Green (Dark) | `SheetKind.MaiaBreakdown` | System 1+2 Human Trap & Maia-2 move distribution |
| 36 | `36_landscape_play_setup` | Landscape | Tournament Green (Dark) | `SheetKind.PlaySetup` | Expanded wide Play Setup (5 opponents in 1 row) |
| 37 | `37_portrait_play_active_clocks` | Portrait | Tournament Green (Dark) | Active Play | Dual clocks, `Undo / Draw / Resign / Flip`, hidden eval |
| 38 | `38_portrait_play_low_time_replenish` | Portrait | Tournament Green (Dark) | Low-Time + Armed Resign | `< 15s` warning clock, `+2s` replenish pill, full `Resign?` |
| 39 | `39_portrait_play_delay_shield` | Portrait | Midnight Slate (Dark) | Simple Delay Shield | `Delay 3s` countdown badge on active clock |
| 40 | `40_portrait_ble_vs_splash` | Portrait | Tournament Green (Dark) | BLE VS Splash | Dramatic pre-match splash with White/Black King emblems |
| 41 | `41_portrait_ble_draw_offer` | Portrait | Tournament Green (Dark) | BLE Draw Offer | Incoming `Draw?` / `Accept` / `Decline` banner |
| 42 | `42_portrait_game_over_checkmate` | Portrait | Tournament Green (Dark) | Game Over Checkmate | Centered `Analyze` / `Rematch` card, suppressed duplicate callout |
| 43 | `43_portrait_confirm_dialog` | Portrait | Tournament Green (Dark) | `ConfirmDiscardDialog` | Shared `ui_kit.confirm_dialog` symmetrical `Cancel` / destructive verb |
| 44 | `44_portrait_light_menu` | Portrait | Porcelain Light | `SheetKind.CommandMenu` | Light mode menu contrast & hairline dividers |

### Group 7 — Exhaustive Desktop Suite (`1120 × 720`)

| # | State ID | Viewport | Theme / Surface | Position / Overlay | What It Verifies |
|---:|---|---|---|---|---|
| 45 | `45_desktop_sheet_engines` | Desktop | Tournament Green (Dark) | `SheetKind.Engines` | 6-engine single-row wide layout + options above fold |
| 46 | `46_desktop_sheet_play_setup` | Desktop | Tournament Green (Dark) | `SheetKind.PlaySetup` | 5-opponent single-row + side/960 side-by-side layout |
| 47 | `47_desktop_sheet_command_menu` | Desktop | Tournament Green (Dark) | `SheetKind.CommandMenu` | Desktop Command Menu proportions & grouped rows |
| 48 | `48_desktop_sheet_settings` | Desktop | Tournament Green (Dark) | `SheetKind.Settings` | Desktop Settings toggles (incl. Threat arrow) |
| 49 | `49_desktop_sheet_appearance` | Desktop | Radiant Indigo (Dark) | `SheetKind.Appearance` | Desktop Appearance selector |
| 50 | `50_desktop_sheet_board_editor` | Desktop | Warm Walnut (Dark) | `SheetKind.BoardEditor` | Desktop Board Editor SVG brush palette |
| 51 | `51_desktop_sheet_new_game_960` | Desktop | Tournament Green (Dark) | `SheetKind.NewGame` | Desktop New Game / Chess960 #0–959 dialog |
| 52 | `52_desktop_sheet_saved_games` | Desktop | Tournament Green (Dark) | `SheetKind.SavedGames` | Desktop Saved Games list |
| 53 | `53_desktop_play_active_clocks` | Desktop | Tournament Green (Dark) | Low-Time + Armed Resign | Desktop Play clocks, replenish badge, `Resign?` dock |
| 54 | `54_desktop_game_over_checkmate` | Desktop | Tournament Green (Dark) | Game Over Checkmate | Desktop centered Game Over card |
| 55 | `55_desktop_confirm_dialog` | Desktop | Tournament Green (Dark) | `ConfirmDiscardDialog` | Desktop modal confirmation dialog |
| 56 | `56_desktop_light_lines` | Desktop | Porcelain Light | Sicilian Live MultiPV | Desktop Porcelain Light mode live analysis |

### Group 8–12 — Storybook, Preflight, Explorer, Retry Drill, Compact, Landscape & Desktop Expansion (`57–96`)

| Range | Viewport | Count | Key States Covered |
|---|---|---:|---|
| `57–58` | Portrait (`412 × 915`) | 2 | Atomic `pkg/ui_kit` Storybook Specimens (Dark & Porcelain Light) |
| `59–70` | Portrait (`412 × 915`) | 12 | Play Setup Step 2 + `(i)` Disclosure, Untimed `Off`, Pass & Play, Nearby BT Off & Permission Preflight, Explorer Masters + Top Games, Explorer My Games, Docked Report v3 + Retry Mistakes Drill, Expanded Engine Strip + Cloud Eval, Single Premove Tint, Lc0 Capabilities, Harmonized Obsidian Ruby Rose |
| `71–76` | Compact (`320 × 568`) | 6 | Active Play + Clocks, Play Setup Step 2, Docked Report Tab, Command Menu, Engines, Board Editor |
| `77–88` | Landscape (`915 × 412`) | 12 | Active Play, Low-Time + `Resign?`, Game Over, Promotion Picker, Confirm Dialog, VS Splash, Draw Offer, Explorer Loaded + Top Games, Retry Mistakes Drill, Play Setup Step 2 + Disclosure, Command Menu, Board Editor |
| `89–97` | Desktop (`1120 × 720`) | 9 | Centered Play Setup Step 2 + Disclosure, Nearby Preflight, Explorer Loaded + Top Games, Retry Mistakes Drill, Expanded Engine Strip + Cloud Eval, Promotion Picker, VS Splash, Centered Full Lines Modal, Move Note & NAG Annotations Sheet |

All 23 Desktop GPU renders (`1120 × 720`, Dark & Porcelain Light) are also collected directly in `docs/ui_states/desktop/`.

---

## Physical Hardware Verification Matrix

Every major UI milestone is verified on real hardware via ADB across both connected devices:

- **Google Pixel 11** (`1080 × 2424`, 420 dpi, 3-button nav bar)
- **Nothing Phone (2a)** (`1084 × 2412`, 420 dpi, 3-button nav bar)

Standard 12-screen live hardware flow:
1. Portrait Main (live engine + outlined arrow)
2. Portrait Engines Sheet
3. Portrait Command Menu
4. Portrait Play Setup (pinned `Start Game` above nav bar)
5. Active Play Mode (clocks + hidden eval)
6. Armed `Resign?` confirmation
7. Game Over card (`Analyze` / `Rematch`)
8. Live Game Report v2 (`Book`, `!! Brilliant`, phase bars, sparkline)
9. Settings (Best-move arrows, Threat arrow, Sound, Reduce motion)
10. Appearance (Porcelain Light, 5 themes, 3 piece sets)
11. Landscape Main
12. Landscape Engines Sheet
