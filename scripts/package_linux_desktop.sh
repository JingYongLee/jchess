#!/usr/bin/env bash
set -euo pipefail

# Shared Linux x86_64 Desktop build, packaging, and real-renderer smoke gate.
# Used by both .github/workflows/ci.yml and .github/workflows/release.yml.
#
# Usage:
#   ./scripts/package_linux_desktop.sh [output_dir] [--smoke-out <dir>]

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

WGPU_VERSION="29.0.1.1"
WGPU_URL="https://github.com/gfx-rs/wgpu-native/releases/download/v${WGPU_VERSION}/wgpu-linux-x86_64-release.zip"
WGPU_SHA256="95a4d90c071005a98d03eab348beaa6b07e16eb00d1dcdb9f8348f75eb97ec5a"

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/jchess-linux-pkg.XXXXXX")"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

WGPU_ZIP="$WORK_DIR/wgpu-linux-x86_64-release.zip"
WGPU_DIR="$WORK_DIR/wgpu-native"
WRAPPER_CC="$WORK_DIR/wgpu-cc"
STAGE_DIR="$WORK_DIR/pkg-linux"
VERIFY_DIR="$WORK_DIR/verify-unpack"

echo "=== 1. Download & SHA-256 verify wgpu-native v${WGPU_VERSION} (Linux x86_64) ==="
curl --proto '=https' --tlsv1.2 -fsSL "$WGPU_URL" -o "$WGPU_ZIP"
echo "${WGPU_SHA256}  ${WGPU_ZIP}" | sha256sum -c -

mkdir -p "$WGPU_DIR"
unzip -q "$WGPU_ZIP" -d "$WGPU_DIR"
rm -f "$WGPU_ZIP"

WEBGPU_H="$WGPU_DIR/include/webgpu/webgpu.h"
WGPU_H="$WGPU_DIR/include/webgpu/wgpu.h"
WGPU_SO="$WGPU_DIR/lib/libwgpu_native.so"

for req in "$WEBGPU_H" "$WGPU_H" "$WGPU_SO"; do
  if [ ! -f "$req" ]; then
    echo "FAIL: expected wgpu-native file missing: $req" >&2
    exit 1
  fi
done

echo "=== 2. Install WebGPU headers to /usr/include/webgpu (Blood-accepted include path) ==="
if [ -w /usr/include ] || [ -w /usr/include/webgpu ]; then
  install -D -m 644 "$WEBGPU_H" /usr/include/webgpu/webgpu.h
  install -D -m 644 "$WGPU_H" /usr/include/webgpu/wgpu.h
elif command -v sudo >/dev/null 2>&1; then
  sudo install -D -m 644 "$WEBGPU_H" /usr/include/webgpu/webgpu.h
  sudo install -D -m 644 "$WGPU_H" /usr/include/webgpu/wgpu.h
else
  echo "FAIL: cannot install WebGPU headers into /usr/include/webgpu (no write permission or sudo)" >&2
  exit 1
fi

echo "=== 3. Build pkg/app_desktop with mandatory UI_LINUX_HAS_WGPU=1 and \$ORIGIN/lib RUNPATH ==="
BASE_CC="${BLOOD_CC:-}"
if [ -z "$BASE_CC" ]; then
  for cand in clang-23 clang-22 clang-21 clang-20 clang-19 clang cc; do
    if command -v "$cand" >/dev/null 2>&1; then
      BASE_CC="$(command -v "$cand")"
      break
    fi
  done
fi
if [ -z "$BASE_CC" ]; then
  echo "FAIL: no C compiler (clang-19+/clang/cc) found in PATH" >&2
  exit 1
fi
echo "Using C compiler: $BASE_CC ($("$BASE_CC" --version | head -n 1))"

cat > "$WRAPPER_CC" <<EOF
#!/usr/bin/env bash
set -euo pipefail
is_compile=0
for arg in "\$@"; do
  case "\$arg" in
    -c|-E|-S|-M|-MM)
      is_compile=1
      break
      ;;
  esac
done
if [ "\$is_compile" -eq 1 ]; then
  exec "${BASE_CC}" -DUI_LINUX_HAS_WGPU=1 "\$@"
else
  # Strip any toolchain-injected /usr/local/lib rpath so the shipped binary only searches \$ORIGIN/lib.
  link_args=()
  for arg in "\$@"; do
    case "\$arg" in
      -Wl,-rpath,/usr/local/lib|-Wl,-rpath=/usr/local/lib|-Wl,-rpath,/usr/local/lib64|-Wl,-rpath=/usr/local/lib64)
        continue
        ;;
    esac
    link_args+=("\$arg")
  done
  exec "${BASE_CC}" -DUI_LINUX_HAS_WGPU=1 -L"${WGPU_DIR}/lib" -Wl,-rpath,'\$ORIGIN/lib' -Wl,--enable-new-dtags -Wl,-z,relro,-z,now,-z,noexecstack "\${link_args[@]}"
fi
EOF
chmod +x "$WRAPPER_CC"

mkdir -p "$STAGE_DIR/lib" "$STAGE_DIR/bin" "$STAGE_DIR/scripts" "$OUT_DIR"
BLOOD_CC="$WRAPPER_CC" blood build pkg/app_desktop/ -o "$STAGE_DIR/jchess-desktop"

VRT_BIN=""
if [ -n "$SMOKE_OUT_DIR" ]; then
  echo "=== 3a. Build temporary Dev desktop binary for VRT presets (excluded from tarball) ==="
  BLOOD_CC="$WRAPPER_CC" blood build app_desktop.dev.main -o "$WORK_DIR/jchess-desktop-vrt"
fi

echo "=== 3b. Build native/bluez_ble_bridge.c (mandatory sd-bus BlueZ GATT helper) ==="
if [ ! -f "native/bluez_ble_bridge.c" ]; then
  echo "FAIL: native/bluez_ble_bridge.c is missing" >&2
  exit 1
fi
if ! command -v pkg-config >/dev/null 2>&1 || ! pkg-config --exists libsystemd; then
  echo "FAIL: libsystemd development files (pkg-config libsystemd) are required to build mandatory bin/jchess-ble-bridge; install libsystemd-dev" >&2
  exit 1
fi
# shellcheck disable=SC2046
"$BASE_CC" -std=c11 -O2 -D_FORTIFY_SOURCE=2 -fPIE -pie -fstack-protector-strong \
  -Wl,-z,relro,-z,now,-z,noexecstack -Wall -Wextra -Werror native/bluez_ble_bridge.c \
  $(pkg-config --cflags --libs libsystemd) -o "$STAGE_DIR/bin/jchess-ble-bridge"

echo "=== 4. Stage relocatable tarball (jchess-desktop + lib/libwgpu_native.so + assets + scripts + notices) ==="
install -m 755 "$WGPU_SO" "$STAGE_DIR/lib/libwgpu_native.so"
cp -R assets "$STAGE_DIR/assets"
if [ -n "${JCHESS_SENTRY_DSN:-}" ]; then
  printf '%s\n' "$JCHESS_SENTRY_DSN" > "$STAGE_DIR/assets/sentry_dsn.txt"
fi
cp scripts/desktop_host_helper.py "$STAGE_DIR/scripts/"
cp LICENSE THIRD_PARTY_NOTICES.md "$STAGE_DIR/"

TARBALL="$OUT_DIR/jchess-linux-x86_64.tar.gz"
tar -czf "$TARBALL" -C "$STAGE_DIR" .
(cd "$OUT_DIR" && sha256sum jchess-linux-x86_64.tar.gz | tee jchess-linux-x86_64.tar.gz.sha256)

# Remove build-time wgpu-native dir before unpacking so smoke check cannot resolve from it.
rm -rf "$WGPU_DIR" "$STAGE_DIR"

echo "=== 5. Unpack tarball into clean directory and verify bundled libwgpu_native.so linkage ==="
mkdir -p "$VERIFY_DIR"
tar -xzf "$TARBALL" -C "$VERIFY_DIR"

BIN="$VERIFY_DIR/jchess-desktop"
BUNDLED_SO="$VERIFY_DIR/lib/libwgpu_native.so"
BLE_BRIDGE="$VERIFY_DIR/bin/jchess-ble-bridge"

if [ ! -x "$BIN" ] || [ ! -f "$BUNDLED_SO" ] || [ ! -x "$BLE_BRIDGE" ]; then
  echo "FAIL: unpacked tarball missing jchess-desktop, lib/libwgpu_native.so, or mandatory bin/jchess-ble-bridge" >&2
  exit 1
fi

DYN_INFO="$(readelf -d "$BIN")"
echo "$DYN_INFO" | grep -E 'NEEDED|RUNPATH|RPATH' || true

if ! printf '%s\n' "$DYN_INFO" | grep -q 'libwgpu_native\.so'; then
  echo "FAIL: jchess-desktop is NOT linked against libwgpu_native.so" >&2
  exit 1
fi

# shellcheck disable=SC2016
if ! printf '%s\n' "$DYN_INFO" | grep -E 'RUNPATH|RPATH' | grep -q '\$ORIGIN/lib'; then
  echo "FAIL: jchess-desktop does not have relocatable \$ORIGIN/lib RUNPATH" >&2
  exit 1
fi

LDD_OUT="$(ldd "$BIN")"
echo "$LDD_OUT" | grep -E 'wgpu|not found' || true

if printf '%s\n' "$LDD_OUT" | grep -q 'not found'; then
  echo "FAIL: unpacked jchess-desktop has unresolved shared library dependencies" >&2
  echo "$LDD_OUT" >&2
  exit 1
fi

if ! printf '%s\n' "$LDD_OUT" | grep -F "libwgpu_native.so => ${BUNDLED_SO}" >/dev/null; then
  echo "FAIL: libwgpu_native.so did not resolve to bundled ${BUNDLED_SO}" >&2
  echo "$LDD_OUT" >&2
  exit 1
fi

echo "=== 5b. Verify ELF64 hardening (PIE, NX stack, full RELRO, exact \$ORIGIN/lib RUNPATH, zero RPATH) ==="
# shellcheck disable=SC2016
python3 "$REPO_ROOT/scripts/engine_build_lib.py" "$BIN" --check-hardening --expected-runpath '$ORIGIN/lib'
python3 "$REPO_ROOT/scripts/engine_build_lib.py" "$BLE_BRIDGE" --check-hardening

echo "=== 5c. Smoke-check unpacked bin/jchess-ble-bridge (CHECK_PREFLIGHT + STOP) ==="
BLE_LDD_OUT="$(ldd "$BLE_BRIDGE")"
if printf '%s\n' "$BLE_LDD_OUT" | grep -q 'not found'; then
  echo "FAIL: unpacked bin/jchess-ble-bridge has unresolved shared library dependencies" >&2
  echo "$BLE_LDD_OUT" >&2
  exit 1
fi
set +e
BLE_SMOKE_OUT="$(printf 'CHECK_PREFLIGHT\nSTOP\n' | timeout 10s "$BLE_BRIDGE" 2>&1)"
BLE_SMOKE_RC=$?
set -e
echo "$BLE_SMOKE_OUT"
if ! printf '%s\n' "$BLE_SMOKE_OUT" | grep -q '^BLE_PREFLIGHT|'; then
  echo "FAIL: unpacked bin/jchess-ble-bridge did not emit BLE_PREFLIGHT| on CHECK_PREFLIGHT/STOP smoke (rc=$BLE_SMOKE_RC)" >&2
  exit 1
fi
if [ "$BLE_SMOKE_RC" -ne 0 ]; then
  if [ "$BLE_SMOKE_RC" -ne 1 ] || ! printf '%s\n' "$BLE_SMOKE_OUT" | grep -q '^BLE_PREFLIGHT|System D-Bus unavailable'; then
    echo "FAIL: unpacked bin/jchess-ble-bridge exited unexpectedly with status $BLE_SMOKE_RC" >&2
    exit 1
  fi
fi

echo "=== 6. Real-renderer smoke check (Mesa software Vulkan lavapipe + wgpu-native) ==="
LVP_ICD="$(find /usr/share/vulkan/icd.d /etc/vulkan/icd.d -name 'lvp_icd*.json' 2>/dev/null | head -n 1 || true)"
if [ -z "$LVP_ICD" ]; then
  echo "FAIL: Mesa software Vulkan driver (lvp_icd*.json) not found; install mesa-vulkan-drivers" >&2
  exit 1
fi

SMOKE_PNG="$VERIFY_DIR/smoke.png"
SMOKE_LOG="$VERIFY_DIR/smoke.log"
ISOLATED_HOME="$WORK_DIR/smoke-home"
mkdir -p "$ISOLATED_HOME/.config" "$ISOLATED_HOME/.local/share" "$ISOLATED_HOME/.cache" "$WORK_DIR/other-cwd"
set +e
(
  cd "$WORK_DIR/other-cwd"
  env -u LD_LIBRARY_PATH \
  HOME="$ISOLATED_HOME" \
  XDG_CONFIG_HOME="$ISOLATED_HOME/.config" \
  XDG_DATA_HOME="$ISOLATED_HOME/.local/share" \
  XDG_CACHE_HOME="$ISOLATED_HOME/.cache" \
  VK_ICD_FILENAMES="$LVP_ICD" \
  JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
  JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
  JCHESS_DB_PATH="$VERIFY_DIR/smoke.db" \
  JCHESS_ENGINE_PATH="" \
  timeout 60s "$BIN" --headless-render "$SMOKE_PNG" --frames 2
) >"$SMOKE_LOG" 2>&1
SMOKE_RC=$?
set -e

cat "$SMOKE_LOG"
if [ "$SMOKE_RC" -ne 0 ]; then
  echo "FAIL: unpacked jchess-desktop headless renderer smoke exited with status $SMOKE_RC" >&2
  exit 1
fi

if grep -q 'built without the wgpu-native' "$SMOKE_LOG"; then
  echo "FAIL: binary reported missing wgpu-native renderer" >&2
  exit 1
fi

if ! grep -q 'wgpu-native Vulkan' "$SMOKE_LOG"; then
  echo "FAIL: smoke output did not confirm wgpu-native Vulkan renderer execution" >&2
  exit 1
fi

if [ ! -s "$SMOKE_PNG" ]; then
  echo "FAIL: smoke check did not produce rendered PNG at $SMOKE_PNG" >&2
  exit 1
fi
if [ -n "$SMOKE_OUT_DIR" ]; then
  mkdir -p "$SMOKE_OUT_DIR"
  SMOKE_OUT_ABS="$(cd "$SMOKE_OUT_DIR" && pwd)"
  cp "$SMOKE_PNG" "$SMOKE_OUT_ABS/smoke.png"
  cp "$WORK_DIR/jchess-desktop-vrt" "$VERIFY_DIR/jchess-desktop-vrt"
  VRT_BIN="$VERIFY_DIR/jchess-desktop-vrt"
  echo "=== 6b. Capture 6 curated Linux Desktop L2 golden PNGs ==="
  for preset in analysis_dark analysis_light menu_sheet settings_dark play_setup engines_sheet; do
    (
      cd "$WORK_DIR/other-cwd"
      env -u LD_LIBRARY_PATH \
      HOME="$ISOLATED_HOME" \
      XDG_CONFIG_HOME="$ISOLATED_HOME/.config" \
      XDG_DATA_HOME="$ISOLATED_HOME/.local/share" \
      XDG_CACHE_HOME="$ISOLATED_HOME/.cache" \
      VK_ICD_FILENAMES="$LVP_ICD" \
      JCHESS_VRT_STATE="$preset" \
      JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
      JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
      JCHESS_DB_PATH="$VERIFY_DIR/vrt_${preset}.db" \
      JCHESS_ENGINE_PATH="" \
      timeout 60s "$VRT_BIN" --headless-render "$SMOKE_OUT_ABS/${preset}.png" --frames 3
    ) >/dev/null 2>&1
  done
  python3 "$REPO_ROOT/scripts/diff_ios_vrt.py" "$SMOKE_OUT_ABS" --platform linux-desktop --min-screens 7
fi

python3 - "$SMOKE_PNG" <<'PY'
import struct
import sys
import zlib
from pathlib import Path

p = Path(sys.argv[1])
data = p.read_bytes()
if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 33:
    raise SystemExit(f"FAIL: {p} is not a valid PNG")
ihdr_len, ihdr_tag = struct.unpack_from(">I4s", data, 8)
if ihdr_tag != b"IHDR" or ihdr_len != 13:
    raise SystemExit(f"FAIL: {p} missing valid IHDR chunk")
w, h = struct.unpack_from(">II", data, 16)
ihdr_crc_actual = zlib.crc32(data[12 : 16 + ihdr_len]) & 0xFFFFFFFF
ihdr_crc_expect, = struct.unpack_from(">I", data, 16 + ihdr_len)
if ihdr_crc_actual != ihdr_crc_expect:
    raise SystemExit(f"FAIL: {p} IHDR CRC32 mismatch")
if w < 640 or h < 480 or len(data) < 10_000:
    raise SystemExit(f"FAIL: rendered PNG too small ({w}x{h}, {len(data)} bytes)")
print(f"OK: rendered real wgpu-native frame ({w}x{h}, {len(data)} bytes PNG, valid IHDR CRC)")
PY

echo "=== 7. Interactive real-binary E2E smoke scenario (different CWD, resize, 1. e4, modal, invariants) ==="
E2E_LOG="$VERIFY_DIR/e2e_smoke.log"
set +e
(
  cd "$WORK_DIR/other-cwd"
  env -u LD_LIBRARY_PATH \
  HOME="$ISOLATED_HOME" \
  XDG_CONFIG_HOME="$ISOLATED_HOME/.config" \
  XDG_DATA_HOME="$ISOLATED_HOME/.local/share" \
  XDG_CACHE_HOME="$ISOLATED_HOME/.cache" \
  VK_ICD_FILENAMES="$LVP_ICD" \
  JCHESS_E2E_SMOKE=1 \
  JCHESS_DEV_INVARIANTS=fail \
  JCHESS_ASSETS_DIR="$VERIFY_DIR/assets" \
  JCHESS_OPENINGS_PATH="$VERIFY_DIR/assets/openings/names.tsv" \
  JCHESS_DB_PATH="$VERIFY_DIR/e2e_smoke.db" \
  JCHESS_ENGINE_PATH="" \
  timeout 60s "$BIN"
) >"$E2E_LOG" 2>&1
E2E_RC=$?
set -e

cat "$E2E_LOG"
if [ "$E2E_RC" -ne 0 ] || ! grep -q 'E2E_SMOKE_OK' "$E2E_LOG"; then
  echo "FAIL: unpacked jchess-desktop interactive E2E smoke failed (rc=$E2E_RC)" >&2
  exit 1
fi

echo "=== Linux desktop packaging & real-renderer smoke gate PASSED ==="
