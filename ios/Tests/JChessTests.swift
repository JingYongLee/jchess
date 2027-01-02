import CoreBluetooth
import CryptoKit
import XCTest
@testable import JChess

final class JChessTests: XCTestCase {
    private func readAllUntilPrefix(_ prefix: String, timeoutSeconds: TimeInterval = 5.0) -> [String] {
        var out: [String] = []
        var buf = [CChar](repeating: 0, count: 16_385)
        let deadline = Date().addingTimeInterval(timeoutSeconds)
        while Date() < deadline {
            let n = buf.withUnsafeMutableBufferPointer { ptr -> Int in
                guard let base = ptr.baseAddress else { return -1 }
                return jchess_uci_read(base, ptr.count)
            }
            if n > 0 {
                buf[min(n, buf.count - 1)] = 0
                let line = String(cString: buf)
                out.append(line)
                if line.hasPrefix(prefix) {
                    return out
                }
            } else if n == 0 {
                Thread.sleep(forTimeInterval: 0.002)
            } else {
                break
            }
        }
        return out
    }

    private func waitForUciPrefix(_ prefix: String, timeoutSeconds: TimeInterval = 5.0) -> String? {
        let lines = readAllUntilPrefix(prefix, timeoutSeconds: timeoutSeconds)
        return lines.last(where: { $0.hasPrefix(prefix) })
    }

    func testPatriciaStaticStartUciSearchBestmoveAndMalformedFenNoExit() {
        // P1-7: Hosted XCTest must have exclusive ownership of the process-global Patricia singleton.
        XCTAssertTrue(JChessApp.isRunningUnderXCTest)
        XCTAssertFalse(jchess_uci_running(), "Host app must not compete for Patricia singleton during XCTest")
        XCTAssertEqual(jchess_uci_start(nil), 0)
        XCTAssertTrue(jchess_uci_running())
        defer {
            jchess_uci_stop()
            XCTAssertFalse(jchess_uci_running())
        }

        XCTAssertEqual(jchess_uci_send("uci\n"), 0)
        let uciOk = waitForUciPrefix("uciok")
        XCTAssertEqual(uciOk, "uciok", "Patricia static bridge must answer uci with uciok")

        // Verify UCI_LimitStrength never toggles Chess960 / crashes and normal options work
        XCTAssertEqual(
            jchess_uci_send(
                "setoption name UCI_LimitStrength value true\n"
                    + "setoption name Hash value 16\n"
                    + "setoption name Threads value 1\n"
                    + "setoption name Skill_Level value 21\n"
                    + "setoption name Move_Overhead value 50\n"
                    + "isready\n"
            ),
            0
        )
        XCTAssertEqual(waitForUciPrefix("readyok"), "readyok")

        // Malformed FEN must NOT call exit()/std::exit() and must keep engine responsive
        XCTAssertEqual(jchess_uci_send("position fen INVALID_GARBAGE_XYZ w KQkq - 0 1\nisready\n"), 0)
        XCTAssertEqual(waitForUciPrefix("readyok"), "readyok")
        XCTAssertTrue(jchess_uci_running())

        // P0-1: Immediate go infinite + stop + isready must never hang
        XCTAssertEqual(jchess_uci_send("position startpos\ngo infinite\nstop\nisready\n"), 0)
        XCTAssertEqual(waitForUciPrefix("readyok", timeoutSeconds: 5.0), "readyok")

        // P1-1: Fast search with delayed consumer must return info score BEFORE bestmove
        XCTAssertEqual(jchess_uci_send("position startpos\ngo nodes 2000\n"), 0)
        Thread.sleep(forTimeInterval: 0.25)
        let searchLines = readAllUntilPrefix("bestmove ", timeoutSeconds: 8.0)
        let bestMove = searchLines.last(where: { $0.hasPrefix("bestmove ") })
        XCTAssertNotNil(bestMove, "Patricia must emit a bestmove")
        XCTAssertFalse(bestMove?.contains("(none)") ?? true, "Expected legal bestmove, got \(bestMove ?? "nil")")
        let infoIdx = searchLines.firstIndex(where: { $0.hasPrefix("info ") && $0.contains(" score ") })
        let bmIdx = searchLines.firstIndex(where: { $0.hasPrefix("bestmove ") })
        XCTAssertNotNil(infoIdx, "Expected at least one info score line before bestmove in \(searchLines)")
        if let infoIdx, let bmIdx {
            XCTAssertLessThan(infoIdx, bmIdx, "info score must precede bestmove in delayed consumer read")
        }
    }

    func testOnnxRuntimeIsAvailableAndRejectsInvalidArgs() {
        XCTAssertTrue(jchess_ios_ort_available(), "AppStoreMit must link real ONNX Runtime (not stub)")

        var errBuf = [CChar](repeating: 0, count: 256)
        var outLogits = [Float](repeating: 0.0, count: 16)
        var dummyBoard = [Float](repeating: 0.0, count: 16)
        var outVal: Float = 0.0
        var hasVal = false
        let ok = "/nonexistent/maia2.onnx".withCString { p in
            dummyBoard.withUnsafeBufferPointer { bp in
                outLogits.withUnsafeMutableBufferPointer { lp in
                    errBuf.withUnsafeMutableBufferPointer { ep in
                        jchess_ios_ort_infer(
                            p, bp.baseAddress, bp.count, 0, 0,
                            lp.baseAddress, lp.count, &outVal, &hasVal, ep.baseAddress, ep.count
                        )
                    }
                }
            }
        }
        XCTAssertFalse(ok)
        let err = String(cString: errBuf)
        XCTAssertFalse(err.isEmpty)
    }

    func testPrivacyManifestPresentAndValidInMainBundle() throws {
        guard let url = Bundle.main.url(forResource: "PrivacyInfo", withExtension: "xcprivacy") else {
            XCTFail("PrivacyInfo.xcprivacy missing from main app bundle")
            return
        }
        let data = try Data(contentsOf: url)
        let plist = try PropertyListSerialization.propertyList(from: data, format: nil)
        guard let dict = plist as? [String: Any] else {
            XCTFail("PrivacyInfo.xcprivacy root must be a dictionary")
            return
        }
        XCTAssertEqual(dict["NSPrivacyTracking"] as? Bool, false)
    }

    func testInboundEventRingDelayedConsumerPreservesOrderAcrossTwoSearchesInOneEpoch() {
        let ring = InboundEventRing(maxInfoCapacity: 16)
        // Search 1 (epoch 1) overflows info capacity before consumer drains
        for i in 1...40 {
            ring.enqueue("UCI_LINE|1|info depth \(i) multipv 1 score cp \(i) pv e2e4")
        }
        ring.enqueue("UCI_LINE|1|bestmove e2e4")
        // Search 2 (same epoch 1) also emits info + bestmove before consumer drains
        for i in 1...40 {
            ring.enqueue("UCI_LINE|1|info depth \(i) multipv 1 score cp \(-i) pv d2d4")
        }
        ring.enqueue("UCI_LINE|1|bestmove d2d4")
        ring.enqueue("UCI_LINE|1|readyok")
        ring.enqueue("MAIA2|1|MAIA2_OK|1500|52|e2e4:450")

        var drained: [String] = []
        let count = ring.drainWithBackpressure(maxBatch: 64) { msg in
            drained.append(msg)
            return true
        }
        XCTAssertEqual(count, drained.count)

        guard let s1ScoreIdx = drained.firstIndex(of: "UCI_LINE|1|info depth 40 multipv 1 score cp 40 pv e2e4"),
              let s1BmIdx = drained.firstIndex(of: "UCI_LINE|1|bestmove e2e4"),
              let s2ScoreIdx = drained.firstIndex(of: "UCI_LINE|1|info depth 40 multipv 1 score cp -40 pv d2d4"),
              let s2BmIdx = drained.firstIndex(of: "UCI_LINE|1|bestmove d2d4"),
              let readyIdx = drained.firstIndex(of: "UCI_LINE|1|readyok"),
              let maiaIdx = drained.firstIndex(of: "MAIA2|1|MAIA2_OK|1500|52|e2e4:450")
        else {
            XCTFail("Missing expected latest scores or critical lines in \(drained)")
            return
        }
        XCTAssertLessThan(s1ScoreIdx, s1BmIdx)
        XCTAssertLessThan(s1BmIdx, s2ScoreIdx)
        XCTAssertLessThan(s2ScoreIdx, s2BmIdx)
        XCTAssertLessThan(s2BmIdx, readyIdx)
        XCTAssertLessThan(readyIdx, maiaIdx)
    }

    func testEngineSupervisorRestartPreventsOldReaderConsumingNewHandshake() {
        final class FakeSingletonQueue {
            let lock = NSLock()
            var lines: [String] = []
            var running = false
        }
        let shared = FakeSingletonQueue()
        let oldReaderEntered = DispatchSemaphore(value: 0)
        let restartStopEntered = DispatchSemaphore(value: 0)
        let releaseOldReader = DispatchSemaphore(value: 0)
        let stateLock = NSLock()
        var startedEpochs: [UInt64] = []
        var pausedFirstEpochOnce = false

        let supervisor = EngineSupervisor()
        var receivedLines: [String] = []
        let rxLock = NSLock()
        let gotReplacementUciOk = expectation(description: "Replacement reader receives uciok")

        supervisor.onLifecycle = { ev in
            let parts = ev.split(separator: "|")
            if parts.count >= 2, parts[0] == "ENGINE_STARTED", let ep = UInt64(parts[1]) {
                stateLock.lock()
                startedEpochs.append(ep)
                stateLock.unlock()
            }
        }
        supervisor.onLine = { line in
            rxLock.lock()
            receivedLines.append(line)
            rxLock.unlock()

            stateLock.lock()
            let secondEpoch: UInt64? = startedEpochs.count >= 2 ? startedEpochs[1] : nil
            stateLock.unlock()
            if let secondEpoch, line == "UCI_LINE|\(secondEpoch)|uciok" {
                gotReplacementUciOk.fulfill()
            }
        }
        supervisor.onBeforeReaderDequeueForTesting = { ep in
            stateLock.lock()
            let firstEpoch = startedEpochs.first
            let shouldPause = (firstEpoch == ep) && !pausedFirstEpochOnce
            if shouldPause {
                pausedFirstEpochOnce = true
            }
            stateLock.unlock()
            if shouldPause {
                oldReaderEntered.signal()
                _ = releaseOldReader.wait(timeout: .now() + 2.0)
            }
        }

        let startFn: EngineSupervisor.EngineStartFn = { _ in
            shared.lock.lock()
            shared.running = true
            shared.lines = ["uciok"]
            shared.lock.unlock()
            return 0
        }
        let sendFn: EngineSupervisor.EngineSendFn = { _ in 0 }
        let readFn: EngineSupervisor.EngineReadFn = { buf, cap in
            guard let buf, cap > 1 else { return -1 }
            shared.lock.lock()
            defer { shared.lock.unlock() }
            if shared.lines.isEmpty {
                return shared.running ? 0 : -1
            }
            let next = shared.lines.removeFirst()
            let utf8 = Array(next.utf8)
            let n = min(utf8.count, cap - 1)
            for i in 0..<n {
                buf[i] = CChar(bitPattern: utf8[i])
            }
            buf[n] = 0
            return n
        }
        let stopFn: EngineSupervisor.EngineStopFn = {
            shared.lock.lock()
            shared.running = false
            shared.lines.removeAll()
            shared.lock.unlock()
            restartStopEntered.signal()
        }

        XCTAssertTrue(supervisor.loadEngineForTesting(start: startFn, send: sendFn, read: readFn, stop: stopFn))
        XCTAssertEqual(oldReaderEntered.wait(timeout: .now() + 2.0), .success)

        // Trigger restart while first reader is paused immediately before dequeue; wait until
        // invalidation/stopFn executes, then release the old reader so only the replacement delivers uciok.
        let restartDone = expectation(description: "Restart completed")
        DispatchQueue.global(qos: .userInitiated).async {
            let ok = supervisor.loadEngineForTesting(start: startFn, send: sendFn, read: readFn, stop: stopFn)
            XCTAssertTrue(ok)
            restartDone.fulfill()
        }
        XCTAssertEqual(restartStopEntered.wait(timeout: .now() + 2.0), .success)
        releaseOldReader.signal()

        wait(for: [restartDone, gotReplacementUciOk], timeout: 3.0)
        supervisor.shutdownSync()

        stateLock.lock()
        let epochs = startedEpochs
        stateLock.unlock()
        XCTAssertEqual(epochs.count, 2)
        XCTAssertGreaterThan(epochs[1], epochs[0])

        rxLock.lock()
        let lines = receivedLines
        rxLock.unlock()
        XCTAssertTrue(lines.contains("UCI_LINE|\(epochs[1])|uciok"), "Expected second reader handshake in \(lines)")
        XCTAssertFalse(lines.contains("UCI_LINE|\(epochs[0])|uciok"), "First reader must not deliver replacement handshake in \(lines)")
    }

    func testEngineSupervisorDeinitOnReaderThreadDoesNotDeadlock() {
        let readerEntered = DispatchSemaphore(value: 0)
        let ownerDropped = DispatchSemaphore(value: 0)
        let stopCalled = expectation(description: "Engine stopFn called from reader-thread deinit without deadlock")
        let stateLock = NSLock()
        var signalledOnce = false

        var supervisor: EngineSupervisor? = EngineSupervisor()
        supervisor?.onBeforeReaderDequeueForTesting = { _ in
            stateLock.lock()
            let first = !signalledOnce
            signalledOnce = true
            stateLock.unlock()
            if first {
                readerEntered.signal()
                _ = ownerDropped.wait(timeout: .now() + 2.0)
            }
        }

        let loaded = supervisor?.loadEngineForTesting(
            start: { _ in 0 },
            send: { _ in 0 },
            read: { _, _ in -1 },
            stop: { stopCalled.fulfill() }
        )
        XCTAssertEqual(loaded, true)
        XCTAssertEqual(readerEntered.wait(timeout: .now() + 2.0), .success)

        // Drop the sole external strong reference while the reader thread holds the last strong
        // `self` binding; releasing it at loop exit enters `deinit` on the reader thread itself.
        supervisor = nil
        ownerDropped.signal()

        wait(for: [stopCalled], timeout: 3.0)
    }

    func testSuspensionFlushesNativeStopBehindMoreThan64QueuedEffects() {
        let handle = jchess_ios_open(nil, 0)
        XCTAssertNotEqual(handle, 0)
        defer { _ = jchess_ios_close(handle) }

        let coord = JChessSurfaceContainer.Coordinator()
        let cmdLock = NSLock()
        var sentCommands: [String] = []
        var stopFulfilled = false
        let epochLock = NSLock()
        var engineEpoch: UInt64 = 0
        let sawTrailingStop = expectation(description: "Trailing UCI stop behind >1,024 effects delivered to engine")
        let expectedMinCommands = 1051 // 210 cycles * 5 UCI commands + trailing stop

        coord.services.engines.onLifecycle = { ev in
            let parts = ev.split(separator: "|")
            if parts.count >= 2, parts[0] == "ENGINE_STARTED", let ep = UInt64(parts[1]) {
                epochLock.lock()
                engineEpoch = ep
                epochLock.unlock()
            }
        }

        XCTAssertTrue(
            coord.services.engines.loadEngineForTesting(
                start: { _ in 0 },
                send: { cStr in
                    if let cStr {
                        let line = String(cString: cStr)
                        cmdLock.lock()
                        sentCommands.append(line)
                        let shouldFulfill = !stopFulfilled && sentCommands.count >= expectedMinCommands && line == "stop\n"
                        if shouldFulfill {
                            stopFulfilled = true
                        }
                        cmdLock.unlock()
                        if shouldFulfill {
                            sawTrailingStop.fulfill()
                        }
                    }
                    return 0
                },
                read: { _, _ in 0 },
                stop: {}
            )
        )
        defer { coord.services.engines.shutdownSync() }

        epochLock.lock()
        let ep = engineEpoch
        epochLock.unlock()
        XCTAssertGreaterThan(ep, 0)

        // 1. P1-6: Lone Maia-2 reply enqueued on an idle surface is transferred by pumpInbound
        // BEFORE jchess_ios_event so it is never stranded waiting for unrelated user input.
        coord.services.inboundRing.enqueue("MAIA2|MAIA2_READY")
        coord.services.inboundRing.enqueue("MAIA2|0|MAIA2_OK|1500|54|e2e4:480")
        XCTAssertTrue(coord.pumpInbound(handle: handle))
        XCTAssertFalse(coord.services.inboundRing.hasPendingItems)
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 1_000_000_000, false, nil, 0)

        // 2. Complete Patricia handshake and drain initial startup effects (including ENGINE_START).
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_STARTED|\(ep)|patricia"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|option name Hash type spin default 32 min 8 max 128"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|option name Skill_Level type spin default 21 min 1 max 21"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|option name Move_Overhead type spin default 50 min 0 max 5000"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|uciok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|readyok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|readyok"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 2_000_000_000, false, nil, 0)
        _ = BloodFFI.drainOutboundEffects(handle: handle)

        // 3. P1-3: Queue >1,024 outbound UCI effects (210 pressure/drain/restart cycles = 1,050 effects)
        // WITHOUT draining, leaving engine in Searching, then append lifecycle stop at the tail.
        for cycle in 0..<210 {
            let baseNs = UInt64(3 + cycle) * 1_000_000_000
            XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_PRESSURE|memory"))
            _ = jchess_ios_event(handle, 3, 0, -1, -1, baseNs, false, nil, 0)
            XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|bestmove e2e4"))
            _ = jchess_ios_event(handle, 3, 0, -1, -1, baseNs + 100, false, nil, 0)
            XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|\(ep)|readyok"))
            _ = jchess_ios_event(handle, 3, 0, -1, -1, baseNs + 200, false, nil, 0)
        }

        XCTAssertTrue(jchess_ios_flush_lifecycle(handle))
        coord.flushOutboundEffects(handle: handle)

        // Queue MUST be fully drained (not truncated at 64 items) and trailing stop delivered!
        XCTAssertTrue(BloodFFI.drainOutboundEffects(handle: handle).isEmpty)
        wait(for: [sawTrailingStop], timeout: 3.0)

        cmdLock.lock()
        let delivered = sentCommands
        cmdLock.unlock()
        XCTAssertGreaterThanOrEqual(delivered.count, expectedMinCommands)
        XCTAssertEqual(delivered.last, "stop\n")
        XCTAssertTrue(jchess_ios_resume_lifecycle(handle))
    }

    func testMaia2CancelledDownloadDoesNotClearReplacement() {
        final class FakeDownloadTask: MaiaDownloadTaskHandle {
            var response: URLResponse?
            var cancelCalls = 0
            var resumeCalls = 0
            func cancel() { cancelCalls += 1 }
            func resume() { resumeCalls += 1 }
        }

        let service = Maia2Service()
        service.modelFileURLOverride = FileManager.default.temporaryDirectory
            .appendingPathComponent("maia2_nonexistent_\(UUID().uuidString).onnx")
        var createdTasks: [FakeDownloadTask] = []
        service.downloadTaskFactoryForTesting = { _ in
            let t = FakeDownloadTask()
            createdTasks.append(t)
            return t
        }

        var events: [String] = []
        service.startDownload { events.append($0) }
        XCTAssertEqual(createdTasks.count, 1)
        let firstTask = createdTasks[0]

        // Cancel first download -> emits single MAIA2_IDLE, then start replacement immediately.
        service.cancelDownload()
        service.startDownload { events.append($0) }
        XCTAssertEqual(createdTasks.count, 2)
        let replacementTask = createdTasks[1]
        XCTAssertTrue(service.activeDownloadTaskForTesting() === replacementTask)

        // Late progress and cancellation completion from firstTask MUST NOT touch replacementTask or emit Idle!
        service.handleDownloadProgress(task: firstTask, totalBytesWritten: 100, totalBytesExpectedToWrite: 1000)
        let cancelErr = NSError(domain: NSURLErrorDomain, code: NSURLErrorCancelled)
        service.handleDownloadCompleted(task: firstTask, error: cancelErr)

        XCTAssertTrue(service.activeDownloadTaskForTesting() === replacementTask, "Late cancel of old task cleared replacement!")
        XCTAssertEqual(events, ["MAIA2|MAIA2_IDLE"], "Late callbacks from cancelled task must not emit progress or duplicate idle")

        // Replacement task progress IS still delivered
        service.handleDownloadProgress(task: replacementTask, totalBytesWritten: 500, totalBytesExpectedToWrite: 1000)
        XCTAssertEqual(events.last, "MAIA2|MAIA2_PROGRESS|50")
    }

    func testMaia2InstallMoveFailureDoesNotDeadlockAndAllowsSubsequentDownload() throws {
        final class FakeDownloadTask: MaiaDownloadTaskHandle {
            var response: URLResponse?
            var cancelCalls = 0
            var resumeCalls = 0
            func cancel() { cancelCalls += 1 }
            func resume() { resumeCalls += 1 }
        }

        let service = Maia2Service()
        let payload = Data("fake-maia2-model-payload".utf8)
        let shaHex = SHA256.hash(data: payload).map { String(format: "%02x", $0) }.joined()
        service.expectedSHA256OverrideForTesting = shaHex

        let tmpDownload = FileManager.default.temporaryDirectory
            .appendingPathComponent("maia2_tmp_\(UUID().uuidString).onnx")
        try payload.write(to: tmpDownload)

        // Destination inside a non-existent parent directory guarantees FileManager.moveItem throws.
        let badDst = FileManager.default.temporaryDirectory
            .appendingPathComponent("nonexistent_dir_\(UUID().uuidString)", isDirectory: true)
            .appendingPathComponent("maia2_rapid.onnx")
        service.modelFileURLOverride = badDst

        var createdTasks: [FakeDownloadTask] = []
        service.downloadTaskFactoryForTesting = { url in
            let t = FakeDownloadTask()
            t.response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: nil)
            createdTasks.append(t)
            return t
        }

        let eventsLock = NSLock()
        var events: [String] = []
        service.startDownload { msg in
            eventsLock.lock()
            events.append(msg)
            eventsLock.unlock()
        }
        XCTAssertEqual(createdTasks.count, 1)
        let firstTask = createdTasks[0]

        // Run handleDownloadFinished off-main with an expectation so any lock self-deadlock fails fast.
        let finishedDone = expectation(description: "Throwing install reports terminal error without deadlock")
        DispatchQueue.global(qos: .userInitiated).async {
            service.handleDownloadFinished(task: firstTask, location: tmpDownload)
            finishedDone.fulfill()
        }
        wait(for: [finishedDone], timeout: 3.0)

        eventsLock.lock()
        let firstEvents = events
        eventsLock.unlock()
        XCTAssertEqual(firstEvents.count, 1)
        XCTAssertTrue(firstEvents[0].hasPrefix("MAIA2|MAIA2_ERR|"), "Expected terminal MAIA2_ERR, got \(firstEvents)")
        XCTAssertFalse(service.hasActiveDownloadForTesting)
        XCTAssertFalse(FileManager.default.fileExists(atPath: tmpDownload.path))

        // Subsequent startDownload MUST succeed cleanly without blocking on a poisoned lock.
        let restartDone = expectation(description: "Subsequent download starts without deadlock")
        DispatchQueue.global(qos: .userInitiated).async {
            service.startDownload { msg in
                eventsLock.lock()
                events.append(msg)
                eventsLock.unlock()
            }
            restartDone.fulfill()
        }
        wait(for: [restartDone], timeout: 3.0)
        XCTAssertEqual(createdTasks.count, 2)
        XCTAssertTrue(service.activeDownloadTaskForTesting() === createdTasks[1])
    }

    func testMaia2ProgressPublicationSerializedWithCancelAndReplacement() {
        final class FakeDownloadTask: MaiaDownloadTaskHandle {
            var response: URLResponse?
            func cancel() {}
            func resume() {}
        }

        let service = Maia2Service()
        service.modelFileURLOverride = FileManager.default.temporaryDirectory
            .appendingPathComponent("maia2_race_\(UUID().uuidString).onnx")
        var createdTasks: [FakeDownloadTask] = []
        service.downloadTaskFactoryForTesting = { _ in
            let t = FakeDownloadTask()
            createdTasks.append(t)
            return t
        }

        let eventsLock = NSLock()
        var events: [String] = []
        let progressEntered = DispatchSemaphore(value: 0)
        let allowProgressReturn = DispatchSemaphore(value: 0)
        var pausedOnce = false

        service.startDownload { msg in
            eventsLock.lock()
            events.append(msg)
            let shouldPause = msg.hasPrefix("MAIA2|MAIA2_PROGRESS|") && !pausedOnce
            if shouldPause { pausedOnce = true }
            eventsLock.unlock()
            if shouldPause {
                progressEntered.signal()
                _ = allowProgressReturn.wait(timeout: .now() + 2.0)
            }
        }
        let firstTask = createdTasks[0]

        // 1. Start progress delivery on thread A, pause inside callback, issue cancelDownload on thread B.
        // Serialization guarantees PROGRESS completes strictly BEFORE IDLE (never reordered after IDLE).
        let progDone = expectation(description: "Progress callback done")
        let cancelDone = expectation(description: "Cancel done")
        DispatchQueue.global(qos: .userInitiated).async {
            service.handleDownloadProgress(task: firstTask, totalBytesWritten: 40, totalBytesExpectedToWrite: 100)
            progDone.fulfill()
        }
        XCTAssertEqual(progressEntered.wait(timeout: .now() + 2.0), .success)
        DispatchQueue.global(qos: .userInitiated).async {
            service.cancelDownload()
            cancelDone.fulfill()
        }
        Thread.sleep(forTimeInterval: 0.03)
        allowProgressReturn.signal()
        wait(for: [progDone, cancelDone], timeout: 3.0)

        // 2. Reverse race: pause inside cancelDownload's IDLE delivery while stale progress arrives
        // concurrently on another thread. Stale progress waits on publishLock, sees cleared ownership,
        // and NEVER lands after IDLE.
        let idleEntered = DispatchSemaphore(value: 0)
        let allowIdleReturn = DispatchSemaphore(value: 0)
        var pausedIdleOnce = false
        service.startDownload { msg in
            eventsLock.lock()
            events.append(msg)
            let shouldPauseIdle = (msg == "MAIA2|MAIA2_IDLE") && !pausedIdleOnce
            if shouldPauseIdle { pausedIdleOnce = true }
            eventsLock.unlock()
            if shouldPauseIdle {
                idleEntered.signal()
                _ = allowIdleReturn.wait(timeout: .now() + 2.0)
            }
        }
        let secondTask = createdTasks[1]
        let cancel2Done = expectation(description: "Second cancel done")
        let staleProgDone = expectation(description: "Stale progress attempt done")
        DispatchQueue.global(qos: .userInitiated).async {
            service.cancelDownload()
            cancel2Done.fulfill()
        }
        XCTAssertEqual(idleEntered.wait(timeout: .now() + 2.0), .success)
        DispatchQueue.global(qos: .userInitiated).async {
            service.handleDownloadProgress(task: secondTask, totalBytesWritten: 75, totalBytesExpectedToWrite: 100)
            staleProgDone.fulfill()
        }
        Thread.sleep(forTimeInterval: 0.03)
        allowIdleReturn.signal()
        wait(for: [cancel2Done, staleProgDone], timeout: 3.0)

        // 3. Replacement download receives only its own progress, never stale first/second task progress.
        service.startDownload { msg in
            eventsLock.lock()
            events.append(msg)
            eventsLock.unlock()
        }
        let thirdTask = createdTasks[2]
        service.handleDownloadProgress(task: firstTask, totalBytesWritten: 90, totalBytesExpectedToWrite: 100)
        service.handleDownloadProgress(task: secondTask, totalBytesWritten: 95, totalBytesExpectedToWrite: 100)
        service.handleDownloadProgress(task: thirdTask, totalBytesWritten: 10, totalBytesExpectedToWrite: 100)

        eventsLock.lock()
        let recorded = events
        eventsLock.unlock()
        XCTAssertEqual(
            recorded,
            ["MAIA2|MAIA2_PROGRESS|40", "MAIA2|MAIA2_IDLE", "MAIA2|MAIA2_IDLE", "MAIA2|MAIA2_PROGRESS|10"],
            "Progress must never land after IDLE or from a superseded task: \(recorded)"
        )
    }

    func testSystemServicesExportShareReportsSuccessCancelAndFailure() {
        let services = SystemServices()
        // Drain launch-time LOCALE / NET_STATUS / MAIA2_READY events first.
        _ = services.inboundRing.drain()
        func drainExportEvents() -> [String] {
            // NWPathMonitor delivers NET_STATUS asynchronously on its queue and may arrive after initial drain.
            services.inboundRing.drain().filter { !$0.hasPrefix("NET_STATUS|") }
        }

        // 1. COPY_PGN reports EXPORT_OK
        services.dispatch(effectLine: "COPY_PGN|1. e4 e5 *", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_OK|PGN copied to clipboard"])

        // 2. SHARE_PGN completed -> EXPORT_OK
        services.sharePresenterForTesting = { _, _, done in done(true, nil) }
        services.dispatch(effectLine: "SHARE_PGN|1. e4 e5 *", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_OK|Shared PGN"])

        // 3. SHARE_PGN cancelled -> EXPORT_CANCELLED
        services.sharePresenterForTesting = { _, _, done in done(false, nil) }
        services.dispatch(effectLine: "SHARE_PGN|1. e4 e5 *", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_CANCELLED|PGN share cancelled"])

        // 4. SHARE_PGN error -> EXPORT_FAILED
        let shareErr = NSError(domain: "JChessTest", code: 42, userInfo: [NSLocalizedDescriptionKey: "Disk full"])
        services.sharePresenterForTesting = { _, _, done in done(false, shareErr) }
        services.dispatch(effectLine: "SHARE_PGN|1. e4 e5 *", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_FAILED|PGN export failed: Disk full"])

        // 5. Missing presenter without test hook -> EXPORT_FAILED (never silently dropped)
        services.sharePresenterForTesting = nil
        services.dispatch(effectLine: "SAF_EXPORT_PGN|1. d4 d5 *", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_FAILED|Unable to present PGN share sheet"])

        // 6. Malformed EXPORT_PNG payload -> EXPORT_FAILED
        services.dispatch(effectLine: "EXPORT_PNG|bad_payload", assetsDir: "", presenter: nil)
        XCTAssertEqual(drainExportEvents(), ["EXPORT_FAILED|Invalid PNG export parameters"])
    }

    func testBleHostIsolatesAcceptedCentralAndEnforcesMtuLimit() {
        let transport = BleChessTransport()
        var events: [String] = []
        var delivered: [(String, UUID)] = []
        transport.onEvent = { events.append($0) }
        transport.hostNotifySinkForTesting = { data, targetId in
            delivered.append((String(decoding: data, as: UTF8.self), targetId))
            return true
        }

        let centralA = UUID()
        let centralB = UUID()

        // Central A subscribes with small MTU (20 bytes) and becomes the sole accepted peer.
        transport.handleHostSubscribePeer(id: centralA, maxUpdateValueLength: 20)
        // Central B attempts to subscribe -> ignored, must not displace Central A.
        transport.handleHostSubscribePeer(id: centralB, maxUpdateValueLength: 180)

        // Oversized packet (25 bytes > 20) MUST be rejected before sending/storing.
        let oversized = String(repeating: "x", count: 25)
        transport.sendPacket(oversized)
        XCTAssertTrue(delivered.isEmpty)
        XCTAssertTrue(events.contains { $0.contains("Packet too large for BLE MTU (25 > 20)") })

        // In-MTU packet succeeds and targets ONLY Central A.
        transport.sendPacket("BLE_MOVE|e2e4")
        XCTAssertEqual(delivered.count, 1)
        XCTAssertEqual(delivered[0].0, "BLE_MOVE|e2e4")
        XCTAssertEqual(delivered[0].1, centralA)

        // Central B cannot read or write rxTx game characteristic; Central A can.
        let (bReadCode, bReadVal) = transport.handleHostReadRxTx(fromPeerId: centralB, offset: 0)
        XCTAssertEqual(bReadCode, .readNotPermitted)
        XCTAssertNil(bReadVal)

        let (aReadCode, aReadVal) = transport.handleHostReadRxTx(fromPeerId: centralA, offset: 0)
        XCTAssertEqual(aReadCode, .success)
        XCTAssertEqual(aReadVal, Data("BLE_MOVE|e2e4".utf8))

        let eventsBeforeWrite = events.count
        XCTAssertEqual(
            transport.handleHostWriteRxTx(fromPeerId: centralB, offset: 0, value: Data("BLE_MOVE|h7h5".utf8)),
            .writeNotPermitted
        )
        XCTAssertEqual(events.count, eventsBeforeWrite, "Rejected central write must not emit game events")

        XCTAssertEqual(
            transport.handleHostWriteRxTx(fromPeerId: centralA, offset: 0, value: Data("BLE_MOVE|e7e5".utf8)),
            .success
        )
        XCTAssertEqual(events.last, "BLE_MOVE|e7e5")

        // Central B unsubscribing must NOT drop Central A's match.
        transport.handleHostUnsubscribePeer(id: centralB)
        XCTAssertFalse(events.contains("BLE_LINK_LOST|gatt_disc"))

        // Central A transiently unsubscribing emits BLE_LINK_LOST but retains Central A's peer identity!
        transport.handleHostUnsubscribePeer(id: centralA)
        XCTAssertTrue(events.contains("BLE_LINK_LOST|gatt_disc"))

        // P1-18: Central B arriving during Central A's 60s RESUME window MUST be rejected!
        let eventsAfterAUnsub = events.count
        let deliveredAfterAUnsub = delivered.count
        transport.handleHostSubscribePeer(id: centralB, maxUpdateValueLength: 180)
        XCTAssertEqual(events.count, eventsAfterAUnsub, "Central B must not trigger BLE_LINK_RECONNECTED during A's recovery window")
        transport.sendPacket("BLE_RESUME|secret_sync")
        XCTAssertEqual(delivered.count, deliveredAfterAUnsub, "Must not send match RESUME payload to Central B")
        XCTAssertEqual(transport.handleHostReadRxTx(fromPeerId: centralB, offset: 0).0, .readNotPermitted)
        XCTAssertEqual(
            transport.handleHostWriteRxTx(fromPeerId: centralB, offset: 0, value: Data("BLE_MOVE|a7a5".utf8)),
            .writeNotPermitted
        )

        // Central A returning during recovery window IS accepted and receives RESUME sync packets!
        transport.handleHostSubscribePeer(id: centralA, maxUpdateValueLength: 180)
        XCTAssertEqual(events.last, "BLE_LINK_RECONNECTED")
        transport.sendPacket("BLE_RESUME|sync_state")
        XCTAssertEqual(delivered.count, deliveredAfterAUnsub + 1)
        XCTAssertEqual(delivered.last?.0, "BLE_RESUME|sync_state")
        XCTAssertEqual(delivered.last?.1, centralA)
        XCTAssertEqual(
            transport.handleHostWriteRxTx(fromPeerId: centralA, offset: 0, value: Data("BLE_MOVE|d7d5".utf8)),
            .success
        )
        XCTAssertEqual(events.last, "BLE_MOVE|d7d5")

        // Explicit stop() clears match peer identity so a fresh session can accept Central B.
        transport.stop()
        transport.handleHostSubscribePeer(id: centralB, maxUpdateValueLength: 180)
        XCTAssertTrue(events.contains("BLE_LINK_RECONNECTED"))
        transport.sendPacket("BLE_MOVE|d2d4")
        XCTAssertEqual(delivered.last?.0, "BLE_MOVE|d2d4")
        XCTAssertEqual(delivered.last?.1, centralB)
    }

    func testBloodFfiUciAndMaia2RoundTrip() {
        XCTAssertEqual(jchess_ios_abi_version(), 1)
        XCTAssertEqual(jchess_ios_local_engine_count(0), 2)

        let handle = jchess_ios_open(nil, 0)
        XCTAssertNotEqual(handle, 0)
        defer { _ = jchess_ios_close(handle) }

        let buildInfo = Array("Debug|1|iOS sim|abc1234|arm64|Metal|AppStoreMIT|2027-01-01|1".utf8)
        let buildOk = buildInfo.withUnsafeBufferPointer { ptr in
            jchess_ios_set_build_info(handle, ptr.baseAddress, ptr.count)
        }
        XCTAssertTrue(buildOk)

        // Pump non-tick event (JcMove = 3) to run route_ios_host_effects without requiring a Metal renderer
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 1_000_000_000, false, nil, 0)
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_STARTED|1|patricia"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 2_000_000_000, false, nil, 0)

        let effects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertTrue(effects.contains("UCI_CMD|1|uci"), "Expected UCI_CMD|1|uci in \(effects)")

        // Complete handshake + trigger search + verify memory pressure enforces stop -> bestmove -> setoption Hash 16
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|id name Patricia 5.1"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Hash type spin default 32 min 8 max 128"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Threads type spin default 1 min 1 max 2"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name MultiPV type spin default 1 min 1 max 255"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Skill_Level type spin default 21 min 1 max 21"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|uciok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|readyok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|readyok"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 3_000_000_000, false, nil, 0)
        let searchEffects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertTrue(searchEffects.contains("UCI_CMD|1|go infinite"), "Expected go infinite in \(searchEffects)")

        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_PRESSURE|memory"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 4_000_000_000, false, nil, 0)
        let pressureEffects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertTrue(pressureEffects.contains("UCI_CMD|1|stop"), "Expected stop on pressure in \(pressureEffects)")
        XCTAssertFalse(pressureEffects.contains { $0.contains("setoption") }, "Must not emit setoption while Searching")

        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|bestmove e2e4"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 5_000_000_000, false, nil, 0)
        let trimEffects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertTrue(trimEffects.contains("UCI_CMD|1|setoption name Hash value 16"), "Expected Hash 16 after bestmove in \(trimEffects)")
        XCTAssertTrue(trimEffects.contains("UCI_CMD|1|isready"), "Expected isready after Hash 16 in \(trimEffects)")

        // Verify Maia-2 board encoder & ELO bucket helpers
        let cat = jchess_ios_maia2_elo_category(1500)
        XCTAssertGreaterThanOrEqual(cat, 0)
        let fen = Array("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1".utf8)
        var tensor = [Float](repeating: 0.0, count: 1152)
        let n = fen.withUnsafeBufferPointer { fp in
            tensor.withUnsafeMutableBufferPointer { tp in
                jchess_ios_maia2_encode_board(fp.baseAddress, fp.count, tp.baseAddress, tp.count)
            }
        }
        XCTAssertEqual(n, 1152)
    }
}
