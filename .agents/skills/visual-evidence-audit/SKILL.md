---
name: visual-evidence-audit
description: Manual-only visual, craft, and motion evidence audit across L1 GPU, L2 4-platform captures, and motion filmstrips.
disable-model-invocation: true
---

# Visual Evidence Audit (Manual Invocation Only)

> **STOP-GUARD:** Do NOT invoke this skill implicitly or automatically during routine coding. Run ONLY when the user explicitly requests a visual or motion evidence audit.

## 1. Deterministic Craft & Gate Checks (Blocking)

Run and inspect real 2x GPU renders and real-device/emulator captures (never `FakeShell` proxies):
- **Layout lint & contrast (`JCHESS_HARNESS_MODE=lint`):** `ui.lint_layout` (with `check_viewport_read: false`, per-state `Theme`) and `ui.lint_contrast_pixels` = 0 hard fails.
- **Active/bold toggle invariance (`A1`):** Use `ui.snapshot_rects` + `ui.lint_layout_invariance` on 2x real-font GPU scenes, requiring exact expected IDs on both snapshots, positive dimensions, and proof that selection changed (track stable siblings: `ws_seg` tabs, Explorer source row, desktop compact tabs).
- **Primary-control overflow (`A2`):** Baseline first on steady 2x GPU scenes; hard-fail confirmed primary-control violations by node index / hierarchical ID; verify final-row scroll reachability on long lists.
- **Targeted row/target heights (`A3`):** `>= 48dp` grouped touch rows, `>= 44dp` `ug_r_*` rows, `32dp` dense desktop exceptions, `>= 40dp` pointer minimum.
- **Board geometry (`A4`):** Gate square geometry (`|w - h| <= 1dp`), visibility, containment, hinge clearance, and fixture-specific minimum `board_px` (do NOT apply a universal 34%/35% area floor).
- **Coordinate containment (`A5`):** Gate coordinate containment and visibility at `sq_px >= 30` (do NOT apply a 1dp piece-rect rule against 86% piece images).
- **L2 interior integrity (`gen_design_site.py` & `diff_ios_vrt.py`):** Mask OS system bars, require `>= 8` distinct colors, `<= 15%` letterbox, zero unintended duplicate interiors, and zero missing manifest PNGs.

## 2. Genuine Motion Filmstrips (`JCHESS_HARNESS_MODE=motion`, 2x GPU)

Inspect the 3 genuinely animated 5-frame horizontal strips stepped via virtual clock `ui.Input.Tick { now_ns }` with `scene.prefer(.Full)`:
1. `motion_sheet_open_mobile`
2. `motion_sheet_dismiss_mobile`
3. `motion_submenu_enter_mobile`

Verify observed displacement/alpha progression, bounded settlement, and reduced-motion displacement suppression. Treat frame hashes as provenance only (not cross-GPU gates).

## 3. Advisory Multimodal Design Critique Rubric (Non-Blocking Triage)

- **Authority rule:** Multimodal visual critique NEVER fails CI alone and NEVER waives a deterministic failure.
- **Evidence requirement:** Every confirmed blocking defect (`P0`/`P1`/`P2`) MUST cite: exact screenshot file path, bounding box or named region, frame/time (for motion), and the violated criterion.
- **Severity hygiene:** Keep `P3` polish advisory. Any `UNSURE` verdict on a required criterion routes to human review. If clean/planted control captures fail detection, invalidate that review pass.
