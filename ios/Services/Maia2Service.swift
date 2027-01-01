import CryptoKit
import Foundation
import UIKit

/// Minimal task handle protocol allowing identity-checked download lifecycle tests
/// without instantiating deprecated `URLSessionDownloadTask()` directly.
internal protocol MaiaDownloadTaskHandle: AnyObject {
    var response: URLResponse? { get }
    func resume()
    func cancel()
}

extension URLSessionDownloadTask: MaiaDownloadTaskHandle {}

/// On-device Maia-2 ONNX Runtime Mobile (CoreML EP with CPU fallback) companion service.
/// Caches one OrtEnv + OrtSession via Maia2OrtBridge.mm on a dedicated serial queue, evicts on
/// memory warning, enforces generation staleness cancellation, stream-verifies model SHA-256,
/// treats user download cancellation as idle (not Failed/WeightMissing), and routes runtime
/// inference errors to `MAIA2_ERROR|` without corrupting installed `Ready` state.
final class Maia2Service: NSObject, URLSessionDownloadDelegate {
    static let modelFileName = "maia2_rapid.onnx"
    static let modelURL = URL(string: "https://huggingface.co/renatospc/maia2-rapid/resolve/main/maia2-rapid.onnx")!
    static let expectedSHA256 = "0586eb4c157f10087789d0d94c595e07bbb4063646ea70aa5bfaf48f29f94326"

    private let ortQueue = DispatchQueue(label: "com.jchess.maia2.ort", qos: .userInitiated)
    private let genLock = NSLock()
    private var latestGen: UInt64 = 0
    /// Serializes download ownership transitions with `onInbound` publication so stale
    /// progress or completion callbacks can never interleave after `MAIA2_IDLE` or replacement.
    /// Lock hierarchy: always acquire `publishLock` before `downloadLock`.
    private let publishLock = NSLock()
    private let downloadLock = NSLock()
    private var downloadTask: MaiaDownloadTaskHandle?
    private var downloadGeneration: UInt64 = 0
    private var onInbound: ((String) -> Void)?
    internal var modelFileURLOverride: URL?
    internal var expectedSHA256OverrideForTesting: String?
    internal var downloadTaskFactoryForTesting: ((URL) -> MaiaDownloadTaskHandle)?
    private lazy var dlSession: URLSession = {
        URLSession(configuration: .default, delegate: self, delegateQueue: nil)
    }()

    override init() {
        super.init()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleMemoryWarning),
            name: UIApplication.didReceiveMemoryWarningNotification,
            object: nil
        )
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
        closeSession()
    }

    @objc private func handleMemoryWarning() {
        closeSession()
    }

    func closeSession() {
        ortQueue.async {
            jchess_ios_ort_close()
        }
    }

    var modelFileURL: URL {
        if let override = modelFileURLOverride {
            return override
        }
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        let dir = base.appendingPathComponent("jchess", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent(Self.modelFileName)
    }

    var isInstalled: Bool {
        let path = modelFileURL.path
        guard FileManager.default.fileExists(atPath: path),
              let attrs = try? FileManager.default.attributesOfItem(atPath: path),
              let size = attrs[.size] as? NSNumber else {
            return false
        }
        return size.int64Value > 0
    }

    private static func sanitizeError(_ raw: String) -> String {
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

    func startDownload(onInbound: @escaping (String) -> Void) {
        if isInstalled {
            let previous: MaiaDownloadTaskHandle?
            publishLock.lock()
            downloadLock.lock()
            previous = downloadTask
            downloadTask = nil
            downloadGeneration &+= 1
            self.onInbound = onInbound
            downloadLock.unlock()
            onInbound("MAIA2|MAIA2_READY")
            publishLock.unlock()
            previous?.cancel()
            return
        }
        let task = downloadTaskFactoryForTesting?(Self.modelURL) ?? dlSession.downloadTask(with: Self.modelURL)
        let previous: MaiaDownloadTaskHandle?
        publishLock.lock()
        downloadLock.lock()
        previous = downloadTask
        self.onInbound = onInbound
        self.downloadTask = task
        downloadGeneration &+= 1
        downloadLock.unlock()
        publishLock.unlock()
        previous?.cancel()
        task.resume()
    }

    func cancelDownload() {
        let cancelledTask: MaiaDownloadTaskHandle?
        publishLock.lock()
        downloadLock.lock()
        cancelledTask = downloadTask
        let cb = onInbound
        if downloadTask != nil {
            downloadTask = nil
            downloadGeneration &+= 1
        }
        downloadLock.unlock()
        if cancelledTask != nil {
            cb?("MAIA2|MAIA2_IDLE")
        }
        publishLock.unlock()
        cancelledTask?.cancel()
    }

    internal var hasActiveDownloadForTesting: Bool {
        downloadLock.lock()
        let active = downloadTask != nil
        downloadLock.unlock()
        return active
    }

    internal func activeDownloadTaskForTesting() -> MaiaDownloadTaskHandle? {
        downloadLock.lock()
        let task = downloadTask
        downloadLock.unlock()
        return task
    }

    func infer(gen: String, eloSelf: UInt32, eloOppo: UInt32, fen: String, legalCsv: String, onInbound: @escaping (String) -> Void) {
        guard isInstalled else {
            onInbound("MAIA2|\(gen)|MAIA2_ERROR|weights_not_installed")
            return
        }
        guard jchess_ios_ort_available() else {
            onInbound("MAIA2|\(gen)|MAIA2_ERROR|ort_unavailable")
            return
        }
        let genNum = UInt64(gen) ?? 0
        genLock.lock()
        if genNum >= latestGen {
            latestGen = genNum
        }
        genLock.unlock()

        ortQueue.async { [weak self] in
            guard let self else { return }
            self.genLock.lock()
            let stale = genNum > 0 && genNum < self.latestGen
            self.genLock.unlock()
            if stale { return }

            let result: String = BloodFFI.withBackgroundThread("jchess_ios_maia2_infer") {
                var boardTensor = [Float](repeating: 0.0, count: 1152)
                let fenBytes = Array(fen.utf8)
                let encodedCount = fenBytes.withUnsafeBufferPointer { fp in
                    boardTensor.withUnsafeMutableBufferPointer { tp in
                        jchess_ios_maia2_encode_board(fp.baseAddress, fp.count, tp.baseAddress, tp.count)
                    }
                }
                guard encodedCount == 1152 else {
                    return "MAIA2|\(gen)|MAIA2_ERROR|encode_failed"
                }
                return self.runOrtSession(gen: gen, fen: fen, eloSelf: eloSelf, eloOppo: eloOppo, legalCsv: legalCsv, boardTensor: boardTensor)
            }
            onInbound(result)
        }
    }

    private func runOrtSession(gen: String, fen: String, eloSelf: UInt32, eloOppo: UInt32, legalCsv: String, boardTensor: [Float]) -> String {
        let selfCat = jchess_ios_maia2_elo_category(eloSelf)
        let oppCat = jchess_ios_maia2_elo_category(eloOppo)
        var logits = [Float](repeating: 0.0, count: 1880)
        var valRaw: Float = 0.0
        var hasVal = false
        var errBuf = [CChar](repeating: 0, count: 256)

        let ok = modelFileURL.path.withCString { pathPtr in
            boardTensor.withUnsafeBufferPointer { bp in
                logits.withUnsafeMutableBufferPointer { lp in
                    errBuf.withUnsafeMutableBufferPointer { ep in
                        jchess_ios_ort_infer(
                            pathPtr,
                            bp.baseAddress,
                            bp.count,
                            selfCat,
                            oppCat,
                            lp.baseAddress,
                            lp.count,
                            &valRaw,
                            &hasVal,
                            ep.baseAddress,
                            ep.count
                        )
                    }
                }
            }
        }
        guard ok else {
            let errMsg = Self.sanitizeError(String(cString: errBuf))
            return "MAIA2|\(gen)|MAIA2_ERROR|\(errMsg.isEmpty ? "ort_infer_failed" : errMsg)"
        }

        let fenBytes = Array(fen.utf8)
        let legBytes = Array(legalCsv.utf8)
        var outBuf = [UInt8](repeating: 0, count: 4096)
        let written = fenBytes.withUnsafeBufferPointer { fp in
            legBytes.withUnsafeBufferPointer { lp in
                logits.withUnsafeBufferPointer { lgp in
                    outBuf.withUnsafeMutableBufferPointer { op in
                        jchess_ios_maia2_decode_logits(fp.baseAddress, fp.count, eloSelf, lp.baseAddress, lp.count, lgp.baseAddress, lgp.count, valRaw, hasVal, op.baseAddress, op.count)
                    }
                }
            }
        }
        if written > 0, let decoded = String(bytes: outBuf.prefix(Int(written)), encoding: .utf8) {
            return "MAIA2|\(gen)|\(decoded)"
        }
        return "MAIA2|\(gen)|MAIA2_ERROR|decode_failed"
    }

    // MARK: - Streaming SHA-256 (avoids 89 MiB RAM spike)

    private static func streamingSHA256Hex(fileURL: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: fileURL)
        defer { try? handle.close() }
        var hasher = SHA256()
        while true {
            let chunk = try handle.read(upToCount: 65_536) ?? Data()
            if chunk.isEmpty { break }
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    // MARK: - URLSessionDownloadDelegate

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64, totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        handleDownloadProgress(
            task: downloadTask,
            totalBytesWritten: totalBytesWritten,
            totalBytesExpectedToWrite: totalBytesExpectedToWrite
        )
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        handleDownloadFinished(task: downloadTask, location: location)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let dlTask = task as? MaiaDownloadTaskHandle else { return }
        handleDownloadCompleted(task: dlTask, error: error)
    }

    private enum InstallOutcome {
        case superseded
        case installed(((String) -> Void)?, URL)
    }

    internal func handleDownloadProgress(task: MaiaDownloadTaskHandle, totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        guard totalBytesExpectedToWrite > 0 else { return }
        let pct = Int((totalBytesWritten * 100) / totalBytesExpectedToWrite)
        publishLock.lock()
        defer { publishLock.unlock() }
        downloadLock.lock()
        let isCurrent = (self.downloadTask === task)
        let cb = isCurrent ? onInbound : nil
        downloadLock.unlock()
        guard isCurrent else { return }
        cb?("MAIA2|MAIA2_PROGRESS|\(pct)")
    }

    internal func handleDownloadFinished(task: MaiaDownloadTaskHandle, location: URL) {
        var moved = false
        defer {
            if !moved {
                try? FileManager.default.removeItem(at: location)
            }
        }
        guard isCurrentTask(task) else { return }

        guard let http = task.response as? HTTPURLResponse, http.statusCode == 200 else {
            let code = (task.response as? HTTPURLResponse)?.statusCode ?? -1
            finishAndPublish(task: task, message: "MAIA2|MAIA2_ERR|http_\(code)")
            return
        }
        let hex: String
        do {
            hex = try Self.streamingSHA256Hex(fileURL: location)
        } catch {
            finishAndPublish(task: task, message: "MAIA2|MAIA2_ERR|\(Self.sanitizeError(error.localizedDescription))")
            return
        }
        let expectedHex = expectedSHA256OverrideForTesting ?? Self.expectedSHA256
        guard hex.caseInsensitiveCompare(expectedHex) == .orderedSame else {
            finishAndPublish(task: task, message: "MAIA2|MAIA2_ERR|sha256_mismatch")
            return
        }

        commitVerifiedModel(task: task, location: location, moved: &moved)
    }

    private func installVerifiedModel(task: MaiaDownloadTaskHandle, location: URL) throws -> InstallOutcome {
        downloadLock.lock()
        defer { downloadLock.unlock() }
        guard self.downloadTask === task else {
            return .superseded
        }
        let dstURL = modelFileURL
        let fm = FileManager.default
        if fm.fileExists(atPath: dstURL.path) {
            try fm.removeItem(at: dstURL)
        }
        try fm.moveItem(at: location, to: dstURL)
        let cb = onInbound
        self.downloadTask = nil
        self.downloadGeneration &+= 1
        return .installed(cb, dstURL)
    }

    private func commitVerifiedModel(task: MaiaDownloadTaskHandle, location: URL, moved: inout Bool) {
        publishLock.lock()
        defer { publishLock.unlock() }

        do {
            let outcome = try installVerifiedModel(task: task, location: location)
            switch outcome {
            case .superseded:
                return
            case .installed(let cb, let dstURL):
                moved = true
                var rv = URLResourceValues()
                rv.isExcludedFromBackup = true
                var dst = dstURL
                try? dst.setResourceValues(rv)
                closeSession()
                cb?("MAIA2|MAIA2_READY")
            }
        } catch {
            let cb = clearCurrentTaskLocked(task)
            cb?("MAIA2|MAIA2_ERR|\(Self.sanitizeError(error.localizedDescription))")
        }
    }

    internal func handleDownloadCompleted(task: MaiaDownloadTaskHandle, error: Error?) {
        guard let error else {
            publishLock.lock()
            _ = clearCurrentTaskLocked(task)
            publishLock.unlock()
            return
        }
        let nsErr = error as NSError
        if nsErr.domain == NSURLErrorDomain && nsErr.code == NSURLErrorCancelled {
            finishAndPublish(task: task, message: "MAIA2|MAIA2_IDLE")
            return
        }
        finishAndPublish(task: task, message: "MAIA2|MAIA2_ERR|\(Self.sanitizeError(error.localizedDescription))")
    }

    private func isCurrentTask(_ task: MaiaDownloadTaskHandle) -> Bool {
        downloadLock.lock()
        defer { downloadLock.unlock() }
        return self.downloadTask === task
    }

    private func clearCurrentTaskLocked(_ task: MaiaDownloadTaskHandle) -> ((String) -> Void)? {
        downloadLock.lock()
        defer { downloadLock.unlock() }
        guard self.downloadTask === task else {
            return nil
        }
        self.downloadTask = nil
        self.downloadGeneration &+= 1
        return onInbound
    }

    private func finishAndPublish(task: MaiaDownloadTaskHandle, message: String) {
        publishLock.lock()
        defer { publishLock.unlock() }
        guard let cb = clearCurrentTaskLocked(task) else {
            return
        }
        cb(message)
    }
}
