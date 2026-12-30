---
name: state-invariant-seams
description: Design and verify explicit state machines, pkg/verify proofs, resize seams, and lifecycle invariants in JChess.
---

# State & Invariant Seams

Use this skill when modifying game lifecycle, BLE/P2P sync, engine supervision, desktop/foldable resize seams, or modal/sheet state transitions in `pkg/ui_chess`, `pkg/engine`, or host adapters.

## Required Engineering Standards

1. **Explicit State Modeling:**
   - Represent mutually exclusive modes as algebraic `enum`s — zero magic sentinel numbers or parallel booleans that can desync.
   - Route all host side-effects through the FIFO `HostEffect` queue; keep `BoardApp.update(...)` pure and deterministic.
2. **Bounded Model Proofs (`pkg/verify`):**
   - For every multi-step state machine (play/rematch/clock, BLE two-peer, broadcast nav, foldable postures, engine supervision), maintain a `verify.Model` proof in `pkg/ui_chess/src/state_machine_proofs.blood` or `pkg/ui_chess/src/fold_proofs.blood` with explicit invariants and dead-state checks.
3. **Resize & Modality Seam Reconciliation:**
   - Any state that chooses presentation based on viewport width or fold posture (e.g., Desktop `1279 ↔ 1280` sidebar sheet vs. drawer, Book/Tabletop/Flat transitions) MUST reconcile on resize via a single helper (`reconcile_desktop_sidebar_for_viewport`, `host_apply_fold_window`) guaranteeing exactly one mounted surface and preserved tab/intent.
4. **Engine Supervision & Admission Guards:**
   - Validate all FENs at the shared engine-admission boundary (Stockfish `Position::set()` invariants + halfmove/fullmove limits).
   - Handle transport faults explicitly via `Session.on_transport_fault()` with generation/epoch tagging so stale engine output never wedges `State.Stopping`.
5. **Negative Controls:**
   - Every readiness oracle, invariant check, or CI gate MUST have a negative self-test proving it fails loudly when the postcondition is violated.
