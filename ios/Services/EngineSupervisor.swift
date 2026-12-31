import Darwin
import Foundation
import UIKit

/// Embedded `.framework` lazy-loading UCI engine supervisor for iOS.
/// - `AppStoreMit`: strictly MIT engines only (`patricia` + `maia2`). Zero GPL symbols referenced.
/// - `SideloadFull`: lazily `dlopen(..., RTLD_LOCAL | RTLD_NOW)` embedded frameworks for
///   Stockfish 19, Berserk 14, PlentyChess 8, Lc0, and Patricia 5.1 with disk-loaded NNUEs.
/// - Keeps loaded Mach-O handles resident (never calls unsafe `dlclose` on Apple `dyld4`).
/// - Validates `jchess_uci_start` return code, pumps `jchess_uci_read` on a dedicated reader thread
///   with epoch tagging, and stops active searches before trimming Hash on memory warnings or backgrounding.
final class EngineSupervisor {
    typealias UciStartFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciSendFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciReadFn = @convention(c) (UnsafeMutablePointer<CChar>?, Int) -> Int
    typealias UciStopFn = @convention(c) () -> Void

    private let lock = NSLock()
    /// Resident framework handles keyed by framework name (never `dlclose`d on dyld4).
    private var loadedHandles: [String: UnsafeMutableRawPointer] = [:]
    private var activeEngineId: String = ""
    private var epoch: UInt64 = 0
    private var readerRunning: Bool = false
    private var sendFn: UciSendFn?
    private var readFn: UciReadFn?
    private var stopFn: UciStopFn?
    var onLine: ((String) -> Void)?

    init() {
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleMemoryWarning),
            name: UIApplication.didReceiveMemoryWarningNotification,
            object: nil
        )
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleDidEnterBackground),
            name: UIApplication.didEnterBackgroundNotification,
            object: nil
        )
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
        shutdown()
    }

    static func allowedEngineIds() -> [String] {
        #if JCHESS_FLAVOR_SIDELOAD_FULL
        return ["stockfish", "berserk", "plentychess", "lc0", "patricia", "maia2"]
        #else
        return ["patricia", "maia2"]
        #endif
    }

    private static func frameworkName(for engineId: String) -> String? {
        guard allowedEngineIds().contains(engineId) else { return nil }
        switch engineId {
        case "patricia": return "JChessPatricia"
        #if JCHESS_FLAVOR_SIDELOAD_FULL
        case "stockfish": return "JChessStockfish"
        case "berserk": return "JChessBerserk"
        case "plentychess": return "JChessPlentyChess"
        case "lc0": return "JChessLc0"
        #endif
        default: return nil
        }
    }

    func loadEngine(_ engineId: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard let fwName = Self.frameworkName(for: engineId),
              let fwRoot = Bundle.main.privateFrameworksPath else {
            return false
        }
        shutdownLocked()

        let handle: UnsafeMutableRawPointer
        if let existing = loadedHandles[fwName] {
            handle = existing
        } else {
            let dylibPath = "\(fwRoot)/\(fwName).framework/\(fwName)"
            guard FileManager.default.fileExists(atPath: dylibPath),
                  let opened = dlopen(dylibPath, RTLD_LOCAL | RTLD_NOW) else {
                return false
            }
            loadedHandles[fwName] = opened
            handle = opened
        }

        guard let startSym = dlsym(handle, "jchess_uci_start"),
              let sendSym = dlsym(handle, "jchess_uci_send"),
              let readSym = dlsym(handle, "jchess_uci_read"),
              let stopSym = dlsym(handle, "jchess_uci_stop") else {
            return false
        }

        let startFn = unsafeBitCast(startSym, to: UciStartFn.self)
        let sFn = unsafeBitCast(sendSym, to: UciSendFn.self)
        let rFn = unsafeBitCast(readSym, to: UciReadFn.self)
        let stFn = unsafeBitCast(stopSym, to: UciStopFn.self)

        let nnueDir = Bundle.main.resourceURL?.appendingPathComponent("assets/nnue").path ?? ""
        let startRc = nnueDir.withCString { startFn($0) }
        guard startRc == 0 else {
            stFn()
            return false
        }

        self.sendFn = sFn
        self.readFn = rFn
        self.stopFn = stFn
        self.activeEngineId = engineId
        self.epoch += 1
        let myEpoch = self.epoch
        self.readerRunning = true
        startReaderThread(epoch: myEpoch, readFn: rFn)
        return true
    }

    private func startReaderThread(epoch myEpoch: UInt64, readFn: @escaping UciReadFn) {
        let thread = Thread { [weak self] in
            var buf = [CChar](repeating: 0, count: 4096)
            while true {
                guard let self else { break }
                self.lock.lock()
                let alive = self.readerRunning && self.epoch == myEpoch
                self.lock.unlock()
                if !alive { break }

                let n = buf.withUnsafeMutableBufferPointer { ptr -> Int in
                    guard let base = ptr.baseAddress else { return -1 }
                    return readFn(base, ptr.count - 1)
                }
                if n < 0 { break }
                if n == 0 {
                    Thread.sleep(forTimeInterval: 0.005)
                    continue
                }
                buf[min(n, buf.count - 1)] = 0
                let line = String(cString: buf)
                if !line.isEmpty {
                    self.lock.lock()
                    let stillAlive = self.readerRunning && self.epoch == myEpoch
                    self.lock.unlock()
                    if !stillAlive { break }
                    self.onLine?("UCI_LINE|\(myEpoch)|\(line)")
                }
            }
        }
        thread.name = "jchess-uci-read-\(myEpoch)"
        thread.qualityOfService = .userInitiated
        thread.start()
    }

    func sendCommand(_ line: String) {
        lock.lock()
        defer { lock.unlock() }
        guard let fn = sendFn else { return }
        _ = line.withCString { fn($0) }
    }

    @objc private func handleMemoryWarning() {
        // UCI spec forbids setoption while searching: stop active search only.
        sendCommand("stop\n")
    }

    @objc private func handleDidEnterBackground() {
        sendCommand("stop\n")
    }

    func shutdown() {
        lock.lock()
        shutdownLocked()
        lock.unlock()
    }

    private func shutdownLocked() {
        readerRunning = false
        epoch += 1
        if let stopFn {
            stopFn()
        }
        sendFn = nil
        readFn = nil
        stopFn = nil
        activeEngineId = ""
    }
}
