// Library-safe iOS dynamic framework C-ABI bridge for Berserk 14 (GPL-3.0-or-later).
// Compiled with -DJCHESS_BERSERK_NO_EMBED -DNDEBUG -fvisibility=hidden.
// Loads disk-staged NNUE from <nnue_dir>/berserk/berserk-9b84c340af7e.nn via LoadNetwork().
// C11 <stdatomic.h> engine internals stay strictly inside C TUs (patched uci.c).

#include "jchess_bridge_common.hpp"

#include <cstdarg>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

extern "C" {
int jchess_berserk_printf(const char *fmt, ...);
void jchess_berserk_record_fault(const char *msg);
void jchess_berserk_init_engine(void);
int jchess_berserk_load_network(const char *path);
void jchess_berserk_reset_board(void);
void jchess_berserk_stop_search(void);
int jchess_berserk_handle_line(char *line);
}

namespace {

static jchess_bridge::BridgeState g_state;
static std::once_flag g_berserk_init_once;
static std::string g_berserk_net_path;

static std::string sanitize_berserk_command(const std::string &raw) {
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
        if (low == "syzygypath" || low == "evalfile") {
            return "";
        }
        if (low == "hash") {
            int mb = std::max(jchess_bridge::kMinIosHashMb, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosGplHashMb));
            return "setoption name Hash value " + std::to_string(mb);
        }
        if (low == "threads") {
            int thr = std::max(jchess_bridge::kMinIosThreads, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosThreads));
            return "setoption name Threads value " + std::to_string(thr);
        }
        if (low == "multipv") {
            int pv = std::max(jchess_bridge::kMinIosMultiPv, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosMultiPv));
            return "setoption name MultiPV value " + std::to_string(pv);
        }
        if (low == "contempt") {
            int c = std::max(-100, std::min(std::atoi(val.c_str()), 100));
            return "setoption name Contempt value " + std::to_string(c);
        }
        if (low == "moveoverhead" || low == "move overhead") {
            int mo = std::max(0, std::min(std::atoi(val.c_str()), 5000));
            return "setoption name MoveOverhead value " + std::to_string(mo);
        }
        return raw;
    }
    return raw;
}

static void berserk_uci_main() {
    jchess_berserk_reset_board();
    std::string line;
    while (g_state.wait_pop_input(line)) {
        std::string safe = sanitize_berserk_command(line);
        if (safe.empty()) {
            continue;
        }
        std::vector<char> mut_buf(safe.begin(), safe.end());
        mut_buf.push_back('\0');
        if (!jchess_berserk_handle_line(mut_buf.data())) {
            break;
        }
    }
    jchess_berserk_stop_search();
    g_state.running.store(false);
}

} // namespace

extern "C" {

int jchess_berserk_printf(const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    int n = g_state.vprintf_output(fmt, args);
    va_end(args);
    return n;
}

void jchess_berserk_record_fault(const char *msg) {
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
        g_state.record_fault("missing_berserk_nnue_dir");
        return -1;
    }
    std::string net_path = std::string(nnue_dir) + "/berserk/berserk-9b84c340af7e.nn";
    if (!jchess_bridge::file_readable_nonempty(net_path)) {
        g_state.record_fault("missing_berserk_nnue_file");
        return -2;
    }
    g_berserk_net_path = net_path;

    std::call_once(g_berserk_init_once, []() {
        jchess_berserk_init_engine();
    });
    if (!jchess_berserk_load_network(g_berserk_net_path.c_str())) {
        g_state.record_fault("berserk_load_network_failed");
        return -4;
    }

    g_state.stop_requested.store(false);
    g_state.running.store(true);
    g_state.uci_thread = std::thread(berserk_uci_main);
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
    jchess_berserk_stop_search();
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
