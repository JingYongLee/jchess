import XCTest
@testable import JChess

final class JChessTests: XCTestCase {
    private func waitForUciPrefix(_ prefix: String, timeoutSeconds: TimeInterval = 5.0) -> String? {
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
                if line.hasPrefix(prefix) {
                    return line
                }
            } else if n == 0 {
                Thread.sleep(forTimeInterval: 0.002)
            } else {
                break
            }
        }
        return nil
    }

    func testPatriciaStaticStartUciSearchBestmoveAndMalformedFenNoExit() {
        XCTAssertEqual(jchess_uci_start(nil), 0)
        XCTAssertTrue(jchess_uci_running())
        defer { jchess_uci_stop() }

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

        // Standard search must return a real non-(none) bestmove
        XCTAssertEqual(jchess_uci_send("position startpos\ngo nodes 2000\n"), 0)
        let bestMove = waitForUciPrefix("bestmove ", timeoutSeconds: 8.0)
        XCTAssertNotNil(bestMove, "Patricia must emit a bestmove")
        XCTAssertFalse(bestMove?.contains("(none)") ?? true, "Expected legal bestmove, got \(bestMove ?? "nil")")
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

    func testInboundEventRingPreservesCriticalEventsUnderInfoBurst() {
        let ring = InboundEventRing()
        for i in 0..<1000 {
            ring.enqueue("UCI_LINE|1|info depth 12 nodes \(i) score cp 15 pv e2e4")
        }
        ring.enqueue("UCI_LINE|1|bestmove e2e4")
        ring.enqueue("UCI_LINE|1|readyok")
        ring.enqueue("MAIA2|1|MAIA2_OK|1500|52|e2e4:450")

        var drained: [String] = []
        ring.drainWithBackpressure(maxBatch: 16) { msg in
            drained.append(msg)
            return true
        }
        XCTAssertGreaterThanOrEqual(drained.count, 3)
        XCTAssertEqual(drained[0], "UCI_LINE|1|bestmove e2e4")
        XCTAssertEqual(drained[1], "UCI_LINE|1|readyok")
        XCTAssertEqual(drained[2], "MAIA2|1|MAIA2_OK|1500|52|e2e4:450")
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
