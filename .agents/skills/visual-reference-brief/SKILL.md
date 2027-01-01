---
name: visual-reference-brief
description: Produce a primary-source UI, layout, contrast, and motion brief before editing JChess Blood UI views or styles.
---

# Visual Reference Brief

Use this skill **before** implementing any non-trivial UI, layout, theme, foldable, or motion change in `pkg/ui_kit`, `pkg/ui_chess`, or `pkg/ui_stories`.

## Required Pre-Code Checklist

1. **Primary-Source Grounding:**
   - Read the exact Blood `0.0.30` UI source symbols under `~/.cache/blood/v1/pkgs/` before assuming behavior (`Style`, `View.on_input`, `gpu/encode.blood:resolve_quad_fill`, `layout_lint.blood`).
   - Match platform HIG constraints (Android Material 3 / Jetpack WindowManager fold postures, Apple iOS HIG safe-area / Dynamic Island, Desktop pointer density).
2. **Intended Visual Hierarchy & Surface Taxonomy:**
   - Name the surface tier (`S0` Popover, `S1` Palette, `S2` Two-Pane, `S3` Compact Modal, `S4` Mobile Sheet) and target theme matrix (all 5 `ChromeTheme` palettes × Dark & Porcelain Light).
   - Verify WCAG 2.1 AA contrast (`>= 4.5:1` normal text, `>= 3.0:1` UI components) and explicit `bg: .Some(ui.Color.clear())` on every ghost/idle `Kind.Button` style.
3. **Layout & Modality Constraints:**
   - Enforce the hard modality firewall: `InputModality.PointerDesktop` drives desktop chrome; `TouchMobile` (including unfolded foldables) keeps mobile touch targets (`>= 48dp` grouped rows, `>= 44dp` dense touch rows) and hinge-safe keepouts.
   - Verify responsive seams: `320×568` compact phone, `344×882` cover, `712×840` Book/Tabletop, `756×904` unfolded, `1024×768` expanded, and Desktop `1099/1100`, `1279/1280` (sidebar sheet ↔ drawer reconciliation), `1439/1440`.
4. **Motion Intent:**
   - Specify exact enter/exit transitions (`fade_enter`, `fade_exit`, `enter_dy`) and verify every animated property respects `!s.reduced_motion` so frame-1 reduced-motion renders at 100% opacity with zero displacement.
5. **Reference IDs:**
   - List the exact `ui.Id` keys, `ViewportPreset` / `states.blood` fixture IDs, and `ui_stories` component specimens that must be inspected after implementation.
