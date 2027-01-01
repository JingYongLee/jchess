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

/// Thread-safe 2-lane FIFO ring for delivering async Swift service results to the main thread.
/// - Critical lane (lossless): `bestmove`, `readyok`, `uciok`, `id`, `option`, `ENGINE_STARTED`,
///   `ENGINE_FAULT`, `ENGINE_PRESSURE`, `APP_BACKGROUND`, `MAIA2_OK`, `MAIA2_READY`, `MAIA2_ERROR`,
///   and all non-`info` host messages are NEVER dropped under UCI `info` bursts.
/// - Info lane (bounded): `UCI_LINE|<epoch>|info ...` lines are capped at `maxInfoCapacity` and
///   drop oldest `info` entries only, never starving critical protocol transitions.
/// - Coalesces `onWake` calls so bursts of engine output trigger one main-queue wakeup at a time.
final class InboundEventRing {
    private let lock = NSLock()
    private var criticalItems: [String] = []
    private var infoItems: [String] = []
    private var wakeScheduled: Bool = false
    private let maxInfoCapacity = 512
    var onWake: (() -> Void)?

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

    func enqueue(_ payload: String) {
        guard !payload.isEmpty else { return }
        var shouldScheduleWake = false
        lock.lock()
        if Self.isCriticalPayload(payload) {
            criticalItems.append(payload)
        } else {
            if infoItems.count >= maxInfoCapacity {
                infoItems.removeFirst()
            }
            infoItems.append(payload)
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

    /// Drains critical items first, then info items, preserving order and returning any unaccepted
    /// items back to the front of their respective lane when Blood reports backpressure (`push == false`).
    func drainWithBackpressure(maxBatch: Int = 128, push: (String) -> Bool) {
        var processed = 0
        var hasMore = false
        while processed < maxBatch {
            let nextItem: (payload: String, critical: Bool)?
            lock.lock()
            if !criticalItems.isEmpty {
                nextItem = (criticalItems.removeFirst(), true)
            } else if !infoItems.isEmpty {
                nextItem = (infoItems.removeFirst(), false)
            } else {
                nextItem = nil
            }
            lock.unlock()

            guard let item = nextItem else { break }
            if !push(item.payload) {
                lock.lock()
                if item.critical {
                    criticalItems.insert(item.payload, at: 0)
                } else {
                    infoItems.insert(item.payload, at: 0)
                }
                hasMore = true
                lock.unlock()
                break
            }
            processed += 1
        }

        if !hasMore {
            lock.lock()
            hasMore = !criticalItems.isEmpty || !infoItems.isEmpty
            lock.unlock()
        }
        if hasMore {
            scheduleWakeIfNeeded()
        }
    }

    func drain() -> [String] {
        lock.lock()
        let out = criticalItems + infoItems
        criticalItems.removeAll(keepingCapacity: true)
        infoItems.removeAll(keepingCapacity: true)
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
