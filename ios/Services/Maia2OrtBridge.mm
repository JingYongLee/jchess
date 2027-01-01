// C-ABI bridge to Microsoft ONNX Runtime static xcframework (CoreML EP + CPU fallback)
// for on-device iOS Maia-2 inference. Zero CocoaPods dependency.

#import "../JChessBridge.h"
#include <algorithm>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#if __has_include(<onnxruntime/onnxruntime_c_api.h>)
#define JCHESS_HAS_ORT_C_API 1
#include <onnxruntime/onnxruntime_c_api.h>
#if __has_include(<onnxruntime/coreml_provider_factory.h>)
#include <onnxruntime/coreml_provider_factory.h>
#define JCHESS_HAS_COREML_EP 1
#endif
#else
#define JCHESS_HAS_ORT_C_API 0
#if defined(JCHESS_REQUIRE_ORT) && JCHESS_REQUIRE_ORT
#error "JCHESS_REQUIRE_ORT is set but <onnxruntime/onnxruntime_c_api.h> was not found; refusing to compile silent ORT stub"
#endif
#endif

#if JCHESS_HAS_ORT_C_API

namespace {

static constexpr size_t kMaia2BoardElements = 1152;
static constexpr size_t kMaia2LogitsElements = 1880;

std::mutex g_ort_mu;
const OrtApi *g_api = nullptr;
OrtEnv *g_env = nullptr;
OrtSession *g_session = nullptr;
std::string g_model_path;
bool g_has_logits_maia = false;
bool g_has_logits_value = false;

static void write_err(char *err_buf, size_t err_cap, const char *msg) {
    if (!err_buf || err_cap == 0) {
        return;
    }
    if (!msg) {
        err_buf[0] = '\0';
        return;
    }
    size_t n = std::min(std::strlen(msg), err_cap - 1);
    std::memcpy(err_buf, msg, n);
    err_buf[n] = '\0';
}

static void release_session_locked() {
    if (g_api && g_session) {
        g_api->ReleaseSession(g_session);
        g_session = nullptr;
    }
    g_model_path.clear();
    g_has_logits_maia = false;
    g_has_logits_value = false;
}

static bool inspect_session_outputs_locked(char *err_buf, size_t err_cap) {
    g_has_logits_maia = false;
    g_has_logits_value = false;

    OrtAllocator *allocator = nullptr;
    OrtStatus *st = g_api->GetAllocatorWithDefaultOptions(&allocator);
    if (st || !allocator) {
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
        } else {
            write_err(err_buf, err_cap, "ort_allocator_unavailable");
        }
        return false;
    }

    size_t out_count = 0;
    st = g_api->SessionGetOutputCount(g_session, &out_count);
    if (st) {
        write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
        g_api->ReleaseStatus(st);
        return false;
    }

    for (size_t i = 0; i < out_count; ++i) {
        char *name = nullptr;
        OrtStatus *n_st = g_api->SessionGetOutputName(g_session, i, allocator, &name);
        if (n_st) {
            g_api->ReleaseStatus(n_st);
            continue;
        }
        if (name) {
            if (std::strcmp(name, "logits_maia") == 0) {
                g_has_logits_maia = true;
            } else if (std::strcmp(name, "logits_value") == 0) {
                g_has_logits_value = true;
            }
            OrtStatus *f_st = g_api->AllocatorFree(allocator, name);
            if (f_st) {
                g_api->ReleaseStatus(f_st);
            }
        }
    }

    if (!g_has_logits_maia) {
        write_err(err_buf, err_cap, "missing_logits_maia_output");
        return false;
    }
    return true;
}

static bool validate_tensor_element_count(const OrtValue *val, size_t expected_min, size_t expected_exact, bool check_exact, char *err_buf, size_t err_cap) {
    if (!val) {
        write_err(err_buf, err_cap, "null_output_tensor");
        return false;
    }
    OrtTensorTypeAndShapeInfo *info = nullptr;
    OrtStatus *st = g_api->GetTensorTypeAndShape(val, &info);
    if (st || !info) {
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
        } else {
            write_err(err_buf, err_cap, "tensor_shape_unavailable");
        }
        return false;
    }

    ONNXTensorElementDataType elem_type = ONNX_TENSOR_ELEMENT_DATA_TYPE_UNDEFINED;
    OrtStatus *t_st = g_api->GetTensorElementType(info, &elem_type);
    size_t elem_count = 0;
    OrtStatus *c_st = g_api->GetTensorShapeElementCount(info, &elem_count);
    g_api->ReleaseTensorTypeAndShapeInfo(info);

    if (t_st) {
        write_err(err_buf, err_cap, g_api->GetErrorMessage(t_st));
        g_api->ReleaseStatus(t_st);
        if (c_st) g_api->ReleaseStatus(c_st);
        return false;
    }
    if (c_st) {
        write_err(err_buf, err_cap, g_api->GetErrorMessage(c_st));
        g_api->ReleaseStatus(c_st);
        return false;
    }
    if (elem_type != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT) {
        write_err(err_buf, err_cap, "unexpected_output_dtype");
        return false;
    }
    if (check_exact) {
        if (elem_count != expected_exact) {
            write_err(err_buf, err_cap, "unexpected_logits_element_count");
            return false;
        }
    } else if (elem_count < expected_min) {
        write_err(err_buf, err_cap, "unexpected_value_element_count");
        return false;
    }
    return true;
}

static bool ensure_session_locked(const char *model_path, char *err_buf, size_t err_cap) {
    if (!g_api) {
        g_api = OrtGetApiBase()->GetApi(ORT_API_VERSION);
        if (!g_api) {
            write_err(err_buf, err_cap, "ort_api_unavailable");
            return false;
        }
    }
    if (g_session && g_model_path == model_path && g_has_logits_maia) {
        return true;
    }
    release_session_locked();

    if (!g_env) {
        OrtStatus *st = g_api->CreateEnv(ORT_LOGGING_LEVEL_WARNING, "jchess_maia2", &g_env);
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
            return false;
        }
    }

    // Attempt CoreML EP first, then fall back cleanly to CPU EP if CoreML compilation fails.
#if JCHESS_HAS_COREML_EP
    {
        OrtSessionOptions *opts = nullptr;
        OrtStatus *st = g_api->CreateSessionOptions(&opts);
        if (!st && opts) {
            OrtStatus *t_st = g_api->SetIntraOpNumThreads(opts, 2);
            if (t_st) {
                g_api->ReleaseStatus(t_st);
            }
            OrtStatus *cm_st = OrtSessionOptionsAppendExecutionProvider_CoreML(opts, 0u);
            if (cm_st) {
                g_api->ReleaseStatus(cm_st);
            } else {
                OrtSession *candidate = nullptr;
                OrtStatus *s_st = g_api->CreateSession(g_env, model_path, opts, &candidate);
                if (!s_st && candidate) {
                    g_session = candidate;
                    g_api->ReleaseSessionOptions(opts);
                    if (inspect_session_outputs_locked(err_buf, err_cap)) {
                        g_model_path = model_path;
                        return true;
                    }
                    release_session_locked();
                    return false;
                }
                if (candidate) {
                    g_api->ReleaseSession(candidate);
                }
                if (s_st) {
                    g_api->ReleaseStatus(s_st);
                }
                g_session = nullptr;
            }
            g_api->ReleaseSessionOptions(opts);
        } else if (st) {
            g_api->ReleaseStatus(st);
        }
    }
#endif

    OrtSessionOptions *cpu_opts = nullptr;
    OrtStatus *st = g_api->CreateSessionOptions(&cpu_opts);
    if (st || !cpu_opts) {
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
        }
        return false;
    }
    OrtStatus *t_st = g_api->SetIntraOpNumThreads(cpu_opts, 2);
    if (t_st) {
        g_api->ReleaseStatus(t_st);
    }
    OrtSession *cpu_session = nullptr;
    st = g_api->CreateSession(g_env, model_path, cpu_opts, &cpu_session);
    g_api->ReleaseSessionOptions(cpu_opts);
    if (st || !cpu_session) {
        if (cpu_session) {
            g_api->ReleaseSession(cpu_session);
        }
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
        }
        g_session = nullptr;
        return false;
    }
    g_session = cpu_session;
    if (!inspect_session_outputs_locked(err_buf, err_cap)) {
        release_session_locked();
        return false;
    }
    g_model_path = model_path;
    return true;
}

} // namespace

#endif // JCHESS_HAS_ORT_C_API

extern "C" {

bool jchess_ios_ort_available(void) {
#if JCHESS_HAS_ORT_C_API
    return true;
#else
    return false;
#endif
}

void jchess_ios_ort_close(void) {
#if JCHESS_HAS_ORT_C_API
    std::lock_guard<std::mutex> lk(g_ort_mu);
    release_session_locked();
    if (g_api && g_env) {
        g_api->ReleaseEnv(g_env);
        g_env = nullptr;
    }
#endif
}

bool jchess_ios_ort_infer(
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
) {
#if !JCHESS_HAS_ORT_C_API
    (void)model_path;
    (void)board_tensor;
    (void)board_len;
    (void)self_cat;
    (void)oppo_cat;
    (void)out_logits;
    (void)out_logits_len;
    (void)out_value;
    (void)out_has_value;
    if (err_buf && err_cap > 0) {
        const char *m = "ONNX Runtime unavailable in this iOS build";
        size_t n = std::min(std::strlen(m), err_cap - 1);
        std::memcpy(err_buf, m, n);
        err_buf[n] = '\0';
    }
    return false;
#else
    if (!model_path || !board_tensor || board_len != kMaia2BoardElements || !out_logits || out_logits_len < kMaia2LogitsElements) {
        write_err(err_buf, err_cap, "invalid_args");
        return false;
    }
    if (out_has_value) {
        *out_has_value = false;
    }
    if (out_value) {
        *out_value = 0.0f;
    }
    std::lock_guard<std::mutex> lk(g_ort_mu);
    if (!ensure_session_locked(model_path, err_buf, err_cap)) {
        return false;
    }

    OrtMemoryInfo *mem_info = nullptr;
    OrtStatus *st = g_api->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &mem_info);
    if (st || !mem_info) {
        if (st) {
            write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
            g_api->ReleaseStatus(st);
        }
        return false;
    }

    const int64_t board_shape[4] = {1, 18, 8, 8};
    const int64_t elo_shape[1] = {1};
    int64_t self_buf = self_cat;
    int64_t oppo_buf = oppo_cat;

    OrtValue *v_boards = nullptr;
    OrtValue *v_self = nullptr;
    OrtValue *v_oppo = nullptr;
    OrtValue *outputs[2] = {nullptr, nullptr};
    bool ok = false;

    st = g_api->CreateTensorWithDataAsOrtValue(
        mem_info, const_cast<float *>(board_tensor), board_len * sizeof(float),
        board_shape, 4, ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &v_boards);
    if (!st) {
        st = g_api->CreateTensorWithDataAsOrtValue(
            mem_info, &self_buf, sizeof(int64_t),
            elo_shape, 1, ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64, &v_self);
    }
    if (!st) {
        st = g_api->CreateTensorWithDataAsOrtValue(
            mem_info, &oppo_buf, sizeof(int64_t),
            elo_shape, 1, ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64, &v_oppo);
    }

    const size_t num_outputs = g_has_logits_value ? 2 : 1;
    if (!st) {
        const char *in_names[3] = {"boards", "elo_self", "elo_oppo"};
        const OrtValue *in_vals[3] = {v_boards, v_self, v_oppo};
        const char *out_names[2] = {"logits_maia", "logits_value"};
        st = g_api->Run(g_session, nullptr, in_names, in_vals, 3, out_names, num_outputs, outputs);
    }

    if (st) {
        write_err(err_buf, err_cap, g_api->GetErrorMessage(st));
        g_api->ReleaseStatus(st);
    } else if (outputs[0]) {
        if (validate_tensor_element_count(outputs[0], kMaia2LogitsElements, kMaia2LogitsElements, true, err_buf, err_cap)) {
            float *logits_ptr = nullptr;
            OrtStatus *l_st = g_api->GetTensorMutableData(outputs[0], reinterpret_cast<void **>(&logits_ptr));
            if (!l_st && logits_ptr) {
                std::memcpy(out_logits, logits_ptr, kMaia2LogitsElements * sizeof(float));
                ok = true;
            } else if (l_st) {
                write_err(err_buf, err_cap, g_api->GetErrorMessage(l_st));
                g_api->ReleaseStatus(l_st);
            }
        }
        if (ok && num_outputs == 2 && outputs[1] && out_value && out_has_value) {
            char val_err[64] = {0};
            if (validate_tensor_element_count(outputs[1], 1, 1, false, val_err, sizeof(val_err))) {
                float *val_ptr = nullptr;
                OrtStatus *v_st = g_api->GetTensorMutableData(outputs[1], reinterpret_cast<void **>(&val_ptr));
                if (!v_st && val_ptr) {
                    *out_value = val_ptr[0];
                    *out_has_value = true;
                } else if (v_st) {
                    g_api->ReleaseStatus(v_st);
                }
            }
        }
    } else {
        write_err(err_buf, err_cap, "missing_logits");
    }

    if (outputs[0]) g_api->ReleaseValue(outputs[0]);
    if (outputs[1]) g_api->ReleaseValue(outputs[1]);
    if (v_boards) g_api->ReleaseValue(v_boards);
    if (v_self) g_api->ReleaseValue(v_self);
    if (v_oppo) g_api->ReleaseValue(v_oppo);
    g_api->ReleaseMemoryInfo(mem_info);
    return ok;
#endif
}

} // extern "C"
