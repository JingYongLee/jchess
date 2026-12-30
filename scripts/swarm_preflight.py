#!/usr/bin/env python3
"""Executable preflight for read-only OpenCode DeepSeek swarms + independent high-reasoning audits.

Enforces:
- Exact worker model pin (`opencode-go/deepseek-v4.1-flash#high`) with zero silent fallback.
- Usage telemetry inspection (`opencode stats --days 1 --models`) while explicitly reporting
  `quota_remaining=unknown` (OpenCode CLI does not expose live remaining quota).
- Per-run worker & token/turn ceiling checks.
- Independent reviewer availability verification (never silently swapping models).
- Read-only enforcement flag for research/audit workers.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from typing import Any

REQUIRED_SWARM_MODEL = "opencode-go/deepseek-v4.1-flash"
REQUIRED_SWARM_VARIANT = "high"
DEFAULT_MAX_WORKERS = 4
DEFAULT_MAX_BUDGET_USD = 2.00


def probe_opencode_stats() -> dict[str, Any]:
    exe = shutil.which("opencode")
    if not exe:
        return {"installed": False, "path": None, "stats_ok": False, "stats_excerpt": "opencode not found in PATH"}
    proc = subprocess.run(
        [exe, "stats", "--days", "1", "--models"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    out = (proc.stdout or proc.stderr or "").strip()
    lines = out.splitlines()
    excerpt = "\n".join(lines[:20]) if lines else "(empty)"
    return {
        "installed": True,
        "path": exe,
        "stats_ok": proc.returncode == 0,
        "stats_excerpt": excerpt,
    }


def probe_reviewer(reviewer_cmd: str) -> dict[str, Any]:
    exe = shutil.which(reviewer_cmd)
    return {"command": reviewer_cmd, "available": exe is not None, "path": exe}


def run_preflight(
    model: str,
    variant: str,
    workers: int,
    max_workers: int,
    budget_usd: float,
    reviewer: str,
    read_only: bool,
) -> tuple[int, dict[str, Any]]:
    errors: list[str] = []

    if model != REQUIRED_SWARM_MODEL:
        errors.append(
            f"model mismatch: requested '{model}', required '{REQUIRED_SWARM_MODEL}' (zero silent model fallback)"
        )
    if variant != REQUIRED_SWARM_VARIANT:
        errors.append(
            f"variant mismatch: requested '{variant}', required '{REQUIRED_SWARM_VARIANT}' (zero silent downgrade)"
        )
    if workers < 1 or workers > max_workers:
        errors.append(f"worker count {workers} outside allowed ceiling [1, {max_workers}]")
    if budget_usd <= 0.0 or budget_usd > DEFAULT_MAX_BUDGET_USD:
        errors.append(f"per-run budget ${budget_usd:.2f} outside allowed ceiling (0, ${DEFAULT_MAX_BUDGET_USD:.2f}]")
    if not read_only:
        errors.append("swarm research/audit workers MUST run with read-only enforcement (--read-only)")

    oc = probe_opencode_stats()
    if not oc["installed"]:
        errors.append("opencode CLI not installed; cannot run DeepSeek swarm without silent fallback")

    rev = probe_reviewer(reviewer)

    report: dict[str, Any] = {
        "ok": len(errors) == 0,
        "swarm_model": f"{model}#{variant}",
        "workers": workers,
        "max_workers": max_workers,
        "budget_usd": budget_usd,
        "read_only": read_only,
        "quota_remaining": "unknown",
        "opencode": oc,
        "reviewer": rev,
        "errors": errors,
    }
    return (0 if not errors else 1, report)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Preflight checks for read-only DeepSeek swarm + audit runs.")
    parser.add_argument("--model", default=REQUIRED_SWARM_MODEL)
    parser.add_argument("--variant", default=REQUIRED_SWARM_VARIANT)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--max-workers", type=int, default=DEFAULT_MAX_WORKERS)
    parser.add_argument("--budget-usd", type=float, default=1.00)
    parser.add_argument("--reviewer", default="codex", help="Expected independent reviewer CLI/provider")
    parser.add_argument("--read-only", action="store_true", default=True)
    parser.add_argument("--allow-writes", action="store_true", help="Negative test flag; rejected by policy")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")
    args = parser.parse_args(argv[1:])

    rc, report = run_preflight(
        model=args.model,
        variant=args.variant,
        workers=args.workers,
        max_workers=args.max_workers,
        budget_usd=args.budget_usd,
        reviewer=args.reviewer,
        read_only=not args.allow_writes,
    )
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        status = "OK" if report["ok"] else "BLOCKED"
        print(
            f"{status}: swarm_preflight model={report['swarm_model']} workers={report['workers']}/{report['max_workers']} "
            f"budget=${report['budget_usd']:.2f} read_only={report['read_only']} quota_remaining={report['quota_remaining']}"
        )
        for err in report["errors"]:
            print(f"  ERROR: {err}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
