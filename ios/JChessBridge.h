#ifndef JCHESS_IOS_BRIDGE_H
#define JCHESS_IOS_BRIDGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t jchess_ios_abi_version(void);
uint64_t jchess_ios_local_engine_count(uint8_t sideload_flag);
uint64_t jchess_ios_open(const uint8_t *snapshot, size_t snapshot_len);
bool     jchess_ios_configure_paths(uint64_t handle, const uint8_t *db_path, size_t db_len, const uint8_t *openings_path, size_t openings_len);
uint32_t jchess_ios_event(uint64_t handle, uint32_t kind, uint32_t mods, int32_t a, int32_t b, uint64_t t_ns, bool reduce_motion);
bool     jchess_ios_set_insets(uint64_t handle, float top, float bottom, float left, float right, float ime_bottom);
bool     jchess_ios_apply_maia2_payload(uint64_t handle, const uint8_t *payload, size_t payload_len);
uint64_t jchess_ios_snapshot(uint64_t handle, uint8_t *out, size_t out_len);
bool     jchess_ios_close(uint64_t handle);

uint32_t    blood_last_trap_code(void);
const char *blood_last_trap_msg(void);

#ifdef __cplusplus
}
#endif

#endif // JCHESS_IOS_BRIDGE_H
