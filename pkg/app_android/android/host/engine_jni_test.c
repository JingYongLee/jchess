#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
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

    // 5. P0.4: Strict single-queue FIFO ordering (option before uciok, final info before bestmove)
    const char *opt = "option name UCI_Chess960 type check default false";
    const char *uciok = "uciok";
    const char *info_final = "info depth 20 score cp 45 pv e2e4";
    const char *bestmv = "bestmove e2e4";
    assert(feed_epoch_line_bytes(1uLL, (const uint8_t *)opt, strlen(opt)));
    assert(feed_epoch_line_bytes(1uLL, (const uint8_t *)uciok, strlen(uciok)));
    assert(feed_epoch_line_bytes(1uLL, (const uint8_t *)info_final, strlen(info_final)));
    assert(feed_epoch_line_bytes(1uLL, (const uint8_t *)bestmv, strlen(bestmv)));

    // g_ctrl_q must NOT reorder critical lines ahead of earlier stdout lines
    assert(jchess_engine_pop_ctrl_line(buf, sizeof(buf)) == 0uLL);

    uint8_t line_buf[256];
    uint64_t r1 = jchess_engine_pop_line(line_buf, sizeof(line_buf));
    assert(r1 == strlen("1|option name UCI_Chess960 type check default false"));
    assert(memcmp(line_buf, "1|option name UCI_Chess960 type check default false", (size_t)r1) == 0);

    uint64_t r2 = jchess_engine_pop_line(line_buf, sizeof(line_buf));
    assert(r2 == strlen("1|uciok") && memcmp(line_buf, "1|uciok", (size_t)r2) == 0);

    uint64_t r3 = jchess_engine_pop_line(line_buf, sizeof(line_buf));
    assert(r3 == strlen("1|info depth 20 score cp 45 pv e2e4"));
    assert(memcmp(line_buf, "1|info depth 20 score cp 45 pv e2e4", (size_t)r3) == 0);

    uint64_t r4 = jchess_engine_pop_line(line_buf, sizeof(line_buf));
    assert(r4 == strlen("1|bestmove e2e4") && memcmp(line_buf, "1|bestmove e2e4", (size_t)r4) == 0);
    assert(jchess_engine_pop_line(line_buf, sizeof(line_buf)) == 0uLL);

    // 6. P0.4: Bounded overflow flood retains critical lines (`uciok`, `bestmove`) in exact order
    assert(feed_epoch_line_bytes(2uLL, (const uint8_t *)uciok, strlen(uciok)));
    for (int fi = 0; fi < 320; fi++) {
        char flood[64];
        int flen = snprintf(flood, sizeof(flood), "info depth %d score cp %d", fi, fi);
        assert(flen > 0);
        assert(feed_epoch_line_bytes(2uLL, (const uint8_t *)flood, (size_t)flen));
    }
    assert(feed_epoch_line_bytes(2uLL, (const uint8_t *)bestmv, strlen(bestmv)));

    int saw_uciok_at = -1;
    int saw_bestmv_at = -1;
    int saw_last_info_at = -1;
    int popped_cnt = 0;
    uint64_t rn;
    while ((rn = jchess_engine_pop_line(line_buf, sizeof(line_buf) - 1)) > 0uLL) {
        line_buf[rn] = '\0';
        if (strcmp((char *)line_buf, "2|uciok") == 0) saw_uciok_at = popped_cnt;
        if (strcmp((char *)line_buf, "2|info depth 319 score cp 319") == 0) saw_last_info_at = popped_cnt;
        if (strcmp((char *)line_buf, "2|bestmove e2e4") == 0) saw_bestmv_at = popped_cnt;
        popped_cnt++;
    }
    assert(popped_cnt == JCHESS_QUEUE_CAP);
    assert(saw_uciok_at == 0);
    assert(saw_last_info_at > saw_uciok_at);
    assert(saw_bestmv_at == popped_cnt - 1);

    // 7. Phase B.4: Blocking condvar pop waits return 0 on timeout and wake immediately on push
    uint8_t wait_buf[64];
    assert(queue_pop_wait(&g_stdin_q, wait_buf, sizeof(wait_buf), 10u) == 0);
    size_t blob_wait_len = 0;
    assert(blob_queue_pop_wait(&g_clip_req_q, &blob_wait_len, 10u) == NULL);
    assert(blob_wait_len == 0);

    const char *wcmd = "go movetime 50";
    assert(jchess_engine_push_cmd((const uint8_t *)wcmd, strlen(wcmd)));
    size_t wn = queue_pop_wait(&g_stdin_q, wait_buf, sizeof(wait_buf), 500u);
    assert(wn == strlen(wcmd) && memcmp(wait_buf, wcmd, wn) == 0);

    const char *wblob = "OAUTH";
    assert(jchess_clip_push_req((const uint8_t *)wblob, strlen(wblob)));
    uint8_t *wb = blob_queue_pop_wait(&g_clip_req_q, &blob_wait_len, 500u);
    assert(wb != NULL && blob_wait_len == strlen(wblob) && memcmp(wb, wblob, blob_wait_len) == 0);
    free(wb);
    jchess_engine_wake_waiters();

    // 8. One-shot build info defaults fail-closed to Release and latches immutably on first set
    assert(jchess_android_is_release_build() == true);
    assert(jchess_android_include_build_info() == false);
    set_build_info_once(false, true, (const uint8_t *)"d2e280f", 7u, (const uint8_t *)"2026-12-31T00:00:00Z", 20u);
    assert(jchess_android_is_release_build() == false);
    assert(jchess_android_include_build_info() == true);
    // Second call must be ignored (immutable session identity)
    set_build_info_once(true, false, (const uint8_t *)"bad", 3u, (const uint8_t *)"bad", 3u);
    assert(jchess_android_is_release_build() == false);
    uint8_t sha_out[32];
    uint64_t sha_n = jchess_android_build_commit_sha(sha_out, sizeof(sha_out));
    assert(sha_n == 7uLL && memcmp(sha_out, "d2e280f", 7u) == 0);

    puts("engine_jni_test: ok");
    return 0;
}
