# JChess Desktop Surfaces Spec — Menus, Sheets, Modals & Visual Craft Overhaul

> **Scope:** Desktop (`LayoutMode.Desktop || vp_w >= 960dp`) replacement of the single 640dp / 740dp centered modal with a 5-surface taxonomy. Mobile (`< 960dp`) keeps the existing drag-dismiss bottom sheet (S4) unchanged.
> **Benchmarks:** En Croissant, Linear, Raycast, Radix/Floating UI, macOS HIG, Emil Kowalski (aiforui.dev / animations.dev).

---

## 0. Design Principles (non-negotiables)

1. **Pick the smallest surface that fits the job.** A command menu is not a page; a context menu is not a dialog. Only configuration surfaces deserve a two-pane window.
2. **Popovers don't dim the app.** No scrim for anchored menus — the board stays visible, hoverable context is preserved, and dismissal is one click anywhere else.
3. **One elevation language.** Surface tier = tonal lightness step (`L0→L3`) + one 1dp border + one shadow. Never stack border-on-card-on-card.
4. **Instant feedback, quiet motion.** Hover/pressed = immediate color step (no delay). Enter animation ≤ 160ms, exit ≤ 90ms, transform + opacity only, origin at the trigger. Reduce Motion → opacity only.
5. **Right-aligned metadata grid.** Every actionable row shares one layout: `[16dp icon] 8dp [Label …] [detail muted] 8dp [keycap]`. Keycaps always right-aligned, never wrap.
6. **Numbers never jitter.** Ply counts, clocks, Elo, MB/%, evals, shortcuts use `IBM Plex Mono` tabular digits (`desk_keycap`, `desk_move_num`, `text_kpi_big`).
7. **Concentric radii.** Inner radius = outer radius − inset, for insets ≤ 8dp; beyond that use the fixed hierarchy `dialog 16 → section 12 → control 8 → keycap 5`.
8. **Mobile parity, desktop enhancement.** Same `SheetKind`, same `Msg`/element IDs, same scroll keys. Desktop only changes the *shell* each sheet body renders inside.

---

## 1. Surface Taxonomy

`fn surface_tier(kind: SheetKind, is_desktop: bool, vp_w: f32) -> SurfaceTier`

| Tier | Surface | Geometry | Scrim | Chrome | Used by |
|---|---|---|---|---|---|
| **S0** | **Anchored Popover / Dropdown / Context Menu** | Width `240dp` (range 220–280), hug height, `max_h = min(420dp, vp_h − 32dp)`; `r=14`, 1dp border, shadow `blur 24 / dy 8 / α .30` (dark) `.12` (light) | **None** (transparent full-fill click-catcher, `overlay: true`) | 4dp inset pad, no header, optional 26dp section labels | `MoveContext`, `CommandMenu` (from doc-bar trigger), `BoardActions` mobile→unchanged |
| **S1** | **Command Palette** | Width `520dp` (clamp `vp_w−32`), `max_h = min(420dp, 60vh)`, centered horizontally, `top = 14vh`; `r=16`, shadow `blur 40 / dy 14 / α .38`; macOS `frost` backdrop | `rgba(0,0,0,.32)` dark / `rgba(24,22,18,.22)` light, `overlay: true` click-dismiss | 46dp borderless search row + 32dp footer strip | `CommandMenu` via `Ctrl/Cmd+K` (new `SheetKind.CommandPalette`) |
| **S2** | **Two-Pane Settings / Engines Dialog** | Width `820dp` (clamp 780–840, `min(vp_w−48)`), `h = min(620dp, 84vh)`; `r=16`, shadow `blur 48 / dy 16 / α .42` | `rgba(0,0,0,.40)` dark / `.24` light | 200dp left nav (`#16191D`–adjacent L1) + 1dp hairline + fill right pane; header 48dp | `Settings`, `Engines`, `Appearance` (desktop deep-link → Settings cat 1) |
| **S3** | **Compact Focused Utility Dialog** | Width per-map (confirm 380, NewGame 440, ImportExport/SavedGames 480, ChessComImport/PlaySetup 500), `max_h = 84vh`; `r=16`, shadow `blur 48 / dy 16 / α .42` | `rgba(0,0,0,.40)` dark / `.24` light | 48dp header (title 15.5 SemiBold + `×` ghost), body pad 16, **sticky 52dp footer** with top hairline and right-aligned actions | `NewGame`, `PlaySetup`, `ImportExport`, `SavedGames`, `ChessComImport`, `MoveNote`, `BoardEditor`, `BluetoothPlay`, `Tablebase`, `MaiaBreakdown`, `About`, `BoardActions` (desktop shortcuts), confirm dialogs |
| **S4** | **Mobile Bottom Sheet** *(unchanged)* | Full width, bottom-anchored, drag-dismiss | `0.48 × drag_frac` | Existing grab handle + header | Every sheet when `!is_desktop` |

### 1.1 S0 — Anchored Popover / Context Menu contract
- **Placement** (`place_popover`): preferred below-left of anchor (`gap 4dp`), flip above if overflow, shift horizontally into `8dp` viewport margin, clamp Y to `8dp`. Render as `overlay: true` full-fill wrapper with a transparent click-catcher (`Msg.CloseSheet`) + a `pad`-positioned column at `(x, y)`.
- **Rows:** 32dp height, horizontal pad 8, radius 10, 16dp icon slot (fixed, always reserved so selection never shifts), label 13.5 Medium, optional right `detail` muted 11.5, optional `keycap`. Hover = `desk_overlay_hover` (`#252B32` / `#F0EEE8`), pressed = one step darker, destructive label = danger ink, destructive hover = `danger_surface` wash. 4dp inset pad; hairline dividers full-bleed inside pad.
- **Keyboard:** `Esc` closes, `↑/↓` roving focus (wrap), `Enter/Space` activate, type-ahead first-letter jump, `←` back (when pushed from another surface, e.g. MoveContext → MoveNote). Focus returns to the anchor element on close.
- **Context-menu anchor:** `Msg.OpenMoveContext { node_id }` gains anchor rect (`OpenMoveContextAt { node_id, x, y, w, h }`); fall back to last cursor/rail position when no rect is supplied (keyboard `•••` trigger).

### 1.2 S1 — Command Palette contract
```
┌──────────────────────────────────────────────┐
│ ⌕  Search actions, games, engines…           │  46dp, no border, focus underline hairline
├──────────────────────────────────────────────┤
│ GAME                                         │  26dp section label, 11dp muted, pad-x 12
│ ▸ Analyze Game                         ⌘R    │  38dp, selected = selected_surface + 1dp accent
│   New Game / Chess960…                 ⌘N    │
│   Import & Export                      ⌘O    │
│ NAVIGATE                                     │
│   Saved Games                          3     │  right detail = tabular count
│   Settings                             ⌘,    │
├──────────────────────────────────────────────┤
│ ↑↓ Navigate   ↵ Select   esc Close           │  32dp footer, L1 bg, top hairline, keycaps
└──────────────────────────────────────────────┘
```
- **Single command registry** shared by the dropdown (S0) and palette (S1):
  `struct CommandSpec { id: str, group: str, label: str, hint: str, keycap: str, keywords: str, msg: Msg }`.
- **Fuzzy filter:** case-insensitive subsequence over `label + keywords`; every space-separated token must match; score = contiguous-run bonus + word-start bonus + prefix bonus − gap penalty; sort by score, then group order; render max 12. Recompute on every `TextField` change (`Msg.PaletteSetQuery`); reset selection to index 0.
- **Keyboard:** `↑/↓` move with scroll-into-view, `Enter` execute + close, `Esc` clears non-empty query first, second `Esc` closes (Raycast pattern), `Tab` cycles groups, mouse hover syncs selection. Empty state: centered muted "No matching commands" + 24dp glyph, not a blank box.
- **Entry:** `Ctrl/Cmd+K` toggles from anywhere (`v.key(.Char('k'), ui.Mods { cmd: true }, Msg.ToggleCommandPalette)`), doc-bar `≡` button opens the **S0 dropdown** instead (lighter weight, no scrim). `⌘,` opens Settings.

### 1.3 S2 — Two-Pane Dialog contract
- **Shell:** 48dp header (title 15.5 SemiBold left; `×` 28dp ghost right) above a `row` of `[200dp nav] [1dp hairline desk_sep] [fill pane, scroll]`. Pane pad `20dp 24dp 24dp`; bottom 16dp safe inset. Left nav bg = one step below pane (`desk_overlay_nav`), nav pad `10dp 8dp`, group labels 11dp muted; nav items 36dp, radius 8, icon 16 + label 13 Medium, selected = `selected_surface` wash + 1px `selected_border` + `selected_ink` (no 3px bars). Hover = `desk_overlay_hover`.
- **Right pane anatomy:** category title 17 SemiBold + optional 1-line muted description → grouped sections (`group_card`-equivalent on desktop: `desk_overlay` bg, 1px border, `r=12`, hairline-separated 44dp rows, pad-x 12) where the right control column is right-aligned with a 12dp gutter and fixed control widths: switch 40, stepper 32/58/32, segmented equal thirds, buttons hug.
- **Instant apply** (macOS HIG): no Apply/Cancel footer. Escape / `×` / scrim click closes. Scroll is per-pane and keyed (`sheet_scroll_settings`), nav stays put.
- **Footer (optional):** only for Engines if a global action is needed; keep out otherwise.

### 1.4 S3 — Compact Dialog contract
```
┌──────────────────────────────────────┐
│ New Game                         ×   │  48dp header, title 15.5 SemiBold
├──────────────────────────────────────┤
│ Variant                              │  label 11.5 muted
│ [  Standard  |  Chess960   ]         │  segmented control, 38dp, track L1, thumb L3
│ ┌──────────────────────────────────┐ │
│ │ Position #     [−]  #518  [+] 🎲 │ │  44dp grouped row
│ └──────────────────────────────────┘ │
├──────────────────────────────────────┤
│                  Cancel  [ Start ]   │  sticky 52dp footer, right-aligned, gap 8
└──────────────────────────────────────┘
```
- Header: title + single ghost `×` (no "Done" text button on desktop; mobile keeps Done). Back arrow (`‹`) only when there is a real Step 1 (PlaySetup step 2).
- Footer: `justify: .End`, gap 8, top hairline, pad `10dp 16dp`; secondary/ghost left of primary; destructive confirmations use destructive fill on the right button. **No full-width equal-track `action_pair` on desktop** — full-width pairs remain S4 mobile only.
- Confirm dialog (`ui_kit.confirm_dialog`): 380dp, `r=16`, pad 18, title 15.5 + body muted 13, footer right-aligned `[Cancel] [Verb]`; destructive verb uses `btn_destructive`; Escape/scrim dismiss preserved.

---

## 2. Per-Sheet Redesign

| Sheet | Mobile | Desktop tier | Width | Anchor / Notes |
|---|---|---|---|---|
| `CommandMenu` (doc-bar `≡`) | S4 | **S0 dropdown** | 248 | Top-right under doc bar: `top 44, right 8` |
| `CommandPalette` (`⌘K`) | S4/S1 | **S1 palette** | 520 | Top `14vh`, centered |
| `MoveContext` | S4 | **S0 context** | 240 | Anchored to move cell; flip above; `8dp` clamp |
| `Settings` | S4 | **S2** | 820 | 7-category nav; persists last category |
| `Appearance` | S4 | **S2** (Settings cat 1) | 820 | Miniature swatches; deep-links into Settings |
| `Engines` | S4 | **S2** | 820 | 200dp engine rail (grouped) + detail pane |
| `PlaySetup` | S4 | **S3** | 500 | 2-step; sticky footer |
| `NewGame` | S4 | **S3** | 440 | Segmented variant + conditional 960 row |
| `ImportExport` | S4 | **S3** | 480 | Info strip + 3 grouped lists with keycaps |
| `SavedGames` | S4 | **S3** | 480 | Toolbar + rich rows + illustrated empty state |
| `ChessComImport` | S4 | **S3** | 500 | Input row, month grid, game rows, skeleton/error states |
| `BoardActions` (desktop shortcuts) | S4 | **S3** | 480 | Two-column grouped keycap reference (same as Settings→Shortcuts body) |
| `MoveNote` / `BoardEditor` / `BluetoothPlay` / `Tablebase` / `MaiaBreakdown` / `About` | S4 | **S3** | 440–500 | Shell-only win; content unchanged this pass |

### 2.1 CommandMenu → Anchored Dropdown (S0) + Command Palette (S1)
- **Dropdown (248dp)** anchored `top: 44, right: 8` (below the 40dp doc bar hairline, right-aligned to the `≡` trigger). Content: accent-tinted primary row **Analyze Game** (`⌘R`), hairline, then `New Game / Chess960…`, `Board Editor`, `Saved Games` (right detail = tabular count), `Import & Export`, hairline, `Settings` (`⌘,`). Each row 32dp with 16dp leading glyph, label fill, right keycap/detail. No `Play Game` duplicate when rail is visible; compact viewports keep the pair as two rows.
- **Palette (520dp)** groups: `GAME` (Analyze Game, New Game, Saved Games, Import & Export, Board Editor), `PLAY` (Play Computer, Pass & Play, Nearby Match), `VIEW` (Toggle Sidebar, Flip Board, Focus Mode), `ENGINE` (Engines & Weights, Toggle Pause), `HELP` (Keyboard Shortcuts, About). All existing `Msg` values reused — zero behavior change.
- Remove `SheetKind.CommandMenu` from the scroll-modal path entirely on desktop; keep the enum arm only for `< 960dp`.

### 2.2 Settings → Two-Pane (S2, 820dp)
**Left nav (200dp, grouped):**
- *Account* — Accounts
- *Preferences* — Appearance, Analysis & Feedback, Engines, Storage & Tablebases
- *Reference* — Shortcuts, About

**Right pane mapping (existing Msg/element IDs preserved):**
| Category | Content |
|---|---|
| **Accounts** | Lichess row (label + sub + Connect / Connected `@user` + Disconnect destructive), hairline, Chess.com row (username or "Public username · Read-only", Browse + Forget). Status pill `success_ink` on connected. |
| **Appearance** | Surface mode **3-way segmented** `Dark · Light · System` with mini preview tiles (replaces bare toggle; keep `Msg.ToggleSurfaceMode` mapping: System resolves to current OS default, default Dark). Board theme **swatch grid**. Piece set **preview cards**. Then `Sound effects`, `Reduce motion` toggles. |
| **Analysis** | Best-move arrows, Threat arrow (sub), Lichess cloud evaluation (sub), all 44dp rows with sub-lines allowed. |
| **Engines** | Summary card of active engine (name, role, `Active binary: …` mono line, Threads/Hash/MultiPV readout) + button **Open Engines & Weights** → `PushSheet Engines`. |
| **Storage** | Syzygy status row (ready count or path hint), Saved games count with **Open Saved Games** link, data location row (mono muted, copyable). |
| **Shortcuts** | Body of keyboard shortcuts reference (read-only, grouped: Navigation, Board, File, View), 32dp rows, right-aligned `desk_keycap`s. |
| **About** | Version + build, licenses list (existing About content), disclaimer muted. |

- Default category: persisted `settings_category: u8` (default Appearance = 1); `Msg.OpenSheet { kind: SheetKind.Appearance }` on desktop opens Settings at Appearance; `s.settings_category` resets to Appearance when no persisted value.
- New `Msg`: `SettingsSelectCategory { cat: u8 }` (no new sheet needed).

### 2.3 Appearance → Visual Swatches (inside Settings right pane)
- **Board themes:** 5 swatches in a `repeat(2, fill)` grid (last spans 2 columns or a 3-col grid at pane width ≥ 560 — use 3 columns × 2 rows; 5 cards + 1 "Custom…"? No — 3×2 grid with 5 cards and an empty cell is ugly; use **grid 2-col, 5th card spans 2 with horizontal preview**). Each card: 40dp tall container `r=10` with 2×2 miniature board (`light_rgb()`/`dark_rgb()`) at `r=6`, a 20dp white knight image from the active piece atlas on square 0 and 20dp black pawn on square 3; label 12.5 Medium below-left; selected = 1dp `selected_border` + `selected_surface` wash + 16dp check pill top-right; hover = border brightens, no lift. IDs stay `th_green`, `th_ruby`, `th_slate`, `th_walnut`, `th_indigo` (click target = whole card via `v.on_click`).
- **Piece sets:** 3 horizontal cards (`pt_regent`, `pt_pebble`, `pt_vertex`), each shows a 32dp white knight + 32dp black knight from that set's atlas over a 50/50 light/dark mini tile, name below. Selected state as above.
- **Live preview strip** at top of the Appearance pane: 120dp mini-board (8×8 squares at 15dp, 2 starting pieces) + a mock eval pill + a mock move row, reflecting theme + piece set + surface mode instantly.
- All controls keep existing `Msg.SetBoardTheme`, `Msg.SetPieceTheme`, `Msg.ToggleSurfaceMode`, `Msg.ToggleReducedMotion`, `Msg.ToggleSound`.

### 2.4 Engines → Two-Pane (S2, 820dp)
- **Left rail (200dp):** group labels `CLASSICAL` / `NEURAL`; rows 44dp: engine name (13 Medium) + role 11.5 muted (`Reference`, `Attacking`, `Sharp C`, `Threat NNUE` / `Neural MCTS`, `Human Prior`); selected = `selected_surface` + 1px `selected_border`; 16dp status dot (`accent` when active/ready). All 6 engines retained (`Msg.SelectEngineIndex`).
- **Right pane:** profile header block (name 17 SemiBold + role chip; description 13 muted; capability chips as 11.5 muted mono/muted line; `Active binary on this host` line only when different) → weight download card(s) using existing `download_progress_row` with width `fill − 48dp` (replaces the hardcoded `360dp` bar) → grouped option sections with title (`SEARCH`, `STRENGTH`, `BEHAVIOUR`): steppers/toggles 44dp, hairlines, sub-line descriptions. Pane scrolls independently; brand hairline divider; zero horizontal overflow at 780dp.
- Mobile `is_wide_sheet == false` path stays as-is (stacked cards).

### 2.5 PlaySetup → Compact Dialog (S3, 500dp)
- **Step 1:** segmented `Computer · Pass & Play · Nearby` (track `seg_track`, thumb `desk_tab_active`, 36dp). Computer: 2×2 opponent card grid (44dp cards, name + 1-line role muted, selected tonal) + cue text 12.5 muted; preflight card when weights missing. Pass & Play: info card. Nearby: status line + `Join Nearby (Scan)` + handle chip + peer rows (32dp) or "Scanning…" with spinner. **Footer:** left ghost `Cancel` (`Msg.CloseSheet`), right primary `Next: Clock & Rules →`.
- **Step 2:** grouped form: `Side` segmented (White / Random / Black), `Variant` segmented (Standard / Chess960 #N) + conditional dice stepper row, `Time control` preset chips in a 6×2 (wide) or 4×3 grid — chip = `label` 13 tabular + tiny speed tag? Keep single-line chips but equal-width grid cells (flex fill, 34dp, 8dp gap); custom Base/Bonus stepper rows; bonus mode row; options grouped toggles. **Footer:** left ghost `‹ Back`, right primary `Start Game`. No full-width CTA.

### 2.6 NewGame → Compact Dialog (S3, 440dp)
- Title `New Game`; if moves exist, a 1-line danger callout (`danger_surface` bg, `r=8`, 36dp, icon + "Starting a new game discards your current analysis.") instead of bare red text.
- `Variant` segmented `Standard | Chess960`; conditional 960 dice-stepper row inside a grouped card; footer right-aligned `Cancel` + `Start Game` (or `Discard & Start` destructive when dirty).

### 2.7 ImportExport → Compact Dialog (S3, 480dp)
- **Position summary strip** at top: `desk_overlay_hover` L2 card, `r=10`, 40dp: ECO + opening name (13 Medium), right side mono tabular `N legal · 50-move x/100`.
- Three grouped sections with 11.5 muted labels: `IMPORT` — Paste PGN, FEN or Lichess link (right keycap `⌘V`), Import PGN file… (right `~` hint or `…`), Chess.com games… (right detail `@user ›`); `COPY` — Copy FEN (`⌘C`), Copy PGN (`⇧⌘C`); `EXPORT` — Export PGN file (right `~/Downloads` muted mono), Share PGN, Export GIF (N frames muted), Export PNG. Rows 38dp, hover `desk_overlay_hover`, 4dp item radius inside 6dp card padding. Keep every existing handler `Msg`.

### 2.8 SavedGames → Compact Dialog (S3, 480dp)
- **Toolbar row (44dp):** secondary button `+ Save Current Game` right-aligned (or left with count "3 games" muted on left).
- **Rows (52dp):** two-line: title (13 Medium, e.g. `White vs Black` / saved title) + meta line 11.5 muted (`Chess.com · 42 ply · 1-0`), right side: hover-revealed ghost trash icon button (always visible on touch), whole row click loads. Hover `desk_overlay_hover`; `sg_del` keeps ID.
- **Empty state:** 32dp piece glyph/board icon muted, title "No saved games yet" (13.5 Medium), body "Save a game to pin it here for quick analysis." (12.5 muted), primary button `Save Current Game`. Centered, 24dp vertical pad — not a lone apostrophe sentence.
- Selection/load highlight flashes one subtle row tint then closes.

### 2.9 ChessComImport → Compact Dialog (S3, 500dp)
- **Sub-header:** `Public archive import · Read-only` 11.5 muted with lock glyph.
- **Input row:** single-line TextField (40dp, `r=8`, `desk_input_bg`, focus = 1px accent border, pad-x 10) filling width + primary `Load` button (hug, 40dp) + ghost `Forget` when username set. Keep `cc_user_in` field ID + `focus_for`.
- **Status area:** spinner + text for Loading states; danger banner (`danger_surface`, `r=8`, 36dp) for errors; hint muted when Idle.
- **Archives:** 4-col month chip grid (`yyyy-MM`, 32dp, tabular mono 12, equal fill cells) with selected accent tonal; scrollable within pane.
- **Games list:** rows 52dp: left — `White (elo) vs Black (elo)` 13 Medium + meta line (`1-0 · blitz · 2026.12.18` or `variant · unsupported` muted); right — `Open` primary-ink tonal button + `Save`/`Saved` ghost toggle. Skeleton: 3 placeholder rows using `desk_overlay_hover` blocks while loading a month. Empty month: centered muted line + icon.
- Disclaimer footnote 11 muted, bottom of pane.

### 2.10 MoveContext → Anchored Context Menu (S0, 240dp)
- Anchored to the clicked move chip/row rect; keyboard invocation anchors right-edge of row. Items: `Promote variation` (only sideline), `Edit note & NAG`, `Copy FEN at this move`, `Run Game Report`, hairline, `Delete from here` (destructive). 16dp icons + label + right keycap hint (`N` for note, etc.). Opening `Edit note` pushes `MoveNote` as S3 (desktop) and closing returns focus to the move row. On mobile remains S4 sheet.

### 2.11 BoardActions (Desktop Shortcuts) → Compact Dialog (S3, 480dp)
- Triggered by `?` or palette `Keyboard Shortcuts`. One scroll pane with two grouped columns/sections: `NAVIGATION` (←/→, Home/End, ⌘Z, Space, F, A, N), `FILES & VIEW` (⌘C, ⌘V, ⌘B, ⌘K, ⌘,, ?). Row 32dp: action label left, `desk_keycap` right; platform label uses `⌘` on macOS and `Ctrl` elsewhere via one `mod_label()` helper. Same body reused in Settings → Shortcuts. Mobile keeps existing action list sheet.

---

## 3. Visual Craft Checklist (aiforui.dev / Linear / macOS HIG)

### 3.1 Tonal hierarchy & new tokens
Extend `Kit` (new `desk_surface_*` tokens; zero mobile impact):
| Token | Dark | Light (Porcelain) |
|---|---|---|
| `desk_overlay` (L2: popover, palette, dialog, cards) | `#1E2329` | `#FFFFFF` |
| `desk_overlay_nav` (S2 left rail) | `#181C21` | `#F3F1EB` |
| `desk_overlay_hover` | `#252B32` | `#F0EEE8` |
| `desk_overlay_pressed` | `#2C333B` | `#E5E1D8` |
| `desk_input_bg` (recessed field well) | `#101317` | `#FFFFFF` |
| `desk_overlay_border` | `rgba(255,255,255,.10)` | `rgba(28,27,26,.10)` |
| `desk_selected_wash` | `#203B34` | `#DFECE7` |
| `desk_scrim` (S1/S2/S3) | `rgba(0,0,0,.32/.40/.40)` | `rgba(24,22,18,.22/.24/.24)` |

- **Rule:** hover is a *single* tonal step, no border change. Selected uses wash + 1dp accent border + accent-dark ink (or `desk_tab_active`-style neutral for nav). Never use 2px borders; replace `selected_card` 1.5dp on desktop surfaces with 1dp + wash. Keep existing `desk_sep` 1dp.

### 3.2 Radius concentricity table
| Outer | Inset / pad | Inner |
|---|---|---|
| Popover `14` | `4` | Menu item `10` |
| Palette `16` | `6` | Result row `10`; input well `8` |
| Dialog `16` | `8` | Button/input `8` |
| Dialog `16` | `12` | Section card `12` (hierarchy step, inset > 8) |
| Section card `12` | `6` | Row `6` / inner tile `8` |
| Board frame `8` | `2` | Mini-board squares `6` |
| Keycap `5` | — | — |

### 3.3 Hairline discipline
- 1dp everywhere (`hairline_sep`, `desk_sep`); section dividers full-bleed inside padded cards (`draw_hairline`), header/footer dividers full-bleed; no divider between last row and card edge. No shadows on flat grouped cards — elevation only for true overlays (S0–S3).

### 3.4 Typography scale (desktop surfaces)
| Role | Face / size |
|---|---|
| Dialog title | Outfit SemiBold 15.5 |
| Pane title (Settings) | Outfit SemiBold 17 |
| Row label | Outfit Medium 13.5 |
| Secondary/body | Outfit Regular 13 muted |
| Section label | Outfit Regular 11.5 uppercase-tone muted (`ink_secondary`) |
| Meta/detail | Outfit Regular 11.5 muted |
| Keycap / counters / evals | IBM Plex Mono 11.5–12, `tabular_digits: true` |
| All | `TextTrim.Cap`, no autosizing |

### 3.5 Motion tokens (add to `ui_kit`, gate every use on `s.reduced_motion`)
| Token | Value |
|---|---|
| `DUR_FAST` / `BASE` / `SLOW` | 90ms / 140ms / 160ms |
| `EASE_OUT` | `cubic-bezier(0.16, 1, 0.3, 1)` |
| `EASE_IN` | `cubic-bezier(0.3, 0, 0.8, 1)` |
| Popover enter | opacity 0→1 + scale 0.98→1 + y −4→0, origin anchor corner, 120ms `EASE_OUT` |
| Palette enter | opacity + scale 0.985→1 + y −6→0, 140ms |
| Dialog enter | opacity + scale 0.985→1 + y +6→0, 160ms (scrim 120ms opacity only) |
| Exit | 80–90ms `EASE_IN`, opacity + 2px y drift only (80% of enter) |
| Selected-row / hover | color only, 90ms or instant |
| Reduced motion | opacity 0→1 over 60ms, **no scale/translate**, no shimmer, no sheet settle spring |

### 3.6 Interaction states (every row/button/input)
- Hover: `desk_overlay_hover` (immediate, no delay). Pressed: `desk_overlay_pressed` + optional 0.99 scale. Disabled: 45% ink + no hover. Focus-visible (keyboard): 1px accent border + 2px inner accent wash (`selected_surface`) — never animate the ring in.
- Selected list row: `desk_selected_wash` + 1dp accent border at 0.65 alpha; hover on selected stays selected.
- Inputs: 40dp height, 1dp border, `desk_input_bg`; focus = accent 1px border, no glow; placeholder muted; caret accent.

### 3.7 Icon + label + keycap grid
Fixed 16dp icon slot → 8dp gap → label fill → right detail (optional, muted, no wrap) → 8dp gap → keycap (fixed min-width 20dp, centered mono, radius 5, `desk_keycap`). Every menu/popover/palette/shortcut row uses this exact grid so selection never reflows.

### 3.8 Scrims & frost
- No scrim on S0; S1/S2/S3 scrims stop pointer events on the app and dismiss on click. Light mode uses a warm translucent scrim (not black at 0.5). macOS only: palette + popovers may set `Style.frost` with the opaque token as fallback behind it; never rely on frost for contrast (text/border tokens still pass AA against the opaque base).

---

## 4. Blood 0.0.25 Implementation Blueprint

### 4.1 New module `pkg/ui_kit/src/surfaces.blood`
```blood
pub enum SurfaceTier { Popover, Palette, TwoPane, Compact, MobileSheet }

pub struct SurfaceSpec {
    pub w: f32, pub max_w: f32, pub max_h: f32,
    pub radius: f32, pub pad: f32,
    pub scrim_alpha: f32,
    pub shadow_blur: f32, pub shadow_dy: f32, pub shadow_alpha: f32,
}

pub fn surface_spec(tier: SurfaceTier, vp_w: f32, vp_h: f32, is_light: bool) -> SurfaceSpec
pub fn place_popover(ax: f32, ay: f32, aw: f32, ah: f32, w: f32, h: f32, vp_w: f32, vp_h: f32) -> (f32, f32)
pub fn surface_shell<M>(...): scrim/click-catcher/escape/enter-exit + panel frame
pub fn two_pane_shell<M>(...): 200dp nav slot + hairline + fill detail pane
pub fn dialog_footer<M>(...): hairline + right-aligned actions
pub fn menu_item_row<M>(...): 32dp fixed icon/label/detail/keycap grid (also palette 38dp variant)
pub fn command_palette<M>(...): search row + grouped results + footer
```
- `place_popover` math: margin 8, gap 4; flip above when `ay + ah + gap + h + margin > vp_h`; shift X to keep inside `[8, vp_w − w − 8]`; clamp Y `≥ 8`.
- Palette fuzzy matcher lives in `ui_kit` as `pub fn fuzzy_score(query: str, haystack: str) -> i32` (returns <0 for no match) + unit tests in `ui_kit_tests.blood`.

### 4.2 Changes in `pkg/ui_kit`
- `kit.blood`: add `desk_overlay`, `desk_overlay_nav`, `desk_overlay_hover`, `desk_overlay_pressed`, `desk_input_bg`, `desk_overlay_border`, `desk_scrim` styles; add `desk_row_item` (32dp hover row), `desk_nav_item`, `desk_nav_item_active`, `desk_section_card`, `desk_seg_track`, `desk_seg_thumb`.
- `molecules.blood`: keep mobile `menu_row` 44dp; add `desk_menu_row` (32/38dp). Keep `toggle_row` 48dp for mobile; `two_pane_shell` uses 44dp desktop rows.
- `overlays.blood`: `confirm_dialog` updated to 380dp S3 styling (radius 16, shadow 48/16) + right-aligned footer.

### 4.3 Changes in `pkg/ui_chess`
- `ui_chess.blood` sheet dispatcher (~L5390–6720): compute `let tier = surface_tier(kind, is_desktop_modal, vp_w)`. Branch once:
  - `MobileSheet` → existing path untouched;
  - `Popover` → `place_popover` + scrimless click-catcher;
  - `Palette` → `command_palette`;
  - `TwoPane` → `two_pane_shell` (Settings / Engines body routed to right pane);
  - `Compact` → `surface_shell(Compact)` + sticky header/footer wrapper.
  Then the existing `match kind { ... }` only renders the **body** — no per-sheet width math. Delete `panel_max_w = 640/740` and `footer_reserve`.
- Split the monolithic match into `pkg/ui_chess/src/sheets/` modules (`appearance.blood`, `settings.blood`, `engines.blood`, `command.blood`, `play_setup.blood`, `new_game.blood`, `import_export.blood`, `saved_games.blood`, `chesscom.blood`, `move_context.blood`, `shortcuts.blood`). Each exports `draw_<sheet>_body(mut v, kit, pal, s, ctx)`.
- State additions in `BoardApp`: `sheet_anchor: SheetAnchor` (x, y, w, h, valid), `palette_query: str`, `palette_sel: u64`, `palette_query_field`, `settings_category: u8 = 1`, `settings_category_persisted: bool`.
- `Msg` additions: `OpenMoveContextAt { node_id, x, y, w, h }` (keep `OpenMoveContext { node_id }` as keyboard fallback), `OpenCommandPalette`, `ToggleCommandPalette`, `PaletteSetQuery { value, rev, anchor, caret }`, `PaletteMoveSel { delta: i32 }`, `PaletteExec { idx: u64 }`, `SettingsSelectCategory { cat: u8 }`, `SheetAnchorSet { .. }`.
- `sheet_back_stack`: palette Esc-with-query handled in reducer before popping; `MoveContext → MoveNote` keeps push/pop back semantics. Focus return: store `last_trigger_id: str` on open, no visual change.
- Shortcut wiring near existing key bindings (~L4841): add `.Char('k')` with `cmd` mods → `ToggleCommandPalette`, `.Char(',')` with `cmd` → Settings. Existing `?`, `⌘B` unchanged.
- Persistence: add `settings_category` to existing prefs (`persistence.blood`).

### 4.4 Migration order (each step shippable)
1. Tokens + `surfaces.blood` scaffolds + `surface_tier()` with Desktop widths (behind new shell, bodies unchanged) → verify no mobile diff.
2. S3 Compact shell → NewGame, ImportExport, SavedGames, PlaySetup, ChessComImport, shortcuts, confirm.
3. S2 Two-Pane → Settings (category nav + existing groups) → Appearance swatches → Engines rail/detail.
4. S0 Popover → CommandMenu dropdown + MoveContext with anchor + flip.
5. S1 Palette → command registry, fuzzy filter, footer, empty state.
6. Motion pass (enter/exit tokens, reduced-motion gate) + focus/keyboard polish.

### 4.5 Tests, VRT & state catalog
- `ui_kit_tests.blood`: `surface_spec` table asserts; `place_popover` flip/shift/clamp cases; `fuzzy_score` & token-AND matching; WCAG AA for `desk_overlay` + all ink pairs; radius/inset invariants.
- `ui_chess_tests.blood`: `surface_tier` mapping; `SettingsSelectCategory` switching; palette open/query/execute closes correctly; Esc-on-query clears then closes; `MoveContext` fallback anchor; reduced-motion disables transform flags.
- `pkg/ui_harness/src/states.blood` + VRT goldens (Dark + Porcelain): desktop `CommandMenuDropdown`, `CommandPalette` (typed query + empty state), `SettingsAppearance` (swatches), `SettingsAnalysis`, `Engines` rail selected Lc0, `PlaySetup` step 1 & 2, `NewGame` dirty warn, `ImportExport`, `SavedGames` empty + populated, `ChessComImport` ready + error, `MoveContext` anchored. Update `docs/UI_STATES_CATALOG.md` and `docs/DESKTOP_SPEC.md` §4.
- Guardrails: no element ID renames; mobile S4 code path untouched; all numeric state keys (`scroll_key`) preserved; modal Escape/click-outside behavior preserved; `sheet_scrim_dismiss` only on S4.

---

## 5. Definition of Done Checklist

- [ ] No desktop sheet uses 640dp/740dp one-size modal; every `SheetKind` maps to S0/S1/S2/S3 via `surface_tier`.
- [ ] S0 popovers have no scrim, clamp/flip within 8dp viewport margin, and close on outside click + Esc.
- [ ] Palette opens via `Ctrl/Cmd+K`, fuzzy filters, arrow-navigates, right-aligns keycaps, has designed empty state.
- [ ] Settings has 7-category 200dp nav, instant-apply, aligned control column; Appearance shows 2×2 board swatches + piece previews + live preview.
- [ ] Engines uses shared 820dp two-pane shell with grouped rail; download bars fill pane width.
- [ ] All S3 dialogs share header (48) / body (16 pad) / sticky footer (52, right-aligned actions, top hairline); no stretched equal-track buttons on desktop.
- [ ] Empty/loading/error states designed for SavedGames, ChessComImport, Palette.
- [ ] Concentric radii + hairline-only + L0–L3 tokens applied; tabular numerals on every counter; keycaps on every shortcut.
- [ ] Motion ≤160ms enter / ≤90ms exit, color/opacity/transform only, fully disabled under Reduce Motion.
- [ ] AA contrast verified for new overlay tokens in both themes; mobile S4 unchanged; existing element IDs and VRT states updated.
