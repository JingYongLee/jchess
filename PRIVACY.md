# JChess Privacy Policy

**Effective date:** 2026-12-31  
**Maintainer / Contact:** Jing Yong Lee — [github.com/JingYongLee/jchess/issues](https://github.com/JingYongLee/jchess/issues)

JChess is an offline-first, open-source chess workbench. You can play, analyze games with local engines, edit positions, and manage your library without creating an account or sending telemetry.

## 1. Opt-In Structured Diagnostics (Default: Off)

- **Strictly opt-in & Settings-only:** Diagnostics are **disabled by default** on every platform (Linux, macOS, Android, iOS). JChess never initializes telemetry on first launch and never displays a startup consent prompt. You may opt in or withdraw at any time under **Settings → Privacy & Diagnostics**.
- **No usage analytics:** JChess does **not** collect usage analytics, session counts, feature metrics, advertising identifiers, or behavioral profiles.
- **Recipient:** When you opt in and a production build has a valid HTTPS Sentry destination configured, structured diagnostic events are sent to **Sentry** (`sentry.io`, US region) solely to diagnose storage, engine, and state-machine defects.
- **Exact data sent (strict allowlist):**
  - Fixed allowlisted fault or constant-time invariant code (e.g., `storage_save_failed`, `tree_cursor_oob`)
  - Normalized platform (`linux`, `macos`, `android`, `ios`, `desktop`)
  - App version (e.g., `0.1.0`) and build type (`release`)
  - For runtime fault events only: allowlisted built-in engine name (never custom binary paths), bounded node count, and numeric error code
- **Explicit exclusions (never included in diagnostics):**
  - Chess positions (FEN), game notation (PGN), moves, annotations, or repertoires
  - Usernames, handles, OAuth tokens, file paths, or custom engine binaries
  - Stack traces, screenshots, view hierarchies, breadcrumbs, cookies, or persistent user/device IDs
- **IP & geographic data:** Network transit to Sentry necessarily exposes your source IP address to the receiving server during HTTP delivery. Our Sentry project is configured with server-side IP address and `$user.geo.**` scrubbing so IP addresses and derived geolocation are not stored.
- **Volume limits:** Diagnostics are strictly capped in-app to at most **1 event per code per session**, at least **30 seconds** between events, and at most **5 events total per session**.
- **Withdrawal & limitations:** Turning diagnostics **Off** immediately closes the in-app transmission gate, cancels pending local workers, and removes the local authorization marker before updating local storage so diagnostics do not resume on restart. Bytes already handed to the network before withdrawal cannot be recalled.

## 2. Optional Online Chess Features (User-Initiated Only)

Separate from diagnostics, JChess provides optional online features that only contact third-party services when you explicitly use them:

- **Lichess** (`lichess.org` / `explorer.lichess.ovh` / `tablebase.lichess.ovh`): Opening Explorer, Masters database, Cloud Evaluation, 7-piece Syzygy Tablebase, Live Broadcasts, and optional Lichess OAuth sign-in. Using these features sends the queried board position (FEN) or game ID to Lichess under the [Lichess Privacy Policy](https://lichess.org/privacy).
- **Chess.com Public API** (`api.chess.com`): Optional read-only public archive lookup for a username you enter, governed by the [Chess.com Privacy Policy](https://www.chess.com/legal/privacy).
- **Neural model downloads:** Optional user-initiated downloads of Maia-2 (ONNX) or Leela Chess Zero weights over HTTPS with SHA-256 verification.

## 3. Local Data Storage

Games, analysis preferences, custom local UCI engine profiles, and your diagnostics preference are stored locally on your device in SQLite (`jchess_state.db`). Android cloud backup (`android:allowBackup="false"`) is disabled so local OAuth tokens and databases are not automatically uploaded.
