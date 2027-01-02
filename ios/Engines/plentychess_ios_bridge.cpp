// Library-safe iOS dynamic framework C-ABI bridge for PlentyChess 8 (GPL-3.0-or-later).
// Compiled with -DARCH_ARM -march=armv8-a+simd -DJCHESS_IOS_NETWORK_FILE -DNDEBUG -fvisibility=hidden.
// Loads host-processed ARM64 network from <nnue_dir>/plentychess/processed-arm64-ios.bin.

#include "jchess_bridge_common.hpp"

#include "bitboard.h"
#include "board.h"
#include "magic.h"
#include "nnue.h"
#include "search.h"
#include "thread.h"
#include "tt.h"
#include "uci.h"
#include "zobrist.h"

#include <exception>
#include <mutex>
#include <sstream>
#include <string>

bool jchess_plenty_init_network_file(const char *path);
void jchess_plenty_prepare_defaults(void);
bool jchess_plenty_process_line(const std::string &line);
void jchess_plenty_stop_and_exit_threads(void);

namespace {

static jchess_bridge::BridgeState g_state;
static jchess_bridge::BridgeStreamBuf g_stream_buf(g_state);
static std::ostream g_bridge_ostream(&g_stream_buf);
static std::once_flag g_plenty_init_once;
static std::string g_plenty_net_path;

static std::string sanitize_plenty_command(const std::string &raw) {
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
        if (low == "syzygypath" || low == "syzygyprobelimit" || low == "datagen") {
            return "";
        }
        if (low == "threads") {
            int n = std::max(jchess_bridge::kMinIosThreads, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosThreads));
            return "setoption name Threads value " + std::to_string(n);
        }
        if (low == "hash") {
            int mb = std::max(jchess_bridge::kMinIosHashMb, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosGplHashMb));
            return "setoption name Hash value " + std::to_string(mb);
        }
        if (low == "multipv") {
            int pv = std::max(jchess_bridge::kMinIosMultiPv, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosMultiPv));
            return "setoption name MultiPV value " + std::to_string(pv);
        }
        return raw;
    }
    return raw;
}

static void plenty_uci_main() {
    try {
        jchess_plenty_prepare_defaults();
        std::string line;
        while (g_state.wait_pop_input(line)) {
            std::string safe = sanitize_plenty_command(line);
            if (safe.empty()) {
                continue;
            }
            try {
                if (!jchess_plenty_process_line(safe)) {
                    break;
                }
            } catch (const std::exception &ex) {
                g_state.record_fault(std::string("plenty_line_exception: ") + ex.what());
                g_state.emit_line(std::string("info string error ") + ex.what());
            }
        }
    } catch (const std::exception &ex) {
        g_state.record_fault(std::string("plenty_fatal: ") + ex.what());
        g_state.emit_line(std::string("info string error ") + ex.what());
    }
    jchess_plenty_stop_and_exit_threads();
    g_state.running.store(false);
}

} // namespace

extern "C" {

std::ostream &jchess_plenty_ostream(void) {
    return g_bridge_ostream;
}

void jchess_plenty_record_fault(const char *msg) {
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
        g_state.record_fault("missing_plentychess_nnue_dir");
        return -1;
    }
    std::string net_path = std::string(nnue_dir) + "/plentychess/processed-arm64-ios.bin";
    if (!jchess_bridge::file_readable_nonempty(net_path)) {
        g_state.record_fault("missing_plentychess_processed_net");
        return -2;
    }
    g_plenty_net_path = net_path;

    try {
        std::call_once(g_plenty_init_once, []() {
            generateMagics();
            BB::init();
            initReductions();
            Zobrist::init();
        });
        if (!jchess_plenty_init_network_file(g_plenty_net_path.c_str())) {
            g_state.record_fault("plentychess_network_load_failed");
            return -3;
        }
        TT.clear();
    } catch (const std::exception &ex) {
        g_state.record_fault(std::string("plentychess_init_exception: ") + ex.what());
        return -4;
    }

    g_state.stop_requested.store(false);
    g_state.running.store(true);
    g_state.uci_thread = std::thread(plenty_uci_main);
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
