// Library-safe iOS C-ABI wrapper for Patricia 5.1 (MIT).
// Exposes jchess_uci_start / jchess_uci_send / jchess_uci_read / jchess_uci_stop
// with in-memory line queues (no stdin/stdout redirection) and cooperative shutdown
// (never calls exit() or std::exit() inside the iOS host process).

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>

namespace jchess_patricia {

static std::mutex g_out_mu;
static std::deque<std::string> g_out_lines;
static std::string g_out_partial;

static std::mutex g_in_mu;
static std::condition_variable g_in_cv;
static std::deque<std::string> g_in_lines;

static std::mutex g_life_mu;
static std::atomic<bool> g_running{false};
static std::atomic<bool> g_stop_requested{false};
static std::thread g_uci_thread;

static int bridge_printf(const char *fmt, ...) {
    char stack_buf[2048];
    va_list args;
    va_start(args, fmt);
    int n = std::vsnprintf(stack_buf, sizeof(stack_buf), fmt, args);
    va_end(args);
    if (n <= 0) {
        return n;
    }

    std::string chunk;
    if (static_cast<size_t>(n) < sizeof(stack_buf)) {
        chunk.assign(stack_buf, static_cast<size_t>(n));
    } else {
        chunk.resize(static_cast<size_t>(n));
        va_list args2;
        va_start(args2, fmt);
        std::vsnprintf(chunk.data(), chunk.size() + 1, fmt, args2);
        va_end(args2);
    }

    std::lock_guard<std::mutex> lk(g_out_mu);
    g_out_partial.append(chunk);
    size_t pos = 0;
    while (true) {
        size_t nl = g_out_partial.find('\n', pos);
        if (nl == std::string::npos) {
            break;
        }
        std::string line = g_out_partial.substr(pos, nl - pos);
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (!line.empty()) {
            if (g_out_lines.size() >= 4096) {
                g_out_lines.pop_front();
            }
            g_out_lines.push_back(std::move(line));
        }
        pos = nl + 1;
    }
    if (pos > 0) {
        g_out_partial.erase(0, pos);
    }
    return n;
}

} // namespace jchess_patricia

// Redirect Patricia's printf output to our thread-safe line queue (never touches process stdout).
#define printf(...) ::jchess_patricia::bridge_printf(__VA_ARGS__)

#include "human.h"
#include "search.h"

#undef printf

namespace jchess_patricia {

static constexpr std::array<int, 20> kSkillLevels = {
    500,  800,  1000, 1200, 1300, 1400, 1500, 1600, 1700, 1800,
    1900, 2000, 2100, 2200, 2300, 2400, 2500, 2650, 2800, 3000};

static Move uci_to_internal_move(const Position &position, const std::string &uci_str) {
    std::array<Move, ListSize> list;
    int nmoves = movegen_dispatch<Generate::GenAll>(
        position,
        list.data(),
        attacks_square(position, get_king_pos(position, position.color), position.color ^ 1));
    for (int i = 0; i < nmoves; ++i) {
        if (internal_to_uci(position, list[i]) == uci_str) {
            return list[i];
        }
    }
    return 0;
}

static void launch_search_thread(Position &position, ThreadInfo &thread_info, std::thread &s) {
    if (thread_info.is_human) {
        s = std::thread(search_human, std::ref(position), std::ref(thread_info));
    } else {
        s = std::thread(search_position, std::ref(position), std::ref(thread_info), std::ref(TT));
    }
}

static void stop_worker_threads() {
    thread_data.stop = true;
    thread_data.terminate = true;
    if (!thread_data.threads.empty()) {
        reset_barrier.arrive_and_wait();
        idle_barrier.arrive_and_wait();
        for (auto &t : thread_data.threads) {
            if (t.joinable()) {
                t.join();
            }
        }
    }
    thread_data.thread_infos.clear();
    thread_data.threads.clear();
    thread_data.terminate = false;
    thread_data.num_threads = 1;
    reset_barrier.reset(1);
    idle_barrier.reset(1);
    search_end_barrier.reset(1);
}

static void uci_loop_main() {
    Position position;
    auto thread_info = std::make_unique<ThreadInfo>();

    static std::once_flag init_once;
    std::call_once(init_once, []() {
        init_LMR();
        init_bbs();
    });

    new_game(*thread_info, TT);
    set_board(position, *thread_info,
              "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");

    std::thread search_thr;

    while (true) {
        std::string input;
        {
            std::unique_lock<std::mutex> lk(g_in_mu);
            g_in_cv.wait(lk, []() { return !g_in_lines.empty() || g_stop_requested.load(); });
            if (g_in_lines.empty() && g_stop_requested.load()) {
                break;
            }
            input = std::move(g_in_lines.front());
            g_in_lines.pop_front();
        }

        std::istringstream input_stream(input);
        std::string command;
        input_stream >> std::skipws >> command;
        if (command.empty()) {
            continue;
        }

        if (command == "quit") {
            thread_data.stop = true;
            if (search_thr.joinable()) {
                search_thr.join();
            }
            stop_worker_threads();
            break;
        } else if (command == "uci") {
            bridge_printf(
                "id name Patricia 5.1\n"
                "id author Adam Kulju\n"
                "option name Hash type spin default 32 min 1 max 131072\n"
                "option name Threads type spin default 1 min 1 max 1024\n"
                "option name SyzygyPath type string default null\n"
                "option name MultiPV type spin default 1 min 1 max 255\n"
                "option name Skill_Level type spin default 21 min 1 max 21\n"
                "option name Move_Overhead type spin default 50 min 0 max 5000\n"
                "option name UCI_Chess960 type check default false\n"
                "uciok\n");
        } else if (command == "isready") {
            bridge_printf("readyok\n");
        } else if (command == "setoption") {
            std::string tok;
            std::string name;
            input_stream >> tok >> name >> tok; // name <name> value
            if (name == "UCI_LimitStrength" || name == "UCI_Chess960") {
                std::string v;
                input_stream >> v;
                thread_data.is_frc = (v == "true");
            } else if (name == "SyzygyPath") {
                std::string v;
                input_stream >> v;
                tb_init(v.c_str());
            } else {
                int val = 0;
                if (input_stream >> val) {
                    if (name == "Hash") {
                        int clamped = std::max(1, std::min(val, 256));
                        resize_TT(clamped);
                    } else if (name == "Threads") {
                        int clamped = std::max(1, std::min(val, 4));
                        thread_data.stop = true;
                        if (search_thr.joinable()) {
                            search_thr.join();
                        }
                        stop_worker_threads();
                        thread_data.num_threads = clamped;
                        reset_barrier.reset(clamped);
                        idle_barrier.reset(clamped);
                        search_end_barrier.reset(clamped);
                        for (int i = 0; i < clamped - 1; ++i) {
                            thread_data.thread_infos.emplace_back();
                            thread_data.threads.emplace_back(loop, i);
                        }
                    } else if (name == "Skill_Level") {
                        int clamped = std::max(1, std::min(val, 21));
                        if (clamped == 21) {
                            thread_info->is_human = false;
                        } else {
                            thread_info->is_human = true;
                            int to_elo = kSkillLevels[static_cast<size_t>(clamped - 1)];
                            thread_info->cp_loss = 120 - (to_elo / 25);
                        }
                    } else if (name == "MultiPV") {
                        thread_info->multipv = std::max(1, std::min(val, 255));
                    } else if (name == "Move_Overhead") {
                        thread_data.move_overhead = std::max(0, std::min(val, 5000));
                    }
                }
            }
        } else if (command == "stop") {
            thread_data.stop = true;
            if (search_thr.joinable()) {
                search_thr.join();
            }
        } else if (command == "ucinewgame") {
            thread_data.stop = true;
            if (search_thr.joinable()) {
                search_thr.join();
            }
            new_game(*thread_info, TT);
            set_board(position, *thread_info,
                      "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
        } else if (command == "position") {
            thread_info->game_ply = 6;
            std::string setup;
            input_stream >> setup;
            if (setup == "fen") {
                std::string fen;
                for (int i = 0; i < 6; ++i) {
                    std::string sub;
                    if (input_stream >> sub) {
                        fen += sub + " ";
                    }
                }
                if (!fen.empty()) {
                    set_board(position, *thread_info, fen);
                }
            } else {
                set_board(position, *thread_info,
                          "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
            }
            calculate(position);
            std::string has_moves;
            if (input_stream >> has_moves && has_moves == "moves") {
                std::string mv_s;
                while (input_stream >> mv_s) {
                    Move mv = uci_to_internal_move(position, mv_s);
                    if (mv == 0) {
                        break;
                    }
                    ss_push(position, *thread_info, mv);
                    make_move(position, mv);
                }
            }
        } else if (command == "go") {
            thread_info->start_time = std::chrono::steady_clock::now();
            for (size_t i = 0; i < thread_data.thread_infos.size(); ++i) {
                while (thread_data.thread_infos[i].searching) {
                    std::this_thread::yield();
                }
            }
            if (search_thr.joinable()) {
                search_thr.join();
            }
            thread_data.stop = false;
            thread_info->max_nodes_searched = UINT64_MAX / 2;
            thread_info->max_iter_depth = MaxSearchDepth;

            int color = position.color;
            int time_ms = INT32_MAX;
            int inc_ms = 0;
            bool fixed_movetime = false;
            std::string token;
            while (input_stream >> token) {
                if (token == "wtime" && color == Colors::White) {
                    input_stream >> time_ms;
                } else if (token == "btime" && color == Colors::Black) {
                    input_stream >> time_ms;
                } else if (token == "winc" && color == Colors::White) {
                    input_stream >> inc_ms;
                } else if (token == "binc" && color == Colors::Black) {
                    input_stream >> inc_ms;
                } else if (token == "nodes") {
                    uint64_t nodes = 0;
                    input_stream >> nodes;
                    thread_info->max_nodes_searched = nodes;
                } else if (token == "depth") {
                    int depth = 0;
                    input_stream >> depth;
                    thread_info->max_iter_depth = depth;
                } else if (token == "movetime") {
                    int mt = 0;
                    input_stream >> mt;
                    thread_info->max_time = std::max(2, mt - thread_data.move_overhead);
                    thread_info->opt_time = INT32_MAX / 2;
                    fixed_movetime = true;
                    break;
                }
            }
            if (!fixed_movetime) {
                time_ms = std::max(2, time_ms - thread_data.move_overhead);
                thread_info->max_time = time_ms * 8 / 10;
                thread_info->opt_time = (time_ms / 20 + inc_ms) * 6 / 10;
            }
            launch_search_thread(position, *thread_info, search_thr);
        }
    }

    thread_data.stop = true;
    if (search_thr.joinable()) {
        search_thr.join();
    }
    stop_worker_threads();
    g_running.store(false);
}

} // namespace jchess_patricia

extern "C" {

__attribute__((visibility("default")))
int32_t jchess_uci_start(const char * /*nnue_dir*/) {
    std::lock_guard<std::mutex> lk(jchess_patricia::g_life_mu);
    if (jchess_patricia::g_running.load()) {
        return 0;
    }
    if (jchess_patricia::g_uci_thread.joinable()) {
        jchess_patricia::g_uci_thread.join();
    }
    {
        std::lock_guard<std::mutex> in_lk(jchess_patricia::g_in_mu);
        jchess_patricia::g_in_lines.clear();
    }
    {
        std::lock_guard<std::mutex> out_lk(jchess_patricia::g_out_mu);
        jchess_patricia::g_out_lines.clear();
        jchess_patricia::g_out_partial.clear();
    }
    jchess_patricia::g_stop_requested.store(false);
    jchess_patricia::g_running.store(true);
    jchess_patricia::g_uci_thread = std::thread(jchess_patricia::uci_loop_main);
    return 0;
}

__attribute__((visibility("default")))
int32_t jchess_uci_send(const char *line) {
    if (!line || !jchess_patricia::g_running.load()) {
        return -1;
    }
    std::string raw(line);
    std::istringstream ss(raw);
    std::string sub;
    {
        std::lock_guard<std::mutex> lk(jchess_patricia::g_in_mu);
        while (std::getline(ss, sub)) {
            if (!sub.empty() && sub.back() == '\r') {
                sub.pop_back();
            }
            if (!sub.empty()) {
                jchess_patricia::g_in_lines.push_back(std::move(sub));
            }
        }
    }
    jchess_patricia::g_in_cv.notify_one();
    return 0;
}

__attribute__((visibility("default")))
intptr_t jchess_uci_read(char *buf, size_t max_len) {
    if (!buf || max_len == 0) {
        return -1;
    }
    std::lock_guard<std::mutex> lk(jchess_patricia::g_out_mu);
    if (jchess_patricia::g_out_lines.empty()) {
        return jchess_patricia::g_running.load() ? 0 : -1;
    }
    std::string line = std::move(jchess_patricia::g_out_lines.front());
    jchess_patricia::g_out_lines.pop_front();
    size_t n = std::min(line.size(), max_len - 1);
    std::memcpy(buf, line.data(), n);
    buf[n] = '\0';
    return static_cast<intptr_t>(n);
}

__attribute__((visibility("default")))
void jchess_uci_stop(void) {
    std::lock_guard<std::mutex> lk(jchess_patricia::g_life_mu);
    jchess_patricia::g_stop_requested.store(true);
    {
        std::lock_guard<std::mutex> in_lk(jchess_patricia::g_in_mu);
        jchess_patricia::g_in_lines.push_back("quit");
    }
    jchess_patricia::g_in_cv.notify_all();
    if (jchess_patricia::g_uci_thread.joinable()) {
        jchess_patricia::g_uci_thread.join();
    }
    jchess_patricia::g_running.store(false);
}

} // extern "C"
