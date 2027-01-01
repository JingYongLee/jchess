#ifndef JCHESS_IOS_BRIDGE_H
#define JCHESS_IOS_BRIDGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Blood runtime thread registration & trap inspection
void        blood_thread_enter(void);
void        blood_thread_leave(void);
uint32_t    blood_last_trap_code(void);
const char *blood_last_trap_msg(void);

// Core JChess iOS ABI (mirrors @export("jchess_ios_*") in pkg/app_ios/src/app_ios.blood)
uint32_t jchess_ios_abi_version(void);
uint64_t jchess_ios_local_engine_count(uint8_t sideload_flag);
uint64_t jchess_ios_open(const uint8_t *snapshot, size_t snapshot_len);
bool     jchess_ios_configure_paths(
    uint64_t handle,
    const uint8_t *db_path, size_t db_len,
    const uint8_t *openings_path, size_t openings_len,
    const uint8_t *assets_dir, size_t assets_len
);
bool     jchess_ios_set_build_info(uint64_t handle, const uint8_t *payload, size_t payload_len);
uint32_t jchess_ios_event(
    uint64_t handle,
    uint32_t kind,
    uint32_t mods,
    int32_t a,
    int32_t b,
    uint64_t t_ns,
    bool reduce_motion,
    const uint8_t *text, size_t text_len
);
bool     jchess_ios_set_insets(uint64_t handle, float top, float bottom, float left, float right, float ime_bottom);
bool     jchess_ios_set_fold_window(
    uint64_t handle,
    uint64_t revision,
    float width_pt, float height_pt,
    float top, float bottom, float left, float right, float ime_bottom,
    uint8_t posture_code, uint8_t axis_code, uint8_t occlusion_code,
    float hinge_x, float hinge_y, float hinge_w, float hinge_h,
    uint64_t t_ns
);
bool     jchess_ios_apply_maia2_payload(uint64_t handle, const uint8_t *payload, size_t payload_len);
uint64_t jchess_ios_snapshot(uint64_t handle, uint8_t *out, size_t out_len);
uint64_t jchess_ios_peek_effect_len(uint64_t handle);
uint64_t jchess_ios_pop_effect(uint64_t handle, uint8_t *out, size_t out_len);
bool     jchess_ios_push_inbound(uint64_t handle, const uint8_t *payload, size_t payload_len);
bool     jchess_ios_flush_lifecycle(uint64_t handle);
bool     jchess_ios_resume_lifecycle(uint64_t handle);
bool     jchess_ios_close(uint64_t handle);

// Offline board PNG/GIF export (call blood_thread_enter() on background threads)
bool     jchess_ios_export_png_file(
    const uint8_t *fen, size_t fen_len,
    const uint8_t *theme_id, size_t theme_len,
    const uint8_t *piece_theme, size_t piece_len,
    bool flipped,
    const uint8_t *assets_dir, size_t assets_len,
    const uint8_t *out_path, size_t out_len
);
bool     jchess_ios_export_gif_file(
    const uint8_t *fens_csv, size_t fens_len,
    const uint8_t *theme_id, size_t theme_len,
    const uint8_t *piece_theme, size_t piece_len,
    bool flipped,
    const uint8_t *assets_dir, size_t assets_len,
    const uint8_t *out_path, size_t out_len
);

// Maia-2 ONNX tensor codec helpers (call blood_thread_enter() on background threads)
int64_t  jchess_ios_maia2_elo_category(uint32_t elo);
uint64_t jchess_ios_maia2_encode_board(const uint8_t *fen, size_t fen_len, float *out, size_t out_len);
uint64_t jchess_ios_maia2_decode_logits(
    const uint8_t *fen, size_t fen_len,
    uint32_t elo_self,
    const uint8_t *legal_csv, size_t legal_len,
    const float *logits, size_t logits_len,
    float value_raw,
    bool has_value,
    uint8_t *out, size_t out_len
);

// Maia-2 ONNX Runtime C-API bridge (Maia2OrtBridge.mm -> onnxruntime.xcframework)
bool     jchess_ios_ort_available(void);
void     jchess_ios_ort_close(void);
bool     jchess_ios_ort_infer(
    const char *model_path,
    const float *board_tensor,
    size_t board_len,
    int64_t self_cat,
    int64_t oppo_cat,
    float *out_logits,
    size_t out_logits_len,
    float *out_value,
    bool *out_has_value,
    char *err_buf,
    size_t err_cap
);

// Patricia 5.1 (MIT) static UCI C-ABI bridge (libjchess_patricia.a in JChessPatricia.xcframework)
int32_t  jchess_uci_start(const char *nnue_dir);
int32_t  jchess_uci_send(const char *line);
intptr_t jchess_uci_read(char *buf, size_t max_len);
void     jchess_uci_stop(void);
bool     jchess_uci_running(void);
intptr_t jchess_uci_last_fault(char *buf, size_t max_len);

#ifdef __cplusplus
}
#endif

#ifdef __OBJC__
#import "JChessSurfaceHost.h"
#endif

#endif // JCHESS_IOS_BRIDGE_H
