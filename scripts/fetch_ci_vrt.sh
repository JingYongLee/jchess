#!/usr/bin/env bash
set -euo pipefail

# Download exhaustive cross-platform VRT artifacts (Linux Vulkan + macOS Metal)
# from the latest completed GitHub Actions CI run on main.
#
# Usage:
#   ./scripts/fetch_ci_vrt.sh [out_dir] [run_id]

OUT_DIR="${1:-}"
RUN_ID="${2:-}"

if ! command -v gh >/dev/null 2>&1; then
  echo "ERROR: GitHub CLI (gh) is required to download CI VRT artifacts." >&2
  exit 1
fi

if [ -z "$RUN_ID" ]; then
  RUN_ID="$(gh run list --workflow ci.yml --branch main --status completed --limit 1 --json databaseId -q '.[0].databaseId')"
fi

if [ -z "$RUN_ID" ]; then
  echo "ERROR: No completed CI run found for workflow ci.yml on main." >&2
  exit 1
fi

STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/jchess-ci-vrt.XXXXXX")"
trap 'rm -rf "$STAGE_DIR"' EXIT

echo "Downloading CI VRT artifacts from completed run ${RUN_ID}..."
gh run download "$RUN_ID" --name vrt-snapshots-linux --dir "${STAGE_DIR}/linux" || true
gh run download "$RUN_ID" --name vrt-linux-desktop --dir "${STAGE_DIR}/linux-desktop" || true
gh run download "$RUN_ID" --name vrt-windows-desktop --dir "${STAGE_DIR}/windows-desktop" || true
gh run download "$RUN_ID" --name vrt-snapshots-macos --dir "${STAGE_DIR}/macos" || true
gh run download "$RUN_ID" --name vrt-android-emulator --dir "${STAGE_DIR}/android-emulator" || true
gh run download "$RUN_ID" --name ui-review-site --dir "${STAGE_DIR}/review-site" || true

if [ -n "$OUT_DIR" ]; then
  if [ -e "$OUT_DIR" ]; then
    echo "ERROR: Refusing to overwrite existing path: ${OUT_DIR}" >&2
    exit 1
  fi
  mkdir -p "$(dirname "$OUT_DIR")"
  mv "$STAGE_DIR" "$OUT_DIR"
  trap - EXIT
  FINAL_DIR="$OUT_DIR"
else
  trap - EXIT
  FINAL_DIR="$STAGE_DIR"
fi

echo "Downloaded VRT files into ${FINAL_DIR}:"
find "$FINAL_DIR" -maxdepth 3 -name '*.png' | sort
