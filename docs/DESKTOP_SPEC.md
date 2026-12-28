# jchess Desktop Architecture & Visual Specification

## 1. Competitive Benchmarks & Synthesis

| Benchmark | Strengths Adopted in `jchess` Desktop | Anti-Patterns Avoided |
|---|---|---|
| **En Croissant** | Multi-tab top bar (open multiple games/studies), local SQLite reference DB, clean modern dark/light cards, PGN annotations & repertoire SRS | Electron memory overhead; fragmented modal trees |
| **Nibbler** | Real-time Lc0 policy/visit-count/WDL overlays, crisp multi-PV comparison, keyboard-first stepping | Cluttered raw debug tables with poor visual hierarchy |
| **ChessBase / HIARCS Pro** | Concurrent multi-engine kibitzers (2–3 engines side-by-side with disagreement highlights), full PGN round-trip (`{comments}`, NAGs, `[%cal]`, `[%csl]`, `[%clk]`), local 5–6-piece Syzygy | Dated Windows 95 chrome; low-contrast dense toolbars |
| **Chessable MoveTrainer** | Level-based Spaced-Repetition System (SRS) extending `Retry Mistakes` for White/Black opening repertoires | Paywalled / cloud-only training lock-in |
| **Lichess Study & Analysis** | Instant `Masters | Lichess | My Games` explorer, Cloud Eval fallback, Study/Broadcast URL import, single premove, right-click colored arrows/squares | Browser-only local engine limits (WASM threads/hash) |
| **ChessEver** | Clean tabbed inspector with synchronized variation tree + inline notes | Single-engine ceiling |

---

## 2. Responsive Desktop Layout Grid

### Standard Desktop (`1120×720` — 2-Column Primary Layout)
```text
┌────────────────────────────────────────────────────────────────────────────┐
│ [ Tab 1: Alekhine Defense × ] [ Tab 2: Study Ch.1 × ] [ + ]   [Engine] [≡] │  34dp Top Tab Bar
├──────────────────────────────────────┬─────────────────────────────────────┤
│                                      │  [Moves][Explorer][Report][DB][Rep] │
│   Top Player / Clock / Material      │ ┌─────────────────────────────────┐ │
│  ┌──────────────────────────────┬─┐  │ │  Tabbed Inspector (Bounded      │ │
│  │                              │E│  │ │  v.scroll):                     │ │
│  │      Resizable Board         │v│  │ │  • Variation Tree + Inline      │ │
│  │      (0.55..1.00 + snap)     │a│  │ │    NAGs / Notes / [%cal/%csl]   │ │
│  │      + Right-Click Arrows    │l│  │ │  • Explorer (Masters/Lichess/Me)│ │
│  │                              │ │  │ │  • Docked Game Report v3        │ │
│  └──────────────────────────────┴─┘  │ │  • Local Reference DB           │ │
│   Bottom Player / Clock / Material   │ │  • Repertoire SRS Trainer       │ │
│   [ ⇅ ][ 🧠 ][ ⏮ ][ ◀ ][ ▶ ][ ⏭ ]    │ ├─────────────────────────────────┤ │
│                                      │ │  Multi-Engine Kibitzer Dock     │ │
│                                      │ │  (1–3 concurrent engines + WDL) │ │
└──────────────────────────────────────┴─────────────────────────────────────┘
```

### Wide Monitor (`>= 1440×900` — 3-Column Power Workspace)
- **Left Column (~300dp):** Repertoire / Reference DB / Broadcasts / Saved Games browser.
- **Center Column (Flexible):** Resizable Board + Eval Bar + Clocks + Capsule Dock.
- **Right Column (~420dp):** Docked Variation Tree + PGN Note/Annotation Editor + Concurrent Multi-Engine Kibitzer Dock (Stockfish 19 + Lc0 GPU + Toby 2 / Patricia).

---

## 3. Cross-Platform PGN Annotation Data Model (Mobile + Desktop)

Every `chess.MoveNode` in `pkg/chess/src/tree.blood` preserves full PGN round-trip fidelity:
- **Headers (`PgnGame.headers`):** `Event`, `Site`, `Date`, `Round`, `White`, `Black`, `Result`, `ECO`, `WhiteElo`, `BlackElo`, `FEN`, `SetUp`.
- **Comments (`comment: str`):** `{...}` text notes on root (`id == 0`) and any move node.
- **NAGs (`nags: Vec<u8>`):** Standard numeric annotation glyphs:
  - Move quality: `$1` (`!`), `$2` (`?`), `$3` (`!!`), `$4` (`??`), `$5` (`!?`), `$6` (`?!`).
  - Positional evaluation: `$10` (`=`), `$14` (`+=`), `$15` (`=+`), `$18` (`+-`), `$19` (`-+`).
- **Graphical Annotations (`arrows: Vec<BoardArrow>`, `highlights: Vec<SquareHighlight>`):**
  - Serialized as standard Lichess/ChessBase `[%cal Ge2e4,Rd7d5]` and `[%csl Ye4,Bf6]` tags inside PGN comments.
  - Colors: `G` (Green), `R` (Red), `Y` (Yellow), `B` (Blue).
- **Clock Stamps (`clk: str`):** Preserved as `[%clk h:mm:ss]` inside PGN comments.

---

## 4. Desktop Ergonomics & Hardware Parity

- **Keyboard Navigation:** `←`/`→` step back/forward, `↑`/`↓` switch variations, `Home`/`End` jump to start/end, `f` flip board, `Space` pause/resume engine, `Ctrl+C`/`Ctrl+V` copy/paste FEN/PGN, `Ctrl+Z` undo/back, `?` shortcuts overlay.
- **Mouse Interactions:** Scroll wheel steps moves; right-click drag draws colored arrows (`G` default, `Shift`=Red, `Alt`=Yellow, `Ctrl`=Blue); right-click square toggles colored highlight.
- **Linux BlueZ D-Bus Nearby Match:** Uses the exact GATT UUIDs from `BleChessTransport.kt` (`9b2d0001/0002/0003-6a63-6865-7373-626c65676174`) for direct offline Desktop ↔ Android BLE matches.
- **Design System Rigor:** Every new component belongs in `pkg/ui_kit`, satisfies WCAG AA (`>= 4.5:1`) in both Dark and Porcelain Light modes, and is covered by VRT states at `1120×720` and `1440×900`.
