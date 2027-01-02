#!/usr/bin/env python3
"""Validate release version & build_number parity across all JChess platforms (stdlib-only)."""

from __future__ import annotations

import argparse
import json
import plistlib
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Strict ASCII SemVer 2.0.0 core (no leading zeros on numeric components)
_NUM_IDENT = r"(?:0|[1-9][0-9]*)"
_PRE_IDENT = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER_RE = re.compile(rf"^{_NUM_IDENT}\.{_NUM_IDENT}\.{_NUM_IDENT}$", re.ASCII)
TAG_RE = re.compile(
    rf"^v({_NUM_IDENT}\.{_NUM_IDENT}\.{_NUM_IDENT})(?:-({_PRE_IDENT}(?:\.{_PRE_IDENT})*))?$",
    re.ASCII,
)
GRADLE_VNAME_ANY_RE = re.compile(r"\bversionName[ \t]*=(?!=)")
GRADLE_VCODE_ANY_RE = re.compile(r"\bversionCode[ \t]*=(?!=)")
GRADLE_VNAME_RE = re.compile(r'^[ \t]*versionName[ \t]*=[ \t]*"([^"]+)"[ \t]*$', re.MULTILINE)
GRADLE_VCODE_RE = re.compile(r"^[ \t]*versionCode[ \t]*=[ \t]*([1-9][0-9]*)[ \t]*$", re.MULTILINE)
# String-aware Kotlin comment stripper: preserves string/char literals while replacing comments with spaces.
_KOTLIN_TOKEN_RE = re.compile(
    r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*[\s\S]*?\*/|//[^\n]*'
)


def strip_kotlin_comments(src: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok.startswith(("/*", "//")):
            return "\n" * tok.count("\n") if "\n" in tok else " "
        return tok

    return _KOTLIN_TOKEN_RE.sub(_repl, src)


def check_workspace_blood(root: Path, expected_blood: str | None) -> str:
    ws_path = root / "workspace.blood"
    text = ws_path.read_text(encoding="utf-8")
    m = re.search(r'^\s*toolchain:\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise ValueError(f"Could not parse toolchain from {ws_path}")
    toolchain = m.group(1)
    if expected_blood and toolchain != expected_blood:
        raise ValueError(
            f"workspace.blood toolchain ({toolchain!r}) != expected ({expected_blood!r})"
        )
    return toolchain


def check_all_versions(
    *,
    root: Path = ROOT,
    tag: str = "",
    expected_blood: str | None = None,
) -> dict[str, str]:
    version_json = json.loads((root / "version.json").read_text(encoding="utf-8"))
    version = str(version_json.get("version", "")).strip()
    build_number_raw = version_json.get("build_number")
    if not SEMVER_RE.fullmatch(version):
        raise ValueError(f"version.json has invalid SemVer version: {version!r}")
    if not isinstance(build_number_raw, int) or isinstance(build_number_raw, bool) or build_number_raw < 1:
        raise ValueError(f"version.json has invalid build_number: {build_number_raw!r}")
    build_number = str(build_number_raw)

    errors: list[str] = []

    # 1. Desktop (Linux / macOS / Windows): pkg/app_desktop/package.blood
    desktop_pkg = (root / "pkg/app_desktop/package.blood").read_text(encoding="utf-8")
    m_desk = re.search(r'^[ \t]*version:[ \t]*"([^"]+)"[ \t]*$', desktop_pkg, re.MULTILINE)
    if not m_desk:
        errors.append("pkg/app_desktop/package.blood: missing literal version field")
    elif m_desk.group(1) != version:
        errors.append(
            f"pkg/app_desktop/package.blood version ({m_desk.group(1)!r}) != version.json ({version!r})"
        )

    # 2. Android: android/app/build.gradle.kts (string-aware comment strip; reject any non-literal or extra assignments)
    gradle_raw = (root / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    gradle = strip_kotlin_comments(gradle_raw)
    vname_all = GRADLE_VNAME_ANY_RE.findall(gradle)
    vcode_all = GRADLE_VCODE_ANY_RE.findall(gradle)
    vnames = GRADLE_VNAME_RE.findall(gradle)
    vcodes = GRADLE_VCODE_RE.findall(gradle)
    if len(vname_all) != 1 or len(vnames) != 1:
        errors.append(
            f"android/app/build.gradle.kts: expected exactly 1 literal versionName assignment "
            f"(total={len(vname_all)}, literal={len(vnames)})"
        )
    elif vnames[0] != version:
        errors.append(
            f"android/app/build.gradle.kts versionName ({vnames[0]!r}) != version.json ({version!r})"
        )
    if len(vcode_all) != 1 or len(vcodes) != 1:
        errors.append(
            f"android/app/build.gradle.kts: expected exactly 1 literal versionCode assignment "
            f"(total={len(vcode_all)}, literal={len(vcodes)})"
        )
    elif vcodes[0] != build_number:
        errors.append(
            f"android/app/build.gradle.kts versionCode ({vcodes[0]}) != version.json build_number ({build_number})"
        )

    # 3. iOS: ios/Info.plist
    with (root / "ios/Info.plist").open("rb") as f:
        plist = plistlib.load(f)
    ios_short = str(plist.get("CFBundleShortVersionString", "")).strip()
    ios_build = str(plist.get("CFBundleVersion", "")).strip()
    if ios_short != version:
        errors.append(
            f"ios/Info.plist CFBundleShortVersionString ({ios_short!r}) != version.json ({version!r})"
        )
    if ios_build != build_number:
        errors.append(
            f"ios/Info.plist CFBundleVersion ({ios_build!r}) != version.json build_number ({build_number!r})"
        )

    # 4. Blood toolchain parity
    try:
        toolchain = check_workspace_blood(root, expected_blood)
    except ValueError as exc:
        errors.append(str(exc))
        toolchain = ""

    # 5. Optional Git tag validation (strict SemVer 2.0.0: vX.Y.Z or vX.Y.Z-<prerelease>)
    is_prerelease = False
    if tag:
        m_tag = TAG_RE.fullmatch(tag)
        if not m_tag:
            errors.append(
                f"Invalid SemVer release tag {tag!r}; expected vX.Y.Z or vX.Y.Z-<prerelease>"
            )
        else:
            tag_base, pre = m_tag.group(1), m_tag.group(2)
            if tag_base != version:
                errors.append(
                    f"Release tag {tag!r} base version ({tag_base!r}) != version.json ({version!r})"
                )
            is_prerelease = pre is not None

    if errors:
        raise ValueError("\n".join(errors))

    return {
        "version": version,
        "build_number": build_number,
        "toolchain": toolchain,
        "tag": tag,
        "is_prerelease": "true" if is_prerelease else "false",
    }


def run_self_tests() -> None:
    """Self-test SemVer tag validation and Gradle/iOS/Desktop parity checks."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "pkg/app_desktop").mkdir(parents=True)
        (root / "android/app").mkdir(parents=True)
        (root / "ios").mkdir(parents=True)

        (root / "version.json").write_text('{"version": "0.1.0", "build_number": 1}\n', encoding="utf-8")
        (root / "workspace.blood").write_text('Workspace {\n  toolchain: "0.0.30"\n}\n', encoding="utf-8")
        (root / "pkg/app_desktop/package.blood").write_text('Package {\n  version: "0.1.0"\n}\n', encoding="utf-8")
        (root / "android/app/build.gradle.kts").write_text(
            'defaultConfig {\n    versionCode = 1\n    versionName = "0.1.0"\n}\n',
            encoding="utf-8",
        )
        with (root / "ios/Info.plist").open("wb") as f:
            plistlib.dump({"CFBundleShortVersionString": "0.1.0", "CFBundleVersion": "1"}, f)

        # Valid tags
        assert check_all_versions(root=root, tag="v0.1.0", expected_blood="0.0.30")["is_prerelease"] == "false"
        assert check_all_versions(root=root, tag="v0.1.0-rc.1", expected_blood="0.0.30")["is_prerelease"] == "true"
        assert check_all_versions(root=root, tag="v0.1.0--foo", expected_blood="0.0.30")["is_prerelease"] == "true"
        assert check_all_versions(root=root, tag="v0.1.0-0a", expected_blood="0.0.30")["is_prerelease"] == "true"

        # Invalid SemVer / mismatched tags
        for bad_tag in ("v0.1.0-01", "v0.1.0-rc.01", "v01.1.0", "v0.2.0", "0.1.0", "v0.1.0-", "v0.1.0-rc..1"):
            try:
                check_all_versions(root=root, tag=bad_tag, expected_blood="0.0.30")
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected tag {bad_tag!r} to be rejected")

        # Partial Gradle expression must be rejected
        (root / "android/app/build.gradle.kts").write_text(
            'defaultConfig {\n    versionCode = 1 + 1\n    versionName = "0.1.0"\n}\n',
            encoding="utf-8",
        )
        try:
            check_all_versions(root=root, tag="v0.1.0", expected_blood="0.0.30")
        except ValueError:
            pass
        else:
            raise AssertionError("Expected non-literal Gradle versionCode expression to be rejected")

        # Block-commented Gradle assignment must be ignored (not falsely accepted)
        (root / "android/app/build.gradle.kts").write_text(
            'defaultConfig {\n    /*\n    versionCode = 1\n    versionName = "0.1.0"\n    */\n    versionCode = 2\n    versionName = "0.2.0"\n}\n',
            encoding="utf-8",
        )
        try:
            check_all_versions(root=root, tag="v0.1.0", expected_blood="0.0.30")
        except ValueError:
            pass
        else:
            raise AssertionError("Expected block-commented Gradle mismatch to be rejected")

        # Equality comparison (==) must NOT be treated as a duplicate assignment
        (root / "android/app/build.gradle.kts").write_text(
            'defaultConfig {\n    versionCode = 1\n    versionName = "0.1.0"\n    check(versionCode == 1)\n}\n',
            encoding="utf-8",
        )
        assert check_all_versions(root=root, tag="v0.1.0", expected_blood="0.0.30")["version"] == "0.1.0"

        # Duplicate / overridden Gradle assignments (regardless of RHS syntax or URLs in strings) must be rejected
        for bad_gradle in (
            'defaultConfig {\n    versionCode = 1\n    versionCode = 2\n    versionName = "0.1.0"\n}\n',
            'defaultConfig {\n    versionCode = 1\n    versionCode = 1 + 1\n    versionName = "0.1.0"\n}\n',
            'defaultConfig {\n    versionCode = 1\n    versionCode = 2;\n    versionName = "0.1.0"\n}\n',
            'defaultConfig {\n    versionCode = 1\n    versionName = "0.1.0"\n    versionName = "0.1.0" + "-dev"\n}\n',
            'defaultConfig {\n    versionCode = 1\n    versionName = "0.1.0"\n    val site = "https://example.org"; versionCode = 2\n}\n',
        ):
            (root / "android/app/build.gradle.kts").write_text(bad_gradle, encoding="utf-8")
            try:
                check_all_versions(root=root, tag="v0.1.0", expected_blood="0.0.30")
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected Gradle override to be rejected:\n{bad_gradle}")

    print("OK: check_release_versions.py self-tests passed")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="", help="Optional release tag (e.g. v0.1.0 or v0.1.0-rc.1)")
    parser.add_argument("--expected-blood", default="", help="Optional expected workspace.blood toolchain version")
    parser.add_argument("--github-output", type=Path, default=None, help="Write key=value outputs to GITHUB_OUTPUT")
    parser.add_argument("--self-test", action="store_true", help="Run built-in unit self-tests and exit")
    args = parser.parse_args(argv[1:])

    if args.self_test:
        run_self_tests()
        return 0

    try:
        info = check_all_versions(
            root=ROOT,
            tag=args.tag.strip(),
            expected_blood=args.expected_blood.strip() or None,
        )
    except ValueError as exc:
        for line in str(exc).splitlines():
            print(f"FAIL: {line}", file=sys.stderr)
        return 1

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8", newline="\n") as out:
            for k, v in info.items():
                out.write(f"{k}={v}\n")

    print(
        f"OK: version parity verified across Desktop, Android, and iOS "
        f"(version={info['version']}, build_number={info['build_number']}, "
        f"blood={info['toolchain']}, prerelease={info['is_prerelease']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
