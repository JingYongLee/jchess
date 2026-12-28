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

## 2. 4-Tier Responsive Desktop Workbench Grid

Window layouts are driven by container dimensions (`classify_window_size` + `compute_desktop_layout_budget` in `pkg/ui_chess/src/desktop_workspace.blood`) with hard minimum pane widths so tiled, compact, standard, and ultrawide windows never crush or clip:

| Tier | Window Condition | Layout Structure | Hard Budgets |
|---|---|---|---|
| **Tier 1 — Stacked Narrow** | `w < 760dp` or `w < h * 0.9` (e.g. `780×950` tiled half-screen) | Vertical `Portrait` stack (Header → Board + Eval → Dock → Tabbed Workspace) | Zero side-panel starvation |
| **Tier 2 — Compact Split** | `760dp <= w < 1100dp` (and `w >= h * 0.9`) | 2-column (Board + single tabbed right pane; rail/drawer hidden) | `min_right_w = 320dp` |
| **Tier 3 — Standard Desktop** | `1100dp <= w < 1440dp` (e.g. `1280×800`) | `48dp` Left Icon Rail + Resizable Board + Vertically Split Right Workbench (collapses to single pane if `h < 620dp`) | `left_chrome = 58dp`, `min_right_w = 380dp` |
| **Tier 4 — Wide Desktop** | `w >= 1440dp` (e.g. `1576×950`) | `48dp` Left Icon Rail + Collapsible `260dp` Left Drawer (`Ctrl+B`, defaults collapsed) + Resizable Board (up to `768dp` / `96dp` squares when `>= 1200×820`) + Vertically Split Right Workbench | `min_right_w = 400dp`, drawer auto-hidden below `1280dp` |

### Standard & Wide Workbench (`>= 1100×620` — En Croissant / Nibbler Split)
```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ [ Game 1 ] [ Study Ch.1 × ] [ + ]                                            │  32dp Top Tab Bar
├───┬───────────┬──────────────────────────────────┬───────────────────────────┤
│ P │ (Optional │   Top Player / Clock / Material  │ Opening · [Stockfish 19]  │
│ D │  260dp    │  ┌──────────────────────────┬─┐  ├───────────────────────────┤
│ R │  Drawer   │  │                          │E│  │ [Engines][Explorer][Rpt][A│
│ L │  Ctrl+B:  │  │     Resizable Board      │v│  │ Top Workbench (~48% h):   │
│ E │  DB /     │  │     (up to 768dp)        │a│  │ MultiPV + Kibitzers /     │
│   │  Rep /    │  │     + Right-Click Arrows │l│  │ Explorer / Report / NAGs  │
│   │  Live)    │  └──────────────────────────┴─┘  ├───────────────────────────┤
│ T │           │   Bottom Player / Clock          │ Moves (ALWAYS visible!)   │
│ C │           │                                  │ Variation Tree + Inline   │
│ ≡ │           │                                  │ Eval Sparkline            │
│   │           │                                  │ [⇅][🧠][⏮][◀][▶][⏭][≡]   │
└───┴───────────┴──────────────────────────────────┴───────────────────────────┘
```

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
