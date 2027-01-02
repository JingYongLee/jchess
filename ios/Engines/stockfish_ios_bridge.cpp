// Library-safe iOS dynamic framework C-ABI bridge for Stockfish 19 (GPL-3.0-or-later).
// Compiled with -DNNUE_EMBEDDING_OFF -fno-exceptions -DNDEBUG -fvisibility=hidden.
// Loads disk-staged NNUE from <nnue_dir>/stockfish/nn-1a298aa575a0.nnue via `EvalFile`
// (pinned Stockfish 19 edb0d9db has `EvalFile` only; no `EvalFileSmall`).

#include "jchess_bridge_common.hpp"

#include "attacks.h"
#include "misc.h"
#include "position.h"
#include "tune.h"
#include "uci.h"

#include <mutex>
#include <sstream>
#include <string>

namespace {

static jchess_bridge::BridgeState g_state;
static jchess_bridge::BridgeStreamBuf g_stream_buf(g_state);
static std::ostream g_bridge_ostream(&g_stream_buf);
static std::once_flag g_sf_init_once;
static std::string g_eval_file_path;

static std::string sanitize_sf_command(const std::string &raw) {
    std::istringstream ss(raw);
    std::string cmd;
    if (!(ss >> cmd)) {
        return "";
    }
    if (cmd == "position") {
        std::string err;
        if (!jchess_bridge::validate_position_command(raw, err)) {
            g_state.emit_line("info string error " + err);
            return "";
        }
        return raw;
    }
    if (cmd == "setoption") {
        std::string name;
        std::string val;
        if (!jchess_bridge::parse_setoption(raw, name, val)) {
            return "";
        }
        std::string low = jchess_bridge::to_lower_ascii(name);
        if (low == "syzygypath" || low == "debug log file" || low == "evalfile") {
            return "";
        }
        if (low == "threads") {
            int n = std::atoi(val.c_str());
            n = std::max(jchess_bridge::kMinIosThreads, std::min(n, jchess_bridge::kMaxIosThreads));
            return "setoption name Threads value " + std::to_string(n);
        }
        if (low == "hash") {
            int mb = std::atoi(val.c_str());
            mb = std::max(jchess_bridge::kMinIosHashMb, std::min(mb, jchess_bridge::kMaxIosGplHashMb));
            return "setoption name Hash value " + std::to_string(mb);
        }
        if (low == "multipv") {
            int pv = std::atoi(val.c_str());
            pv = std::max(jchess_bridge::kMinIosMultiPv, std::min(pv, jchess_bridge::kMaxIosMultiPv));
            return "setoption name MultiPV value " + std::to_string(pv);
        }
        return raw;
    }
    return raw;
}

static void stockfish_uci_main() {
    std::call_once(g_sf_init_once, []() {
        Stockfish::Attacks::init();
        Stockfish::Position::init();
    });

    char prog_name[] = "stockfish";
    char *argv[] = {prog_name, nullptr};
    Stockfish::CommandLine cli(1, argv);
    Stockfish::UCIEngine uci(std::move(cli));
    Stockfish::Tune::init(uci.engine_options());

    // Bind verified disk NNUE via Stockfish's `EvalFile` option before first `go`.
    std::istringstream eval_iss("name EvalFile value " + g_eval_file_path);
    uci.engine_options().setoption(eval_iss);
    std::istringstream hash_iss("name Hash value 16");
    uci.engine_options().setoption(hash_iss);
    std::istringstream thr_iss("name Threads value 1");
    uci.engine_options().setoption(thr_iss);

    std::string line;
    while (g_state.wait_pop_input(line)) {
        std::string safe = sanitize_sf_command(line);
        if (safe.empty()) {
            continue;
        }
        if (!uci.jchess_process_line(safe)) {
            break;
        }
    }
    uci.jchess_process_line("stop");
    g_state.running.store(false);
}

} // namespace

// Hook called by staged Stockfish `sync_cout` macro (in patched `misc.h`) and fault handlers.
extern "C" {

std::ostream &jchess_stockfish_ostream(void) {
    return g_bridge_ostream;
}

void jchess_stockfish_record_fault(const char *msg) {
    if (msg) {
        g_state.record_fault(msg);
        g_state.emit_line(std::string("info string error ") + msg);
    }
}

__attribute__((visibility("default")))
int32_t jchess_uci_start(const char *nnue_dir) {
    std::lock_guard<std::mutex> lk(g_state.life_mu);
    if (g_state.running.load()) {
        return 0;
    }
    if (g_state.uci_thread.joinable()) {
        g_state.uci_thread.join();
    }
    g_state.reset_queues_locked();
    if (!nnue_dir || nnue_dir[0] == '\0') {
        g_state.record_fault("missing_stockfish_nnue_dir");
        return -1;
    }
    std::string eval_path = std::string(nnue_dir) + "/stockfish/nn-1a298aa575a0.nnue";
    if (!jchess_bridge::file_readable_nonempty(eval_path)) {
        g_state.record_fault("missing_stockfish_nnue_file");
        return -2;
    }
    g_eval_file_path = std::move(eval_path);
    g_state.stop_requested.store(false);
    g_state.running.store(true);
    g_state.uci_thread = std::thread(stockfish_uci_main);
    return 0;
}

__attribute__((visibility("default")))
int32_t jchess_uci_send(const char *line) {
    return g_state.enqueue_input(line);
}

__attribute__((visibility("default")))
intptr_t jchess_uci_read(char *buf, size_t max_len) {
    return g_state.read_output(buf, max_len);
}

__attribute__((visibility("default")))
void jchess_uci_stop(void) {
    std::lock_guard<std::mutex> lk(g_state.life_mu);
    g_state.stop_requested.store(true);
    {
        std::lock_guard<std::mutex> in_lk(g_state.in_mu);
        g_state.in_lines.push_back("quit");
    }
    g_state.in_cv.notify_all();
    if (g_state.uci_thread.joinable()) {
        g_state.uci_thread.join();
    }
    g_state.running.store(false);
}

__attribute__((visibility("default")))
bool jchess_uci_running(void) {
    return g_state.running.load();
}

__attribute__((visibility("default")))
intptr_t jchess_uci_last_fault(char *buf, size_t max_len) {
    return g_state.copy_last_fault(buf, max_len);
}

} // extern "C"
