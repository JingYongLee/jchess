#ifndef JCHESS_BRIDGE_COMMON_HPP
#define JCHESS_BRIDGE_COMMON_HPP

// Shared header-only C++17/20 runtime helpers for JChess iOS in-process UCI engine bridges.
// Mirrors ios/Engines/patricia_ios_bridge.cpp's exact lossless-critical + bounded-info
// output queue, bounded input queue, FEN validator, setoption parser, and fault recorder.
// Compiled into each dynamic framework with -fvisibility=hidden (exports ZERO symbols itself).

#include <algorithm>
#include <atomic>
#include <cctype>
#include <condition_variable>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <mutex>
#include <ostream>
#include <pthread.h>
#include <sstream>
#include <streambuf>
#include <string>
#include <vector>

namespace jchess_bridge {

static constexpr size_t kMaxUciLineBytes = 16384;
static constexpr size_t kMaxInLineBytes = 16384;
static constexpr size_t kMaxInfoOutQueue = 2048;
static constexpr size_t kMaxInQueue = 512;
static constexpr size_t kMaxPositionMoves = 1500;
static constexpr int kMinIosThreads = 1;
static constexpr int kMaxIosThreads = 2;
static constexpr int kMinIosHashMb = 8;
static constexpr int kMaxIosGplHashMb = 64;
static constexpr int kMinIosMultiPv = 1;
static constexpr int kMaxIosMultiPv = 5;

struct OutLine {
    std::string line;
    bool critical = false;
    int multipv = 1;
    bool has_score = false;
};

inline bool is_critical_uci_line(const std::string &line) {
    return line == "uciok"
        || line == "readyok"
        || line.rfind("bestmove", 0) == 0
        || line.rfind("id ", 0) == 0
        || line.rfind("option ", 0) == 0
        || line.rfind("info string error", 0) == 0;
}

inline void parse_info_meta(const std::string &line, int &out_multipv, bool &out_has_score) {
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

struct BridgeState {
    std::mutex out_mu;
    std::deque<OutLine> out_lines;
    size_t info_out_count = 0;
    std::string out_partial;

    std::mutex in_mu;
    std::condition_variable in_cv;
    std::deque<std::string> in_lines;

    std::mutex fault_mu;
    std::string last_fault;

    std::mutex life_mu;
    std::atomic<bool> running{false};
    std::atomic<bool> stop_requested{false};
    pthread_t uci_pthread{};
    bool uci_thread_active = false;

    static void *pthread_trampoline(void *arg) {
        auto fn = reinterpret_cast<void (*)()>(arg);
        fn();
        return nullptr;
    }

    bool start_worker_thread_locked(void (*fn)()) {
        join_worker_thread_locked();
        pthread_attr_t attr;
        pthread_attr_init(&attr);
        // iOS secondary threads default to 512 KiB; chess search & Eigen need 8 MiB.
        pthread_attr_setstacksize(&attr, 8u * 1024u * 1024u);
        int rc = pthread_create(&uci_pthread, &attr, &BridgeState::pthread_trampoline, reinterpret_cast<void *>(fn));
        pthread_attr_destroy(&attr);
        if (rc != 0) {
            record_fault("pthread_create_failed");
            return false;
        }
        uci_thread_active = true;
        return true;
    }

    void join_worker_thread_locked() {
        if (uci_thread_active) {
            pthread_join(uci_pthread, nullptr);
            uci_thread_active = false;
        }
    }

    void record_fault(const std::string &msg) {
        std::lock_guard<std::mutex> lk(fault_mu);
        last_fault = msg;
    }

    intptr_t copy_last_fault(char *buf, size_t max_len) {
        if (!buf || max_len == 0) {
            return -1;
        }
        std::lock_guard<std::mutex> lk(fault_mu);
        size_t n = std::min(last_fault.size(), max_len - 1);
        std::memcpy(buf, last_fault.data(), n);
        buf[n] = '\0';
        return static_cast<intptr_t>(n);
    }

    void reset_queues_locked() {
        {
            std::lock_guard<std::mutex> lk(in_mu);
            in_lines.clear();
        }
        {
            std::lock_guard<std::mutex> lk(out_mu);
            out_lines.clear();
            info_out_count = 0;
            out_partial.clear();
        }
        {
            std::lock_guard<std::mutex> lk(fault_mu);
            last_fault.clear();
        }
    }

    void evict_one_info_line_locked() {
        std::vector<int> seen_score_pvs;
        size_t oldest_non_score = SIZE_MAX;
        size_t oldest_superseded = SIZE_MAX;
        size_t oldest_info = SIZE_MAX;
        for (size_t idx = out_lines.size(); idx-- > 0;) {
            const OutLine &entry = out_lines[idx];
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
                bool already_seen =
                    std::find(seen_score_pvs.begin(), seen_score_pvs.end(), entry.multipv) != seen_score_pvs.end();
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
            out_lines.erase(out_lines.begin() + static_cast<std::ptrdiff_t>(victim));
            if (info_out_count > 0) {
                --info_out_count;
            }
        }
    }

    void push_line_locked(std::string line) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (line.size() > kMaxUciLineBytes) {
            line.resize(kMaxUciLineBytes);
        }
        if (line.empty()) {
            return;
        }
        bool crit = is_critical_uci_line(line);
        if (crit) {
            out_lines.push_back(OutLine{std::move(line), true, 0, false});
        } else {
            while (info_out_count >= kMaxInfoOutQueue) {
                evict_one_info_line_locked();
            }
            int mpv = 1;
            bool has_sc = false;
            parse_info_meta(line, mpv, has_sc);
            out_lines.push_back(OutLine{std::move(line), false, mpv, has_sc});
            ++info_out_count;
        }
    }

    void emit_line(const std::string &line) {
        std::lock_guard<std::mutex> lk(out_mu);
        push_line_locked(line);
    }

    void append_output(const char *data, size_t len) {
        if (!data || len == 0) {
            return;
        }
        std::lock_guard<std::mutex> lk(out_mu);
        out_partial.append(data, len);
        if (out_partial.size() > kMaxUciLineBytes * 2) {
            out_partial.erase(0, out_partial.size() - kMaxUciLineBytes);
        }
        size_t pos = 0;
        while (true) {
            size_t nl = out_partial.find('\n', pos);
            if (nl == std::string::npos) {
                break;
            }
            push_line_locked(out_partial.substr(pos, nl - pos));
            pos = nl + 1;
        }
        if (pos > 0) {
            out_partial.erase(0, pos);
        }
    }

    int vprintf_output(const char *fmt, va_list args) {
        char stack_buf[2048];
        va_list copy;
        va_copy(copy, args);
        int n = std::vsnprintf(stack_buf, sizeof(stack_buf), fmt, args);
        if (n <= 0) {
            va_end(copy);
            return n;
        }
        if (static_cast<size_t>(n) < sizeof(stack_buf)) {
            va_end(copy);
            append_output(stack_buf, static_cast<size_t>(n));
        } else {
            std::string heap_buf(static_cast<size_t>(n), '\0');
            std::vsnprintf(heap_buf.data(), heap_buf.size() + 1, fmt, copy);
            va_end(copy);
            append_output(heap_buf.data(), heap_buf.size());
        }
        return n;
    }

    int32_t enqueue_input(const char *line) {
        if (!line || !running.load()) {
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
            if (sub.size() > kMaxInLineBytes) {
                record_fault("input_line_too_long");
                emit_line("info string error input line exceeds limit");
                return -1;
            }
            parsed.push_back(std::move(sub));
        }
        if (parsed.empty()) {
            return 0;
        }
        bool overflow = false;
        {
            std::lock_guard<std::mutex> lk(in_mu);
            size_t projected = in_lines.size();
            for (const std::string &item : parsed) {
                bool is_urgent = (item == "stop" || item == "quit");
                if (!is_urgent && projected >= kMaxInQueue) {
                    overflow = true;
                    break;
                }
                ++projected;
            }
            if (!overflow) {
                for (std::string &item : parsed) {
                    in_lines.push_back(std::move(item));
                }
            }
        }
        if (overflow) {
            record_fault("input_queue_overflow");
            return -1;
        }
        in_cv.notify_one();
        return 0;
    }

    bool wait_pop_input(std::string &out_line) {
        std::unique_lock<std::mutex> lk(in_mu);
        in_cv.wait(lk, [this]() { return !in_lines.empty() || stop_requested.load(); });
        if (stop_requested.load()) {
            return false;
        }
        out_line = std::move(in_lines.front());
        in_lines.pop_front();
        return true;
    }

    intptr_t read_output(char *buf, size_t max_len) {
        if (!buf || max_len == 0) {
            return -1;
        }
        std::lock_guard<std::mutex> lk(out_mu);
        if (out_lines.empty()) {
            return running.load() ? 0 : -1;
        }
        OutLine entry = std::move(out_lines.front());
        out_lines.pop_front();
        if (!entry.critical && info_out_count > 0) {
            --info_out_count;
        }
        size_t n = std::min(entry.line.size(), max_len - 1);
        std::memcpy(buf, entry.line.data(), n);
        buf[n] = '\0';
        return static_cast<intptr_t>(n);
    }
};

/// Custom `std::streambuf` that routes C++ `std::ostream` output directly into a `BridgeState`
/// without mutating process-wide `std::cout`.
class BridgeStreamBuf : public std::streambuf {
public:
    explicit BridgeStreamBuf(BridgeState &state) : state_(state) {}

protected:
    int_type overflow(int_type ch) override {
        if (ch != traits_type::eof()) {
            char c = static_cast<char>(ch);
            state_.append_output(&c, 1);
        }
        return ch;
    }

    std::streamsize xsputn(const char *s, std::streamsize count) override {
        if (s && count > 0) {
            state_.append_output(s, static_cast<size_t>(count));
        }
        return count;
    }

private:
    BridgeState &state_;
};

/// Strict FEN validator guarding against upstream engine `exit()`/`abort()` on malformed inputs.
inline bool is_valid_fen_tokens(const std::vector<std::string> &tokens) {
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
            case 'P': case 'N': case 'B': case 'R': case 'Q':
            case 'p': case 'n': case 'b': case 'r': case 'q':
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

inline bool validate_position_command(const std::string &line, std::string &err_out) {
    std::istringstream ss(line);
    std::string cmd;
    std::string setup;
    if (!(ss >> cmd) || cmd != "position" || !(ss >> setup)) {
        err_out = "unsupported position setup";
        return false;
    }
    if (setup == "startpos") {
        std::string tok;
        size_t move_count = 0;
        if (ss >> tok) {
            if (tok != "moves") {
                err_out = "invalid startpos syntax";
                return false;
            }
            while (ss >> tok) {
                if (++move_count > kMaxPositionMoves) {
                    err_out = "move history exceeds limit";
                    return false;
                }
            }
        }
        return true;
    }
    if (setup == "fen") {
        std::vector<std::string> fen_tokens;
        std::string tok;
        bool in_moves = false;
        size_t move_count = 0;
        while (ss >> tok) {
            if (tok == "moves") {
                in_moves = true;
                continue;
            }
            if (in_moves) {
                if (++move_count > kMaxPositionMoves) {
                    err_out = "move history exceeds limit";
                    return false;
                }
            } else if (fen_tokens.size() < 6) {
                fen_tokens.push_back(std::move(tok));
            }
        }
        if (!is_valid_fen_tokens(fen_tokens)) {
            err_out = "invalid FEN";
            return false;
        }
        return true;
    }
    err_out = "unsupported position setup";
    return false;
}

inline bool parse_setoption(const std::string &line, std::string &out_name, std::string &out_value) {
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

inline std::string to_lower_ascii(const std::string &s) {
    std::string out = s;
    for (char &c : out) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return out;
}

inline bool file_readable_nonempty(const std::string &path) {
    if (path.empty()) {
        return false;
    }
    std::FILE *fp = std::fopen(path.c_str(), "rb");
    if (!fp) {
        return false;
    }
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::fclose(fp);
    return sz > 0;
}

} // namespace jchess_bridge

#endif // JCHESS_BRIDGE_COMMON_HPP
