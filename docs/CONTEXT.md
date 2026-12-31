# jchess — Domain Glossary (`CONTEXT.md`)

Canonical vocabulary shared across Blood packages, formal `pkg/verify` specs, UI components, and code reviews. One term = one meaning.

| Term | Canonical Meaning |
|---|---|
| **Ply** | A single half-move (White's move or Black's move). Fullmove 1 starts at ply 0 (initial position). |
| **Position** | Complete FIDE chess state: piece placement, side to move, castling rights, legal en-passant target square, halfmove clock, fullmove number. |
| **Repetition Key** | Position equality tuple `(pieces, side_to_move, castling_rights, legal_ep_capture)` per FIDE Articles 9.2/9.6. |
| **MoveTree** | Arena-indexed variation tree of plies with a root `Position`, main line, nested sidelines, and active `Cursor` (`NodeId`). |
| **Focus** | The currently selected `NodeId` and its move history from root; uniquely tagged by monotonic `focus_gen: u64`. |
| **EngineSlot** | A logical analysis worker slot owning an `EngineLifecycle` (`Idle → Starting → Ready → Searching → Stopping → Draining → Faulted`). Mobile caps active continuous search slots at 1; Desktop allows N. |
| **CompanionSlot** | A lightweight, one-shot inference/diagnostic slot (e.g., Maia-2 forward pass or Stockfish `eval`) that runs alongside the active `EngineSlot` without continuous CPU burn. |
| **EngineTransport** | Blood `service` abstracting UCI byte/line I/O across `SubprocessLayer` (Android PIE / Desktop), `InProcessCAbiLayer` (iOS), `RemoteUciLayer`, and `AdversarialMockLayer` (`pkg/verify`). |
| **Generation (`gen`)** | Monotonic `u64` attached to each `go` request. Any `info`/`bestmove` whose `gen != focus_gen` is stale and dropped; `Stopping → Draining` drains stale `bestmove` before starting a new search. |
| **Capability Flags** | Typed set of engine features discovered/declared by an adapter (`wdl`, `static_eval`, `verbose_move_stats`, `contempt`, `skill_level`, `human_policy`, `rating_conditioned_wdl`). UI renders strictly from flags, never engine name checks. |
| **PV Line** | One Principal Variation candidate from a search batch: `rank (1..MultiPV)`, `depth`, `seldepth`, `nodes`, `score` (normalized to **White's POV**), optional `bound` (`lower`/`upper`), optional `wdl`, and legal move sequence. |
| **MoveStats** | Per-candidate telemetry distinct from PV lines: Lc0 `policy_prior (P)`, `visits (N)`, `Q/V/D`, `moves_left (M)`, or Maia-2 `human_prob`. Never conflated across provenance types. |
| **Winning Chance** | Empirical win probability `100 / (1 + exp(-0.00368208 * white_cp))` (inverted for Black; forced mates map to endpoints) used for deterministic move-quality classification. |
| **Analysis Aids** | Deterministic offline indicators: move quality (`Best`, `Good`, `Inaccuracy`, `Mistake`, `Blunder`), `OnlyMove` (≥15 pp gap at depth ≥12), `Threat` (opponent best move after hypothetical pass), and `Repetition` (3-fold / 5-fold). |
| **System 1 + System 2** | Pairing a fast human prior (**Maia-2** on mobile and desktop) with an objective search engine (**Stockfish**/**Patricia** or a user-registered Desktop UCI engine) to surface deterministic *Human Trap* and *Only Computer Move* badges without mixing objective eval and human probability. |
| **ActionCaps** | Single-source-of-truth capability struct (`play_capabilities(s)`) governing both `BoardApp.update()` transition guards and UI enablement so disabled controls emit zero `HostEffect`s. |
| **PeerPresence** | Unified live BLE peer state (`Online`, `Reconnecting`, `Synchronizing`, `Offline`, `Abandoned`, `Disputed`) derived by `derive_peer_presence(s)` for header pills, lobby, and Game Over cards. |
| **No contest** | `GameResult.Draw { reason: 10u8 }` triggered when a local player's running clock reaches `0ms` while their BLE opponent is disconnected and board submission is locked (prevents winning by ghosting). |
| **ChromeTheme** | One of the 5 WCAG 2.1 AA/AAA application chrome palettes (`Green`, `Ruby`, `Slate`, `Walnut`, `Indigo`) owned by `pkg/ui_kit`, strictly separate from the 8 chess `BoardTheme` enum variants (5 selectable swatches). |
| **VRT Tier 1 / 2 / 3** | Tier 1: `ui.FakeShell` semantic/bounds/a11y + `ui.lint_layout` hard-fail gate. Tier 2: `SurfaceMode.Headless` 2x GPU PNGs + rendered `ui.lint_contrast_pixels` + `manifest.jsonl` (`vrt-out/{components,harness}/`). Tier 3: Perceptual baseline diff & real-device/emulator parity. |
