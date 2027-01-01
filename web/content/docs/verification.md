+++
title = "How JChess is tested"
description = "Explore chess rules tests, state checks and visual comparisons in the VRT Portal."
weight = 130
+++

JChess verifies its chess rules, UI state machines, and visual rendering automatically on every change.

## Rules and invariant verification

- **Chess rules:** Perft move-generation checks and FIDE / Chess960 legality tests across `pkg/chess`.
- **State machines:** Exhaustive model-checked UI state transitions in `pkg/ui_chess/src/state_machine_proofs.blood`.
- **Host & packaging audits:** C23 ASan/UBSan tests for Android Vulkan/JNI host code, `scripts/audit_invariants.py` for assets, fonts, i18n, and binary alignment, and `windows-2025` CI packaging checks (`scripts/package_windows_desktop.ps1`) verifying PE32+ GUI subsystem metadata plus unpacked D3D12 WARP `--headless-render` and `JCHESS_E2E_SMOKE=1` execution from a spaced path.

## Visual Regression Portal (VRT)

The visual test catalog covers **183 numbered UI states** and **60 component specimens**. Open the [VRT Portal](../../vrt/index.html) to compare captures across commits with perceptual YIQ+AA diffing (`Visual` vs `Noise`), 2-up, Swipe, Onion Skin, Difference, and Blink inspection.
