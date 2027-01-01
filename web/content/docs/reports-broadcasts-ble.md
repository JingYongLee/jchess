+++
title = "Game Reports, Broadcasts & Offline BLE"
description = "Adaptive Lichess-parity Game Reports, Retry Mistakes drills, live GM tournaments, and Bluetooth LE play."
weight = 30
+++

## Lichess-Parity Game Reports

Game Reports evaluate the played branch with an isolated review cache (never polluted by shallow live analysis) and compute:

- **Adaptive Standard & Deep budgets:** Standard mode runs ~50–65k nodes/ply MultiPV 1 with targeted MultiPV 2 rechecks on unstable or tactical turning points; Deep mode raises the per-ply budget for deeper post-mortems.
- **8,192 Opening Theory Edges:** Built from CC0 Lichess opening data (`assets/openings/edges.tsv`). Theory membership is displayed separately from move quality so opening traps still teach honestly.
- **Volatility-Weighted & Harmonic Accuracy:** Separates Opening, Middlegame, and Endgame accuracy alongside Turning Points formatted in your chosen notation (FAN, English SAN, or localized SAN).

## Retry Mistakes Drills

From any completed Game Report, start a **Retry Mistakes** drill scoped to **Both**, **White**, or **Black** (emphasizing your played side when coming from a finished game):

- **Non-destructive grading:** Every legal move — including underpromotions and auto-queen — is graded without mutating your game `MoveTree` or persisted cursor/orientation.
- **Clear feedback:** Wrong moves display on the board for 550 ms before reverse-sliding back over 180 ms (or snapping statically under Reduced Motion). Any new tap, drag, or button cancels immediately with zero swallowed input.
- **Temporary orientation:** Single-side drills orient once on entry; manual flips stay sticky until drill exit, when your original cursor and orientation are restored together.

## Live GM Broadcasts & Offline Bluetooth LE

- **Live Broadcasts:** Browse Active, Past, and Searchable Lichess tournaments with live board clocks normalized once on receipt and persistent PGN streaming.
- **Offline Bluetooth LE (Nearby Match):** Play clock-synced over-the-board games between Linux Desktop (BlueZ GATT bridge) and Android with zero internet connection required.
