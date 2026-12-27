#!/usr/bin/env bash
set -euo pipefail

# Render fresh pure-Blood TTF/SVG VRT frames, then encode a stepped-frame H.264 MP4 walkthrough.
blood test pkg/vrt_render

OUT_MP4="${1:-vrt-out/jchess_walkthrough.mp4}"
TMP_LIST="$(mktemp)"
trap 'rm -f "$TMP_LIST"' EXIT

# Ordered portrait walkthrough frames (normalized to 390x590 even dimensions for yuv420p H.264)
FRAMES=(
    "vrt-out/01_initial_regent_green.png"
    "vrt-out/02_selected_e2_legal_dots.png"
    "vrt-out/03_sicilian_pebble_walnut.png"
    "vrt-out/04_checkmate_vertex_slateblue.png"
    "vrt-out/05_promotion_picker_overlay.png"
    "vrt-out/07_analysis_aids_onlymove_threat.png"
    "vrt-out/08_system12_human_trap_maia2.png"
    "vrt-out/09_lc0_verbose_policy_visit_arrows.png"
    "vrt-out/11_masters_explorer_sheet.png"
    "vrt-out/12_ios_app_store_mit_view.png"
    "vrt-out/13_blood_theme_dark.png"
    "vrt-out/14_blood_theme_light.png"
    "vrt-out/15_appearance_sheet_blood_themes.png"
    "vrt-out/16_radiant_indigo_brilliant_scrubber.png"
    "vrt-out/17_blood_dark_fluid_checkmate_fx.png"
    "vrt-out/18_game_review_medals_accuracy_sheet.png"
)

for f in "${FRAMES[@]}"; do
    if [ -f "$f" ]; then
        printf "file '%s'\nduration 1.2\n" "$(realpath "$f")" >> "$TMP_LIST"
    fi
done
# Repeat final frame per ffmpeg concat demuxer spec
LAST_FRAME="$(tail -n 2 "$TMP_LIST" | head -n 1)"
printf "%s\n" "$LAST_FRAME" >> "$TMP_LIST"

ffmpeg -y -hide_banner -loglevel error \
    -f concat -safe 0 -i "$TMP_LIST" \
    -vf "scale=390:590:force_original_aspect_ratio=decrease,pad=390:590:(ow-iw)/2:(oh-ih)/2:color=#171819,fps=30" \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart \
    "$OUT_MP4"

ls -lh "$OUT_MP4"
