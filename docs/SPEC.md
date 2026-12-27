# jchess Specification (`SPEC.md`)

## Goal
A mobile-first (Android → iOS → Desktop) cross-platform chess analysis app written in **Blood**, supporting free & open-source local chess engines (starting with **Stockfish** and **Lc0**, followed by **Maia-2**, **Toby 2** [Desktop/Remote], **Patricia**, **Berserk**, **Reckless**, **PlentyChess**, **Obsidian**) with both common UCI features and each engine's distinctive capabilities.

## Observable Acceptance Criteria (v1)
1. **Board & Move Tree:** Legal FIDE + Chess960 movegen (perft-verified), full variation tree with branching/undo/redo/promote/delete, PGN/FEN import & export, SQLite restore on relaunch, 3 SVG piece themes (`regent`, `pebble`, `vertex`) and 5 board themes reused from `droidchess`.
2. **UI Craft (`aiforui.dev`):** 1:1 finger-tracking piece drag (5px slop, `scale(1.12)` pickup, ≤180ms interruptible spring settle) + first-class tap-to-move, ≥44px touch targets, CLS = 0 (tabular numerals, fixed eval/PV slots), `prefers-reduced-motion`, passing the 3 Break UI stress tests.
3. **Engine Architecture:** Universal UCI Core + Generation Router (`gen`) + Typed Adapters rendering strictly from capability flags; `pkg/verify` proves freshness safety, stop/drain liveness, and `Sut` refinement against an adversarial mock UCI transport.
4. **Distinctive Engine Features:** Stockfish (`UCI_ShowWDL`, `eval`, `Skill Level`), Lc0 (`VerboseMoveStats` policy/visit arrows, `MovesLeft`, `CPuct*`), Maia-2 (on-device FP16 `(elo_self, elo_oppo)` human probability + System 1+2 *Human Trap / Only Computer Move* overlay), Toby 2 (Desktop/Remote rating-conditioned WDL & options), Patricia (`Skill_Level` 1–21), Berserk (`Contempt`, `threats`/`see`), Reckless/PlentyChess/Obsidian (`eval`, `SyzygyPath`, `Minimal`).
5. **Analysis Aids & Masters:** Offline opening names (3,865 CC0 entries), deterministic move-quality badges, only-move highlight, threat arrow, threefold/fivefold repetition, and opt-in OAuth PKCE Lichess Masters explorer.
6. **Android 16 KiB & VRT Gates:** Every Android `.so` passes `readelf -l` `Align == 0x4000`; Tier 1 (`ui.FakeShell`) and Tier 2/3 (`ui.Window.headless`) VRT pass in `scripts/verify.sh` and CI.

## Vertical Slices
- **Slice 0 (Current):** Repo/GPLv3/hooks/CI + docs + Blood workspace scaffold + `ui_chess` board/SVG/drag spike + Desktop runner + `ui.FakeShell`/`ui.Window.headless` VRT + Android `android-arm64` 16 KiB `cdylib` + thin Kotlin host.
- **Slice 1:** Verified chess core (`pkg/chess`), variation tree, PGN/FEN, offline openings, SQLite persistence.
- **Slice 2:** Full board UX, all 3 SVG piece themes, 5 board themes, bottom sheets, 3-tier VRT harness.
- **Slice 3:** Verified `EngineTransport` + Universal UCI Core + Stockfish & Lc0 integration + `pkg/verify` proofs.
- **Slice 4:** Maia-2 companion + offline analysis aids + System 1+2 badges + Toby 2 Desktop/Remote adapter.
- **Slice 5:** Patricia, Berserk, Reckless, PlentyChess, Obsidian adapters + OEX + Desktop concurrent comparison.
- **Slice 6:** Opt-in Lichess Masters explorer.
- **Slice 7:** Thin Swift iOS host (App Store MIT + Sideload full flavors) & release benchmarks.
