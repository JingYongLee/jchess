#!/usr/bin/env bash
set -euo pipefail

# Render fresh realistic-dimension VRT matrix, then encode a 390x844 narrative H.264 MP4 walkthrough.
rm -f vrt-out/*.png
blood test pkg/vrt_render

OUT_MP4="${1:-vrt-out/jchess_walkthrough.mp4}"
TMP_LIST="$(mktemp)"
trap 'rm -f "$TMP_LIST"' EXIT

# Ordered 390x844 mobile portrait user journey (cold launch -> import -> analysis -> sheets -> offline)
FRAMES=(
    "vrt-out/01_portrait_cold_launch_390x844.png"
    "vrt-out/02_portrait_import_fen_pgn_sheet_390x844.png"
    "vrt-out/03_portrait_midgame_multipv_movetape_390x844.png"
    "vrt-out/04_portrait_drag_legal_targets_390x844.png"
    "vrt-out/05_portrait_promotion_picker_390x844.png"
    "vrt-out/06_portrait_analysis_aids_system12_390x844.png"
    "vrt-out/07_portrait_engine_settings_sheet_390x844.png"
    "vrt-out/08_portrait_masters_explorer_sheet_390x844.png"
    "vrt-out/09_portrait_game_report_white_black_390x844.png"
    "vrt-out/10_portrait_appearance_blood_themes_390x844.png"
    "vrt-out/11_portrait_app_settings_sheet_390x844.png"
    "vrt-out/12_portrait_offline_error_state_390x844.png"
    "vrt-out/14_ios_light_mit_390x844.png"
)

for f in "${FRAMES[@]}"; do
    if [ -f "$f" ]; then
        printf "file '%s'\nduration 1.4\n" "$(realpath "$f")" >> "$TMP_LIST"
    fi
done
LAST_FRAME="$(tail -n 2 "$TMP_LIST" | head -n 1)"
printf "%s\n" "$LAST_FRAME" >> "$TMP_LIST"

ffmpeg -y -hide_banner -loglevel error \
    -f concat -safe 0 -i "$TMP_LIST" \
    -vf "scale=390:844:force_original_aspect_ratio=decrease,pad=390:844:(ow-iw)/2:(oh-ih)/2:color=#140B0D,fps=30" \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart \
    "$OUT_MP4"

ls -lh "$OUT_MP4"
ls -1 vrt-out/*.png | wc -l
