// Library-safe iOS C-ABI wrapper for Patricia 5.1 (MIT).
// Exposes jchess_uci_start / jchess_uci_send / jchess_uci_read / jchess_uci_stop /
// jchess_uci_running / jchess_uci_last_fault with a single order-preserving output queue
// (lossless critical lines + bounded info lines keeping latest score per PV before bestmove,
// 16 KiB line limit, bounded input queue and move history) and cooperative shutdown
// (never calls exit() or std::exit() inside the iOS host process).

#include <algorithm>
#include <array>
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
#include <vector>

namespace jchess_patricia {

static constexpr size_t kMaxUciLineBytes = 16384;
static constexpr size_t kMaxInLineBytes = 16384;
static constexpr size_t kMaxInfoOutQueue = 2048;
static constexpr size_t kMaxInQueue = 512;
static constexpr size_t kInitialGamePly = 6;
static constexpr size_t kMaxPositionMoves = 1500;

struct OutLine {
    std::string line;
    bool critical = false;
    int multipv = 1;
    bool has_score = false;
};

static std::mutex g_out_mu;
static std::deque<OutLine> g_out_lines;
static size_t g_info_out_count = 0;
static std::string g_out_partial;

static std::mutex g_in_mu;
static std::condition_variable g_in_cv;
static std::deque<std::string> g_in_lines;

static std::mutex g_fault_mu;
static std::string g_last_fault;

static std::mutex g_life_mu;
static std::atomic<bool> g_running{false};
static std::atomic<bool> g_stop_requested{false};
static std::thread g_uci_thread;

static void record_fault(const std::string &msg) {
    std::lock_guard<std::mutex> lk(g_fault_mu);
    g_last_fault = msg;
}

static bool is_critical_uci_line(const std::string &line) {
    return line == "uciok"
        || line == "readyok"
        || line.rfind("bestmove", 0) == 0
        || line.rfind("id ", 0) == 0
        || line.rfind("option ", 0) == 0
        || line.rfind("info string error", 0) == 0;
}

static void parse_info_meta(const std::string &line, int &out_multipv, bool &out_has_score) {
    out_multipv = 1;
    out_has_score = false;
    std::istringstream ss(line);
    std::string tok;
    while (ss >> tok) {
        if (tok == "multipv") {
            int pv = 1;
            if (ss >> pv && pv > 0) {
                out_multipv = pv;
            }
        } else if (tok == "score") {
            out_has_score = true;
        }
    }
}

static void evict_one_info_line_locked() {
    std::vector<int> seen_score_pvs;
    size_t oldest_non_score = SIZE_MAX;
    size_t oldest_superseded = SIZE_MAX;
    size_t oldest_info = SIZE_MAX;
    for (size_t idx = g_out_lines.size(); idx-- > 0;) {
        const OutLine &entry = g_out_lines[idx];
        if (entry.critical) {
            if (entry.line.rfind("bestmove", 0) == 0) {
                seen_score_pvs.clear();
            }
            continue;
        }
        oldest_info = idx;
        if (!entry.has_score) {
            oldest_non_score = idx;
        } else {
            bool already_seen = std::find(seen_score_pvs.begin(), seen_score_pvs.end(), entry.multipv) != seen_score_pvs.end();
            if (already_seen) {
                oldest_superseded = idx;
            } else {
                seen_score_pvs.push_back(entry.multipv);
            }
        }
    }
    size_t victim = (oldest_non_score != SIZE_MAX)
        ? oldest_non_score
        : ((oldest_superseded != SIZE_MAX) ? oldest_superseded : oldest_info);
    if (victim != SIZE_MAX) {
        g_out_lines.erase(g_out_lines.begin() + static_cast<std::ptrdiff_t>(victim));
        if (g_info_out_count > 0) {
            --g_info_out_count;
        }
    }
}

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
    if (g_out_partial.size() > kMaxUciLineBytes * 2) {
        // Guard against unbounded partial lines lacking a newline.
        g_out_partial.erase(0, g_out_partial.size() - kMaxUciLineBytes);
    }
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
        if (line.size() > kMaxUciLineBytes) {
            line.resize(kMaxUciLineBytes);
        }
        if (!line.empty()) {
            bool crit = is_critical_uci_line(line);
            if (crit) {
                // Critical control lines (bestmove/readyok/uciok/id/option) are NEVER dropped
                // and stay in their exact original emission order relative to info lines.
                g_out_lines.push_back(OutLine{std::move(line), true, 0, false});
            } else {
                while (g_info_out_count >= kMaxInfoOutQueue) {
                    evict_one_info_line_locked();
                }
                int mpv = 1;
                bool has_sc = false;
                parse_info_meta(line, mpv, has_sc);
                g_out_lines.push_back(OutLine{std::move(line), false, mpv, has_sc});
                ++g_info_out_count;
            }
        }
        pos = nl + 1;
    }
    if (pos > 0) {
        g_out_partial.erase(0, pos);
    }
    return n;
}

} // namespace jchess_patricia

// Redirect Patricia's printf output to our thread-safe 2-lane line queue (never touches process stdout).
#define printf(...) ::jchess_patricia::bridge_printf(__VA_ARGS__)

#include "human.h"
#include "search.h"

#undef printf

namespace jchess_patricia {

static_assert(
    kInitialGamePly + kMaxPositionMoves + static_cast<size_t>(MaxSearchDepth) + 64 < static_cast<size_t>(GameSize),
    "Patricia game_hist must keep worst-case search depth headroom beyond kMaxPositionMoves"
);

static constexpr std::array<int, 20> kSkillLevels = {
    500,  800,  1000, 1200, 1300, 1400, 1500, 1600, 1700, 1800,
    1900, 2000, 2100, 2200, 2300, 2400, 2500, 2650, 2800, 3000};

static bool is_valid_fen_for_patricia(const std::vector<std::string> &tokens) {
    if (tokens.size() < 4 || tokens.size() > 6) {
        return false;
    }
    const std::string &board = tokens[0];
    int ranks = 1;
    int files = 0;
    int wk = 0;
    int bk = 0;
    for (char c : board) {
        if (c == '/') {
            if (files != 8) {
                return false;
            }
            ranks += 1;
            files = 0;
        } else if (c >= '1' && c <= '8') {
            files += (c - '0');
            if (files > 8) {
                return false;
            }
        } else {
            switch (c) {
            case 'P':
            case 'N':
            case 'B':
            case 'R':
            case 'Q':
            case 'p':
            case 'n':
            case 'b':
            case 'r':
            case 'q':
                files += 1;
                break;
            case 'K':
                wk += 1;
                files += 1;
                break;
            case 'k':
                bk += 1;
                files += 1;
                break;
            default:
                return false;
            }
            if (files > 8) {
                return false;
            }
        }
    }
    if (ranks != 8 || files != 8 || wk != 1 || bk != 1) {
        return false;
    }
    if (tokens[1] != "w" && tokens[1] != "b") {
        return false;
    }
    const std::string &castling = tokens[2];
    if (castling.empty()) {
        return false;
    }
    if (castling != "-") {
        for (char c : castling) {
            char lo = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
            bool ok = (lo == 'k' || lo == 'q' || (lo >= 'a' && lo <= 'h'));
            if (!ok) {
                return false;
            }
        }
    }
    const std::string &ep = tokens[3];
    if (ep != "-") {
        if (ep.size() != 2 || ep[0] < 'a' || ep[0] > 'h' || (ep[1] != '3' && ep[1] != '6')) {
            return false;
        }
    }
    return true;
}

static bool parse_setoption(const std::string &line, std::string &out_name, std::string &out_value) {
    std::istringstream ss(line);
    std::string tok;
    if (!(ss >> tok) || tok != "setoption") {
        return false;
    }
    if (!(ss >> tok) || tok != "name") {
        return false;
    }
    out_name.clear();
    out_value.clear();
    bool saw_value = false;
    while (ss >> tok) {
        if (!saw_value && tok == "value") {
            saw_value = true;
            continue;
        }
        if (!saw_value) {
            if (!out_name.empty()) {
                out_name.push_back(' ');
            }
            out_name.append(tok);
        } else {
            if (!out_value.empty()) {
                out_value.push_back(' ');
            }
            out_value.append(tok);
        }
    }
    return !out_name.empty();
}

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
            if (g_stop_requested.load()) {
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
                "option name Hash type spin default 32 min 8 max 128\n"
                "option name Threads type spin default 1 min 1 max 2\n"
                "option name MultiPV type spin default 1 min 1 max 255\n"
                "option name Skill_Level type spin default 21 min 1 max 21\n"
                "option name Move_Overhead type spin default 50 min 0 max 5000\n"
                "option name UCI_Chess960 type check default false\n"
                "uciok\n");
        } else if (command == "isready") {
            bridge_printf("readyok\n");
        } else if (command == "setoption") {
            std::string name;
            std::string val_str;
            if (!parse_setoption(input, name, val_str)) {
                continue;
            }
            if (name == "UCI_Chess960") {
                thread_data.is_frc = (val_str == "true");
            } else if (name == "UCI_LimitStrength" || name == "UCI_Elo") {
                // Patricia does not advertise UCI_LimitStrength/UCI_Elo; never toggle is_frc.
                continue;
            } else if (name == "SyzygyPath") {
                // Tablebases are not bundled on iOS; avoid tb_init file/mmap failures.
                continue;
            } else {
                std::istringstream val_ss(val_str);
                int val = 0;
                if (val_ss >> val) {
                    if (name == "Hash") {
                        int clamped = std::max(8, std::min(val, 128));
                        thread_data.stop = true;
                        if (search_thr.joinable()) {
                            search_thr.join();
                        }
                        resize_TT(clamped);
                    } else if (name == "Threads") {
                        int clamped = std::max(1, std::min(val, 2));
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
            thread_data.stop = true;
            if (search_thr.joinable()) {
                search_thr.join();
            }
            std::string setup;
            input_stream >> setup;
            bool position_valid = true;
            bool history_overflow = false;
            std::string target_fen;
            std::vector<std::string> move_tokens;

            if (setup == "fen") {
                std::vector<std::string> fen_tokens;
                std::string tok;
                bool in_moves = false;
                while (input_stream >> tok) {
                    if (tok == "moves") {
                        in_moves = true;
                        continue;
                    }
                    if (in_moves) {
                        if (move_tokens.size() >= kMaxPositionMoves) {
                            history_overflow = true;
                            break;
                        }
                        move_tokens.push_back(std::move(tok));
                    } else if (fen_tokens.size() < 6) {
                        fen_tokens.push_back(std::move(tok));
                    }
                }
                if (history_overflow) {
                    position_valid = false;
                    bridge_printf("info string error move history exceeds limit\n");
                } else if (!is_valid_fen_for_patricia(fen_tokens)) {
                    position_valid = false;
                    bridge_printf("info string error invalid FEN\n");
                } else {
                    target_fen = fen_tokens[0] + " " + fen_tokens[1] + " " + fen_tokens[2] + " " + fen_tokens[3];
                    std::string hm = (fen_tokens.size() >= 5) ? fen_tokens[4] : "0";
                    std::string fm = (fen_tokens.size() >= 6) ? fen_tokens[5] : "1";
                    target_fen += " " + hm + " " + fm;
                }
            } else if (setup == "startpos") {
                target_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
                std::string tok;
                if (input_stream >> tok) {
                    if (tok == "moves") {
                        while (input_stream >> tok) {
                            if (move_tokens.size() >= kMaxPositionMoves) {
                                history_overflow = true;
                                break;
                            }
                            move_tokens.push_back(std::move(tok));
                        }
                        if (history_overflow) {
                            position_valid = false;
                            bridge_printf("info string error move history exceeds limit\n");
                        }
                    }
                }
            } else {
                position_valid = false;
                bridge_printf("info string error unsupported position setup\n");
            }

            // Only mutate the board and history AFTER validating FEN and move-count bounds.
            if (position_valid) {
                set_board(position, *thread_info, target_fen);
                // Patricia indexes (ss - 1), (ss - 2), (ss - 4), (ss - 6) without bounds checks;
                // game_ply must always start at >= 6 (and ss_push increments it per move).
                thread_info->game_ply = static_cast<uint16_t>(kInitialGamePly);
                calculate(position);
                constexpr size_t kHardPlyCeiling =
                    static_cast<size_t>(GameSize) - static_cast<size_t>(MaxSearchDepth) - 16;
                for (const std::string &mv_s : move_tokens) {
                    if (static_cast<size_t>(thread_info->game_ply) >= kHardPlyCeiling) {
                        break;
                    }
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
            bool is_infinite = false;
            std::string token;
            while (input_stream >> token) {
                if (token == "infinite") {
                    is_infinite = true;
                } else if (token == "wtime" && color == Colors::White) {
                    input_stream >> time_ms;
                } else if (token == "btime" && color == Colors::Black) {
                    input_stream >> time_ms;
                } else if (token == "winc" && color == Colors::White) {
                    input_stream >> inc_ms;
                } else if (token == "binc" && color == Colors::Black) {
                    input_stream >> inc_ms;
                } else if (token == "nodes") {
                    uint64_t nodes = 0;
                    if (input_stream >> nodes && nodes > 0) {
                        thread_info->max_nodes_searched = nodes;
                    }
                } else if (token == "depth") {
                    int depth = 0;
                    if (input_stream >> depth && depth > 0) {
                        thread_info->max_iter_depth = std::min(depth, static_cast<int>(MaxSearchDepth));
                    }
                } else if (token == "movetime") {
                    int mt = 0;
                    if (input_stream >> mt) {
                        thread_info->max_time = std::max(2, mt - thread_data.move_overhead);
                        thread_info->opt_time = INT32_MAX / 2;
                        fixed_movetime = true;
                    }
                }
            }
            if (is_infinite && !fixed_movetime) {
                thread_info->max_time = INT32_MAX / 2;
                thread_info->opt_time = INT32_MAX / 2;
            } else if (!fixed_movetime) {
                int64_t safe_time = std::max<int64_t>(2, static_cast<int64_t>(time_ms) - thread_data.move_overhead);
                thread_info->max_time = static_cast<int>(std::min<int64_t>(INT32_MAX / 2, (safe_time * 8) / 10));
                thread_info->opt_time = static_cast<int>(std::min<int64_t>(INT32_MAX / 2, ((safe_time / 20) + inc_ms) * 6 / 10));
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
        jchess_patricia::g_info_out_count = 0;
        jchess_patricia::g_out_partial.clear();
    }
    {
        std::lock_guard<std::mutex> f_lk(jchess_patricia::g_fault_mu);
        jchess_patricia::g_last_fault.clear();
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
    std::vector<std::string> parsed;
    while (std::getline(ss, sub)) {
        if (!sub.empty() && sub.back() == '\r') {
            sub.pop_back();
        }
        if (sub.empty()) {
            continue;
        }
        if (sub.size() > jchess_patricia::kMaxInLineBytes) {
            jchess_patricia::record_fault("input_line_too_long");
            jchess_patricia::bridge_printf("info string error input line exceeds limit\n");
            return -1;
        }
        parsed.push_back(std::move(sub));
    }
    if (parsed.empty()) {
        return 0;
    }
    bool overflow = false;
    {
        std::lock_guard<std::mutex> lk(jchess_patricia::g_in_mu);
        size_t projected = jchess_patricia::g_in_lines.size();
        for (const std::string &item : parsed) {
            bool is_urgent = (item == "stop" || item == "quit");
            if (!is_urgent && projected >= jchess_patricia::kMaxInQueue) {
                overflow = true;
                break;
            }
            ++projected;
        }
        if (!overflow) {
            for (std::string &item : parsed) {
                jchess_patricia::g_in_lines.push_back(std::move(item));
            }
        }
    }
    if (overflow) {
        jchess_patricia::record_fault("input_queue_overflow");
        return -1;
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
    jchess_patricia::OutLine entry = std::move(jchess_patricia::g_out_lines.front());
    jchess_patricia::g_out_lines.pop_front();
    if (!entry.critical && jchess_patricia::g_info_out_count > 0) {
        --jchess_patricia::g_info_out_count;
    }
    size_t n = std::min(entry.line.size(), max_len - 1);
    std::memcpy(buf, entry.line.data(), n);
    buf[n] = '\0';
    return static_cast<intptr_t>(n);
}

__attribute__((visibility("default")))
void jchess_uci_stop(void) {
    std::lock_guard<std::mutex> lk(jchess_patricia::g_life_mu);
    jchess_patricia::g_stop_requested.store(true);
    thread_data.stop = true;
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

__attribute__((visibility("default")))
bool jchess_uci_running(void) {
    return jchess_patricia::g_running.load();
}

__attribute__((visibility("default")))
intptr_t jchess_uci_last_fault(char *buf, size_t max_len) {
    if (!buf || max_len == 0) {
        return -1;
    }
    std::lock_guard<std::mutex> lk(jchess_patricia::g_fault_mu);
    size_t n = std::min(jchess_patricia::g_last_fault.size(), max_len - 1);
    std::memcpy(buf, jchess_patricia::g_last_fault.data(), n);
    buf[n] = '\0';
    return static_cast<intptr_t>(n);
}

} // extern "C"
