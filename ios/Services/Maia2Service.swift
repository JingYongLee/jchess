import CryptoKit
import Foundation
import UIKit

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
    private var downloadTask: URLSessionDownloadTask?
    private var onInbound: ((String) -> Void)?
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
        self.onInbound = onInbound
        if isInstalled {
            onInbound("MAIA2|MAIA2_READY")
            return
        }
        downloadTask?.cancel()
        let task = dlSession.downloadTask(with: Self.modelURL)
        downloadTask = task
        task.resume()
    }

    func cancelDownload() {
        let hadTask = downloadTask != nil
        downloadTask?.cancel()
        downloadTask = nil
        if hadTask {
            onInbound?("MAIA2|MAIA2_IDLE")
        }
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
        if totalBytesExpectedToWrite > 0 {
            let pct = Int((totalBytesWritten * 100) / totalBytesExpectedToWrite)
            onInbound?("MAIA2|MAIA2_PROGRESS|\(pct)")
        }
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        var moved = false
        defer {
            if !moved {
                try? FileManager.default.removeItem(at: location)
            }
        }
        guard let http = downloadTask.response as? HTTPURLResponse, http.statusCode == 200 else {
            let code = (downloadTask.response as? HTTPURLResponse)?.statusCode ?? -1
            onInbound?("MAIA2|MAIA2_ERR|http_\(code)")
            return
        }
        do {
            let hex = try Self.streamingSHA256Hex(fileURL: location)
            guard hex.caseInsensitiveCompare(Self.expectedSHA256) == .orderedSame else {
                onInbound?("MAIA2|MAIA2_ERR|sha256_mismatch")
                return
            }
            if FileManager.default.fileExists(atPath: modelFileURL.path) {
                try FileManager.default.removeItem(at: modelFileURL)
            }
            try FileManager.default.moveItem(at: location, to: modelFileURL)
            moved = true
            var rv = URLResourceValues()
            rv.isExcludedFromBackup = true
            var dst = modelFileURL
            try? dst.setResourceValues(rv)
            closeSession()
            onInbound?("MAIA2|MAIA2_READY")
        } catch {
            onInbound?("MAIA2|MAIA2_ERR|\(Self.sanitizeError(error.localizedDescription))")
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        downloadTask = nil
        guard let error else { return }
        let nsErr = error as NSError
        if nsErr.domain == NSURLErrorDomain && nsErr.code == NSURLErrorCancelled {
            onInbound?("MAIA2|MAIA2_IDLE")
            return
        }
        onInbound?("MAIA2|MAIA2_ERR|\(Self.sanitizeError(error.localizedDescription))")
    }
}
