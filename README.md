# jchess

Cross-platform, mobile-first (Android → iOS → Desktop) chess analysis app written in [Blood](https://github.com/anomalyco/blood).

## Goals & Architecture
- **Pure Blood UI:** Shared `pkg/ui`, `pkg/svg`, and `pkg/motion` codebase across Android (`pkg/ui.android`), iOS (`pkg/ui.ios`), and Desktop (`pkg/ui.app`), with thin native surface hosts.
- **Multi-Engine Analysis:** Common UCI core + capability-driven typed adapters for Stockfish, Lc0, Maia-2 (native FP16 ONNX/CoreML companion), Toby 2 (Desktop/Remote UCI), Patricia, Berserk, Reckless, PlentyChess, and Obsidian.
- **Formal Verification & VRT:** In-language `pkg/verify` state-machine proofs (`explore`, `liveness`, `linearizable`, `refine`) and 3-tier headless visual regression testing (`ui.FakeShell` + `ui.Window.headless`).

See [docs/CONTEXT.md](docs/CONTEXT.md), [docs/DECISIONS.md](docs/DECISIONS.md), and [docs/SPEC.md](docs/SPEC.md).

## Development

```bash
git config core.hooksPath .githooks
./scripts/verify.sh
```

## License

GNU General Public License v3.0 or later — see [LICENSE](LICENSE). Piece artwork provenance is documented in [assets/licenses/pieces-SOURCE.txt](assets/licenses/pieces-SOURCE.txt).
