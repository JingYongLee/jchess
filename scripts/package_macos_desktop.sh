#!/usr/bin/env bash
set -euo pipefail

# Shared macOS arm64 Desktop build, packaging, and real Metal renderer smoke gate.
# Used by both .github/workflows/ci.yml and .github/workflows/release.yml.
#
# Usage:
#   ./scripts/package_macos_desktop.sh [output_dir] [--smoke-out <dir>]

OUT_DIR="build/desktop"
SMOKE_OUT_DIR=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --smoke-out)
      SMOKE_OUT_DIR="${2:-}"
      if [ -z "$SMOKE_OUT_DIR" ]; then
        echo "FAIL: --smoke-out requires a directory argument" >&2
        exit 1
      fi
      shift 2
      ;;
    *)
      OUT_DIR="$1"
      shift
      ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/jchess-macos-pkg.XXXXXX")"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

STAGE_DIR="$WORK_DIR/pkg-macos"
VERIFY_DIR="$WORK_DIR/verify-unpack"

echo "=== 1. Build pkg/app_desktop (macOS arm64) & CoreBluetooth BLE bridge ==="
mkdir -p "$STAGE_DIR/scripts" "$STAGE_DIR/bin" "$OUT_DIR"
blood build pkg/app_desktop/ -o "$STAGE_DIR/jchess-desktop"

if ! command -v swiftc >/dev/null 2>&1; then
  echo "FAIL: swiftc is required to build macOS CoreBluetooth bridge (bin/jchess-ble-bridge)" >&2
  exit 1
fi
swiftc -O -whole-module-optimization \
  -target arm64-apple-macos13.0 \
  -framework Foundation -framework CoreBluetooth \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist \
  -Xlinker "$REPO_ROOT/native/macos_ble_bridge_Info.plist" \
  "$REPO_ROOT/native/macos_ble_bridge_core.swift" \
  "$REPO_ROOT/native/macos_ble_bridge.swift" \
  -o "$STAGE_DIR/bin/jchess-ble-bridge"
codesign --force --sign - --identifier io.github.jingyonglee.jchess.blebridge "$STAGE_DIR/bin/jchess-ble-bridge"

echo "=== 2. Stage tarball (jchess-desktop + assets + scripts + notices) ==="
cp -R assets "$STAGE_DIR/assets"
if [ -n "${JCHESS_SENTRY_DSN:-}" ]; then
  printf '%s\n' "$JCHESS_SENTRY_DSN" > "$STAGE_DIR/assets/sentry_dsn.txt"
fi
cp scripts/desktop_host_helper.py "$STAGE_DIR/scripts/"
cp LICENSE THIRD_PARTY_NOTICES.md "$STAGE_DIR/"

TARBALL="$OUT_DIR/jchess-macos-arm64.tar.gz"
tar -czf "$TARBALL" -C "$STAGE_DIR" .
(cd "$OUT_DIR" && shasum -a 256 jchess-macos-arm64.tar.gz | tee jchess-macos-arm64.tar.gz.sha256)

echo "=== 3. Unpack tarball into clean directory and run Metal headless smoke ==="
mkdir -p "$VERIFY_DIR"
tar -xzf "$TARBALL" -C "$VERIFY_DIR"

BIN="$VERIFY_DIR/jchess-desktop"
if [ ! -x "$BIN" ]; then
  echo "FAIL: unpacked tarball missing executable jchess-desktop" >&2
  exit 1
fi

BLE_BIN="$VERIFY_DIR/bin/jchess-ble-bridge"
if [ ! -x "$BLE_BIN" ]; then
  echo "FAIL: unpacked tarball missing executable bin/jchess-ble-bridge" >&2
  exit 1
fi
otool -L "$BLE_BIN" | grep -q 'CoreBluetooth.framework'
otool -L "$BLE_BIN" | grep -q 'Foundation.framework'
codesign --verify --strict "$BLE_BIN"
python3 - "$BLE_BIN" <<'PY'
import select, subprocess, sys, time

proc = subprocess.Popen(
    [sys.argv[1]],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)
assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
proc.stdin.write(b"CHECK_PREFLIGHT\n")
proc.stdin.flush()

lines = []
deadline = time.monotonic() + 8.0
got_preflight = False
while time.monotonic() < deadline:
    remaining = max(0.05, deadline - time.monotonic())
    ready, _, _ = select.select([proc.stdout], [], [], remaining)
    if not ready:
        if proc.poll() is not None:
            break
        continue
    raw = proc.stdout.readline()
    if not raw:
        break
    line = raw.decode("utf-8", errors="replace").strip()
    if line:
        lines.append(line)
        if line.startswith("BLE_PREFLIGHT|"):
            got_preflight = True
            break

try:
    proc.stdin.write(b"STOP\n")
    proc.stdin.flush()
    proc.stdin.close()
except BrokenPipeError:
    pass

try:
    rc = proc.wait(timeout=5)
except subprocess.TimeoutExpired:
    proc.kill()
    proc.wait()
    rc = -1

err = proc.stderr.read().decode("utf-8", errors="replace")
if rc != 0 or not got_preflight:
    sys.stderr.write(
        f"FAIL: macOS BLE bridge smoke failed (rc={rc}, lines={lines!r}, stderr={err!r})\n"
    )
    sys.exit(1)
print("OK: macOS BLE bridge smoke ->", next(ln for ln in lines if ln.startswith("BLE_PREFLIGHT|")))
PY

SMOKE_PNG="$VERIFY_DIR/smoke.png"
JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
JCHESS_DB_PATH="$VERIFY_DIR/smoke.db" \
JCHESS_ENGINE_PATH="" \
"$BIN" --headless-render "$SMOKE_PNG" --frames 3

if [ ! -s "$SMOKE_PNG" ]; then
  echo "FAIL: Metal smoke check did not produce rendered PNG at $SMOKE_PNG" >&2
  exit 1
fi

if [ -n "$SMOKE_OUT_DIR" ]; then
  mkdir -p "$SMOKE_OUT_DIR"
  SMOKE_OUT_ABS="$(cd "$SMOKE_OUT_DIR" && pwd)"
  cp "$SMOKE_PNG" "$SMOKE_OUT_ABS/smoke.png"
  echo "=== 4. Capture 6 curated macOS Desktop L2 golden PNGs (via temporary Dev binary) ==="
  VRT_BIN="$VERIFY_DIR/jchess-desktop-vrt"
  blood build app_desktop.dev.main -o "$VRT_BIN"
  for preset in analysis_dark analysis_light menu_sheet settings_dark play_setup engines_sheet; do
    JCHESS_VRT_STATE="$preset" \
    JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
    JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
    JCHESS_DB_PATH="$VERIFY_DIR/vrt_${preset}.db" \
    JCHESS_ENGINE_PATH="" \
    "$VRT_BIN" --headless-render "$SMOKE_OUT_ABS/${preset}.png" --frames 3
  done
  python3 "$REPO_ROOT/scripts/diff_ios_vrt.py" "$SMOKE_OUT_ABS" --platform macos-desktop --min-screens 7
fi

echo "=== 5. Run E2E smoke test on unpacked binary ==="
JCHESS_E2E_SMOKE=1 \
JCHESS_DEV_INVARIANTS=fail \
JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
JCHESS_DB_PATH="$VERIFY_DIR/e2e_smoke.db" \
JCHESS_ENGINE_PATH="" \
"$BIN"

echo "OK: macOS Desktop package verified -> $TARBALL"
