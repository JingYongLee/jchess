import Foundation

/// Safe FFI helpers for calling into `libjchess_ios.a` from background threads and
/// exchanging 3-lane messages without re-entering `std.hot` boxes.
final class BloodFFI {
    /// Executes `body` on a background thread with `blood_thread_enter()` / `blood_thread_leave()`
    /// and logs any non-zero `blood_last_trap_code()`.
    static func withBackgroundThread<T>(_ op: String, _ body: () -> T) -> T {
        blood_thread_enter()
        defer { blood_thread_leave() }
        let res = body()
        let tc = blood_last_trap_code()
        if tc != 0 {
            let msg = blood_last_trap_msg().map { String(cString: $0) } ?? ""
            NSLog("jchess iOS BG FFI trap in %@: code=%u msg=%@", op, tc, msg)
        }
        return res
    }

    /// Probes and pops all pending outbound `HostEffect` strings from Blood on the main thread.
    static func drainOutboundEffects(handle: UInt64) -> [String] {
        guard handle != 0 else { return [] }
        var out: [String] = []
        for _ in 0..<64 {
            let needed = jchess_ios_peek_effect_len(handle)
            if blood_last_trap_code() != 0 || needed == 0 {
                break
            }
            var buf = [UInt8](repeating: 0, count: Int(needed))
            let got = buf.withUnsafeMutableBufferPointer { ptr in
                jchess_ios_pop_effect(handle, ptr.baseAddress, ptr.count)
            }
            if blood_last_trap_code() != 0 || got == 0 || got > needed {
                break
            }
            if let s = String(bytes: buf.prefix(Int(got)), encoding: .utf8) {
                out.append(s)
            }
        }
        return out
    }

    /// Pushes an inbound async payload into Blood's session queue (must be called on main thread).
    @discardableResult
    static func pushInbound(handle: UInt64, payload: String) -> Bool {
        guard handle != 0, !payload.isEmpty else { return false }
        let bytes = Array(payload.utf8)
        let ok = bytes.withUnsafeBufferPointer { ptr in
            jchess_ios_push_inbound(handle, ptr.baseAddress, ptr.count)
        }
        let tc = blood_last_trap_code()
        if tc != 0 {
            let msg = blood_last_trap_msg().map { String(cString: $0) } ?? ""
            NSLog("jchess iOS FFI trap in jchess_ios_push_inbound: code=%u msg=%@", tc, msg)
            return false
        }
        return ok
    }
}

/// Thread-safe single-queue FIFO ring for delivering async Swift service results to the main thread
/// while preserving exact emission order across control lines (`bestmove`, `readyok`, `uciok`,
/// `ENGINE_*`, `MAIA2_*`) and `info` lines.
/// - Critical payloads are NEVER dropped.
/// - Non-critical `UCI_LINE|<epoch>|info ...` payloads are bounded at `maxInfoCapacity`; under
///   pressure, oldest non-score or superseded same-PV `info` lines are evicted while retaining the
///   latest score per PV ahead of its `bestmove`.
/// - Coalesces `onWake` calls so bursts of engine output trigger one main-queue wakeup at a time.
final class InboundEventRing {
    private struct RingItem {
        let payload: String
        let critical: Bool
        let multipv: Int
        let hasScore: Bool
    }

    private let lock = NSLock()
    private var items: [RingItem] = []
    private var infoCount: Int = 0
    private var wakeScheduled: Bool = false
    private let maxInfoCapacity: Int
    var onWake: (() -> Void)?

    init(maxInfoCapacity: Int = 512) {
        self.maxInfoCapacity = max(1, maxInfoCapacity)
    }

    var hasPendingItems: Bool {
        lock.lock()
        let pending = !items.isEmpty
        lock.unlock()
        return pending
    }

    static func isCriticalPayload(_ payload: String) -> Bool {
        guard payload.hasPrefix("UCI_LINE|") else {
            return true
        }
        // Format: UCI_LINE|<epoch>|<line>
        let afterPrefix = payload.dropFirst("UCI_LINE|".count)
        guard let pipeIdx = afterPrefix.firstIndex(of: "|") else {
            return true
        }
        let line = afterPrefix[afterPrefix.index(after: pipeIdx)...]
        if line.hasPrefix("info string error") {
            return true
        }
        if line.hasPrefix("info ") || line == "info" {
            return false
        }
        return true
    }

    private static func isBestMovePayload(_ payload: String) -> Bool {
        guard payload.hasPrefix("UCI_LINE|") else { return false }
        let afterPrefix = payload.dropFirst("UCI_LINE|".count)
        guard let pipeIdx = afterPrefix.firstIndex(of: "|") else { return false }
        let line = afterPrefix[afterPrefix.index(after: pipeIdx)...]
        return line.hasPrefix("bestmove")
    }

    private static func parseInfoMeta(_ payload: String) -> (multipv: Int, hasScore: Bool) {
        guard payload.hasPrefix("UCI_LINE|") else { return (1, false) }
        let afterPrefix = payload.dropFirst("UCI_LINE|".count)
        guard let pipeIdx = afterPrefix.firstIndex(of: "|") else { return (1, false) }
        let line = afterPrefix[afterPrefix.index(after: pipeIdx)...]
        let tokens = line.split(separator: " ")
        var mpv = 1
        var hasScore = false
        var idx = 0
        while idx < tokens.count {
            let tok = tokens[idx]
            if tok == "multipv", idx + 1 < tokens.count, let parsed = Int(tokens[idx + 1]), parsed > 0 {
                mpv = parsed
                idx += 2
                continue
            }
            if tok == "score" {
                hasScore = true
            }
            idx += 1
        }
        return (mpv, hasScore)
    }

    private func evictOneInfoLocked() {
        var seenScorePvs = Set<Int>()
        var oldestNonScore: Int?
        var oldestSuperseded: Int?
        var oldestInfo: Int?
        for idx in stride(from: items.count - 1, through: 0, by: -1) {
            let entry = items[idx]
            if entry.critical {
                if Self.isBestMovePayload(entry.payload) {
                    seenScorePvs.removeAll(keepingCapacity: true)
                }
                continue
            }
            oldestInfo = idx
            if !entry.hasScore {
                oldestNonScore = idx
            } else if seenScorePvs.contains(entry.multipv) {
                oldestSuperseded = idx
            } else {
                seenScorePvs.insert(entry.multipv)
            }
        }
        if let victim = oldestNonScore ?? oldestSuperseded ?? oldestInfo {
            items.remove(at: victim)
            if infoCount > 0 {
                infoCount -= 1
            }
        }
    }

    func enqueue(_ payload: String) {
        guard !payload.isEmpty else { return }
        var shouldScheduleWake = false
        lock.lock()
        let critical = Self.isCriticalPayload(payload)
        if critical {
            items.append(RingItem(payload: payload, critical: true, multipv: 0, hasScore: false))
        } else {
            while infoCount >= maxInfoCapacity {
                evictOneInfoLocked()
            }
            let meta = Self.parseInfoMeta(payload)
            items.append(RingItem(payload: payload, critical: false, multipv: meta.multipv, hasScore: meta.hasScore))
            infoCount += 1
        }
        if !wakeScheduled && onWake != nil {
            wakeScheduled = true
            shouldScheduleWake = true
        }
        lock.unlock()

        if shouldScheduleWake {
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.lock.lock()
                self.wakeScheduled = false
                let wake = self.onWake
                self.lock.unlock()
                wake?()
            }
        }
    }

    /// Drains items in strict original FIFO order, returning any unaccepted item back to the
    /// front when Blood reports backpressure (`push == false`). Returns the number of items pushed.
    @discardableResult
    func drainWithBackpressure(maxBatch: Int = 128, push: (String) -> Bool) -> Int {
        var processed = 0
        var hasMore = false
        while processed < maxBatch {
            let nextItem: RingItem?
            lock.lock()
            if !items.isEmpty {
                let first = items.removeFirst()
                if !first.critical && infoCount > 0 {
                    infoCount -= 1
                }
                nextItem = first
            } else {
                nextItem = nil
            }
            lock.unlock()

            guard let item = nextItem else { break }
            if !push(item.payload) {
                lock.lock()
                items.insert(item, at: 0)
                if !item.critical {
                    infoCount += 1
                }
                hasMore = true
                lock.unlock()
                break
            }
            processed += 1
        }

        if !hasMore {
            lock.lock()
            hasMore = !items.isEmpty
            lock.unlock()
        }
        if hasMore {
            scheduleWakeIfNeeded()
        }
        return processed
    }

    func drain() -> [String] {
        lock.lock()
        let out = items.map(\.payload)
        items.removeAll(keepingCapacity: true)
        infoCount = 0
        lock.unlock()
        return out
    }

    private func scheduleWakeIfNeeded() {
        var shouldSchedule = false
        lock.lock()
        if !wakeScheduled && onWake != nil {
            wakeScheduled = true
            shouldSchedule = true
        }
        lock.unlock()
        if shouldSchedule {
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.lock.lock()
                self.wakeScheduled = false
                let wake = self.onWake
                self.lock.unlock()
                wake?()
            }
        }
    }
}
