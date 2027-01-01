import CoreBluetooth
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
        let releaseOldReader = DispatchSemaphore(value: 0)
        var pausedEpoch1Once = false
        let hookLock = NSLock()

        let supervisor = EngineSupervisor()
        var receivedLines: [String] = []
        let rxLock = NSLock()
        let gotEpoch2UciOk = expectation(description: "Epoch 2 receives uciok")

        supervisor.onLine = { line in
            rxLock.lock()
            receivedLines.append(line)
            rxLock.unlock()
            if line == "UCI_LINE|2|uciok" {
                gotEpoch2UciOk.fulfill()
            }
        }
        supervisor.onBeforeReaderDequeueForTesting = { ep in
            if ep == 1 {
                hookLock.lock()
                let shouldPause = !pausedEpoch1Once
                pausedEpoch1Once = true
                hookLock.unlock()
                if shouldPause {
                    oldReaderEntered.signal()
                    _ = releaseOldReader.wait(timeout: .now() + 2.0)
                }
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
        }

        XCTAssertTrue(supervisor.loadEngineForTesting(start: startFn, send: sendFn, read: readFn, stop: stopFn))
        XCTAssertEqual(oldReaderEntered.wait(timeout: .now() + 2.0), .success)

        // Trigger restart while epoch 1 reader is paused immediately before dequeue, then release it.
        let restartDone = expectation(description: "Restart completed")
        DispatchQueue.global(qos: .userInitiated).async {
            let ok = supervisor.loadEngineForTesting(start: startFn, send: sendFn, read: readFn, stop: stopFn)
            XCTAssertTrue(ok)
            restartDone.fulfill()
        }
        Thread.sleep(forTimeInterval: 0.03)
        releaseOldReader.signal()

        wait(for: [restartDone, gotEpoch2UciOk], timeout: 3.0)
        supervisor.shutdownSync()
    }

    func testSuspensionFlushesNativeStopAndIdleSurfacePumpsLoneMaiaReply() {
        let handle = jchess_ios_open(nil, 0)
        XCTAssertNotEqual(handle, 0)
        defer { _ = jchess_ios_close(handle) }

        let coord = JChessSurfaceContainer.Coordinator()
        // 1. P1-6: Lone Maia-2 reply enqueued on an idle surface is transferred by pumpInbound
        // BEFORE jchess_ios_event so it is never stranded waiting for unrelated user input.
        coord.services.inboundRing.enqueue("MAIA2|MAIA2_READY")
        coord.services.inboundRing.enqueue("MAIA2|0|MAIA2_OK|1500|54|e2e4:480")
        XCTAssertTrue(coord.pumpInbound(handle: handle))
        XCTAssertFalse(coord.services.inboundRing.hasPendingItems)
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 1_000_000_000, false, nil, 0)

        // 2. P1-3: Start Patricia handshake -> searching -> suspend flushes UCI stop immediately
        // without needing another display frame!
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_STARTED|1|patricia"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Hash type spin default 32 min 8 max 128"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Skill_Level type spin default 21 min 1 max 21"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|option name Move_Overhead type spin default 50 min 0 max 5000"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|uciok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|readyok"))
        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "UCI_LINE|1|readyok"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 2_000_000_000, false, nil, 0)
        _ = BloodFFI.drainOutboundEffects(handle: handle)

        XCTAssertTrue(jchess_ios_flush_lifecycle(handle))
        let suspendEffects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertTrue(suspendEffects.contains("UCI_CMD|1|stop"), "Expected immediate UCI stop on suspend in \(suspendEffects)")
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

        // Central A unsubscribing DOES end the match.
        transport.handleHostUnsubscribePeer(id: centralA)
        XCTAssertTrue(events.contains("BLE_LINK_LOST|gatt_disc"))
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
