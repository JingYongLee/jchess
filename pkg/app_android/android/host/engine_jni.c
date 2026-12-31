#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include <errno.h>
#include <jni.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef __ANDROID__
#include <android/log.h>
#endif

#define JCHESS_QUEUE_CAP 256
#define JCHESS_LINE_MAX 2048
#define JCHESS_BLOB_QUEUE_CAP 512
#define JCHESS_BLOB_MAX (4u * 1024u * 1024u)

typedef struct {
    char lines[JCHESS_QUEUE_CAP][JCHESS_LINE_MAX];
    size_t lens[JCHESS_QUEUE_CAP];
    bool critical[JCHESS_QUEUE_CAP];
    size_t head;
    size_t tail;
    size_t count;
    pthread_mutex_t mu;
    pthread_cond_t cv;
} LineQueue;

typedef struct {
    uint8_t *items[JCHESS_BLOB_QUEUE_CAP];
    size_t lens[JCHESS_BLOB_QUEUE_CAP];
    size_t head;
    size_t tail;
    size_t count;
    pthread_mutex_t mu;
    pthread_cond_t cv;
} BlobQueue;

static LineQueue g_stdout_q = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };
static LineQueue g_ctrl_q   = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };
static LineQueue g_lifecycle_q = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };
static LineQueue g_stdin_q  = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };
static BlobQueue g_clip_req_q = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };
static LineQueue g_clip_in_q  = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER };

// One-shot immutable build identity latched by MainActivity.onCreate before BloodView opens
// (immune to libndk_translation Os.setenv loss; fail-closed to Release if never called).
static pthread_mutex_t g_bi_mu = PTHREAD_MUTEX_INITIALIZER;
static bool g_bi_locked = false;
static bool g_bi_is_release = true;
static bool g_bi_include_details = false;
static char g_bi_sha[64] = "";
static size_t g_bi_sha_len = 0;
static char g_bi_ts[64] = "";
static size_t g_bi_ts_len = 0;

static void set_build_info_once(
    bool is_release,
    bool include_details,
    const uint8_t *sha_ptr,
    size_t sha_len,
    const uint8_t *ts_ptr,
    size_t ts_len
) {
    pthread_mutex_lock(&g_bi_mu);
    if (!g_bi_locked) {
        g_bi_locked = true;
        g_bi_is_release = is_release;
        g_bi_include_details = include_details;
        if (sha_ptr && sha_len > 0) {
            size_t n = sha_len < (sizeof(g_bi_sha) - 1) ? sha_len : (sizeof(g_bi_sha) - 1);
            memcpy(g_bi_sha, sha_ptr, n);
            g_bi_sha[n] = '\0';
            g_bi_sha_len = n;
        }
        if (ts_ptr && ts_len > 0) {
            size_t n = ts_len < (sizeof(g_bi_ts) - 1) ? ts_len : (sizeof(g_bi_ts) - 1);
            memcpy(g_bi_ts, ts_ptr, n);
            g_bi_ts[n] = '\0';
            g_bi_ts_len = n;
        }
    }
    pthread_mutex_unlock(&g_bi_mu);
}

bool jchess_android_is_release_build(void) {
    pthread_mutex_lock(&g_bi_mu);
    bool v = g_bi_is_release;
    pthread_mutex_unlock(&g_bi_mu);
    return v;
}

bool jchess_android_include_build_info(void) {
    pthread_mutex_lock(&g_bi_mu);
    bool v = g_bi_include_details;
    pthread_mutex_unlock(&g_bi_mu);
    return v;
}

uint64_t jchess_android_build_commit_sha(uint8_t *out, size_t cap) {
    if (!out || cap == 0) return 0uLL;
    pthread_mutex_lock(&g_bi_mu);
    size_t n = g_bi_sha_len < cap ? g_bi_sha_len : cap;
    if (n > 0) memcpy(out, g_bi_sha, n);
    pthread_mutex_unlock(&g_bi_mu);
    return (uint64_t)n;
}

uint64_t jchess_android_build_timestamp_utc(uint8_t *out, size_t cap) {
    if (!out || cap == 0) return 0uLL;
    pthread_mutex_lock(&g_bi_mu);
    size_t n = g_bi_ts_len < cap ? g_bi_ts_len : cap;
    if (n > 0) memcpy(out, g_bi_ts, n);
    pthread_mutex_unlock(&g_bi_mu);
    return (uint64_t)n;
}

static void compute_abs_timeout(struct timespec *ts, uint32_t timeout_ms) {
    clock_gettime(CLOCK_REALTIME, ts);
    ts->tv_sec += (time_t)(timeout_ms / 1000u);
    ts->tv_nsec += (long)(timeout_ms % 1000u) * 1000000L;
    if (ts->tv_nsec >= 1000000000L) {
        ts->tv_sec += 1;
        ts->tv_nsec -= 1000000000L;
    }
}

static bool blob_queue_push(BlobQueue *q, const uint8_t *ptr, size_t len) {
    if (!ptr || len == 0 || len > JCHESS_BLOB_MAX) return false;
    uint8_t *copy = (uint8_t *)malloc(len);
    if (!copy) return false;
    memcpy(copy, ptr, len);
    pthread_mutex_lock(&q->mu);
    if (q->count >= JCHESS_BLOB_QUEUE_CAP) {
        pthread_mutex_unlock(&q->mu);
        free(copy);
        return false;
    }
    q->items[q->tail] = copy;
    q->lens[q->tail] = len;
    q->tail = (q->tail + 1) % JCHESS_BLOB_QUEUE_CAP;
    q->count++;
    pthread_cond_signal(&q->cv);
    pthread_mutex_unlock(&q->mu);
    return true;
}

static uint8_t *blob_queue_pop_wait(BlobQueue *q, size_t *out_len, uint32_t timeout_ms) {
    pthread_mutex_lock(&q->mu);
    if (q->count == 0 && timeout_ms > 0u) {
        struct timespec ts;
        compute_abs_timeout(&ts, timeout_ms);
        while (q->count == 0) {
            int rc = pthread_cond_timedwait(&q->cv, &q->mu, &ts);
            if (rc == ETIMEDOUT || rc != 0) break;
        }
    }
    if (q->count == 0) {
        pthread_mutex_unlock(&q->mu);
        *out_len = 0;
        return NULL;
    }
    uint8_t *ptr = q->items[q->head];
    *out_len = q->lens[q->head];
    q->items[q->head] = NULL;
    q->lens[q->head] = 0;
    q->head = (q->head + 1) % JCHESS_BLOB_QUEUE_CAP;
    q->count--;
    pthread_mutex_unlock(&q->mu);
    return ptr;
}

static uint8_t *blob_queue_pop(BlobQueue *q, size_t *out_len) {
    return blob_queue_pop_wait(q, out_len, 0u);
}

static bool queue_push_priority(LineQueue *q, const uint8_t *ptr, size_t len, bool is_critical) {
    if (!ptr || len == 0) return false;
    if (len >= JCHESS_LINE_MAX) len = JCHESS_LINE_MAX - 1;
    pthread_mutex_lock(&q->mu);
    if (q->count >= JCHESS_QUEUE_CAP) {
        // Evict the oldest NON-critical entry while preserving exact FIFO order of all retained lines.
        size_t evict_off = JCHESS_QUEUE_CAP;
        for (size_t off = 0; off < q->count; off++) {
            size_t slot = (q->head + off) % JCHESS_QUEUE_CAP;
            if (!q->critical[slot]) {
                evict_off = off;
                break;
            }
        }
        if (evict_off == 0) {
            q->head = (q->head + 1) % JCHESS_QUEUE_CAP;
            q->count--;
        } else if (evict_off < q->count) {
            for (size_t off = evict_off; off + 1 < q->count; off++) {
                size_t dst = (q->head + off) % JCHESS_QUEUE_CAP;
                size_t src = (q->head + off + 1) % JCHESS_QUEUE_CAP;
                memcpy(q->lines[dst], q->lines[src], q->lens[src] + 1);
                q->lens[dst] = q->lens[src];
                q->critical[dst] = q->critical[src];
            }
            q->tail = (q->tail + JCHESS_QUEUE_CAP - 1) % JCHESS_QUEUE_CAP;
            q->count--;
        } else {
            // Queue is 100% full of critical lines; drop oldest as last resort
            q->head = (q->head + 1) % JCHESS_QUEUE_CAP;
            q->count--;
        }
    }
    memcpy(q->lines[q->tail], ptr, len);
    q->lines[q->tail][len] = '\0';
    q->lens[q->tail] = len;
    q->critical[q->tail] = is_critical;
    q->tail = (q->tail + 1) % JCHESS_QUEUE_CAP;
    q->count++;
    pthread_cond_signal(&q->cv);
    pthread_mutex_unlock(&q->mu);
    return true;
}

static bool queue_push(LineQueue *q, const uint8_t *ptr, size_t len) {
    return queue_push_priority(q, ptr, len, false);
}

static size_t queue_pop_wait(LineQueue *q, uint8_t *out, size_t cap, uint32_t timeout_ms) {
    if (!out || cap == 0) return 0;
    pthread_mutex_lock(&q->mu);
    if (q->count == 0 && timeout_ms > 0u) {
        struct timespec ts;
        compute_abs_timeout(&ts, timeout_ms);
        while (q->count == 0) {
            int rc = pthread_cond_timedwait(&q->cv, &q->mu, &ts);
            if (rc == ETIMEDOUT || rc != 0) break;
        }
    }
    if (q->count == 0) {
        pthread_mutex_unlock(&q->mu);
        return 0;
    }
    size_t len = q->lens[q->head];
    size_t n = len < cap ? len : cap;
    memcpy(out, q->lines[q->head], n);
    q->head = (q->head + 1) % JCHESS_QUEUE_CAP;
    q->count--;
    pthread_mutex_unlock(&q->mu);
    return n;
}

static size_t queue_pop(LineQueue *q, uint8_t *out, size_t cap) {
    return queue_pop_wait(q, out, cap, 0u);
}

static void jchess_engine_wake_waiters(void) {
    pthread_mutex_lock(&g_stdin_q.mu);
    pthread_cond_broadcast(&g_stdin_q.cv);
    pthread_mutex_unlock(&g_stdin_q.mu);
    pthread_mutex_lock(&g_clip_req_q.mu);
    pthread_cond_broadcast(&g_clip_req_q.cv);
    pthread_mutex_unlock(&g_clip_req_q.mu);
}

// Called by Blood render thread (app_android.blood) to enqueue a UCI command to Stockfish stdin.
bool jchess_engine_push_cmd(const uint8_t *ptr, size_t len) {
    return queue_push(&g_stdin_q, ptr, len);
}

// Called by Blood render thread (app_android.blood) to pop one UCI stdout line from Stockfish.
uint64_t jchess_engine_pop_line(uint8_t *out, size_t cap) {
    return (uint64_t)queue_pop(&g_stdout_q, out, cap);
}

// Lossless critical UCI control lines (`uciok`, `readyok`, `bestmove`, `CRITICAL ERROR`).
uint64_t jchess_engine_pop_ctrl_line(uint8_t *out, size_t cap) {
    return (uint64_t)queue_pop(&g_ctrl_q, out, cap);
}

// Typed epoch-tagged engine lifecycle events (`epoch|kind|code|detail`).
uint64_t jchess_engine_pop_lifecycle(uint8_t *out, size_t cap) {
    return (uint64_t)queue_pop(&g_lifecycle_q, out, cap);
}

// Clipboard / host-effect outbound bridge: dynamically allocated (up to 4 MiB, zero 2,047B truncation).
bool jchess_clip_push_req(const uint8_t *ptr, size_t len) {
    return blob_queue_push(&g_clip_req_q, ptr, len);
}

uint64_t jchess_clip_pop_in(uint8_t *out, size_t cap) {
    return (uint64_t)queue_pop(&g_clip_in_q, out, cap);
}

JNIEXPORT jbyteArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopClipReq(
    JNIEnv *env,
    jclass cls
) {
    (void)cls;
    size_t n = 0;
    uint8_t *buf = blob_queue_pop(&g_clip_req_q, &n);
    if (!buf || n == 0) {
        free(buf);
        return NULL;
    }
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (arr) {
        (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)buf);
    }
    free(buf);
    return arr;
}

JNIEXPORT jbyteArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopClipReqWait(
    JNIEnv *env,
    jclass cls,
    jint timeoutMs
) {
    (void)cls;
    uint32_t ms = timeoutMs > 0 ? (uint32_t)timeoutMs : 0u;
    size_t n = 0;
    uint8_t *buf = blob_queue_pop_wait(&g_clip_req_q, &n, ms);
    if (!buf || n == 0) {
        free(buf);
        return NULL;
    }
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (arr) {
        (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)buf);
    }
    free(buf);
    return arr;
}

JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedClipText(
    JNIEnv *env,
    jclass cls,
    jbyteArray text
) {
    (void)cls;
    if (!text) return JNI_FALSE;
    jsize len = (*env)->GetArrayLength(env, text);
    if (len <= 0) return JNI_FALSE;
    jbyte *bytes = (*env)->GetByteArrayElements(env, text, NULL);
    if (!bytes) return JNI_FALSE;
    bool ok = queue_push(&g_clip_in_q, (const uint8_t *)bytes, (size_t)len);
    (*env)->ReleaseByteArrayElements(env, text, bytes, JNI_ABORT);
    return ok ? JNI_TRUE : JNI_FALSE;
}

// Called by Kotlin EngineProcessHost reader thread when Stockfish emits a stdout line.
JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedLine(
    JNIEnv *env,
    jclass cls,
    jbyteArray line
) {
    (void)cls;
    if (!line) return JNI_FALSE;
    jsize len = (*env)->GetArrayLength(env, line);
    if (len <= 0) return JNI_FALSE;
    jbyte *bytes = (*env)->GetByteArrayElements(env, line, NULL);
    if (!bytes) return JNI_FALSE;
    bool ok = queue_push(&g_stdout_q, (const uint8_t *)bytes, (size_t)len);
    (*env)->ReleaseByteArrayElements(env, line, bytes, JNI_ABORT);
    return ok ? JNI_TRUE : JNI_FALSE;
}

static bool is_critical_uci_line(const char *s, size_t len) {
    if (len == 5 && memcmp(s, "uciok", 5) == 0) return true;
    if (len == 7 && memcmp(s, "readyok", 7) == 0) return true;
    if (len >= 9 && memcmp(s, "bestmove ", 9) == 0) return true;
    if (len >= 27 && memcmp(s, "info string CRITICAL ERROR:", 27) == 0) return true;
    return false;
}

static size_t format_u64_dec(uint64_t v, char *dst, size_t cap) {
    char tmp[24];
    size_t n = 0;
    if (v == 0) {
        tmp[n++] = '0';
    } else {
        while (v > 0 && n < sizeof(tmp)) {
            tmp[n++] = (char)('0' + (v % 10));
            v /= 10;
        }
    }
    if (n > cap) n = cap;
    for (size_t i = 0; i < n; i++) {
        dst[i] = tmp[n - 1 - i];
    }
    return n;
}

static size_t format_i32_dec(int32_t v, char *dst, size_t cap) {
    if (cap == 0) return 0;
    size_t pos = 0;
    uint64_t mag;
    if (v < 0) {
        dst[pos++] = '-';
        mag = (uint64_t)(-(int64_t)v);
    } else {
        mag = (uint64_t)v;
    }
    return pos + format_u64_dec(mag, dst + pos, cap - pos);
}

// Internal helper for epoch-tagged UCI stdout lines: preserves strict single-queue FIFO ordering
// while protecting critical control lines (`uciok`, `readyok`, `bestmove`, `CRITICAL ERROR`) from flood eviction.
static bool feed_epoch_line_bytes(uint64_t epoch, const uint8_t *bytes, size_t len) {
    if (!bytes || len == 0 || epoch == 0) return false;
    uint8_t buf[JCHESS_LINE_MAX];
    size_t pos = format_u64_dec(epoch, (char *)buf, 32);
    buf[pos++] = '|';
    size_t copy_len = len;
    if (pos + copy_len >= JCHESS_LINE_MAX) {
        copy_len = JCHESS_LINE_MAX - 1 - pos;
    }
    memcpy(buf + pos, bytes, copy_len);
    bool critical = is_critical_uci_line((const char *)bytes, len);
    return queue_push_priority(&g_stdout_q, buf, pos + copy_len, critical);
}

// Epoch-tagged UCI stdout line: single ordered queue with priority-preserving overflow eviction.
JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedEpochLine(
    JNIEnv *env,
    jclass cls,
    jlong epoch,
    jbyteArray line
) {
    (void)cls;
    if (!line || epoch <= 0) return JNI_FALSE;
    jsize len = (*env)->GetArrayLength(env, line);
    if (len <= 0) return JNI_FALSE;
    jbyte *bytes = (*env)->GetByteArrayElements(env, line, NULL);
    if (!bytes) return JNI_FALSE;
    bool ok = feed_epoch_line_bytes((uint64_t)epoch, (const uint8_t *)bytes, (size_t)len);
    (*env)->ReleaseByteArrayElements(env, line, bytes, JNI_ABORT);
    return ok ? JNI_TRUE : JNI_FALSE;
}

// Typed epoch-tagged engine lifecycle event: `epoch|kind|code|detail`.
JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedLifecycle(
    JNIEnv *env,
    jclass cls,
    jlong epoch,
    jint kind,
    jint code,
    jbyteArray detail
) {
    (void)cls;
    uint8_t buf[JCHESS_LINE_MAX];
    size_t pos = format_u64_dec(epoch > 0 ? (uint64_t)epoch : 0u, (char *)buf, 32);
    buf[pos++] = '|';
    pos += format_i32_dec((int32_t)kind, (char *)(buf + pos), 16);
    buf[pos++] = '|';
    pos += format_i32_dec((int32_t)code, (char *)(buf + pos), 16);
    buf[pos++] = '|';
    if (detail) {
        jsize dlen = (*env)->GetArrayLength(env, detail);
        if (dlen > 0) {
            jbyte *bytes = (*env)->GetByteArrayElements(env, detail, NULL);
            if (bytes) {
                size_t copy_len = (size_t)dlen;
                if (pos + copy_len >= JCHESS_LINE_MAX) {
                    copy_len = JCHESS_LINE_MAX - 1 - pos;
                }
                memcpy(buf + pos, bytes, copy_len);
                pos += copy_len;
                (*env)->ReleaseByteArrayElements(env, detail, bytes, JNI_ABORT);
            }
        }
    }
    bool ok = queue_push(&g_lifecycle_q, buf, pos);
    return ok ? JNI_TRUE : JNI_FALSE;
}

// Called by Kotlin EngineProcessHost writer thread to pop the next queued UCI command.
JNIEXPORT jbyteArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopCmd(
    JNIEnv *env,
    jclass cls
) {
    (void)cls;
    uint8_t buf[JCHESS_LINE_MAX];
    size_t n = queue_pop(&g_stdin_q, buf, sizeof(buf));
    if (n == 0) return NULL;
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (!arr) return NULL;
    (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)buf);
    return arr;
}

JNIEXPORT jbyteArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopCmdWait(
    JNIEnv *env,
    jclass cls,
    jint timeoutMs
) {
    (void)cls;
    uint32_t ms = timeoutMs > 0 ? (uint32_t)timeoutMs : 0u;
    uint8_t buf[JCHESS_LINE_MAX];
    size_t n = queue_pop_wait(&g_stdin_q, buf, sizeof(buf), ms);
    if (n == 0) return NULL;
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (!arr) return NULL;
    (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)buf);
    return arr;
}

JNIEXPORT void JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeWakeWaiters(
    JNIEnv *env,
    jclass cls
) {
    (void)env;
    (void)cls;
    jchess_engine_wake_waiters();
}

JNIEXPORT void JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeSetBuildInfo(
    JNIEnv *env,
    jclass cls,
    jboolean isRelease,
    jboolean includeDetails,
    jbyteArray commitSha,
    jbyteArray buildTimestampUtc
) {
    (void)cls;
    jbyte *sha_b = NULL;
    jsize sha_len = 0;
    if (commitSha) {
        sha_len = (*env)->GetArrayLength(env, commitSha);
        if (sha_len > 0) sha_b = (*env)->GetByteArrayElements(env, commitSha, NULL);
    }
    jbyte *ts_b = NULL;
    jsize ts_len = 0;
    if (buildTimestampUtc) {
        ts_len = (*env)->GetArrayLength(env, buildTimestampUtc);
        if (ts_len > 0) ts_b = (*env)->GetByteArrayElements(env, buildTimestampUtc, NULL);
    }
    set_build_info_once(
        isRelease == JNI_TRUE,
        includeDetails == JNI_TRUE,
        (const uint8_t *)sha_b,
        sha_len > 0 ? (size_t)sha_len : 0u,
        (const uint8_t *)ts_b,
        ts_len > 0 ? (size_t)ts_len : 0u
    );
    if (sha_b) (*env)->ReleaseByteArrayElements(env, commitSha, sha_b, JNI_ABORT);
    if (ts_b) (*env)->ReleaseByteArrayElements(env, buildTimestampUtc, ts_b, JNI_ABORT);
}

extern int32_t blood_thread_enter(void);
extern bool jchess_export_png_file(
    const uint8_t *fen_ptr, size_t fen_len,
    const uint8_t *theme_ptr, size_t theme_len,
    const uint8_t *piece_ptr, size_t piece_len,
    bool flipped,
    const uint8_t *assets_ptr, size_t assets_len,
    const uint8_t *out_ptr, size_t out_len
);
extern bool jchess_export_gif_file(
    const uint8_t *fens_ptr, size_t fens_len,
    const uint8_t *theme_ptr, size_t theme_len,
    const uint8_t *piece_ptr, size_t piece_len,
    bool flipped,
    const uint8_t *assets_ptr, size_t assets_len,
    const uint8_t *out_ptr, size_t out_len
);
extern int64_t jchess_maia2_elo_category(uint32_t elo);
extern uint64_t jchess_maia2_encode_board(
    const uint8_t *fen_ptr, size_t fen_len,
    float *out_ptr, size_t out_len
);
extern uint64_t jchess_maia2_decode_logits(
    const uint8_t *fen_ptr, size_t fen_len,
    uint32_t elo_self,
    const uint8_t *legal_ptr, size_t legal_len,
    const float *logits_ptr, size_t logits_len,
    float value_raw,
    bool has_value,
    uint8_t *out_ptr, size_t out_len
);

JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeExportPng(
    JNIEnv *env, jclass cls,
    jbyteArray fen, jbyteArray theme, jbyteArray piece,
    jboolean flipped, jbyteArray assetsDir, jbyteArray outPath
) {
    (void)cls;
    if (!fen || !theme || !piece || !assetsDir || !outPath) return JNI_FALSE;
    blood_thread_enter();
    jsize fen_len = (*env)->GetArrayLength(env, fen);
    jsize theme_len = (*env)->GetArrayLength(env, theme);
    jsize piece_len = (*env)->GetArrayLength(env, piece);
    jsize assets_len = (*env)->GetArrayLength(env, assetsDir);
    jsize out_len = (*env)->GetArrayLength(env, outPath);
    jbyte *fen_b = (*env)->GetByteArrayElements(env, fen, NULL);
    jbyte *theme_b = (*env)->GetByteArrayElements(env, theme, NULL);
    jbyte *piece_b = (*env)->GetByteArrayElements(env, piece, NULL);
    jbyte *assets_b = (*env)->GetByteArrayElements(env, assetsDir, NULL);
    jbyte *out_b = (*env)->GetByteArrayElements(env, outPath, NULL);
    bool ok = false;
    if (fen_b && theme_b && piece_b && assets_b && out_b) {
        ok = jchess_export_png_file(
            (const uint8_t *)fen_b, (size_t)fen_len,
            (const uint8_t *)theme_b, (size_t)theme_len,
            (const uint8_t *)piece_b, (size_t)piece_len,
            flipped == JNI_TRUE,
            (const uint8_t *)assets_b, (size_t)assets_len,
            (const uint8_t *)out_b, (size_t)out_len
        );
    }
    if (fen_b) (*env)->ReleaseByteArrayElements(env, fen, fen_b, JNI_ABORT);
    if (theme_b) (*env)->ReleaseByteArrayElements(env, theme, theme_b, JNI_ABORT);
    if (piece_b) (*env)->ReleaseByteArrayElements(env, piece, piece_b, JNI_ABORT);
    if (assets_b) (*env)->ReleaseByteArrayElements(env, assetsDir, assets_b, JNI_ABORT);
    if (out_b) (*env)->ReleaseByteArrayElements(env, outPath, out_b, JNI_ABORT);
    return ok ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeExportGif(
    JNIEnv *env, jclass cls,
    jbyteArray fensCsv, jbyteArray theme, jbyteArray piece,
    jboolean flipped, jbyteArray assetsDir, jbyteArray outPath
) {
    (void)cls;
    if (!fensCsv || !theme || !piece || !assetsDir || !outPath) return JNI_FALSE;
    blood_thread_enter();
    jsize fens_len = (*env)->GetArrayLength(env, fensCsv);
    jsize theme_len = (*env)->GetArrayLength(env, theme);
    jsize piece_len = (*env)->GetArrayLength(env, piece);
    jsize assets_len = (*env)->GetArrayLength(env, assetsDir);
    jsize out_len = (*env)->GetArrayLength(env, outPath);
    jbyte *fens_b = (*env)->GetByteArrayElements(env, fensCsv, NULL);
    jbyte *theme_b = (*env)->GetByteArrayElements(env, theme, NULL);
    jbyte *piece_b = (*env)->GetByteArrayElements(env, piece, NULL);
    jbyte *assets_b = (*env)->GetByteArrayElements(env, assetsDir, NULL);
    jbyte *out_b = (*env)->GetByteArrayElements(env, outPath, NULL);
    bool ok = false;
    if (fens_b && theme_b && piece_b && assets_b && out_b) {
        ok = jchess_export_gif_file(
            (const uint8_t *)fens_b, (size_t)fens_len,
            (const uint8_t *)theme_b, (size_t)theme_len,
            (const uint8_t *)piece_b, (size_t)piece_len,
            flipped == JNI_TRUE,
            (const uint8_t *)assets_b, (size_t)assets_len,
            (const uint8_t *)out_b, (size_t)out_len
        );
    }
    if (fens_b) (*env)->ReleaseByteArrayElements(env, fensCsv, fens_b, JNI_ABORT);
    if (theme_b) (*env)->ReleaseByteArrayElements(env, theme, theme_b, JNI_ABORT);
    if (piece_b) (*env)->ReleaseByteArrayElements(env, piece, piece_b, JNI_ABORT);
    if (assets_b) (*env)->ReleaseByteArrayElements(env, assetsDir, assets_b, JNI_ABORT);
    if (out_b) (*env)->ReleaseByteArrayElements(env, outPath, out_b, JNI_ABORT);
    return ok ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jlong JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2EloCategory(
    JNIEnv *env, jclass cls, jint elo
) {
    (void)env;
    (void)cls;
    blood_thread_enter();
    uint32_t uelo = elo > 0 ? (uint32_t)elo : 0u;
    return (jlong)jchess_maia2_elo_category(uelo);
}

JNIEXPORT jfloatArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2EncodeBoard(
    JNIEnv *env, jclass cls, jbyteArray fen
) {
    (void)cls;
    if (!fen) return NULL;
    blood_thread_enter();
    jsize fen_len = (*env)->GetArrayLength(env, fen);
    jbyte *fen_b = (*env)->GetByteArrayElements(env, fen, NULL);
    if (!fen_b) return NULL;
    float buf[1152];
    uint64_t n = jchess_maia2_encode_board((const uint8_t *)fen_b, (size_t)fen_len, buf, 1152);
    (*env)->ReleaseByteArrayElements(env, fen, fen_b, JNI_ABORT);
    if (n != 1152) return NULL;
    jfloatArray arr = (*env)->NewFloatArray(env, 1152);
    if (!arr) return NULL;
    (*env)->SetFloatArrayRegion(env, arr, 0, 1152, buf);
    return arr;
}

JNIEXPORT jbyteArray JNICALL
Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2DecodeLogits(
    JNIEnv *env, jclass cls,
    jbyteArray fen, jint eloSelf, jbyteArray legalCsv,
    jfloatArray logits, jfloat valueRaw, jboolean hasValue
) {
    (void)cls;
    if (!fen || !legalCsv || !logits) return NULL;
    blood_thread_enter();
    jsize fen_len = (*env)->GetArrayLength(env, fen);
    jsize legal_len = (*env)->GetArrayLength(env, legalCsv);
    jsize logits_len = (*env)->GetArrayLength(env, logits);
    jbyte *fen_b = (*env)->GetByteArrayElements(env, fen, NULL);
    jbyte *legal_b = (*env)->GetByteArrayElements(env, legalCsv, NULL);
    jfloat *logits_f = (*env)->GetFloatArrayElements(env, logits, NULL);
    uint8_t out_buf[1024];
    uint64_t n = 0;
    if (fen_b && legal_b && logits_f) {
        n = jchess_maia2_decode_logits(
            (const uint8_t *)fen_b, (size_t)fen_len,
            eloSelf > 0 ? (uint32_t)eloSelf : 1500u,
            (const uint8_t *)legal_b, (size_t)legal_len,
            (const float *)logits_f, (size_t)logits_len,
            (float)valueRaw,
            hasValue == JNI_TRUE,
            out_buf, sizeof(out_buf)
        );
    }
    if (fen_b) (*env)->ReleaseByteArrayElements(env, fen, fen_b, JNI_ABORT);
    if (legal_b) (*env)->ReleaseByteArrayElements(env, legalCsv, legal_b, JNI_ABORT);
    if (logits_f) (*env)->ReleaseFloatArrayElements(env, logits, logits_f, JNI_ABORT);
    if (n == 0) return NULL;
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (!arr) return NULL;
    (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)out_buf);
    return arr;
}

// Bridges Blood dev diagnostics (e.g. INVARIANT_VIOLATION) directly into Android logcat.
void jchess_android_log_warn(const uint8_t *ptr, size_t len) {
    if (!ptr || len == 0) return;
    char buf[512];
    size_t n = len < sizeof(buf) - 1 ? len : sizeof(buf) - 1;
    memcpy(buf, ptr, n);
    buf[n] = '\0';
#ifdef __ANDROID__
    __android_log_write(ANDROID_LOG_WARN, "jchess_inv", buf);
#else
    (void)buf;
#endif
}

// Registers nativeFeedLine / nativePopCmd on io/github/jingyonglee/jchess/EngineProcessHost
// during JNI_OnLoad so hidden cdylib symbol visibility never blocks ART lookup.
void jchess_register_engine_jni(uint64_t vm_raw) {
    JavaVM *vm = (JavaVM *)(uintptr_t)vm_raw;
    if (!vm) return;
    JNIEnv *env = NULL;
    if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK || !env) {
        return;
    }
    jclass cls = (*env)->FindClass(env, "io/github/jingyonglee/jchess/EngineProcessHost");
    if (!cls) {
        (*env)->ExceptionClear(env);
        return;
    }
    static const JNINativeMethod methods[] = {
        { "nativeFeedLine", "([B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedLine },
        { "nativeFeedEpochLine", "(J[B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedEpochLine },
        { "nativeFeedLifecycle", "(JII[B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedLifecycle },
        { "nativePopCmd", "()[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopCmd },
        { "nativePopCmdWait", "(I)[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopCmdWait },
        { "nativePopClipReq", "()[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopClipReq },
        { "nativePopClipReqWait", "(I)[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopClipReqWait },
        { "nativeWakeWaiters", "()V", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeWakeWaiters },
        { "nativeSetBuildInfo", "(ZZ[B[B)V", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeSetBuildInfo },
        { "nativeFeedClipText", "([B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedClipText },
        { "nativeExportPng", "([B[B[BZ[B[B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeExportPng },
        { "nativeExportGif", "([B[B[BZ[B[B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeExportGif },
        { "nativeMaia2EloCategory", "(I)J", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2EloCategory },
        { "nativeMaia2EncodeBoard", "([B)[F", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2EncodeBoard },
        { "nativeMaia2DecodeLogits", "([BI[B[FFZ)[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeMaia2DecodeLogits },
    };
    if ((*env)->RegisterNatives(env, cls, methods, (jint)(sizeof(methods) / sizeof(methods[0]))) != 0) {
        (*env)->ExceptionClear(env);
    }
    (*env)->DeleteLocalRef(env, cls);
}

// Blood 0.0.28 `ui.host_field_offsets` links against `blood_ui_field_offsets` and falls back
// cleanly to `ui.bidi_offsets` (via `blood_ui_measure_text`) when this returns 0.
// Defined here in JChess's host bridge so vendored Blood SDK shims remain untouched.
uint64_t blood_ui_field_offsets(
    uint64_t host,
    const uint8_t *text_ptr,
    uint64_t text_len,
    float size_pt,
    uint64_t face,
    const uint64_t *bytes_ptr,
    uint64_t bytes_len,
    float *out_ptr,
    uint64_t out_len
) {
    (void)host;
    (void)text_ptr;
    (void)text_len;
    (void)size_pt;
    (void)face;
    (void)bytes_ptr;
    (void)bytes_len;
    (void)out_ptr;
    (void)out_len;
    return 0uLL;
}
