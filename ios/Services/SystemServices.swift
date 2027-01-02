import Foundation
import Network
import UIKit

/// System platform services: Clipboard, Share Sheet (with iPad popover anchor),
/// alternate AppIcon synchronization, local UCI engine supervision, Maia-2 ORT,
/// and polled `HostEffect` dispatcher.
final class SystemServices {
    let lichess = LichessService()
    let chessCom = ChessComService()
    let audio = AudioHapticsService()
    let maia2 = Maia2Service()
    let engines = EngineSupervisor()
    let sentry = SentryService()
    let ble: BleChessTransportProtocol = BleChessTransport()
    let inboundRing = InboundEventRing()
    private let pathMonitor = NWPathMonitor()
    private let pathQueue = DispatchQueue(label: "io.github.jingyonglee.jchess.netpath")
    /// Internal test hook intercepting share-sheet presentation `(items, label, completion(completed, error))`.
    internal var sharePresenterForTesting: (([Any], String, @escaping (Bool, Error?) -> Void) -> Void)?

    init() {
        engines.onLine = { [weak self] line in
            self?.inboundRing.enqueue(line)
        }
        engines.onLifecycle = { [weak self] ev in
            self?.inboundRing.enqueue(ev)
        }
        engines.onFault = { [weak self] ev in
            self?.inboundRing.enqueue(ev)
        }
        ble.onEvent = { [weak self] ev in
            self?.inboundRing.enqueue("BLE|\(ev)")
        }
        pathMonitor.pathUpdateHandler = { [weak self] path in
            self?.emitPathStatus(path)
        }
        pathMonitor.start(queue: pathQueue)
        if let preferred = Locale.preferredLanguages.first, !preferred.isEmpty {
            inboundRing.enqueue("LOCALE|\(preferred)")
        }
        // Launch-time installed-model probe so Maia-2 restores Ready state across cold starts.
        if maia2.isInstalled {
            inboundRing.enqueue("MAIA2|MAIA2_READY")
        }
        #if JCHESS_FLAVOR_SIDELOAD_FULL
        if let lc0Weights = Bundle.main.resourceURL?
            .appendingPathComponent("EngineResources/lc0/t1-256x10-distilled-swa-2432500.pb.gz"),
           FileManager.default.fileExists(atPath: lc0Weights.path) {
            inboundRing.enqueue("ENGINE_WEIGHTS|lc0|\(lc0Weights.path)")
        }
        #endif
    }

    private func emitPathStatus(_ path: NWPath) {
        let status: String
        switch path.status {
        case .satisfied:
            status = (path.isExpensive || path.isConstrained) ? "metered" : "online"
        case .requiresConnection:
            // On-demand VPN/cellular wake: report offline until satisfied without blocking manual Retry.
            status = "offline"
        case .unsatisfied:
            status = "offline"
        @unknown default:
            status = "offline"
        }
        inboundRing.enqueue("NET_STATUS|\(status)")
    }

    deinit {
        pathMonitor.cancel()
        engines.shutdown()
    }

    func dispatch(effectLine: String, assetsDir: String, presenter: UIViewController?) {
        let parts = effectLine.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false)
        let cmd = String(parts.first ?? "")
        let arg = parts.count > 1 ? String(parts[1]) : ""

        switch cmd {
        case "CLIP_PASTE":
            if let text = UIPasteboard.general.string, !text.isEmpty {
                switch ClipboardClassifier.classify(text) {
                case .rawNotation(let raw):
                    if !raw.isEmpty {
                        inboundRing.enqueue("CLIP_IN|\(raw)")
                    }
                case .lichessGame(let id8):
                    lichess.fetchPublicGame(id: id8) { [weak self] msg in self?.inboundRing.enqueue(msg) }
                case .lichessStudy(let sid, let cid):
                    lichess.fetchStudy(studyId: sid, chapterId: cid) { [weak self] msg in self?.inboundRing.enqueue(msg) }
                case .chessComGameLink:
                    inboundRing.enqueue("CLIP_ERR|CHESSCOM_LINK")
                case .invalidLink:
                    inboundRing.enqueue("CLIP_ERR|INVALID")
                }
            }
        case "CLIP_COPY_FEN", "COPY_BUILD_INFO":
            UIPasteboard.general.string = arg
        case "COPY_PGN":
            UIPasteboard.general.string = arg
            inboundRing.enqueue("EXPORT_OK|PGN copied to clipboard")
        case "SHARE_PGN", "SAF_EXPORT_PGN":
            presentShare(items: [arg], label: "PGN", presenter: presenter)
        case "EXPORT_PNG":
            let f = arg.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
            guard f.count >= 4 else {
                inboundRing.enqueue("EXPORT_FAILED|Invalid PNG export parameters")
                return
            }
            let outURL = FileManager.default.temporaryDirectory.appendingPathComponent("jchess_board.png")
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                guard let self else { return }
                let ok = BloodFFI.withBackgroundThread("jchess_ios_export_png_file") {
                    self.exportPng(fen: f[0], theme: f[1], piece: f[2], flipped: f[3] == "1", assetsDir: assetsDir, outPath: outURL.path)
                }
                DispatchQueue.main.async {
                    if ok {
                        self.presentShare(items: [outURL], label: "PNG", presenter: presenter)
                    } else {
                        self.inboundRing.enqueue("EXPORT_FAILED|Failed to render board PNG")
                    }
                }
            }
        case "EXPORT_GIF":
            let f = arg.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
            guard f.count >= 4 else {
                inboundRing.enqueue("EXPORT_FAILED|Invalid GIF export parameters")
                return
            }
            let outURL = FileManager.default.temporaryDirectory.appendingPathComponent("jchess_game.gif")
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                guard let self else { return }
                let ok = BloodFFI.withBackgroundThread("jchess_ios_export_gif_file") {
                    self.exportGif(fensCsv: f[0], theme: f[1], piece: f[2], flipped: f[3] == "1", assetsDir: assetsDir, outPath: outURL.path)
                }
                DispatchQueue.main.async {
                    if ok {
                        self.presentShare(items: [outURL], label: "GIF", presenter: presenter)
                    } else {
                        self.inboundRing.enqueue("EXPORT_FAILED|Failed to render game GIF")
                    }
                }
            }
        case "SFX":
            audio.playSfx(arg)
        case "LICHESS_AUTH":
            lichess.startOAuth { [weak self] msg in self?.inboundRing.enqueue(msg) }
        case "LICHESS_DISCONNECT":
            lichess.deleteToken()
            inboundRing.enqueue("LICHESS_SIGNED_OUT")
        case "OPEN_GITHUB":
            DispatchQueue.main.async {
                if let url = URL(string: "https://github.com/JingYongLee/jchess") {
                    UIApplication.shared.open(url)
                }
            }
        case "CRASH_CONSENT":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            let enabled = f.first == "1"
            let gen = f.count > 1 ? f[1] : "0"
            let active = sentry.setConsent(enabled: enabled)
            inboundRing.enqueue("CRASH_CONSENT_ACK|\(active ? "1" : "0")|\(gen)")
        case "DIAG_EVENT":
            let f = arg.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
            if f.count >= 7 {
                sentry.emitStructuredDiagnostic(
                    faultCode: f[0],
                    engineId: f[1],
                    appVersion: f[3],
                    buildType: f[4],
                    moveCount: Int(f[5]) ?? 0,
                    errorCode: Int(f[6]) ?? 0
                )
            }
        case "CLOUD_EVAL":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            if f.count == 2 {
                lichess.fetchCloudEval(gen: f[0], fen: f[1]) { [weak self] msg in self?.inboundRing.enqueue(msg) }
            }
        case "REFRESH_NET":
            emitPathStatus(pathMonitor.currentPath)
        case "MASTERS":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            if f.count == 2 {
                lichess.fetchExplorer(endpoint: "masters", fen: f[1], gen: f[0]) { [weak self] msg in self?.inboundRing.enqueue(msg) }
            } else {
                lichess.fetchExplorer(endpoint: "masters", fen: arg, gen: "0") { [weak self] msg in self?.inboundRing.enqueue(msg) }
            }
        case "EXPLORER_LICHESS":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            if f.count == 2 {
                lichess.fetchExplorer(endpoint: "lichess", fen: f[1], gen: f[0]) { [weak self] msg in self?.inboundRing.enqueue(msg) }
            } else {
                lichess.fetchExplorer(endpoint: "lichess", fen: arg, gen: "0") { [weak self] msg in self?.inboundRing.enqueue(msg) }
            }
        case "USER_GAMES":
            let f = arg.split(separator: "|", maxSplits: 3, omittingEmptySubsequences: false).map(String.init)
            if f.count == 4 {
                lichess.fetchPlayerExplorer(username: f[1], color: f[2], fen: f[3], gen: f[0]) { [weak self] msg in
                    self?.inboundRing.enqueue(msg)
                }
            } else if f.count == 3 {
                lichess.fetchPlayerExplorer(username: f[0], color: f[1], fen: f[2], gen: "0") { [weak self] msg in
                    self?.inboundRing.enqueue(msg)
                }
            }
        case "TABLEBASE":
            lichess.fetchTablebase(fen: arg) { [weak self] msg in self?.inboundRing.enqueue(msg) }
        case "LOAD_MASTER_GAME":
            lichess.fetchMasterGame(id: arg) { [weak self] msg in self?.inboundRing.enqueue(msg) }
        case "CHESSCOM_ARCHIVES":
            chessCom.fetchArchives(username: arg) { [weak self] msg in self?.inboundRing.enqueue(msg) }
        case "CHESSCOM_GAMES":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            if f.count == 2 {
                chessCom.fetchMonthGames(username: f[0], yearMonth: f[1]) { [weak self] msg in self?.inboundRing.enqueue(msg) }
            }
        case "MAIA2_DOWNLOAD":
            maia2.startDownload { [weak self] msg in self?.inboundRing.enqueue(msg) }
        case "MAIA2_INFER":
            let f = arg.split(separator: "|", maxSplits: 4, omittingEmptySubsequences: false).map(String.init)
            if f.count >= 4 {
                let eloSelf = UInt32(f[1]) ?? 1500
                let eloOppo = UInt32(f[2]) ?? 1500
                let legalCsv = f.count >= 5 ? f[4] : ""
                maia2.infer(gen: f[0], eloSelf: eloSelf, eloOppo: eloOppo, fen: f[3], legalCsv: legalCsv) { [weak self] msg in
                    self?.inboundRing.enqueue(msg)
                }
            }
        case "CANCEL_DL":
            if arg == "maia2" {
                maia2.cancelDownload()
            }
        case "ENGINE_START":
            let target = arg.isEmpty ? (EngineSupervisor.allowedEngineIds().first ?? "patricia") : arg
            engines.loadEngineAsync(target)
        case "ENGINE_STOP":
            engines.shutdownAsync()
        case "UCI_CMD":
            let f = arg.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            if f.count == 2, let ep = UInt64(f[0]), !f[1].isEmpty {
                engines.sendCommandAsync(f[1], epoch: ep)
            } else if !arg.isEmpty {
                engines.sendCommandAsync(arg, epoch: nil)
            }
        case "ENGINE_RETRY":
            let target = arg.isEmpty ? (EngineSupervisor.allowedEngineIds().first ?? "patricia") : arg
            engines.loadEngineAsync(target)
        case "BLE_CMD":
            ble.handleCommand(arg)
        case "BLE_MOVE":
            ble.sendPacket("BLE_MOVE|\(arg)")
        default:
            break
        }
    }

    func setAlternateIcon(forBoardTheme themeId: String) {
        guard UIApplication.shared.supportsAlternateIcons else { return }
        let target: String?
        switch themeId {
        case "blood_dark", "slate": target = "AppIconSlate"
        case "walnut": target = "AppIconWalnut"
        case "blood_light", "porcelain": target = "AppIconPorcelain"
        case "ruby": target = "AppIconRuby"
        case "indigo": target = "AppIconIndigo"
        default: target = nil
        }
        if UIApplication.shared.alternateIconName != target {
            UIApplication.shared.setAlternateIconName(target) { err in
                if let err { NSLog("jchess iOS alternate icon error: %@", err.localizedDescription) }
            }
        }
    }

    private static func sanitizeExportDetail(_ raw: String) -> String {
        let clean = raw
            .replacingOccurrences(of: "|", with: " ")
            .replacingOccurrences(of: "\n", with: " ")
            .replacingOccurrences(of: "\r", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if clean.count > 160 {
            return String(clean.prefix(160))
        }
        return clean.isEmpty ? "unknown_error" : clean
    }

    internal func reportShareCompletion(label: String, completed: Bool, error: Error?) {
        if let error {
            inboundRing.enqueue("EXPORT_FAILED|\(label) export failed: \(Self.sanitizeExportDetail(error.localizedDescription))")
        } else if completed {
            inboundRing.enqueue("EXPORT_OK|Shared \(label)")
        } else {
            inboundRing.enqueue("EXPORT_CANCELLED|\(label) share cancelled")
        }
    }

    private func presentShare(items: [Any], label: String, presenter: UIViewController?) {
        if let testHook = sharePresenterForTesting {
            testHook(items, label) { [weak self] completed, error in
                self?.reportShareCompletion(label: label, completed: completed, error: error)
            }
            return
        }
        guard let vc = presenter else {
            inboundRing.enqueue("EXPORT_FAILED|Unable to present \(label) share sheet")
            return
        }
        let avc = UIActivityViewController(activityItems: items, applicationActivities: nil)
        avc.completionWithItemsHandler = { [weak self] _, completed, _, activityError in
            self?.reportShareCompletion(label: label, completed: completed, error: activityError)
        }
        if let pop = avc.popoverPresentationController {
            pop.sourceView = vc.view
            pop.sourceRect = CGRect(x: vc.view.bounds.midX, y: vc.view.bounds.midY, width: 1, height: 1)
            pop.permittedArrowDirections = []
        }
        vc.present(avc, animated: true)
    }

    private func exportPng(fen: String, theme: String, piece: String, flipped: Bool, assetsDir: String, outPath: String) -> Bool {
        let fb = Array(fen.utf8), tb = Array(theme.utf8), pb = Array(piece.utf8), ab = Array(assetsDir.utf8), ob = Array(outPath.utf8)
        return fb.withUnsafeBufferPointer { fp in
            tb.withUnsafeBufferPointer { tp in
                pb.withUnsafeBufferPointer { pp in
                    ab.withUnsafeBufferPointer { ap in
                        ob.withUnsafeBufferPointer { op in
                            jchess_ios_export_png_file(fp.baseAddress, fp.count, tp.baseAddress, tp.count, pp.baseAddress, pp.count, flipped, ap.baseAddress, ap.count, op.baseAddress, op.count)
                        }
                    }
                }
            }
        }
    }

    private func exportGif(fensCsv: String, theme: String, piece: String, flipped: Bool, assetsDir: String, outPath: String) -> Bool {
        let fb = Array(fensCsv.utf8), tb = Array(theme.utf8), pb = Array(piece.utf8), ab = Array(assetsDir.utf8), ob = Array(outPath.utf8)
        return fb.withUnsafeBufferPointer { fp in
            tb.withUnsafeBufferPointer { tp in
                pb.withUnsafeBufferPointer { pp in
                    ab.withUnsafeBufferPointer { ap in
                        ob.withUnsafeBufferPointer { op in
                            jchess_ios_export_gif_file(fp.baseAddress, fp.count, tp.baseAddress, tp.count, pp.baseAddress, pp.count, flipped, ap.baseAddress, ap.count, op.baseAddress, op.count)
                        }
                    }
                }
            }
        }
    }
}
