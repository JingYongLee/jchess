// Library-safe iOS dynamic framework C-ABI bridge for Leela Chess Zero 0.32.1 (GPL-3.0-or-later).
// Compiled with C++20, Eigen CPU backend (-Dblas=true -Dopenblas=false -Daccelerate=false -Dembed=false),
// linked with -Wl,-force_load on libjchess_lc0_core.a so REGISTER_NETWORK("eigen") and
// REGISTER_SEARCH("classic") static initializers are preserved.

#include "jchess_bridge_common.hpp"

#include "chess/bitboard.h"
#include "chess/uciloop.h"
#include "engine.h"
#include "neural/shared_params.h"
#include "search/register.h"
#include "utils/exception.h"
#include "utils/optionsparser.h"

#include <exception>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

namespace {

static jchess_bridge::BridgeState g_state;
static std::once_flag g_lc0_init_once;
static std::string g_weights_path;

class BridgeUciResponder : public lczero::StringUciResponder {
public:
    void SendRawResponses(const std::vector<std::string> &responses) override {
        for (const std::string &resp : responses) {
            g_state.emit_line(resp);
        }
    }
};

static std::string sanitize_lc0_command(const std::string &raw) {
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
        if (low == "syzygypath" || low == "logfile" || low == "hash" || low == "skill level" || low == "skill_level") {
            return "";
        }
        if (low == "threads") {
            int n = std::max(jchess_bridge::kMinIosThreads, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosThreads));
            return "setoption name Threads value " + std::to_string(n);
        }
        if (low == "multipv") {
            int pv = std::max(jchess_bridge::kMinIosMultiPv, std::min(std::atoi(val.c_str()), jchess_bridge::kMaxIosMultiPv));
            return "setoption name MultiPV value " + std::to_string(pv);
        }
        if (low == "nncachesize") {
            int sz = std::max(1000, std::min(std::atoi(val.c_str()), 100000));
            return "setoption name NNCacheSize value " + std::to_string(sz);
        }
        if (low == "ramlimitmb") {
            int mb = std::max(64, std::min(std::atoi(val.c_str()), 384));
            return "setoption name RamLimitMb value " + std::to_string(mb);
        }
        return raw;
    }
    return raw;
}

static void lc0_uci_main() {
    try {
        std::call_once(g_lc0_init_once, []() {
            lczero::InitializeMagicBitboards();
        });

        lczero::OptionsParser parser;
        lczero::Engine::PopulateOptions(&parser);

        lczero::SearchFactory *factory = lczero::SearchManager::Get()->GetFactoryByName("classic");
        if (!factory) {
            g_state.record_fault("lc0_classic_search_factory_missing");
            g_state.emit_line("info string error Lc0 classic search factory missing");
            g_state.running.store(false);
            return;
        }
        factory->PopulateParams(&parser);

        BridgeUciResponder responder;
        responder.PopulateParams(&parser);
        lczero::SharedBackendParams::Populate(&parser);

        // Enforce strict mobile Jetsam-safe defaults before Engine creation.
        const std::pair<const char *, std::string> defaults[] = {
            {"WeightsFile", g_weights_path},
            {"Backend", "eigen"},
            {"BackendOptions", "batch_size=8"},
            {"Threads", "1"},
            {"NNCacheSize", "50000"},
            {"RamLimitMb", "256"},
            {"MinibatchSize", "4"},
            {"TaskWorkers", "0"},
            {"MaxConcurrentSearchers", "1"},
            {"UCI_ShowWDL", "true"},
            {"UCI_ShowMovesLeft", "true"},
        };
        for (const auto &kv : defaults) {
            try {
                parser.SetUciOption(kv.first, kv.second);
            } catch (const std::exception &) {
                // Ignore options not registered in this build configuration.
            }
        }

        lczero::Engine engine(*factory, parser.GetOptionsDict());
        lczero::UciLoop loop(&responder, &parser, &engine);

        std::string line;
        while (g_state.wait_pop_input(line)) {
            std::string safe = sanitize_lc0_command(line);
            if (safe.empty()) {
                continue;
            }
            if (safe == "quit") {
                engine.Stop();
                engine.Wait();
                break;
            }
            try {
                if (!loop.ProcessLine(safe)) {
                    engine.Stop();
                    engine.Wait();
                    break;
                }
            } catch (const lczero::Exception &ex) {
                g_state.emit_line(std::string("info string error ") + ex.what());
            } catch (const std::exception &ex) {
                g_state.record_fault(std::string("lc0_line_exception: ") + ex.what());
                g_state.emit_line(std::string("info string error ") + ex.what());
            }
        }

        engine.Stop();
        engine.Wait();
    } catch (const std::exception &ex) {
        g_state.record_fault(std::string("lc0_fatal: ") + ex.what());
        g_state.emit_line(std::string("info string error ") + ex.what());
    }
    g_state.running.store(false);
}

} // namespace

extern "C" {

void jchess_lc0_record_fault(const char *msg) {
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
        g_state.record_fault("missing_lc0_weights_dir");
        return -1;
    }
    std::string wpath = std::string(nnue_dir) + "/lc0/t1-256x10-distilled-swa-2432500.pb.gz";
    if (!jchess_bridge::file_readable_nonempty(wpath)) {
        g_state.record_fault("missing_lc0_weights_file");
        return -2;
    }
    g_weights_path = std::move(wpath);
    g_state.stop_requested.store(false);
    g_state.running.store(true);
    g_state.uci_thread = std::thread(lc0_uci_main);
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
