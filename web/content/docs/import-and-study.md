+++
title = "Import, annotate and save games"
description = "Bring in a PGN, a public Lichess game or study, or a game from a public Chess.com archive."
weight = 50
+++

JChess lets you open games from clipboard text, public links, or local files, annotate variations, and keep your own Saved Games library on your device.

## Importing games and positions

- **PGN or FEN from clipboard:** Open **Import & Export** and choose the paste option. PGN loads a full game with moves and variations; FEN loads a single position.
- **Public Lichess links (online):** Paste a supported public Lichess game or study link to fetch the PGN directly.
- **Chess.com public archives (online):** Browse public games by username and month through Chess.com's read-only public API (multi-month fetch caps at 24 months). Direct Chess.com game page links are not scraped.
- **Local PGN files:** On Android, use the system file picker in Import & Export.

## Studying and annotating

- **Variation tree:** Play alternative moves on the board to branch without losing the main line.
- **Board Editor:** Set up custom positions, side to move, and castling rights, or load presets.
- **Arrows, highlights, and notes:** Mark tactical squares and record move notes, then export your annotated game as PGN.
- **Saved Games:** Opening a game lets you inspect it immediately; choose **Save Game** to store it in your local SQLite library.
