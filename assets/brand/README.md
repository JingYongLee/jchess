# jchess Brand Master Assets

- **App Mark:** `jchess_mark.svg` — Monogram J-Knight normalized to a `108×108` safe-zone viewport (`66×66` centered at `54,54`).
- **Wordmark:** All-lowercase `jchess` set in **Outfit Bold** (`assets/fonts/outfit_bold.ttf`, SIL OFL 1.1).

## Theme-Adaptive 3-Token Palette

| Theme | Background | Foreground (`j`-Knight) | Accent Dot | Android Alias | iOS Icon |
|---|---|---|---|---|---|
| **Tournament Green** (Default) | `#0F1112` | `#F3F4F6` | `#10B981` | `.MainActivityGreen` | `AppIcon` |
| **Obsidian Ruby** | `#0C0D10` | `#F3F4F6` | `#EF4444` | `.MainActivityRuby` | `AppIconRuby` |
| **Midnight Slate** | `#0B0E14` | `#F3F4F6` | `#6366F1` | `.MainActivitySlate` | `AppIconSlate` |
| **Warm Walnut** | `#11100F` | `#F3F4F6` | `#D97706` | `.MainActivityWalnut` | `AppIconWalnut` |
| **Radiant Indigo** | `#0D0D14` | `#F3F4F6` | `#7C5CFF` | `.MainActivityIndigo` | `AppIconIndigo` |
| **Porcelain Light** | `#F7F6F2` | `#1C1B1A` | `#059669` | `.MainActivityPorcelain` | `AppIconPorcelain` |
| **Material You (Monochrome)** | system | single-color silhouette | same as fg | `ic_launcher_monochrome.xml` | — |

## Desktop Window & App Icons
- **Linux:** Install `assets/brand/jchess_mark.svg` into `hicolor/scalable/apps/io.github.jingyonglee.jchess.svg`.
- **macOS:** Rasterize `assets/brand/jchess_mark.svg` to `.icns` at standard icon sizes (`16`–`1024px`).
- **Windows:** Multi-size `pkg/app_desktop/jchess.ico` (`16, 32, 48, 64, 128, 256` px, 32-bit RGBA) generated from `assets/brand/jchess_mark.svg` and embedded via `pkg/app_desktop/package.blood` (`windows: Windows { icon: "jchess.ico", ... }`). Regenerate with:
  ```sh
  magick -background none -density 512 assets/brand/jchess_mark.svg -define icon:auto-resize=256,128,64,48,32,16 pkg/app_desktop/jchess.ico
  ```
