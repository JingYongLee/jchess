#!/usr/bin/env bash
set -euo pipefail

# Download exhaustive cross-platform VRT artifacts (Linux Vulkan + macOS Metal)
# from the latest GitHub Actions CI run so local Linux AI agents can inspect
# Android, iOS, macOS, and Desktop UI states adversarially without Apple hardware.
#
# Usage:
#   ./scripts/fetch_ci_vrt.sh [out_dir] [run_id]

OUT_DIR="${1:-/tmp/jchess-ci-vrt}"
RUN_ID="${2:-}"

if ! command -v gh >/dev/null 2>&1; then
  echo "ERROR: GitHub CLI (gh) is required to download CI VRT artifacts." >&2
  exit 1
fi

if [ -z "$RUN_ID" ]; then
  RUN_ID="$(gh run list --workflow ci.yml --branch main --limit 1 --json databaseId -q '.[0].databaseId')"
fi

if [ -z "$RUN_ID" ]; then
  echo "ERROR: No CI run found for workflow ci.yml on main." >&2
  exit 1
fi

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"

echo "Downloading CI VRT artifacts from run ${RUN_ID} into ${OUT_DIR}..."
gh run download "$RUN_ID" --name vrt-snapshots-linux --dir "${OUT_DIR}/linux" || true
gh run download "$RUN_ID" --name vrt-snapshots-macos --dir "${OUT_DIR}/macos" || true

echo "Downloaded VRT files:"
find "$OUT_DIR" -maxdepth 3 -name '*.png' | sort
