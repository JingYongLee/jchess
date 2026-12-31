import CryptoKit
import Foundation
import UIKit
#if canImport(onnxruntime_objc)
import onnxruntime_objc
#endif

/// On-device Maia-2 ONNX Runtime Mobile (CoreML EP with CPU fallback) companion service.
/// Caches one ORTEnv + ORTSession on a dedicated serial queue, evicts on memory warning,
/// enforces generation staleness cancellation, and stream-verifies model SHA-256 on download.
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

    #if canImport(onnxruntime_objc)
    private var cachedEnv: ORTEnv?
    private var cachedSession: ORTSession?
    #endif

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
    }

    @objc private func handleMemoryWarning() {
        closeSession()
    }

    func closeSession() {
        ortQueue.async { [weak self] in
            #if canImport(onnxruntime_objc)
            self?.cachedSession = nil
            self?.cachedEnv = nil
            #endif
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
        FileManager.default.fileExists(atPath: modelFileURL.path)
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
        downloadTask?.cancel()
        downloadTask = nil
    }

    func infer(gen: String, eloSelf: UInt32, eloOppo: UInt32, fen: String, legalCsv: String, onInbound: @escaping (String) -> Void) {
        guard isInstalled else {
            onInbound("MAIA2|\(gen)|MAIA2_ERR|Maia-2 weights not installed")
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
                    return "MAIA2|\(gen)|MAIA2_ERR|encode_failed"
                }
                #if canImport(onnxruntime_objc)
                return self.runOrtSession(gen: gen, fen: fen, eloSelf: eloSelf, eloOppo: eloOppo, legalCsv: legalCsv, boardTensor: boardTensor)
                #else
                return "MAIA2|\(gen)|MAIA2_ERR|ONNX Runtime unavailable in this iOS build"
                #endif
            }
            onInbound(result)
        }
    }

    #if canImport(onnxruntime_objc)
    private func ensureOrtSession() throws -> ORTSession {
        if let s = cachedSession {
            return s
        }
        let env = try cachedEnv ?? ORTEnv(loggingLevel: .warning)
        cachedEnv = env
        let opts = try ORTSessionOptions()
        try? opts.setIntraOpNumThreads(2)
        do {
            let coreml = ORTCoreMLExecutionProviderOptions()
            coreml.useCPUOnly = false
            try opts.appendCoreMLExecutionProvider(with: coreml)
            let session = try ORTSession(env: env, modelPath: modelFileURL.path, sessionOptions: opts)
            cachedSession = session
            return session
        } catch {
            // Automatic fallback to CPU EP if CoreML graph compilation fails
            let cpuOpts = try ORTSessionOptions()
            try? cpuOpts.setIntraOpNumThreads(2)
            let session = try ORTSession(env: env, modelPath: modelFileURL.path, sessionOptions: cpuOpts)
            cachedSession = session
            return session
        }
    }

    private func runOrtSession(gen: String, fen: String, eloSelf: UInt32, eloOppo: UInt32, legalCsv: String, boardTensor: [Float]) -> String {
        do {
            let session = try ensureOrtSession()

            let boardData = boardTensor.withUnsafeBufferPointer { Data(buffer: $0) }
            let boardVal = try ORTValue(tensorData: NSMutableData(data: boardData), elementType: .float, shape: [1, 18, 8, 8])
            var selfCat = jchess_ios_maia2_elo_category(eloSelf)
            var oppCat = jchess_ios_maia2_elo_category(eloOppo)
            let selfVal = try ORTValue(tensorData: NSMutableData(bytes: &selfCat, length: 8), elementType: .int64, shape: [1])
            let oppVal = try ORTValue(tensorData: NSMutableData(bytes: &oppCat, length: 8), elementType: .int64, shape: [1])

            let outputs = try session.run(
                withInputs: ["boards": boardVal, "elo_self": selfVal, "elo_oppo": oppVal],
                outputNames: Set(["logits_maia", "logits_value"]),
                runOptions: nil
            )
            guard let logitsData = try outputs["logits_maia"]?.tensorData() as Data? else {
                return "MAIA2|\(gen)|MAIA2_ERR|missing_logits"
            }
            let logits = logitsData.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
            guard logits.count == 1880 else {
                return "MAIA2|\(gen)|MAIA2_ERR|unexpected_logits_len"
            }
            var valRaw: Float = 0.0
            var hasVal = false
            if let vData = try outputs["logits_value"]?.tensorData() as Data?, vData.count == 4 {
                valRaw = vData.withUnsafeBytes { $0.load(as: Float.self) }
                hasVal = true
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
            return "MAIA2|\(gen)|MAIA2_ERR|decode_failed"
        } catch {
            return "MAIA2|\(gen)|MAIA2_ERR|\(error.localizedDescription)"
        }
    }
    #endif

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
            onInbound?("MAIA2|MAIA2_ERR|\(error.localizedDescription)")
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let error {
            onInbound?("MAIA2|MAIA2_ERR|\(error.localizedDescription)")
        }
    }
}
