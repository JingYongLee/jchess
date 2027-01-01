#!/bin/sh
# JChess Desktop Installer & Atomic Upgrader (Linux x86_64 & Apple Silicon macOS)
# POSIX sh, zero eval, strict HTTPS + SHA256SUMS.txt verification, bounded Python 3 extraction.
# Exit codes:
#   0  - Success (or already up-to-date on --check)
#   1  - Operational / network / verification / extraction error
#   2  - Usage / invalid arguments
#   3  - Unsupported OS / architecture / environment
#   4  - No published GitHub Release available yet (pre-v0.1.0)
#   10 - Update available (--check)

set -eu
umask 077

REPO_OWNER="JingYongLee"
REPO_NAME="jchess"
API_BASE="https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}"
WEB_BASE="https://github.com/${REPO_OWNER}/${REPO_NAME}"

ACTION="install"
REQ_VERSION=""
PREFIX="${HOME:-}/.local"
DRY_RUN=0
TMP_DIR=""

cleanup() {
  if [ -n "${TMP_DIR}" ] && [ -d "${TMP_DIR}" ]; then
    rm -rf "${TMP_DIR}"
  fi
}
trap cleanup EXIT INT TERM HUP

usage() {
  cat <<'EOF'
JChess Desktop Installer & Upgrader

Usage:
  sh install.sh [options]

Options:
  --upgrade          Install or atomically upgrade to the latest stable release (default)
  --version <ver>    Install a specific release tag (e.g. v0.1.0 or 0.1.0)
  --prefix <dir>     Install prefix (default: $HOME/.local)
  --check            Check whether an update is available (exits 0=current, 10=update, 4=no release)
  --uninstall        Remove managed JChess installation (preserves user database & weights)
  --dry-run          Print planned actions without writing files
  --help, -h         Show this help text

Requirements:
  - curl (HTTPS / TLS 1.2+)
  - python3 (used for SHA-256 verification, bounded tar extraction, and atomic pointer swap)

Supported platforms:
  - Linux x86_64 (Vulkan + Wayland/X11)
  - macOS arm64 / Apple Silicon (Metal; CLI launcher)
  - Windows x86_64 (Preview): portable .zip on GitHub Releases (install.sh is POSIX-only)
  - Google Play, Apple App Store: Coming Soon
EOF
}

die() {
  code="$1"
  shift
  printf 'jchess install: %s\n' "$*" >&2
  exit "${code}"
}

has_ctrl_chars() {
  printf '%s' "$1" | LC_ALL=C grep -q '[[:cntrl:]]'
}

set_action() {
  new_act="$1"
  if [ "${ACTION}" != "install" ] && [ "${ACTION}" != "${new_act}" ]; then
    die 2 "conflicting actions: --${ACTION} and --${new_act}"
  fi
  ACTION="${new_act}"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --help|-h)
      usage
      exit 0
      ;;
    --upgrade)
      set_action "upgrade"
      shift
      ;;
    --check)
      set_action "check"
      shift
      ;;
    --uninstall)
      set_action "uninstall"
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --version)
      [ "$#" -ge 2 ] || die 2 "--version requires an argument"
      REQ_VERSION="$2"
      shift 2
      ;;
    --prefix)
      [ "$#" -ge 2 ] || die 2 "--prefix requires an argument"
      PREFIX="$2"
      shift 2
      ;;
    *)
      die 2 "unknown option: $1 (try --help)"
      ;;
  esac
done

if [ -z "${PREFIX}" ] || has_ctrl_chars "${PREFIX}"; then
  die 2 "invalid --prefix path"
fi
case "${PREFIX}" in
  /|/usr|/usr/local|/bin|/sbin|/lib|/etc|/var|/tmp)
    die 2 "refusing unsafe --prefix: ${PREFIX}"
    ;;
esac

if [ -n "${REQ_VERSION}" ]; then
  if has_ctrl_chars "${REQ_VERSION}"; then
    die 2 "invalid --version value"
  fi
  case "${REQ_VERSION}" in
    v*) : ;;
    *) REQ_VERSION="v${REQ_VERSION}" ;;
  esac
  if ! printf '%s\n' "${REQ_VERSION}" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
    die 2 "invalid --version '${REQ_VERSION}' (expected vX.Y.Z)"
  fi
fi

# Local offline uninstall does not require network or OS release mapping
if [ "${ACTION}" = "uninstall" ]; then
  BIN_PATH="${PREFIX}/bin/jchess"
  LIB_DIR="${PREFIX}/lib/jchess"
  DESKTOP_PATH="${XDG_DATA_HOME:-${HOME}/.local/share}/applications/jchess.desktop"
  ICON_PATH="${XDG_DATA_HOME:-${HOME}/.local/share}/icons/hicolor/scalable/apps/jchess.svg"
  if [ "${DRY_RUN}" -eq 1 ]; then
    printf 'dry-run: would remove %s, %s (preserving user data in %s/jchess)\n' \
      "${BIN_PATH}" "${LIB_DIR}" "${XDG_DATA_HOME:-${HOME}/.local/share}"
    exit 0
  fi
  if [ -f "${BIN_PATH}" ] && grep -q 'JCHESS_MANAGED_LAUNCHER=1' "${BIN_PATH}" 2>/dev/null; then
    rm -f "${BIN_PATH}"
  fi
  if [ -d "${LIB_DIR}" ] && [ -f "${LIB_DIR}/.managed" ]; then
    rm -rf "${LIB_DIR}"
  fi
  if [ -f "${DESKTOP_PATH}" ] && grep -q 'X-JChess-Managed=true' "${DESKTOP_PATH}" 2>/dev/null; then
    rm -f "${DESKTOP_PATH}"
  fi
  if [ -f "${ICON_PATH}" ] && [ -f "${LIB_DIR}/.managed-icon" ]; then
    rm -f "${ICON_PATH}"
  fi
  printf 'JChess uninstalled from %s (user database & downloaded weights preserved).\n' "${PREFIX}"
  exit 0
fi

# Detect OS & architecture (Termux/Android checked BEFORE Linux)
if [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux" ]; then
  die 3 "Android / Termux is not supported by install.sh; install the Android arm64 APK instead."
fi

OS_RAW="$(uname -s 2>/dev/null || printf 'unknown')"
ARCH_RAW="$(uname -m 2>/dev/null || printf 'unknown')"

ASSET_NAME=""
PLATFORM_KIND=""
case "${OS_RAW}" in
  MINGW*|MSYS*|CYGWIN*)
    die 3 "install.sh is POSIX-only; for Windows x86_64 Preview, download the portable jchess-windows-x86_64.zip from ${WEB_BASE}/releases."
    ;;
  Linux)
    if [ "${ARCH_RAW}" = "x86_64" ]; then
      ASSET_NAME="jchess-linux-x86_64.tar.gz"
      PLATFORM_KIND="linux"
    else
      die 3 "Unsupported Linux architecture '${ARCH_RAW}' (only x86_64 is currently packaged)."
    fi
    ;;
  Darwin)
    if [ "${ARCH_RAW}" = "arm64" ]; then
      ASSET_NAME="jchess-macos-arm64.tar.gz"
      PLATFORM_KIND="macos"
    elif [ "${ARCH_RAW}" = "x86_64" ]; then
      if [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || printf '0')" = "1" ]; then
        die 3 "Running under Rosetta x86_64 on Apple Silicon; re-run with: arch -arm64 sh install.sh"
      fi
      die 3 "Intel macOS (x86_64) is not supported (only Apple Silicon arm64 is packaged)."
    else
      die 3 "Unsupported macOS architecture '${ARCH_RAW}'."
    fi
    ;;
  *)
    die 3 "Unsupported operating system '${OS_RAW}'."
    ;;
esac

command -v curl >/dev/null 2>&1 || die 1 "required tool 'curl' not found in PATH"
command -v python3 >/dev/null 2>&1 || die 1 "required tool 'python3' not found in PATH"

# Resolve release metadata BEFORE creating any temp/prefix/data/lock files
if [ -n "${REQ_VERSION}" ]; then
  META_URL="${API_BASE}/releases/tags/${REQ_VERSION}"
else
  META_URL="${API_BASE}/releases/latest"
fi

META_RESP="$(curl -q -sS --proto '=https' --proto-redir '=https' --tlsv1.2 \
  --connect-timeout 15 --max-time 30 --max-redirs 5 \
  -H 'Accept: application/vnd.github+json' \
  -H 'User-Agent: jchess-installer/1' \
  -w '\n%{http_code}' "${META_URL}" 2>&1)" || die 1 "failed to query GitHub Releases (${META_URL})"

HTTP_CODE="$(printf '%s\n' "${META_RESP}" | tail -n 1)"
META_BODY="$(printf '%s\n' "${META_RESP}" | sed '$d')"

if [ "${HTTP_CODE}" = "404" ]; then
  if [ -n "${REQ_VERSION}" ]; then
    die 4 "release '${REQ_VERSION}' was not found on ${WEB_BASE}/releases (no files written)."
  else
    die 4 "no published GitHub Release exists yet (pre-v0.1.0; see ${WEB_BASE}/releases). No files written."
  fi
fi
if [ "${HTTP_CODE}" != "200" ]; then
  die 1 "unexpected HTTP ${HTTP_CODE} from ${META_URL}"
fi

# Parse tag_name and verify both asset + SHA256SUMS.txt exist in the release JSON
RESOLVED_TAG="$(printf '%s' "${META_BODY}" | python3 -c '
import json, re, sys
data = json.load(sys.stdin)
if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
    sys.exit(4)
tag = str(data.get("tag_name", ""))
if not re.match(r"^v[0-9]+\.[0-9]+\.[0-9]+$", tag):
    sys.exit(1)
names = {str(a.get("name", "")) for a in data.get("assets", []) if isinstance(a, dict)}
asset = sys.argv[1]
if asset not in names or "SHA256SUMS.txt" not in names:
    sys.exit(5)
print(tag)
' "${ASSET_NAME}")" || {
  rc="$?"
  if [ "${rc}" -eq 4 ]; then
    die 4 "no stable GitHub Release published yet (no files written)."
  elif [ "${rc}" -eq 5 ]; then
    die 1 "release metadata is missing required '${ASSET_NAME}' or 'SHA256SUMS.txt'."
  else
    die 1 "invalid release metadata returned by GitHub API."
  fi
}

INSTALLED_TAG=""
if [ -f "${PREFIX}/lib/jchess/current/.version" ]; then
  INSTALLED_TAG="$(cat "${PREFIX}/lib/jchess/current/.version" 2>/dev/null || true)"
fi

if [ "${ACTION}" = "check" ]; then
  if [ -z "${INSTALLED_TAG}" ]; then
    printf 'Not installed. Latest stable release: %s\n' "${RESOLVED_TAG}"
    exit 10
  elif [ "${INSTALLED_TAG}" = "${RESOLVED_TAG}" ]; then
    printf 'Up to date: jchess %s\n' "${INSTALLED_TAG}"
    exit 0
  else
    printf 'Update available: %s -> %s\n' "${INSTALLED_TAG}" "${RESOLVED_TAG}"
    exit 10
  fi
fi

SUMS_URL="${WEB_BASE}/releases/download/${RESOLVED_TAG}/SHA256SUMS.txt"
TAR_URL="${WEB_BASE}/releases/download/${RESOLVED_TAG}/${ASSET_NAME}"

if [ "${DRY_RUN}" -eq 1 ]; then
  printf 'dry-run: platform=%s tag=%s prefix=%s\n' "${PLATFORM_KIND}" "${RESOLVED_TAG}" "${PREFIX}"
  printf 'dry-run: would verify %s and install %s\n' "${SUMS_URL}" "${TAR_URL}"
  exit 0
fi

TMP_DIR="$(mktemp -d)"

curl -q -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 \
  --connect-timeout 15 --max-time 60 --max-redirs 5 --max-filesize 1048576 \
  -o "${TMP_DIR}/SHA256SUMS.txt" "${SUMS_URL}" || die 1 "failed to download SHA256SUMS.txt"

curl -q -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 \
  --connect-timeout 15 --max-time 300 --max-redirs 5 --max-filesize 268435456 \
  -o "${TMP_DIR}/${ASSET_NAME}" "${TAR_URL}" || die 1 "failed to download ${ASSET_NAME}"

# Verify SHA256SUMS.txt, acquire lock, safely extract into immutable versioned dir,
# write launcher wrapper, and atomically swap `current` symlink via os.replace.
python3 - "${TMP_DIR}/SHA256SUMS.txt" "${TMP_DIR}/${ASSET_NAME}" "${ASSET_NAME}" "${RESOLVED_TAG}" "${PREFIX}" "${PLATFORM_KIND}" <<'PYEOF'
import fcntl
import hashlib
import os
import re
import shutil
import stat
import sys
import tarfile
from pathlib import Path

sums_path = Path(sys.argv[1])
tar_path = Path(sys.argv[2])
asset_name = sys.argv[3]
tag = sys.argv[4]
prefix = Path(sys.argv[5]).expanduser().resolve()
platform_kind = sys.argv[6]

# 1. Strict SHA256SUMS.txt parsing through EOF
matches = []
for lineno, line in enumerate(sums_path.read_text(encoding="utf-8").splitlines(), start=1):
    if not line.strip():
        continue
    m = re.match(r"^([0-9a-fA-F]{64})  ([^\x00-\x1f/\\]+)$", line)
    if not m:
        raise SystemExit(f"jchess install: malformed SHA256SUMS.txt line {lineno}")
    digest, fname = m.group(1).lower(), m.group(2)
    if fname == asset_name:
        matches.append(digest)

if len(matches) != 1:
    raise SystemExit(f"jchess install: expected exactly 1 SHA256SUMS.txt entry for {asset_name}, found {len(matches)}")
expected_sha = matches[0]

h = hashlib.sha256()
with tar_path.open("rb") as fh:
    while True:
        chunk = fh.read(65536)
        if not chunk:
            break
        h.update(chunk)
actual_sha = h.hexdigest()
if actual_sha != expected_sha:
    raise SystemExit(f"jchess install: SHA-256 mismatch for {asset_name} (expected {expected_sha}, got {actual_sha})")

# 2. Acquire exclusive lock on prefix/lib/jchess/.install.lock
lib_dir = prefix / "lib" / "jchess"
versions_dir = lib_dir / "versions"
bin_dir = prefix / "bin"
versions_dir.mkdir(parents=True, exist_ok=True)
bin_dir.mkdir(parents=True, exist_ok=True)
(lib_dir / ".managed").write_text("1\n", encoding="utf-8")

lock_fh = (lib_dir / ".install.lock").open("w", encoding="utf-8")
fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)

target_dir = versions_dir / f"{tag}-{actual_sha[:12]}"
stage_dir = versions_dir / f".stage-{tag}-{os.getpid()}"
if stage_dir.exists():
    shutil.rmtree(stage_dir)

MAX_MEMBERS = 512
MAX_TOTAL_BYTES = 512 * 1024 * 1024

try:
    stage_dir.mkdir(parents=True, exist_ok=True)
    seen_lower = set()
    total_written = 0

    with tarfile.open(tar_path, "r:gz") as tf:
        members = tf.getmembers()
        if len(members) > MAX_MEMBERS:
            raise SystemExit("jchess install: archive exceeds member limit")
        for m in members:
            raw_name = m.name
            if raw_name in (".", "./"):
                continue
            if raw_name.startswith("./"):
                norm = raw_name[2:]
            else:
                norm = raw_name
            norm = norm.rstrip("/")
            if not norm:
                continue
            if norm.startswith("/") or "\\" in norm or any(ord(c) < 32 for c in norm):
                raise SystemExit(f"jchess install: unsafe tar member path: {raw_name!r}")
            parts = norm.split("/")
            if any(p in ("", ".", "..") for p in parts):
                raise SystemExit(f"jchess install: path traversal in tar member: {raw_name!r}")
            low = norm.lower()
            if low in seen_lower:
                raise SystemExit(f"jchess install: duplicate or case-colliding tar member: {norm}")
            seen_lower.add(low)

            dst = stage_dir / norm
            if m.isdir():
                dst.mkdir(parents=True, exist_ok=True)
                os.chmod(dst, 0o755)
            elif m.isreg():
                if m.size < 0 or m.size > MAX_TOTAL_BYTES:
                    raise SystemExit(f"jchess install: oversized tar member: {norm}")
                dst.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(m)
                if src_f is None:
                    raise SystemExit(f"jchess install: unreadable tar member: {norm}")
                with dst.open("wb") as out_f:
                    while True:
                        buf = src_f.read(65536)
                        if not buf:
                            break
                        total_written += len(buf)
                        if total_written > MAX_TOTAL_BYTES:
                            raise SystemExit("jchess install: archive exceeds expanded size limit")
                        out_f.write(buf)
                is_exec = bool(m.mode & 0o111) or norm in ("jchess-desktop", "bin/jchess-ble-bridge")
                os.chmod(dst, 0o755 if is_exec else 0o644)
            else:
                raise SystemExit(f"jchess install: disallowed non-regular tar member (symlink/device/fifo): {raw_name!r}")

    if not (stage_dir / "jchess-desktop").is_file():
        raise SystemExit("jchess install: extracted archive missing required jchess-desktop binary")
    (stage_dir / ".version").write_text(tag + "\n", encoding="utf-8")

    # Move stage into immutable target_dir (if target_dir already exists from identical digest, keep it)
    if target_dir.exists():
        shutil.rmtree(stage_dir)
    else:
        os.replace(stage_dir, target_dir)

    # Write stable launcher wrapper pointing through `current`, resolving physical path once
    launcher_tmp = bin_dir / f".jchess.tmp.{os.getpid()}"
    launcher_script = f"""#!/bin/sh
# JCHESS_MANAGED_LAUNCHER=1
set -eu
CURR="{lib_dir}/current"
PHYS="$(cd "${{CURR}}" 2>/dev/null && pwd -P)" || {{
  printf 'jchess: installation missing at %s\\n' "${{CURR}}" >&2
  exit 1
}}
DATA_BASE="${{XDG_DATA_HOME:-}}"
case "${{DATA_BASE}}" in
  /*) : ;;
  *) DATA_BASE="${{HOME}}/.local/share" ;;
esac
DATA_DIR="${{DATA_BASE}}/jchess"
mkdir -p "${{DATA_DIR}}"
chmod 700 "${{DATA_DIR}}" 2>/dev/null || true
export JCHESS_DB_PATH="${{JCHESS_DB_PATH:-${{DATA_DIR}}/jchess_state.db}}"
export JCHESS_ASSETS_DIR="${{JCHESS_ASSETS_DIR:-${{PHYS}}/assets}}"
export JCHESS_OPENINGS_PATH="${{JCHESS_OPENINGS_PATH:-${{PHYS}}/assets/openings/names.tsv}}"
export JCHESS_HELPER_PATH="${{JCHESS_HELPER_PATH:-${{PHYS}}/scripts/desktop_host_helper.py}}"
exec "${{PHYS}}/jchess-desktop" "$@"
"""
    launcher_tmp.write_text(launcher_script, encoding="utf-8")
    os.chmod(launcher_tmp, 0o755)
    os.replace(launcher_tmp, bin_dir / "jchess")

    # Atomic symlink replacement of lib/jchess/current -> versions/<tag>-<sha12>
    link_tmp = lib_dir / f".current.tmp.{os.getpid()}"
    if link_tmp.exists() or link_tmp.is_symlink():
        link_tmp.unlink()
    os.symlink(str(target_dir), str(link_tmp))
    os.replace(link_tmp, lib_dir / "current")

    print(f"Installed jchess {tag} -> {bin_dir / 'jchess'}")
    if platform_kind == "macos":
        print("macOS note: binaries are currently unsigned. If Gatekeeper blocks first launch, see:")
        print("  https://support.apple.com/en-us/102445")
finally:
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    lock_fh.close()
PYEOF
