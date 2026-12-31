#!/usr/bin/env python3
"""Validate repo skills, symlinks, OpenAI sidecars, lockfile hashes, and Markdown links."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / ".agents/skills"
CLAUDE_SKILLS_DIR = ROOT / ".claude/skills"
LOCK_FILE = ROOT / ".agents/SKILLS.lock.json"
MAX_DESC_CHARS = 300


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        return ({}, text)
    end = text.find("\n---\n", 4)
    if end == -1:
        return ({}, text)
    raw = text[4:end]
    body = text[end + 5 :]
    meta: dict[str, str] = {}
    for line in raw.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return (meta, body)


def validate_markdown_links(errors: list[str]) -> int:
    md_files = sorted(
        p
        for p in [
            ROOT / "AGENTS.md",
            ROOT / "CLAUDE.md",
            ROOT / "README.md",
            ROOT / "SECURITY.md",
            ROOT / "THIRD_PARTY_NOTICES.md",
            ROOT / "ios/README.md",
            ROOT / "pkg/ui_harness/README.md",
            *(ROOT / "docs").glob("*.md"),
            *SKILLS_DIR.glob("*/SKILL.md"),
        ]
        if p.is_file()
    )
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    checked = 0
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        for m in link_re.finditer(text):
            target = m.group(1).strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "#", "file://")):
                continue
            rel = target.split("#", 1)[0]
            if not rel:
                continue
            resolved = (md.parent / rel).resolve()
            checked += 1
            if not resolved.exists():
                errors.append(f"{md.relative_to(ROOT)}: broken link -> {target}")
    return checked


def validate_skills(errors: list[str]) -> int:
    if not SKILLS_DIR.is_dir():
        errors.append(f"missing canonical skills directory: {SKILLS_DIR.relative_to(ROOT)}")
        return 0
    if not LOCK_FILE.is_file():
        errors.append(f"missing skills lockfile: {LOCK_FILE.relative_to(ROOT)}")
        return 0

    lock_data: dict[str, Any] = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    locked_skills: dict[str, Any] = lock_data.get("skills", {})
    found_dirs = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())

    for skill_dir in found_dirs:
        name = skill_dir.name
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"{skill_dir.relative_to(ROOT)}: missing SKILL.md")
            continue

        raw_bytes = skill_md.read_bytes()
        text = raw_bytes.decode("utf-8")
        meta, body = parse_frontmatter(text)
        if meta.get("name") != name:
            errors.append(f"{skill_md.relative_to(ROOT)}: frontmatter name '{meta.get('name')}' != dir '{name}'")
        desc = meta.get("description", "")
        if not desc:
            errors.append(f"{skill_md.relative_to(ROOT)}: missing frontmatter description")
        elif len(desc) > MAX_DESC_CHARS:
            errors.append(f"{skill_md.relative_to(ROOT)}: description exceeds {MAX_DESC_CHARS} chars ({len(desc)})")

        # Per-skill relative symlink in .claude/skills/<name> -> ../../.agents/skills/<name>
        claude_link = CLAUDE_SKILLS_DIR / name
        expected_target = f"../../.agents/skills/{name}"
        if not claude_link.is_symlink():
            errors.append(f"{claude_link.relative_to(ROOT)}: missing relative symlink to {expected_target}")
        else:
            actual_target = str(claude_link.readlink())
            if actual_target != expected_target:
                errors.append(f"{claude_link.relative_to(ROOT)}: symlink target '{actual_target}' != '{expected_target}'")
            if not claude_link.resolve().is_dir():
                errors.append(f"{claude_link.relative_to(ROOT)}: symlink target does not resolve to directory")

        # Manual-only skills must declare both frontmatter disable-model-invocation and agents/openai.yaml
        is_manual = meta.get("disable-model-invocation", "").lower() == "true"
        sidecar = skill_dir / "agents/openai.yaml"
        if is_manual:
            if not sidecar.is_file():
                errors.append(f"{skill_dir.relative_to(ROOT)}: manual skill missing agents/openai.yaml sidecar")
            else:
                sidecar_txt = sidecar.read_text(encoding="utf-8")
                if "allow_implicit_invocation: false" not in sidecar_txt:
                    errors.append(f"{sidecar.relative_to(ROOT)}: must set allow_implicit_invocation: false")
            if "explicit" not in body.lower() and "manual" not in body.lower():
                errors.append(f"{skill_md.relative_to(ROOT)}: manual skill body must include explicit stop-guard")

        # Lockfile provenance + SHA-256 verification
        lock_entry = locked_skills.get(name)
        if not isinstance(lock_entry, dict):
            errors.append(f"{LOCK_FILE.relative_to(ROOT)}: missing lock entry for skill '{name}'")
        else:
            actual_sha = sha256_bytes(raw_bytes)
            if lock_entry.get("sha256") != actual_sha:
                errors.append(
                    f"{LOCK_FILE.relative_to(ROOT)}: skill '{name}' sha256 mismatch "
                    f"(expected {lock_entry.get('sha256')}, got {actual_sha})"
                )
            for req_field in ("origin", "license", "invocation"):
                if not lock_entry.get(req_field):
                    errors.append(f"{LOCK_FILE.relative_to(ROOT)}: skill '{name}' missing '{req_field}'")

    for locked_name in sorted(locked_skills):
        if not (SKILLS_DIR / locked_name / "SKILL.md").is_file():
            errors.append(f"{LOCK_FILE.relative_to(ROOT)}: stale lock entry '{locked_name}'")

    return len(found_dirs)


def main() -> int:
    errors: list[str] = []
    if not (ROOT / "AGENTS.md").is_file():
        errors.append("missing root AGENTS.md")
    claude_md = ROOT / "CLAUDE.md"
    if not claude_md.is_file() or "@AGENTS.md" not in claude_md.read_text(encoding="utf-8"):
        errors.append("CLAUDE.md must exist and include @AGENTS.md")
    root_notices = ROOT / "THIRD_PARTY_NOTICES.md"
    asset_notices = ROOT / "assets/licenses/THIRD_PARTY_NOTICES.md"
    if not root_notices.is_file() or not asset_notices.is_file():
        errors.append("missing THIRD_PARTY_NOTICES.md or assets/licenses/THIRD_PARTY_NOTICES.md")
    elif root_notices.read_bytes() != asset_notices.read_bytes():
        errors.append("assets/licenses/THIRD_PARTY_NOTICES.md differs from THIRD_PARTY_NOTICES.md")

    n_skills = validate_skills(errors)
    n_links = validate_markdown_links(errors)

    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1
    print(f"OK: validated {n_skills} repo skill(s), lockfile hashes, symlinks, sidecars, and {n_links} Markdown links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
