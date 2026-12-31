#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Include JChess's own engine_jni.c directly under ASan/UBSan with host JNI stubs.
#include "engine_jni.c"

// Host test stubs for Blood-exported symbols referenced by JNI entry points in engine_jni.c.
int32_t blood_thread_enter(void) { return 0; }
bool jchess_export_png_file(
    const uint8_t *a, size_t b, const uint8_t *c, size_t d,
    const uint8_t *e, size_t f, bool g, const uint8_t *h, size_t i,
    const uint8_t *j, size_t k) {
    (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k;
    return false;
}
bool jchess_export_gif_file(
    const uint8_t *a, size_t b, const uint8_t *c, size_t d,
    const uint8_t *e, size_t f, bool g, const uint8_t *h, size_t i,
    const uint8_t *j, size_t k) {
    (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k;
    return false;
}
int64_t jchess_maia2_elo_category(uint32_t elo) { (void)elo; return 0LL; }
uint64_t jchess_maia2_encode_board(const uint8_t *a, size_t b, float *c, size_t d) {
    (void)a; (void)b; (void)c; (void)d;
    return 0uLL;
}
uint64_t jchess_maia2_decode_logits(
    const uint8_t *a, size_t b, uint32_t c, const uint8_t *d, size_t e,
    const float *f, size_t g, float h, bool i, uint8_t *j, size_t k) {
    (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k;
    return 0uLL;
}

int main(void) {
    // 1. Engine command queue push/pop FIFO roundtrip
    const char *cmd1 = "uci";
    const char *cmd2 = "isready";
    assert(jchess_engine_push_cmd((const uint8_t *)cmd1, (uint64_t)strlen(cmd1)) == 1uLL);
    assert(jchess_engine_push_cmd((const uint8_t *)cmd2, (uint64_t)strlen(cmd2)) == 1uLL);

    uint8_t buf[128];
    size_t n1 = queue_pop(&g_stdin_q, buf, sizeof(buf));
    assert(n1 == strlen(cmd1));
    assert(memcmp(buf, cmd1, n1) == 0);

    size_t n2 = queue_pop(&g_stdin_q, buf, sizeof(buf));
    assert(n2 == strlen(cmd2));
    assert(memcmp(buf, cmd2, n2) == 0);
    assert(queue_pop(&g_stdin_q, buf, sizeof(buf)) == 0);

    // 2. Dynamic outbound blob queue (large > 4 KiB payload, zero 2047B truncation)
    const size_t big_len = 8192;
    uint8_t *big = (uint8_t *)malloc(big_len);
    assert(big != NULL);
    memset(big, 'P', big_len);
    assert(jchess_clip_push_req(big, (uint64_t)big_len) == 1uLL);
    size_t popped_len = 0;
    uint8_t *popped = blob_queue_pop(&g_clip_req_q, &popped_len);
    assert(popped != NULL);
    assert(popped_len == big_len);
    assert(memcmp(popped, big, big_len) == 0);
    free(popped);
    free(big);

    // 3. Blood 0.0.28 blood_ui_field_offsets fallback returns 0 cleanly
    uint64_t offsets_in[2] = { 0uLL, 2uLL };
    float offsets_out[2] = { 0.0f, 0.0f };
    assert(blood_ui_field_offsets(
        1uLL, (const uint8_t *)"e4", 2uLL, 14.0f, 0uLL, offsets_in, 2uLL, offsets_out, 2uLL
    ) == 0uLL);

    // 4. Null / zero-length defensive bounds
    assert(jchess_engine_push_cmd(NULL, 0uLL) == 0uLL);
    assert(jchess_clip_push_req(NULL, 0uLL) == 0uLL);
    assert(jchess_engine_pop_line(NULL, 0uLL) == 0uLL);

    puts("engine_jni_test: ok");
    return 0;
}
