# JChess Agent Rules (`AGENTS.md`)

Blood `0.0.28` multi-platform chess workbench (Linux/macOS Desktop, Android Vulkan, iOS Metal, Foldable mobile).

## Always-On Principles

1. **Official Primary-Source Grounding:** Consult official specifications, platform HIGs, and installed SDK/toolchain sources (`~/.cache/blood/v1/pkgs/`, Blood `0.0.28` `share/skill/SKILL.md`, Stockfish/Android/Apple SDK docs) first. Version-match every API to the pinned toolchain (`workspace.blood` = `0.0.28`), cite exact file/symbol/URL before coding, and record conflicts or unknowns rather than guessing.
2. **Prove It Works:** Verify built artifacts and observable postconditions (real binaries, real GPU renders, real device/emulator frames, `audit_invariants.py`, CI jobs) — never rely on proxy checks, mocked shells, or self-reports.

## Non-Negotiable Architecture Rules

- **Zero Blood SDK Shim Edits:** Never modify vendored Blood `0.0.28` host shims (`BloodView.java`, `view_jni.inc`, `native_activity.c`, `AndroidApp.h`, `ui_host_abi.h`).
- **Hard Modality Firewall:** `InputModality.PointerDesktop` is the sole authority for desktop chrome; `TouchMobile` (including unfolded tablets/foldables) never inherits desktop rail/menus.
- **No App→Harness Coupling:** Never depend on `pkg/ui_harness` from app hosts (`app_desktop`, `app_android`, `app_ios`).
- **Blood `0.0.28` UI Traps:**
  - Attach `v.on_input(...)` immediately *after* closing the target container (`}`), never inside it or on a `Scroll` node.
  - Set explicit `bg: .Some(ui.Color.clear())` on every ghost/idle `Kind.Button` style (unset `bg` triggers Blood's default dark/white button fill).
  - Never call `shell.set_theme(...)` on Android/iOS (C/Obj-C symbol absent); assign `shell.core.theme` directly.
  - Respect `!s.reduced_motion` on all `fade_enter`/`fade_exit`/`enter_dy` animations.

## Exact Build & Verify Commands

- Fast check + lint + dead gate: `blood check --frozen --all-errors && blood lint && blood lint --dead`
- Full local verify: `./scripts/verify.sh` (or `python3 scripts/check.py --profile ci` on Ubuntu CI)
- Regression invariants: `python3 scripts/audit_invariants.py`
- Python tooling (strict, stdlib-only): `uv run --frozen ruff check scripts/*.py && uv run --frozen mypy scripts/*.py`
- C23 Android host tests (ASan/UBSan): `./scripts/run_c_host_tests.sh`
- Android Gradle gate: `(cd android && ./gradlew verifyAppAssetsAndIcons :app:testDebugUnitTest :app:lintDebug :app:lintRelease :app:assembleDebug :app:assembleRelease :app:assembleDebugAndroidTest)`
- Skills & docs validation: `python3 scripts/validate_skills_and_docs.py`
- Swarm + Audit preflight: `python3 scripts/swarm_preflight.py`

## Skill Router

- UI/layout/visual design brief before coding → `.agents/skills/visual-reference-brief/SKILL.md`
- Manual visual & motion evidence audit (explicit invocation only) → `.agents/skills/visual-evidence-audit/SKILL.md`
- State machines, upstream Blood `verify` proofs, resize/lifecycle invariants → `.agents/skills/state-invariant-seams/SKILL.md`
