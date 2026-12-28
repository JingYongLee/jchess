# jchess Specification (`SPEC.md`)

## Goal
A cross-platform chess analysis and play application written in **Blood (`0.0.25`)** targeting **Android**, **iOS**, **Linux Desktop**, and **macOS Desktop**, supporting free & open-source local chess engines (**Stockfish 19**, **Patricia 5.1**, **Berserk 14**, **PlentyChess 8**, **Leela (Lc0)**, and **Maia-2**, plus Desktop/Remote UCI catalog adapters for Toby 2, Reckless, and Obsidian) with both common UCI features and each engine's distinctive capabilities.

## Observable Acceptance Criteria
1. **Board & Move Tree:** Legal FIDE + Chess960 (`#0–959` Scharnagl) movegen (perft-verified), full variation tree with branching/undo/redo/promote/delete, full PGN round-trip (`{comments}`, NAGs, `[%cal]`, `[%csl]`, `[%clk]`), SQLite auto-save restore, pure-Blood PNG & animated GIF89a export, 3 SVG piece themes (`regent`, `pebble`, `vertex`), and 5 WCAG-AA board themes in Dark & Porcelain Light modes.
2. **UI Craft (`pkg/ui_kit`):** 1:1 finger-tracking piece drag + tap-to-move, 1:1 resizable board divider, ≥48dp touch targets on mobile, CLS = 0 (tabular `IBM Plex Mono` numerals, fixed eval/PV slots), `prefers-reduced-motion`, reactive `v.width()`/`v.height()` viewport rebuilds, and animated `DownloadPhase` weight download rows.
3. **Engine Architecture:** Universal UCI Core + monotonic Generation Router (`gen`) + Typed Adapters rendering strictly from capability flags + honest running-engine identity; formal state-machine proofs in `pkg/ui_chess/src/state_machine_proofs.blood` and adversarial UCI tests in `pkg/engine/`.
4. **Distinctive Engine Features:** Stockfish (`UCI_ShowWDL`, `eval`, `Skill Level`, `UCI_Elo`), Lc0 (`VerboseMoveStats` policy/visit arrows, `MovesLeft`, on-demand `~35 MB` net), Maia-2 (on-device FP16 `(elo_self, elo_oppo)` human probability + System 1+2 *Human Trap / Only Computer Move* badges, on-demand `~42 MB` net), Patricia (`Skill_Level` 1–21 High-EAS), Berserk (`Contempt`, `Normalize`, WDL), PlentyChess (`Minimal`, threat NNUE, Syzygy).
5. **Analysis Aids, Game Report v3 & Unified Lichess Hub:** Offline opening names (3,865 CC0 entries), deterministic SEE-verified `!! Brilliant` & move-quality badges, real null-move threat arrow, docked Game Report v3 + Retry Mistakes drill, unified Lichess hub in `Settings` (OAuth 2.0 PKCE, opt-in Cloud Eval, `Masters | Lichess | My Games` Explorer, Study/Broadcast URL import), and 7-piece Tablebase.
6. **Play Mode & Offline Nearby BLE:** 2-step Quick-Fire Play hub (`Computer | Pass & Play | Nearby`), 11 Lichess time-control presets + Fischer / Simple Delay / Bronstein bonus modes, Natural AI pacing, single premove (`0.0s`), and cross-platform Android ↔ Linux BlueZ GATT 2-player matches.
7. **Verification & Packaging Gates:** Every Android `.so` passes `readelf -l` `Align == 0x4000` (16 KiB); Linux Desktop bundles `wgpu-native v29.0.1.1` (`$ORIGIN/lib`) and passes a clean-unpack Mesa software Vulkan rendered-frame smoke check (`scripts/package_linux_desktop.sh`); all **101** VRT states (`pkg/ui_harness`) and `./scripts/verify.sh` (`blood check --all-errors`, `0 lint`, `0 dead`) pass in CI.

## Vertical Slice Status
- **Slice 0 (Done):** Repo/GPLv3/hooks/CI + docs + Blood workspace + `ui_chess` board/SVG/drag + Desktop runner + Android 16 KiB `cdylib` + thin Kotlin host.
- **Slice 1 (Done):** Verified chess core (`pkg/chess`), variation tree, full PGN/FEN round-trip with annotations, offline openings, SQLite persistence.
- **Slice 2 (Done):** Atomic `pkg/ui_kit` design system, all 3 SVG piece themes, 5 WCAG-AA Dark/Light themes, smooth swipe-down bottom sheets, 101-state headless GPU VRT harness.
- **Slice 3 (Done):** Verified `EngineTransport` + Universal UCI Core + Stockfish 19 & Lc0 integration + generation-router proofs.
- **Slice 4 (Done):** Maia-2 companion (pure-Blood tensor/logit math) + SEE `!! Brilliant` + null-move threat + docked Game Report v3 & Retry Mistakes + animated `DownloadPhase` progress rows.
- **Slice 5 (Done):** Patricia 5.1, Berserk 14, PlentyChess 8 adapters + 4-tier flat graphite Desktop workbench + concurrent kibitzers + bundled Linux `wgpu-native v29.0.1.1` CI/release pipeline + Play Mode & Offline Nearby BLE.
- **Slice 6 (Done):** Unified Lichess hub (`Settings` card + OAuth PKCE + Cloud Eval + `Masters | Lichess | My Games` Explorer + Study URL import + 7-piece Tablebase).
- **Slice 7 (In Progress):** Thin SwiftUI + MetalKit iOS host (`ios/`, App Store MIT + Sideload flavors) & release benchmarks.
