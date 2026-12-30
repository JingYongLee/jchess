import Darwin
import Foundation
import UIKit

/// Embedded `.framework` lazy-loading UCI engine supervisor for iOS.
/// - `AppStoreMit`: strictly MIT engines only (`patricia` + `maia2`). Zero GPL symbols referenced.
/// - `SideloadFull`: lazily `dlopen(..., RTLD_LOCAL | RTLD_NOW)` embedded frameworks for
///   Stockfish 19, Berserk 14, PlentyChess 8, Lc0, and Patricia 5.1 with disk-loaded NNUEs.
/// - Responds to `UIApplication.didReceiveMemoryWarningNotification` by trimming Hash to 16 MB.
final class EngineSupervisor {
    typealias UciStartFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciSendFn = @convention(c) (UnsafePointer<CChar>?) -> Int32
    typealias UciReadFn = @convention(c) (UnsafeMutablePointer<CChar>?, Int) -> Int
    typealias UciStopFn = @convention(c) () -> Void

    private let lock = NSLock()
    private var dlHandle: UnsafeMutableRawPointer?
    private var activeEngineId: String = ""
    private var epoch: UInt64 = 0
    private var sendFn: UciSendFn?
    private var readFn: UciReadFn?
    private var stopFn: UciStopFn?

    init() {
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleMemoryWarning),
            name: UIApplication.didReceiveMemoryWarningNotification,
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
        let dylibPath = "\(fwRoot)/\(fwName).framework/\(fwName)"
        guard FileManager.default.fileExists(atPath: dylibPath),
              let handle = dlopen(dylibPath, RTLD_LOCAL | RTLD_NOW) else {
            return false
        }
        guard let startSym = dlsym(handle, "jchess_uci_start"),
              let sendSym = dlsym(handle, "jchess_uci_send"),
              let readSym = dlsym(handle, "jchess_uci_read"),
              let stopSym = dlsym(handle, "jchess_uci_stop") else {
            dlclose(handle)
            return false
        }
        let startFn = unsafeBitCast(startSym, to: UciStartFn.self)
        self.sendFn = unsafeBitCast(sendSym, to: UciSendFn.self)
        self.readFn = unsafeBitCast(readSym, to: UciReadFn.self)
        self.stopFn = unsafeBitCast(stopSym, to: UciStopFn.self)
        self.dlHandle = handle
        self.activeEngineId = engineId
        self.epoch += 1
        let nnueDir = Bundle.main.resourceURL?.appendingPathComponent("assets/nnue").path ?? ""
        _ = nnueDir.withCString { startFn($0) }
        return true
    }

    func sendCommand(_ line: String) {
        lock.lock()
        let fn = sendFn
        lock.unlock()
        guard let fn else { return }
        _ = line.withCString { fn($0) }
    }

    @objc private func handleMemoryWarning() {
        sendCommand("setoption name Hash value 16\n")
    }

    func shutdown() {
        lock.lock()
        shutdownLocked()
        lock.unlock()
    }

    private func shutdownLocked() {
        if let stopFn {
            stopFn()
        }
        sendFn = nil
        readFn = nil
        stopFn = nil
        if let h = dlHandle {
            dlclose(h)
            dlHandle = nil
        }
        activeEngineId = ""
    }
}
