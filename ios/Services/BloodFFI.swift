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
        for _ in 0..<32 {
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

/// Thread-safe bounded FIFO ring for delivering async Swift service results to the main thread.
/// Uses a high ceiling (4096) to prevent silent eviction under bursts and invokes `onWake` on
/// main thread so a paused `CADisplayLink` wakes immediately when native async results arrive.
final class InboundEventRing {
    private let lock = NSLock()
    private var items: [String] = []
    private let maxCapacity = 4096
    var onWake: (() -> Void)?

    func enqueue(_ payload: String) {
        var wake: (() -> Void)?
        lock.lock()
        if items.count < maxCapacity {
            items.append(payload)
            wake = onWake
        } else {
            NSLog("jchess iOS InboundEventRing full (%d); refusing to silently drop older events", maxCapacity)
        }
        lock.unlock()
        if let wake {
            DispatchQueue.main.async(execute: wake)
        }
    }

    func drain() -> [String] {
        lock.lock()
        let out = items
        items.removeAll(keepingCapacity: true)
        lock.unlock()
        return out
    }
}
