#if JCHESS_FLAVOR_SIDELOAD_FULL
import Darwin
#endif
import Foundation
import UIKit

/// In-process UCI engine supervisor for iOS.
/// - `AppStoreMit`: calls the statically linked MIT Patricia 5.1 C API (`libjchess_patricia.a`)
///   directly — zero `dlopen`/`dlsym`, zero nested dynamic framework signing, zero GPL symbols.
/// - `SideloadFull`: calls static Patricia directly and lazily `dlopen(..., RTLD_LOCAL | RTLD_NOW)`
///   optional GPL engine frameworks (never calls unsafe `dlclose` on Apple `dyld4`).
/// - Serializes `loadEngine`/`sendCommand`/`shutdown` on a dedicated `engineControlQueue` (never
///   blocks the main thread), pumps `jchess_uci_read` with a 16 KiB buffer and epoch tagging,
///   emits `ENGINE_FAULT` on EOF/start/send failures, and routes memory-warning & background
///   notifications into Blood so `engine.Session.queue_options` enforces `stop -> bestmove -> setoption`.
final class EngineSupervisor {
    typealias UciStartFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciSendFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciReadFn = @convention(c) (UnsafeMutablePointer<CChar>?, Int) -> Int
    typealias UciStopFn = @convention(c) () -> Void
    typealias UciLastFaultFn = @convention(c) (UnsafeMutablePointer<CChar>?, Int) -> Int

    internal typealias EngineStartFn = (UnsafePointer<CChar>?) -> Int32
    internal typealias EngineSendFn = (UnsafePointer<CChar>?) -> Int32
    internal typealias EngineReadFn = (UnsafeMutablePointer<CChar>?, Int) -> Int
    internal typealias EngineStopFn = () -> Void
    internal typealias EngineLastFaultFn = (UnsafeMutablePointer<CChar>?, Int) -> Int

    private static let uciReadBufferBytes = 16_385

    private let lock = NSLock()
    /// Serializes epoch-check + nonblocking dequeue against engine teardown/restart so a
    /// preempted previous-epoch reader can NEVER dequeue from a newly started engine instance.
    private let readLock = NSLock()
    private let readerWakeCondition = NSCondition()
    private var activeReaderGroup: DispatchGroup?
    private let readerThreadMarkerKey = "io.github.jingyonglee.jchess.engine.reader.\(UUID().uuidString)"
    private let engineControlQueue = DispatchQueue(
        label: "io.github.jingyonglee.jchess.engine.ctrl",
        qos: .userInitiated
    )
    #if JCHESS_FLAVOR_SIDELOAD_FULL
    /// Resident framework handles keyed by framework name (never `dlclose`d on dyld4).
    private var loadedHandles: [String: UnsafeMutableRawPointer] = [:]
    private var lastDynamicLoadError: String?
    #endif
    private var activeEngineId: String = ""
    private var epoch: UInt64 = 0
    private var readerRunning: Bool = false
    private var sendFn: EngineSendFn?
    private var readFn: EngineReadFn?
    private var stopFn: EngineStopFn?
    private var lastFaultFn: EngineLastFaultFn?

    var onLine: ((String) -> Void)?
    var onLifecycle: ((String) -> Void)?
    var onFault: ((String) -> Void)?
    /// Internal test hook invoked right before acquiring `readLock` to deterministically
    /// pause an old reader immediately before dequeue during restart tests.
    internal var onBeforeReaderDequeueForTesting: ((UInt64) -> Void)?

    init() {
        ensureControlQueueTagged()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleMemoryWarning),
            name: UIApplication.didReceiveMemoryWarningNotification,
            object: nil
        )
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
        stopActiveEngine(waitForReader: !isOnOwnReaderThread)
    }

    private var isOnOwnReaderThread: Bool {
        (Thread.current.threadDictionary[readerThreadMarkerKey] as? Bool) == true
    }

    static func allowedEngineIds() -> [String] {
        #if JCHESS_FLAVOR_SIDELOAD_FULL
        return ["stockfish", "berserk", "plentychess", "lc0", "patricia", "maia2"]
        #else
        return ["patricia", "maia2"]
        #endif
    }

    #if JCHESS_FLAVOR_SIDELOAD_FULL
    private static func dynamicFrameworkName(for engineId: String) -> String? {
        guard allowedEngineIds().contains(engineId) else { return nil }
        switch engineId {
        case "stockfish": return "JChessStockfish"
        case "berserk": return "JChessBerserk"
        case "plentychess": return "JChessPlentyChess"
        case "lc0": return "JChessLc0"
        default: return nil
        }
    }
    #endif

    /// Asynchronous non-blocking load entry point for `SystemServices` on main thread.
    func loadEngineAsync(_ engineId: String) {
        engineControlQueue.async { [weak self] in
            guard let self else { return }
            _ = self.loadEngineSync(engineId)
        }
    }

    /// Synchronous load helper (runs on `engineControlQueue` in production or directly in unit tests).
    @discardableResult
    func loadEngine(_ engineId: String) -> Bool {
        if DispatchQueue.getSpecific(key: Self.ctrlQueueKey) != nil {
            return loadEngineSync(engineId)
        }
        return engineControlQueue.sync {
            self.loadEngineSync(engineId)
        }
    }

    private static let ctrlQueueKey = DispatchSpecificKey<UInt8>()

    private func ensureControlQueueTagged() {
        if engineControlQueue.getSpecific(key: Self.ctrlQueueKey) == nil {
            engineControlQueue.setSpecific(key: Self.ctrlQueueKey, value: 1)
        }
    }

    private func loadEngineSync(_ engineId: String) -> Bool {
        ensureControlQueueTagged()
        guard Self.allowedEngineIds().contains(engineId), engineId != "maia2" else {
            let ep = nextFaultEpoch()
            onFault?("ENGINE_FAULT|\(ep)|SpawnFailed|Engine \(engineId) is not a local UCI engine")
            return false
        }

        // Stop any running engine outside the state lock (never holds lock across thread join).
        stopActiveEngineOnControlQueue()

        let resolved: (start: EngineStartFn, send: EngineSendFn, read: EngineReadFn, stop: EngineStopFn, lastFault: EngineLastFaultFn?)?
        if engineId == "patricia" {
            // Static link directly into libjchess_patricia.a (zero dlopen / dlsym).
            resolved = (
                start: { dir in jchess_uci_start(dir) },
                send: { line in jchess_uci_send(line) },
                read: { buf, len in jchess_uci_read(buf, len) },
                stop: { jchess_uci_stop() },
                lastFault: { buf, len in jchess_uci_last_fault(buf, len) }
            )
        } else {
            #if JCHESS_FLAVOR_SIDELOAD_FULL
            lastDynamicLoadError = nil
            if let dyn = resolveDynamicFramework(engineId) {
                resolved = (
                    start: { dir in dyn.start(dir) },
                    send: { line in dyn.send(line) },
                    read: { buf, len in dyn.read(buf, len) },
                    stop: { dyn.stop() },
                    lastFault: dyn.lastFault.map { lf in { buf, len in lf(buf, len) } }
                )
            } else {
                resolved = nil
            }
            #else
            resolved = nil
            #endif
        }

        guard let fns = resolved else {
            let ep = nextFaultEpoch()
            #if JCHESS_FLAVOR_SIDELOAD_FULL
            let detail = lastDynamicLoadError ?? "Engine \(engineId) is unavailable in this build"
            #else
            let detail = "Engine \(engineId) is unavailable in this build"
            #endif
            onFault?("ENGINE_FAULT|\(ep)|SpawnFailed|\(detail)")
            return false
        }

        return activateEngineOnControlQueue(engineId: engineId, fns: fns)
    }

    @discardableResult
    internal func loadEngineForTesting(
        engineId: String = "patricia",
        start: @escaping EngineStartFn,
        send: @escaping EngineSendFn,
        read: @escaping EngineReadFn,
        stop: @escaping EngineStopFn,
        lastFault: EngineLastFaultFn? = nil
    ) -> Bool {
        let fns: (start: EngineStartFn, send: EngineSendFn, read: EngineReadFn, stop: EngineStopFn, lastFault: EngineLastFaultFn?) = (start, send, read, stop, lastFault)
        if DispatchQueue.getSpecific(key: Self.ctrlQueueKey) != nil {
            stopActiveEngineOnControlQueue()
            return activateEngineOnControlQueue(engineId: engineId, fns: fns)
        }
        return engineControlQueue.sync {
            self.ensureControlQueueTagged()
            self.stopActiveEngineOnControlQueue()
            return self.activateEngineOnControlQueue(engineId: engineId, fns: fns)
        }
    }

    private func activateEngineOnControlQueue(
        engineId: String,
        fns: (start: EngineStartFn, send: EngineSendFn, read: EngineReadFn, stop: EngineStopFn, lastFault: EngineLastFaultFn?)
    ) -> Bool {
        #if JCHESS_FLAVOR_SIDELOAD_FULL
        let engineResPath = Bundle.main.resourceURL?.appendingPathComponent("EngineResources").path
        let nnueDir: String
        if let p = engineResPath, FileManager.default.fileExists(atPath: p) {
            nnueDir = p
        } else {
            nnueDir = Bundle.main.resourceURL?.appendingPathComponent("assets/nnue").path ?? ""
        }
        #else
        let nnueDir = Bundle.main.resourceURL?.appendingPathComponent("assets/nnue").path ?? ""
        #endif
        let startRc = nnueDir.withCString { fns.start($0) }
        guard startRc == 0 else {
            fns.stop()
            let ep = nextFaultEpoch()
            let detail = readLastFaultDetail(engineId: engineId, fn: fns.lastFault) ?? "jchess_uci_start returned \(startRc)"
            onFault?("ENGINE_FAULT|\(ep)|SpawnFailed|\(detail)")
            return false
        }

        let readerGroup = DispatchGroup()
        readerGroup.enter()

        readLock.lock()
        lock.lock()
        self.sendFn = fns.send
        self.readFn = fns.read
        self.stopFn = fns.stop
        self.lastFaultFn = fns.lastFault
        self.activeEngineId = engineId
        self.epoch += 1
        let myEpoch = self.epoch
        self.readerRunning = true
        self.activeReaderGroup = readerGroup
        lock.unlock()
        readLock.unlock()

        onLifecycle?("ENGINE_STARTED|\(myEpoch)|\(engineId)")
        startReaderThread(epoch: myEpoch, engineId: engineId, readFn: fns.read, group: readerGroup)
        return true
    }

    #if JCHESS_FLAVOR_SIDELOAD_FULL
    private func resolveDynamicFramework(_ engineId: String) -> (start: UciStartFn, send: UciSendFn, read: UciReadFn, stop: UciStopFn, lastFault: UciLastFaultFn?)? {
        guard let fwName = Self.dynamicFrameworkName(for: engineId),
              let fwRoot = Bundle.main.privateFrameworksPath else {
            lastDynamicLoadError = "Missing Frameworks directory for \(engineId)"
            return nil
        }
        let handle: UnsafeMutableRawPointer
        if let existing = loadedHandles[fwName] {
            handle = existing
        } else {
            let dylibPath = "\(fwRoot)/\(fwName).framework/\(fwName)"
            guard FileManager.default.fileExists(atPath: dylibPath) else {
                lastDynamicLoadError = "Missing framework binary \(fwName).framework"
                return nil
            }
            guard let opened = dlopen(dylibPath, RTLD_LOCAL | RTLD_NOW) else {
                let err = dlerror().map { String(cString: $0) } ?? "unknown dlopen error"
                lastDynamicLoadError = "dlopen \(fwName) failed: \(err.replacingOccurrences(of: "|", with: " "))"
                return nil
            }
            loadedHandles[fwName] = opened
            handle = opened
        }
        guard let startSym = dlsym(handle, "jchess_uci_start"),
              let sendSym = dlsym(handle, "jchess_uci_send"),
              let readSym = dlsym(handle, "jchess_uci_read"),
              let stopSym = dlsym(handle, "jchess_uci_stop") else {
            lastDynamicLoadError = "Framework \(fwName) missing required jchess_uci_* symbol"
            return nil
        }
        let lastFaultSym = dlsym(handle, "jchess_uci_last_fault")
        return (
            start: unsafeBitCast(startSym, to: UciStartFn.self),
            send: unsafeBitCast(sendSym, to: UciSendFn.self),
            read: unsafeBitCast(readSym, to: UciReadFn.self),
            stop: unsafeBitCast(stopSym, to: UciStopFn.self),
            lastFault: lastFaultSym.map { unsafeBitCast($0, to: UciLastFaultFn.self) }
        )
    }
    #endif

    private func nextFaultEpoch() -> UInt64 {
        lock.lock()
        epoch += 1
        let ep = epoch
        lock.unlock()
        return ep
    }

    private func readLastFaultDetail(engineId: String, fn overrideFn: EngineLastFaultFn? = nil) -> String? {
        let faultFn: EngineLastFaultFn?
        if let overrideFn {
            faultFn = overrideFn
        } else {
            lock.lock()
            let curFn = self.lastFaultFn
            lock.unlock()
            if let curFn {
                faultFn = curFn
            } else if engineId == "patricia" {
                faultFn = { buf, len in jchess_uci_last_fault(buf, len) }
            } else {
                faultFn = nil
            }
        }
        guard let faultFn else { return nil }
        var buf = [CChar](repeating: 0, count: 256)
        let n = buf.withUnsafeMutableBufferPointer { ptr -> Int in
            guard let base = ptr.baseAddress else { return -1 }
            return faultFn(base, ptr.count)
        }
        guard n > 0 else { return nil }
        let s = String(cString: buf).replacingOccurrences(of: "|", with: " ")
        return s.isEmpty ? nil : s
    }

    private func startReaderThread(
        epoch myEpoch: UInt64,
        engineId: String,
        readFn: @escaping EngineReadFn,
        group: DispatchGroup
    ) {
        let readerMarkerKey = self.readerThreadMarkerKey
        let thread = Thread { [weak self] in
            let threadDict = Thread.current.threadDictionary
            threadDict[readerMarkerKey] = true
            defer {
                threadDict.removeObject(forKey: readerMarkerKey)
                group.leave()
            }
            var buf = [CChar](repeating: 0, count: Self.uciReadBufferBytes)
            while true {
                guard let self else { break }
                self.onBeforeReaderDequeueForTesting?(myEpoch)

                // Atomically verify epoch + perform nonblocking dequeue under readLock so a
                // superseded reader can NEVER pop a line belonging to a restarted engine.
                self.readLock.lock()
                self.lock.lock()
                let alive = self.readerRunning && self.epoch == myEpoch
                self.lock.unlock()
                if !alive {
                    self.readLock.unlock()
                    break
                }
                let n = buf.withUnsafeMutableBufferPointer { ptr -> Int in
                    guard let base = ptr.baseAddress else { return -1 }
                    return readFn(base, ptr.count)
                }
                self.readLock.unlock()

                if n < 0 {
                    self.lock.lock()
                    let unexpected = self.readerRunning && self.epoch == myEpoch
                    if unexpected {
                        self.readerRunning = false
                    }
                    self.lock.unlock()
                    if unexpected {
                        let detail = self.readLastFaultDetail(engineId: engineId) ?? "uci_reader_eof"
                        self.onFault?("ENGINE_FAULT|\(myEpoch)|UnexpectedEof|\(detail)")
                    }
                    break
                }
                if n == 0 {
                    self.readerWakeCondition.lock()
                    self.lock.lock()
                    let stillRunning = self.readerRunning && self.epoch == myEpoch
                    self.lock.unlock()
                    if stillRunning {
                        _ = self.readerWakeCondition.wait(until: Date().addingTimeInterval(0.005))
                    }
                    self.readerWakeCondition.unlock()
                    continue
                }
                autoreleasepool {
                    buf[min(n, buf.count - 1)] = 0
                    let line = String(cString: buf)
                    if !line.isEmpty {
                        self.lock.lock()
                        let stillAlive = self.readerRunning && self.epoch == myEpoch
                        self.lock.unlock()
                        if stillAlive {
                            self.onLine?("UCI_LINE|\(myEpoch)|\(line)")
                        }
                    }
                }
            }
        }
        thread.name = "jchess-uci-read-\(myEpoch)"
        thread.qualityOfService = .userInitiated
        thread.start()
    }

    /// Serialized command send on `engineControlQueue` so `ENGINE_START` completes before `UCI_CMD`.
    func sendCommandAsync(_ line: String, epoch expectedEpoch: UInt64? = nil) {
        engineControlQueue.async { [weak self] in
            self?.sendCommandSync(line, epoch: expectedEpoch)
        }
    }

    func sendCommand(_ line: String, epoch expectedEpoch: UInt64? = nil) {
        sendCommandAsync(line, epoch: expectedEpoch)
    }

    private func sendCommandSync(_ line: String, epoch expectedEpoch: UInt64?) {
        lock.lock()
        let curEpoch = self.epoch
        let curEngine = self.activeEngineId
        let fn = self.sendFn
        let running = self.readerRunning
        lock.unlock()

        if let expectedEpoch, expectedEpoch != curEpoch {
            return
        }
        guard running, let fn else { return }
        let wire = line.hasSuffix("\n") ? line : "\(line)\n"
        let rc = wire.withCString { fn($0) }
        if rc < 0 {
            let detail = readLastFaultDetail(engineId: curEngine) ?? "uci_send_failed"
            onFault?("ENGINE_FAULT|\(curEpoch)|BrokenPipe|\(detail)")
        }
    }

    @objc private func handleMemoryWarning() {
        // Route memory pressure into Blood so engine.Session.queue_options enforces
        // strict `stop -> bestmove -> setoption name Hash value 16 -> isready` ordering.
        onLifecycle?("ENGINE_PRESSURE|memory")
    }

    func shutdownAsync() {
        // Retain self through async teardown on engineControlQueue so releasing the owner
        // (e.g., SystemServices.deinit) cannot race EngineSupervisor.deinit onto the reader thread.
        engineControlQueue.async {
            self.stopActiveEngineOnControlQueue()
        }
    }

    func shutdown() {
        shutdownAsync()
    }

    internal func shutdownSync() {
        if DispatchQueue.getSpecific(key: Self.ctrlQueueKey) != nil {
            stopActiveEngineOnControlQueue()
        } else {
            engineControlQueue.sync {
                self.stopActiveEngineOnControlQueue()
            }
        }
    }

    private func stopActiveEngineOnControlQueue() {
        stopActiveEngine(waitForReader: !isOnOwnReaderThread)
    }

    private func stopActiveEngine(waitForReader: Bool) {
        readLock.lock()
        lock.lock()
        readerRunning = false
        epoch += 1
        let stFn = stopFn
        let prevReaderGroup = activeReaderGroup
        sendFn = nil
        readFn = nil
        stopFn = nil
        lastFaultFn = nil
        activeEngineId = ""
        activeReaderGroup = nil
        lock.unlock()
        readLock.unlock()

        readerWakeCondition.lock()
        readerWakeCondition.broadcast()
        readerWakeCondition.unlock()

        // Invoke blocking stop/join outside locks, then wait for the previous Swift reader
        // thread to exit completely before reusing the singleton queue on restart (never
        // self-joining if teardown executes from the reader thread's own deinit).
        stFn?()
        if waitForReader {
            prevReaderGroup?.wait()
        }
    }
}
