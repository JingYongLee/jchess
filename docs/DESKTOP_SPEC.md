# jchess Desktop Architecture & Visual Specification

## 1. Competitive Benchmarks & Synthesis

| Benchmark | Strengths Adopted in `jchess` Desktop | Anti-Patterns Avoided |
|---|---|---|
| **En Croissant** | Multi-tab top bar (open multiple games/studies), flush monochrome SVG rail, local SQLite reference DB, PGN annotations & repertoire SRS | Electron memory overhead; fragmented modal trees |
| **Nibbler** | Real-time Lc0 policy/visit-count/WDL overlays, crisp multi-PV comparison, keyboard-first stepping | Cluttered raw debug tables with poor visual hierarchy |
| **ChessBase / HIARCS Pro** | Concurrent multi-engine kibitzers (2–3 engines side-by-side with disagreement highlights), 2-column algebraic move table, full PGN round-trip (`{comments}`, NAGs, `[%cal]`, `[%csl]`, `[%clk]`), local 5–6-piece Syzygy | Dated Windows 95 chrome; low-contrast dense toolbars |
| **Chessable MoveTrainer** | Level-based Spaced-Repetition System (SRS) extending `Retry Mistakes` for White/Black opening repertoires | Paywalled / cloud-only training lock-in |
| **Lichess Study & Analysis** | Instant `Masters \| Lichess \| My Games` explorer, Cloud Eval fallback, Study/Broadcast URL import, single premove, right-click colored arrows/squares | Browser-only local engine limits (WASM threads/hash) |
| **Obsidian Depth & Radiance** | Per-`ChromeTheme` opaque L0→L1→L2→L3 tonal elevation (zero linear-RGB translucent white borders), docked L1 rail/workbench shell + L2 elevated squircle Engine/Moves cards, theme-accented eval hero & active controls, self-contained app-bundled `ui.FACE_USER` Outfit/IBM Plex Mono fonts, `256px` HiDPI piece atlas & `96px` vector icons | Flat washed-out graphite slabs, boxed wireframe card stacks, or host Fontconfig wrapper dependencies |

---

## 2. 5-Class Responsive Desktop Workbench Grid & `S0–S4` Surface Routing

Window layouts are driven reactively from `v.width()` / `v.height()` (`ui_chess.draw` sets `reads_viewport = true` so Wayland/X11/macOS/Windows `EV_RESIZE` triggers an immediate `FrameKind.Rebuild`) through `classify_window_size` + `compute_desktop_layout_budget` in [`pkg/ui_chess/src/desktop_workspace.blood`](../pkg/ui_chess/src/desktop_workspace.blood), strictly gated on `InputModality.PointerDesktop`:

| Class | Window Condition | Layout Structure | Key Budgets |
|---|---|---|---|
| **Stacked Narrow** | `w < 640dp` or `h >= w * 0.92` or `h < 620dp` (e.g. `780 × 950` tiled half-screen) | Vertical stack (Header → Board + Eval → Dock → Tabbed Workspace) | Compact topbar tabs; zero rail/drawer |
| **Compact Split** | `640dp <= w < 1100dp` (and `h >= 620dp`, `h < w * 0.92`, e.g. `960 × 640`) | 2-column (Board + single tabbed right pane; rail/drawer hidden) | `min_right_w = 340dp`, `max_sq = 88dp` |
| **Standard Desktop (1100–1279)** | `1100dp <= w < 1280dp` (e.g. `1120 × 720`, `1279 × 800`) | Flush `52dp` Pure-SVG Activity Rail + Resizable Board + Flat Integrated Right Inspector | Sidebar tabs (`Repertoire`, `Database`, `Broadcasts`) open as `S3 Compact` sheets and reconcile cleanly across `1279 ↔ 1280dp` |
| **Standard Desktop (1280–1439)** | `1280dp <= w < 1440dp` (e.g. `1280 × 800`) | Flush `52dp` Rail + Collapsible `260dp` Left Drawer (`Ctrl+B`) + Resizable Board + Flat Integrated Right Inspector | `left_chrome = 53dp` (closed) / `314dp` (open) |
| **Wide Desktop** | `w >= 1440dp` (e.g. `1576 × 950`) | Flush `52dp` Rail + Collapsible `260dp` Left Drawer + Resizable Board (up to `816dp` / `102dp` squares) + Flat Integrated Right Inspector | Expanded board & right-pane ceiling |

### Desktop Surface Routing (`pkg/ui_chess/src/desktop_surfaces.blood`)
- **`S0` Popover (`SurfaceTier.Popover`):** `CommandMenu` anchored near the trigger button.
- **`S1` Palette (`SurfaceTier.Palette`):** `CommandPalette` (`Ctrl/Cmd+K`) centered top-weighted command runner.
- **`S2` Two-Pane Modal (`SurfaceTier.TwoPane`):** `Settings` (9 categories) and `Engines` management modal.
- **`S3` Compact Modal (`SurfaceTier.Compact`):** All remaining desktop sheets (`Appearance`, `PlaySetup`, `ImportExport`, `SavedGames`, `BoardEditor`, `About`, `Language`, `Shortcuts`, `RepertoireTrainer`, `GameDatabase`, `Broadcasts` when `< 1280dp`).
- **`S4` Mobile Sheet (`SurfaceTier.MobileSheet`):** Used exclusively by `TouchMobile` (never on `PointerDesktop`).

### Standard & Wide Workbench (`>= 1100 × 620` — Flat Graphite Shell)
```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ [ Game 1 ] [ + ]                                                    [?] [≡]  │  40dp Document Tab Bar
├───┬───────────┬──────────────────────────────────┬───────────────────────────┤
│ ▦ │ (Optional │   Top Player · Material       ⇅  │ Analysis  Explorer  Rpt N │  42dp Flat Tab Strip
│ ♟ │  260dp    │  ┌──────────────────────────┬─┐  ├───────────────────────────┤
│ 📖│  Drawer   │  │                          │E│  │ +0.36  Stockfish 19 [||]⚙ │  Content-Sized Engine
│ 🗄│  Ctrl+B:  │  │     Resizable Board      │v│  │ +0.36  1. e4 c5 2. Nf3... │  Summary + Numbered
│ 📡│  Rep /    │  │     (up to 816dp)        │a│  │ +0.25  1. d4 Nf6 2. c4... │  2-dp MultiPV Lines
│   │  DB /     │  │     + 1024px HiDPI Arrows│l│  │ +0.24  1. Nf3 Nf6 2. c4.. │  (or Explorer/Report/
│   │  Live)    │  └──────────────────────────┴─┘  ├───────────────────────────┤   Inline Notes)
│   │           │   Bottom Player · Material       │ Moves              [Note] │  Persistent 2-Column
│   │           │                                  │  1.  e4     c5            │  Algebraic Move Table
│   │           │                                  │  2.  Nf3    d6            │  + Variation Sub-rows
│ ⚙ │           │                                  ├───────────────────────────┤
│   │           │                                  │       ⏮   ◀   ▶   ⏭       │  44dp Borderless Footer
└───┴───────────┴──────────────────────────────────┴───────────────────────────┘
 52dp Pure-SVG Rail                                  Flat Graphite Inspector
```

---

## 3. Cross-Platform PGN Annotation Data Model (Mobile + Desktop)

Every `chess.MoveNode` in [`pkg/chess/src/tree.blood`](../pkg/chess/src/tree.blood) preserves full PGN round-trip fidelity:
- **Headers (`PgnGame.headers`):** `Event`, `Site`, `Date`, `Round`, `White`, `Black`, `Result`, `ECO`, `WhiteElo`, `BlackElo`, `FEN`, `SetUp`, `Variant`, `TimeControl`, `Termination`.
- **Comments (`comment: str`):** `{...}` text notes on root (`id == 0`) and any move node.
- **NAGs (`nags: Vec<u8>`):** Standard numeric annotation glyphs:
  - Move quality: `$1` (`!`), `$2` (`?`), `$3` (`!!`), `$4` (`??`), `$5` (`!?`), `$6` (`?!`).
  - Positional evaluation: `$10` (`=`), `$14` (`+=`), `$15` (`=+`), `$18` (`+-`), `$19` (`-+`).
- **Graphical Annotations (`arrows: Vec<BoardArrow>`, `highlights: Vec<SquareHighlight>`):**
  - Serialized as standard Lichess/ChessBase `[%cal Ge2e4,Rd7d5]` and `[%csl Ye4,Bf6]` tags inside PGN comments (`G` Green, `R` Red, `Y` Yellow, `B` Blue).
- **Clock Stamps (`clk: str`):** Preserved as `[%clk h:mm:ss]` inside PGN comments.

---

## 4. Desktop Ergonomics, Shortcuts & Hardware Parity

- **Keyboard Navigation (Primary modifier = `Ctrl` on Linux/Windows, `Cmd` on macOS via Blood `ui.Mods { cmd: true }`):**
  - `Left` / `Right` — Step backward / forward
  - `Home` / `End` — Jump to start / end
  - `Ctrl+Z` — Step back (undo view)
  - `F` — Flip board
  - `Space` — Pause / resume engine
  - `Ctrl+C` / `Ctrl+V` — Copy FEN / Paste PGN, FEN, or Lichess URL
  - `N` — Open inline Move Notes tab
  - `A` — Toggle board arrow/square drawing mode
  - `Ctrl+B` — Toggle collapsible left drawer (`>= 1280dp`) / compact sidebar sheet (`< 1280dp`)
  - `Ctrl+K` — Toggle Command Palette
  - `Ctrl+,` — Toggle Settings
  - `Ctrl+R` — Run Game Review
  - `Shift+F10` — Open context menu for focused move
  - `?` — Open centered Keyboard Shortcuts reference (right-aligned keycaps)
  - `Esc` — Close open modal / cancel promotion
- **Mouse Interactions:** Right-click drag draws colored arrows; right-click square toggles colored highlight; drag board resize divider tracks 1:1.
- **Honest Running Engine Identity:** `BoardApp.running_engine_label()` always displays the actual spawned UCI engine binary (e.g. `Stockfish 19`) rather than mislabeling a fallback binary.
- **Non-Blocking Background Weight Downloads:** `scripts/desktop_host_helper.py` streams Maia-2 (`~89 MiB` / `93,353,873` bytes) and Lc0 (`~35 MB`) weights in a detached background worker into `~/.local/share/jchess/weights/`, driving live `ui_kit.DownloadPhase` progress & shimmer animations in the Engines sheet.
- **Linux BlueZ D-Bus Nearby Match:** Uses the exact GATT UUIDs from `BleChessTransport.kt` (`9b2d0001/0002/0003-6a63-6865-7373-626c65676174`) via the native C `sd-bus` helper [`native/bluez_ble_bridge.c`](../native/bluez_ble_bridge.c) (packaged as `bin/jchess-ble-bridge`) for direct offline Desktop ↔ Android BLE matches.

---

## 5. Linux Desktop Packaging & Real-Renderer Smoke Gate

Both `.github/workflows/ci.yml` and `.github/workflows/release.yml` package Linux x86_64 Desktop through the single shared script [`scripts/package_linux_desktop.sh`](../scripts/package_linux_desktop.sh):

1. Downloads and SHA-256 verifies official **`wgpu-native v29.0.1.1`** (`wgpu-linux-x86_64-release.zip`).
2. Installs `webgpu/webgpu.h` and `webgpu/wgpu.h` into `/usr/include/webgpu` and compiles `pkg/app_desktop/` with `clang-19+` (required for C23 `#embed` in `shaders_wgsl.h`), mandatory `-DUI_LINUX_HAS_WGPU=1`, and relocatable `-Wl,-rpath,'$ORIGIN/lib'`.
3. Bundles `lib/libwgpu_native.so` inside `jchess-linux-x86_64.tar.gz` alongside `jchess-desktop`, `assets/`, `scripts/desktop_host_helper.py`, and `bin/jchess-ble-bridge` (leaving host Vulkan loader/drivers to the OS/NixOS wrapper).
4. Removes build-time `wgpu-native` files, unpacks the tarball into a clean directory, verifies `readelf -d` + `ldd` resolve `$ORIGIN/lib/libwgpu_native.so`, and runs `./jchess-desktop --headless-render ... --frames 2` on Mesa software Vulkan (`lavapipe`), asserting a valid non-empty rendered PNG.

---

## 6. Windows x86-64 Preview Packaging & D3D12 WARP Smoke Gate

Both `.github/workflows/ci.yml` and `.github/workflows/release.yml` package Windows x86-64 Desktop (Preview) on `windows-2025` through [`scripts/package_windows_desktop.ps1`](../scripts/package_windows_desktop.ps1):

1. Compiles `pkg/app_desktop/` with `BLOOD_CPU=x86-64` and Blood `0.0.30`'s Win32/Direct3D 12/DirectWrite backend (zero external runtime DLLs), embedding multi-size `pkg/app_desktop/jchess.ico` (`16`–`256px`), `VERSIONINFO`, and `-Wl,/SUBSYSTEM:WINDOWS` (no console window flash).
2. Validates the built PE32+ binary (`MZ`/`PE\0\0`, machine `0x8664`, subsystem == `2` GUI, non-empty `FileVersionInfo`).
3. Stages a portable `jchess-windows-x86_64.zip` (`jchess.exe`, bundled embeddable `python/` 3.12.10 runtime verified against [`native/windows_python.json`](../native/windows_python.json), `assets/`, `scripts/desktop_host_helper.py`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `README-WINDOWS.txt`, zero `.pdb`/`.obj`/`__pycache__`) alongside `jchess-windows-x86_64.zip.sha256`.
4. Unpacks the archive into a temporary directory containing spaces and runs `BLOOD_UI_FORCE_WARP=1` `--headless-render` (validating PNG signature, IHDR, dimensions, and size) plus stripped-`PATH` `JCHESS_E2E_SMOKE=1` (`JCHESS_DEV_INVARIANTS=fail`) from a different CWD, proving bundled `python\python.exe` discovery, exe-anchored assets, and `%LOCALAPPDATA%\jchess\jchess_state.db` persistence.
5. **Windows Desktop Runtime Scope:** Unsigned preview builds (SmartScreen **More info → Run anyway** until signed), BYO Stockfish `.exe`, zero-setup bundled CPython 3.12.10 (Windows cert store TLS, on-demand SHA-256-verified `numpy`/`onnxruntime` wheel provisioning for Maia-2), stdlib `ctypes` DXGI 1.1 VRAM probing for AMD/Intel/NVIDIA Lc0 GPU gating, native `IFileSaveDialog` exports via `ui.desktop.save_file`, and automatic Windows OS locale detection (`GetUserDefaultLocaleName`). Nearby Match (Bluetooth) remains cleanly deferred on Windows.
