+++
title = "Openings and endgames"
description = "Recognize openings offline, sign in for Explorer or check an endgame online."
weight = 60
+++

JChess combines local offline opening recognition with optional online lookups when you want master statistics or exact endgame evaluations.

## Offline opening recognition

JChess bundles a local table of 3,865 named positions (3,177 distinct opening names) so the current opening name updates locally as you step through moves, even without an internet connection.

## Opening Explorer (online, Lichess sign-in required)

- Open the **Explorer** tab to browse **Masters**, **Lichess**, or **Lichess My Games** statistics for the current position.
- JChess requires signing in with your Lichess account (OAuth PKCE) before querying the Explorer endpoints.

## Online position tools

- **Lichess Cloud Eval (optional, online):** Enable Cloud Eval in settings to request cached deep evaluations when available. Cloud Eval can return no result for rare positions and cannot replace a local engine for Game Reports.
- **Syzygy 7-piece endgame tablebase (online):** Look up eligible positions with up to 7 pieces and no castling rights via the Lichess Syzygy service. Local engine tablebase directories can be configured separately inside your UCI engine options.
