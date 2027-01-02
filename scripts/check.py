#!/usr/bin/env python3
"""Unified verification runner for jchess (profiles: pre-commit, pre-push, ci, windows).

Run with `uv run python scripts/check.py --profile pre-push` (or `python3`).
Stdlib-only at runtime; invokes `uvx ruff` / `uvx mypy` when available (required in CI).
"""

from __future__ import annotations

import argparse
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_PKGS = {"ui_chess", "ui_kit", "ui_stories", "ui_harness", "app_android", "app_desktop", "app_ios", "app_storybook"}


def run(cmd: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    print(f"+ {' '.join(cmd)}", flush=True)
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(cmd, cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=capture, check=True)


def staged_files() -> list[str]:
    res = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def is_docs_only(files: list[str]) -> bool:
    if not files:
        return False
    return all(
        f.endswith(".md") or f.startswith("docs/") or f == "LICENSE" or f.startswith("third_party/")
        for f in files
    )


def discover_packages() -> tuple[list[str], list[str]]:
    pure: list[str] = []
    vm_ui: list[str] = []
    for manifest in sorted((ROOT / "pkg").glob("*/package.blood")):
        name = manifest.parent.name
        rel = f"pkg/{name}"
        if name in UI_PKGS:
            if name in {"ui_kit", "ui_stories", "ui_chess", "ui_harness", "app_ios"}:
                vm_ui.append(rel)
        else:
            pure.append(rel)
    return pure, vm_ui


def check_python_syntax_and_lint(is_ci: bool) -> None:
    print("=== Python AST, ruff & mypy hygiene ===", flush=True)
    py_files = sorted((ROOT / "scripts").glob("*.py"))
    for p in py_files:
        ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
    print(f"OK: ast.parse clean on {len(py_files)} scripts/*.py (zero __pycache__ written)")

    py_strs = [str(p.relative_to(ROOT)) for p in py_files]
    ruff_cmd: list[str] | None = None
    mypy_cmd: list[str] | None = None
    if shutil.which("uv") and (ROOT / "uv.lock").is_file():
        ruff_cmd = ["uv", "run", "--frozen", "ruff", "check", *py_strs]
        mypy_cmd = ["uv", "run", "--frozen", "mypy", *py_strs]
    elif shutil.which("uvx"):
        ruff_cmd = ["uvx", "ruff", "check", *py_strs]
        mypy_cmd = ["uvx", "mypy", *py_strs]
    else:
        if shutil.which("ruff"):
            ruff_cmd = ["ruff", "check", *py_strs]
        if shutil.which("mypy"):
            mypy_cmd = ["mypy", *py_strs]

    if ruff_cmd is not None:
        run(ruff_cmd)
    elif is_ci:
        raise RuntimeError("ruff/uvx not available in CI")
    else:
        print("SKIP: ruff/uvx not installed locally")

    if mypy_cmd is not None:
        run(mypy_cmd)
    elif is_ci:
        raise RuntimeError("mypy/uvx not available in CI")
    else:
        print("SKIP: mypy/uvx not installed locally")

    if sys.platform == "win32":
        print("SKIP: shellcheck skipped on Windows")
    elif shutil.which("shellcheck"):
        sh_files = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "scripts").glob("*.sh"))]
        hooks = [str(p.relative_to(ROOT)) for p in sorted((ROOT / ".githooks").glob("*")) if p.is_file()]
        run(["shellcheck", *sh_files, *hooks])
    elif is_ci:
        raise RuntimeError("shellcheck not available in CI")
    else:
        print("SKIP: shellcheck not installed locally")


def check_blood_core() -> None:
    print("=== Blood check --frozen --all-errors + lint + dead gate ===", flush=True)
    run(["blood", "check", "--frozen", "--all-errors"])
    run(["blood", "lint"])
    dead = run(["blood", "lint", "--dead"], capture=True)
    sys.stdout.write(dead.stdout)
    if not any(line.startswith("dead: none") for line in dead.stdout.splitlines()):
        raise RuntimeError("dead Blood definitions detected (0 allowed)")


def run_blood_tests(profile: str) -> None:
    print("=== Blood tests ===", flush=True)
    pure_pkgs, vm_ui_pkgs = discover_packages()
    is_nixos_local = Path("/nix/store").is_dir() and not os.environ.get("CI")
    if profile in ("ci", "windows"):
        run(["blood", "test"])
    elif profile == "pre-commit" or is_nixos_local:
        print("PARTIAL COVERAGE: native_ui tests skipped locally (run with --profile ci or on Ubuntu CI)", flush=True)
        run(["blood", "test", *pure_pkgs])
        run(["blood", "test", "--engine", "vm", *vm_ui_pkgs, "--skip-tag", "native_ui"])
    else:
        run(["blood", "test"])


def run_android_cdylib_if_configured() -> None:
    ndk = os.environ.get("ANDROID_NDK_HOME", "").strip()
    if not ndk:
        sdk = os.environ.get("ANDROID_SDK_ROOT", "") or os.environ.get("ANDROID_HOME", "")
        if sdk:
            cand = Path(sdk) / "ndk" / "28.2.13676358"
            if cand.is_dir():
                ndk = str(cand)
    if not ndk:
        print("SKIP: ANDROID_NDK_HOME not set; skipping local Android arm64 cdylib build")
        return
    env = os.environ.copy()
    env["ANDROID_NDK_HOME"] = ndk
    print(f"=== Android arm64 16 KiB cdylib (NDK={ndk}) ===", flush=True)
    subprocess.run([str(ROOT / "scripts/build_android_cdylib.sh")], cwd=ROOT, env=env, check=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["pre-commit", "pre-push", "ci", "windows"], default="pre-push")
    args = parser.parse_args(argv[1:])

    if args.profile == "pre-commit":
        staged = staged_files()
        if is_docs_only(staged):
            print(f"OK: docs-only commit ({len(staged)} file(s)); skipping Blood/C23 compile gates")
            return 0
        check_blood_core()
        check_python_syntax_and_lint(is_ci=False)
        run_blood_tests("pre-commit")
        print("=== pre-commit OK ===")
        return 0

    is_windows = sys.platform == "win32" or args.profile == "windows"
    is_ci = args.profile in ("ci", "windows") or bool(os.environ.get("CI"))
    check_blood_core()
    check_python_syntax_and_lint(is_ci=is_ci and not is_windows)
    run_blood_tests(args.profile)
    print("=== Python broadcast, sentry, clipboard, VRT archive & installer unit tests ===", flush=True)
    run([sys.executable, str(ROOT / "scripts/test_broadcast_helper.py")])
    run([sys.executable, str(ROOT / "scripts/test_sentry_helper.py")])
    run([sys.executable, str(ROOT / "scripts/test_clipboard_import.py")])
    run([sys.executable, str(ROOT / "scripts/test_maia2_helper.py")])
    env_py = os.environ.copy()
    env_py["PYTHONPATH"] = str(ROOT / "scripts")
    unittest_targets = [
        str(ROOT / "scripts/test_build_ios_engines.py"),
        str(ROOT / "scripts/test_gen_design_site.py"),
        str(ROOT / "scripts/test_vrt_archive.py"),
        str(ROOT / "scripts/test_windows_packaging.py"),
    ]
    if is_windows:
        print("SKIP: POSIX install.sh tests skipped on Windows")
    else:
        unittest_targets.append(str(ROOT / "scripts/test_install_scripts.py"))
    subprocess.run(
        [sys.executable, "-m", "unittest", "-v", *unittest_targets],
        cwd=ROOT,
        env=env_py,
        encoding="utf-8",
        check=True,
    )
    if is_windows:
        print("SKIP: C23 Android host unit tests (bash/ASan) skipped on Windows")
    else:
        print("=== C23 Android host unit tests (ASan + UBSan) ===", flush=True)
        run([str(ROOT / "scripts/run_c_host_tests.sh")])
    if args.profile == "pre-push" and not is_windows:
        run_android_cdylib_if_configured()
    print("=== Regression invariant audit ===", flush=True)
    run([sys.executable, str(ROOT / "scripts/audit_invariants.py")])
    print(f"=== check ({args.profile}) OK ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
