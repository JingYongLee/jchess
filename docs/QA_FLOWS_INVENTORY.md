# JChess — Exhaustive Repeatable QA Flows & Scenarios Inventory

This document is the canonical, repeatable verification playbook for **JChess** across automated Blood/C23/Gradle gates, **Desktop (Linux/macOS)**, **Mobile 1-Phone (Android/iOS)**, **Mobile 2-Phone Offline BLE**, **Engines & Analysis**, **Persistence & Recovery**, and **Design System / Storybook**.

Execute individual sections on demand or run the full matrix before major releases.

---

## 0. Automated Verification Gates (Zero-Human-Intervention Baseline)

| ID | Gate | Command | What It Proves |
|---|---|---|---|
| **A-01** | Core Blood & Python Gate | `./scripts/verify.sh` | `blood check --frozen --all-errors` (all 16 packages), `blood lint` = 0, `blood lint --dead` = 0, `ruff`, `mypy --strict`, 45 core + 54 VM UI tests, C23 ASan/UBSan host tests (3 modes), `audit_invariants.py` (fonts, glyphs, caps, JNI `javap -s`, 16 KiB `.so`, 117 VRT states) |
| **A-02** | Native UI & Component Gate | `blood test` (CI `blood-verify`) | All 118+ native tests including `E2EDriver` 64/0 square obstruction, changed-viewport rebuild, full-motion tick-only sheet settle, scroll isolation, and 36-case `component_registry_structural_a11y_and_hit_gate` (5-point hit ownership + disabled click blocking + `Pseudo` locale) |
| **A-03** | Real-Reducer Formal Proofs | `blood test ui_chess.ble_two_peer_protocol_and_recovery_formal_proof --engine vm` | Exhaustive `pkg/verify` exploration over real `BoardApp` BLE reducer (no ghosting time loss, no offline/ongoing rematch, no board moves during recovery, `check_invariants` = 0 violations) |
| **A-04** | Android 16 KiB + Gradle Gate | `./scripts/build_android_cdylib.sh && (cd android && ./gradlew :app:testDebugUnitTest :app:lintDebug :app:assembleDebug)` | 16 KiB `PT_LOAD` alignment on `libjchess.so`, Kotlin `allWarningsAsErrors = true`, Android unit tests, Lint = 0 errors, APK assembly |
| **A-05** | Linux Desktop Packaged Renderer Gate | `./scripts/package_linux_desktop.sh build/desktop` | Mandatory `UI_LINUX_HAS_WGPU=1`, bundled `$ORIGIN/lib/libwgpu_native.so`, clean-unpack Mesa lavapipe real-frame smoke check (`JCHESS_E2E_SMOKE=1`) |
| **A-06** | Design System GPU Review Site | `./scripts/verify.sh --visual` (or CI `ui-review`) | 46 1:1 GPU component PNGs + same-scene `manifest.jsonl` + 4-section static HTML review site (`vrt-out/review/index.html`) |

---

## 1. Desktop App Flows (`app_desktop` — Linux Wayland/X11 & macOS)

| ID | Flow / Scenario | Exact Steps | Expected Observable Result |
|---|---|---|---|
| **D-01** | Cold Launch & First-Frame Resize | Launch `jchess` (tiled half-screen `780×950` and full-screen `1576×950`) with `LD_LIBRARY_PATH` unset. | Immediate rendered frame with zero lag or missing widgets; snaps cleanly to window size without requiring a keypress. |
| **D-02** | 4-Tier Responsive Breakpoints | Resize window across `<760dp` (Stacked), `760–1099dp` (CompactSplit), `1100–1439dp` (StandardDesktop), `>=1440dp` (WideDesktop). | Zero clipped/crushed panels; left rail visible `>=1100dp`; collapsible `260dp` drawer (`Ctrl+B`) auto-hides `<1280dp`; CommandMenu omits `Play Game`/`Settings` when rail is visible (`>=1100dp`) and restores them `<1100dp`. |
| **D-03** | Board Interaction & Drag-to-Resize | Tap-to-move, drag-to-move, Chess960 castling (king-onto-rook), drag board resize divider smoothly. | 1:1 cursor tracking without compounding jump; board ceiling up to `102dp` squares on wide monitors. |
| **D-04** | Right-Click Annotations & Context Menus | Right-click drag on board (Plain=Green, Shift=Red, Alt=Blue, Shift+Alt=Yellow); `Ctrl+Shift+Right-Click` square menu; right-click move node, PV line, and game tab. | Colored arrows/highlights render cleanly; context menu opens without mutating `tree.cursor` or `sheet_back_stack`; `Escape` dismisses in precedence `ConfirmDialog > ContextMenu > Promotion > PaletteQueryClear > SheetBack`. |
| **D-05** | Multi-Tab Bar & Keyboard Shortcuts | Open new game tab, switch tabs, close tab; press `Ctrl+K` (Command Palette), `Ctrl+B` (Drawer), `?` (Shortcuts), Left/Right/Home/End/F. | Independent `MoveTree` per tab; Command Palette autofocuses input and fuzzy-filters commands; `?` shows shortcuts overlay. |
| **D-06** | Multi-Engine Concurrent Kibitzers & Hover PV | Open `Engines`, enable Stockfish 19 + Patricia/Berserk/PlentyChess/Lc0/Maia-2; hover PV rows. | Concurrent kibitzer cards stream live MultiPV/WDL/depth without stale-gen bleed; hovering a PV previews the target position cleanly without frame storms. |
| **D-07** | PGN Notes, NAGs & Import/Export | Open `Notes` tab, add comment & NAG (`!`, `?`, `+=`), open `Import & Export` → Copy FEN/PGN, Export PGN/PNG/GIF. | Desktop hides Android-only SAF/Share stubs; exported PGN round-trips comments, NAGs, `[%cal]`, `[%csl]`, `Variant`, `TimeControl`, `Termination`. |
| **D-08** | Explorer (`Masters \| Lichess \| My Games`) | Switch `Masters`, `Lichess`, `My Games` (`Lichess` vs `Chess.com`); enter Chess.com public username, filter by opponent/color/time class/result, open & save game. | `Chess.com` works while signed out of Lichess; non-blocking `DesktopAsyncJobs` keeps UI responsive; `Open` loads PGN into `MoveTree`. |
| **D-09** | Docked Game Report v3 & Retry Mistakes | Run `Analyze Game`, inspect accuracy/eval chart/key moments, launch `Retry Mistakes` drill, play wrong then best move. | Accuracy & blunder/mistake/inaccuracy/brilliant counts populate; Retry drill gives feedback and advances on best move. |
| **D-10** | Play vs Computer & Pass & Play | Start Computer game (e.g. Stockfish `3+2`, Chess960 `#321`), play moves, queue premove (including promotion premove with `auto_queen` OFF), test `Undo`, `Draw`, 2-tap `Resign`, `Rematch`, `Analyze`. | Clock ticks before AI move fires; `Undo` clears pending AI move & premove; compact desktop `"Agree?"` dispatches `BleAcceptDraw` when peer offered draw; `Game Over` card uses shared `draw_game_over_card` with `ActionCaps`. |

---

## 2. Mobile 1-Phone Flows (Android Pixel 11 / Nothing Phone (2a) & iOS)

> **ADB Safety Rule:** Never send `KEYCODE_BACK` during automated testing. Verify `mCurrentFocus` contains `io.github.jingyonglee.jchess` before every tap/swipe.

| ID | Flow / Scenario | Exact Steps | Expected Observable Result |
|---|---|---|---|
| **M-01** | Cold Launch & Layout Sanity | Launch fresh install on Portrait (`412×915`), Compact (`320×568`), and Landscape (`915×412`). | Board, eval bar, header status pill, dock capsule, and bottom workspace render cleanly with zero clipping or missing glyphs. |
| **M-02** | Swipe-Down Bottom Sheet Physics | Open `Menu`, drag grab handle down `40dp` and release (restore); drag down `>96dp` and release (dismiss); drag up. | 1:1 finger tracking, progressive scrim fade, top-only `20dp` radii, smooth spring auto-restore (`<96dp`) or auto-dismiss (`>=96dp`) — never stuck half-open. |
| **M-03** | Menu → Settings → Appearance / About IA | Open `Menu` → verify compact layout (`Play Game \| Analyze Game`, `New Game / Chess960…`, `Board Editor`, `Saved Games`, `Import & Export`, `Settings`); navigate `Settings → Appearance` (switch all 5 themes & Dark/Light) and `Settings → About`. | Zero duplicate rows; nested `‹ Back` chain works cleanly; `Settings` persists `cloud_eval_enabled`, `show_threat`, `surface_mode`, `reduced_motion` across app kill. |
| **M-04** | Mobile IME & Text Inputs | Focus Chess.com username input (`Explorer → My Games → Chess.com`) and Nearby Match display name input (`Play → Nearby`); type text, test validation error, tap Clear (`×`), tap Randomize (Dice icon). | Soft keyboard appears cleanly (`BloodEditor`), text commits via IME, invalid handles show error border & message, dice icon cycles valid names. |
| **M-05** | Famous Games, Promotion, Clocks & Threefold | Play Fool's Mate (`3+2` Fischer), Berlin 14-move threefold repetition (`3+0 d3` Simple Delay → claim draw), and Lasker's Trap (`5+0 b3` Bronstein + Knight underpromotion + Pass & Play `Draw` → `Cancel` → 2-tap `Resign`). | Exact Fischer/Delay/Bronstein clock math; Knight underpromotion works; threefold repetition allows unilateral `Claim Draw` (`reason: 9`); Game Over card displays exact result label. |
| **M-06** | Local App-Kill Crash Recovery & Saved Games | Start Computer or Pass & Play game, play 3 plies, `am force-stop`, relaunch. | Docked `Resume Game` / `Abandon` banner appears with clocks paused; `Resume Game` restores exact position, clocks, and Chess960 #; finished games auto-save to 2-line `Saved Games` cards (0-ply aborts skipped). |
| **M-07** | Device Rotation & Board Resize | Rotate Portrait ↔ Landscape during Analysis, during an open sheet, and during an active game; drag board resize divider vertically. | Immediate viewport relayout on `EV_RESIZE` with zero stale orientation frame; vertical divider drag tracks finger 1:1 without scroll hijack. |
| **M-08** | Engine Switching & Weight Downloads | Open `Engines`, switch Stockfish 19 / Patricia 5.1 / Berserk 14 / PlentyChess 8; trigger Lc0 / Maia-2 weight download, test Cancel & Retry. | Live engine output switches cleanly; animated `DownloadPhase` progress bar & MB/s readout advance smoothly without freezing UI. |

---

## 3. Mobile 2-Phone Offline BLE Flows (Pixel 11 + Nothing Phone (2a))

| ID | Flow / Scenario | Exact Steps | Expected Observable Result |
|---|---|---|---|
| **B-01** | Discovery, Challenge & Pairing | Phone A: `Play → Nearby → Host a Match` (`5+0` or Chess960 `#321`); Phone B: `Play → Nearby → Join Nearby (Scan)` → tap Phone A → `Accept`. | BLE discovers peer (`requestMtu(247)` prevents truncation); both enter match with synced TC/variant/sides and header pill showing live green dot (`<Peer> online`). |
| **B-02** | Move Sync, Premoves & Clock Checkpoint | Exchange moves (`1. e4 e5 2. Nf3`), queue a premove on opponent's turn, verify clock parity on both phones. | Moves transmit with monotonic `seq` + post-move clocks; peer clocks apply *before* `active_match` checkpoint; queued premove executes at `0.0s` after incoming move commits. |
| **B-03** | Draw Offer, Revoke, Decline & Accept | Phone A offers Draw → cancels (`Revoke`) → verify Phone B banner disappears and stale `ACCEPT` is rejected; re-offer → Phone B `Decline`; re-offer → Phone B `Accept`. | Strict `offer_id` matching; declined offer clears `Sent`; accepted offer finishes both phones with `Draw by agreement` (`reason: 5`). |
| **B-04** | Threefold Repetition & 2-Tap Resign | Trigger threefold repetition or 2-tap `Resign` on Phone A. | `J2|...|END|0|CLAIM_REP` or `RESIGN` finishes both phones cleanly and archives to `Saved Games` with unique `ble-<match_id>`. |
| **B-05** | Game Over Presence & Inline Rematch (`Accept` / `Decline` / `Cancel`) | After Game Over while both connected: verify green `<Peer> online` dot on Game Over card; Phone B taps `Rematch` → Phone B shows `Waiting…` + `Cancel`, Phone A shows inline `<Peer> wants a rematch` + `Accept` / `Decline`; test `Decline`, `Cancel`, and `Accept`. | `Accept` launches new match with **swapped colors** (White ↔ Black), preserving TC & Chess960 #. Crossing rematch offers resolve deterministically using Host's `next_match_id`. |
| **B-06** | Running Clocks on Disconnect (Case A — Peer's Turn) | Force-stop Phone B while it is **Phone B's turn**. | Phone A header switches to amber `Reconnecting · Xs`, banner shows `Peer disconnected · Clock running · Xs`, board input is locked, and **Phone B's clock keeps running**. If Phone B flags before reconnecting → Phone A wins on time (`reason: 2`). |
| **B-07** | Running Clocks on Disconnect (Case B — Local Turn, Anti-Ghosting) | Force-stop Phone B while it is **Phone A's turn** with low time. | Phone A's clock keeps running while board is locked; if Phone A's clock hits `0ms` while Phone B is still absent → **`No contest · Opponent disconnected`** (`reason: 10`), NEVER a loss! |
| **B-08** | 60s Abandonment Grace, Claims & Disputed | Let 60s grace expire without flagging → tap `Claim Victory` or `Claim Draw`. If peer sends conflicting offline claim later → verify `Disputed`. | Both `Claim Victory` (Primary) and `Claim Draw` (Secondary) unlock at `0s`; conflicting claims mark `MatchDisputed` and preserve PGN without silent overwrite. |
| **B-09** | Post-Game Link Loss & Offline Rematch Guard | After normal Game Over, force-stop Phone B (or miss 3× 5s heartbeats). | Phone A transitions to grey `<Peer> offline`, cancels any uncommitted rematch offer, and visually + functionally disables `Rematch` (0 `HostEffect`s on tap). |
| **B-10** | Reconnect `RESUME` / `SYNC` Reconciliation | Reconnect peer within 60s grace; verify `BLE_LINK_RECONNECTED` → `Synchronizing` → `RESUME`/`SYNC`. | Clocks reconcile cleanly, `BleRole.Guest` is preserved (never forced to Host), `Connected` restores, and play resumes seamlessly. |
| **B-11** | BLE → Local Archive Non-Overwrite | Finish a BLE match (`ble-<id>`), then start & finish a local Computer or Pass & Play game. | Local game clears `ble_match_id = 0` and appends a separate `Saved Games` row without overwriting the BLE archive. |

---

## 4. Design System & Storybook Flows (`pkg/ui_kit`, `pkg/ui_stories`, `pkg/app_storybook`)

| ID | Flow / Scenario | Exact Steps | Expected Observable Result |
|---|---|---|---|
| **S-01** | Native Interactive Storybook Launch | Run `blood run pkg/app_storybook` (and test `JCHESS_STORYBOOK_URL=jchess-storybook://comp_overlay_game_over`). | Window opens to target story; sidebar switches all 9 stories; toolbar cycles 5 themes, Dark/Light, Touch/Pointer, `EnUs`/`Pseudo`, Full/Reduced motion; clicking controls updates `Last Action` badge, disabled controls emit no events. |
| **S-02** | 4-Section Static HTML Review Site | Run `./scripts/verify.sh --visual` (or download CI `ui-review-site`), open `vrt-out/review/index.html`. | All 4 sections (`Foundations`, `Components`, `Screens`, `Visual Diff`) load offline; search/mode filters work; 1:1 GPU PNGs match `manifest.jsonl`; `api/catalog.json` and `llms.txt` are valid and complete. |
| **S-03** | WCAG 2.1 AA/AAA Token Matrix | Run `blood test pkg/ui_kit --engine vm`. | All 5 `ChromeTheme` × 2 modes pass AA normal (`>=4.5:1`), AA UI (`>=3.0:1` for `border_control`, `focus_ring`, `presence_*`), and AAA primary text (`>=7.0:1`). |
