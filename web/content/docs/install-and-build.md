+++
title = "Install & Build"
description = "Desktop installer behavior, source builds for Linux/macOS/Android/iOS, and persistent data directories."
weight = 10
+++

## Pre-`v0.1.0` Release Status

JChess is currently in pre-`v0.1.0` development on `main`. Until `v0.1.0` is tagged and published on GitHub Releases, prebuilt binaries are not yet hosted. You can build from source today using **Blood `0.0.28`** (pinned in `workspace.blood`).

## Desktop Installer (`install.sh`)

Once `v0.1.0` is published, Linux `x86_64` and Apple Silicon (`arm64`) macOS users can download, inspect, and run the POSIX `sh` installer:

```sh
curl -fsSL --proto '=https' --tlsv1.2 -o install.sh https://jingyonglee.github.io/jchess/install.sh
sh install.sh --check    # exits 4 before v0.1.0 without writing to disk
sh install.sh --upgrade  # verifies SHA256SUMS.txt, extracts via Python 3, swaps atomically
```

Key installer guarantees:

- **Strict verification:** Downloads `SHA256SUMS.txt` over HTTPS (TLS 1.2+) and verifies the exact tarball SHA-256 before extraction.
- **Safe bounded extraction:** Uses an embedded Python 3 helper that rejects symlinks, hardlinks, devices, FIFOs, path traversal, and case collisions.
- **Atomic upgrades & data preservation:** Swaps `$PREFIX/lib/jchess/current` via `os.replace` and never deletes user data under `$XDG_DATA_HOME/jchess/` (SQLite database `jchess_state.db`, opening edges, and downloaded neural weights).
- **macOS Gatekeeper:** Ships a CLI wrapper first; binaries are currently unsigned. See Apple's official guidance for opening unsigned developer software.
- **Windows:** Native Windows packaging is **Coming Soon**.

## Building from Source

Requires **Blood `0.0.28`**.

```sh
# Full local verification (Blood check/lint/dead, unit tests, C23 ASan/UBSan, invariants)
./scripts/verify.sh

# Package self-contained Linux x86_64 desktop bundle (includes libwgpu_native.so)
./scripts/package_linux_desktop.sh

# Build Android arm64 16 KiB-aligned cdylib & debug APK
./scripts/build_android_cdylib.sh
(cd android && ./gradlew :app:assembleDebug)
```

## Persistent Data & Environment Overrides

The desktop launcher wrapper exports:

| Variable | Default | Purpose |
|---|---|---|
| `JCHESS_DB_PATH` | `$XDG_DATA_HOME/jchess/jchess_state.db` | SQLite session, preferences, saved games, reference DB, SRS cards |
| `JCHESS_ASSETS_DIR` | `<payload>/assets` | Bundled piece SVGs, fonts, and opening assets |
| `JCHESS_OPENINGS_PATH` | `<payload>/assets/openings/names.tsv` | ECO opening names (paired with sibling `edges.tsv`) |
| `JCHESS_HELPER_PATH` | `<payload>/scripts/desktop_host_helper.py` | Desktop host helper for clipboard, Explorer, and broadcasts |
