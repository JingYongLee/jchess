#include <jni.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define JCHESS_QUEUE_CAP 256
#define JCHESS_LINE_MAX 2048

typedef struct {
    char lines[JCHESS_QUEUE_CAP][JCHESS_LINE_MAX];
    size_t lens[JCHESS_QUEUE_CAP];
    size_t head;
    size_t tail;
    size_t count;
    pthread_mutex_t mu;
} LineQueue;

static LineQueue g_stdout_q = { .mu = PTHREAD_MUTEX_INITIALIZER };
static LineQueue g_stdin_q  = { .mu = PTHREAD_MUTEX_INITIALIZER };
static LineQueue g_clip_req_q = { .mu = PTHREAD_MUTEX_INITIALIZER };
static LineQueue g_clip_in_q  = { .mu = PTHREAD_MUTEX_INITIALIZER };

static bool queue_push(LineQueue *q, const uint8_t *ptr, size_t len) {
    if (!ptr || len == 0) return false;
    if (len >= JCHESS_LINE_MAX) len = JCHESS_LINE_MAX - 1;
    pthread_mutex_lock(&q->mu);
    if (q->count >= JCHESS_QUEUE_CAP) {
        // Drop oldest line under backpressure so engine never blocks UI or writer
        q->head = (q->head + 1) % JCHESS_QUEUE_CAP;
        q->count--;
    }
    memcpy(q->lines[q->tail], ptr, len);
    q->lines[q->tail][len] = '\0';
    q->lens[q->tail] = len;
    q->tail = (q->tail + 1) % JCHESS_QUEUE_CAP;
    q->count++;
    pthread_mutex_unlock(&q->mu);
    return true;
}

static size_t queue_pop(LineQueue *q, uint8_t *out, size_t cap) {
    if (!out || cap == 0) return 0;
    pthread_mutex_lock(&q->mu);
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

// Called by Blood render thread (app_android.blood) to enqueue a UCI command to Stockfish stdin.
bool jchess_engine_push_cmd(const uint8_t *ptr, size_t len) {
    return queue_push(&g_stdin_q, ptr, len);
}

// Called by Blood render thread (app_android.blood) to pop one UCI stdout line from Stockfish.
uint64_t jchess_engine_pop_line(uint8_t *out, size_t cap) {
    return (uint64_t)queue_pop(&g_stdout_q, out, cap);
}

// Clipboard bridge: Blood pushes "PASTE" or "COPY:<fen>" requests; Kotlin feeds pasted PGN/FEN.
bool jchess_clip_push_req(const uint8_t *ptr, size_t len) {
    return queue_push(&g_clip_req_q, ptr, len);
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
    uint8_t buf[JCHESS_LINE_MAX];
    size_t n = queue_pop(&g_clip_req_q, buf, sizeof(buf));
    if (n == 0) return NULL;
    jbyteArray arr = (*env)->NewByteArray(env, (jsize)n);
    if (!arr) return NULL;
    (*env)->SetByteArrayRegion(env, arr, 0, (jsize)n, (const jbyte *)buf);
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
        { "nativePopCmd", "()[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopCmd },
        { "nativePopClipReq", "()[B", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativePopClipReq },
        { "nativeFeedClipText", "([B)Z", (void *)Java_io_github_jingyonglee_jchess_EngineProcessHost_nativeFeedClipText },
    };
    if ((*env)->RegisterNatives(env, cls, methods, 4) != 0) {
        (*env)->ExceptionClear(env);
    }
    (*env)->DeleteLocalRef(env, cls);
}
