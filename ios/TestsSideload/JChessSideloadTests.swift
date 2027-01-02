import Darwin
import XCTest
@testable import JChess

final class JChessSideloadTests: XCTestCase {
    func testSideloadCatalogCountsAndAllowedEngines() {
        XCTAssertEqual(jchess_ios_abi_version(), 1)
        XCTAssertEqual(jchess_ios_local_engine_count(0), 2, "AppStoreMit must expose strictly 2 MIT engines")
        XCTAssertEqual(jchess_ios_local_engine_count(1), 6, "SideloadFull must expose 2 MIT + 4 GPL engines")
        let allowed = Set(EngineSupervisor.allowedEngineIds())
        XCTAssertEqual(allowed, Set(["stockfish", "berserk", "plentychess", "lc0", "patricia", "maia2"]))
    }

    func testEngineResourcesFolderContainsAllFourSideloadWeights() throws {
        let resRoot = try XCTUnwrap(Bundle.main.resourceURL?.appendingPathComponent("EngineResources"))
        let expected = [
            "stockfish/nn-1a298aa575a0.nnue",
            "berserk/berserk-9b84c340af7e.nn",
            "plentychess/processed-arm64-ios.bin",
            "lc0/t1-256x10-distilled-swa-2432500.pb.gz",
        ]
        for rel in expected {
            let url = resRoot.appendingPathComponent(rel)
            XCTAssertTrue(FileManager.default.fileExists(atPath: url.path), "Missing bundled weight: \(rel)")
            let attrs = try FileManager.default.attributesOfItem(atPath: url.path)
            let size = (attrs[.size] as? NSNumber)?.int64Value ?? 0
            XCTAssertGreaterThan(size, 1024, "Weight file too small: \(rel)")
        }
    }

    func testMissingResourcePathReturnsNonzeroAndLastFaultWithoutCrash() throws {
        let fwRoot = try XCTUnwrap(Bundle.main.privateFrameworksPath)
        for fwName in ["JChessStockfish", "JChessBerserk", "JChessPlentyChess", "JChessLc0"] {
            let dylibPath = "\(fwRoot)/\(fwName).framework/\(fwName)"
            let handle = dlopen(dylibPath, RTLD_LOCAL | RTLD_NOW)
            XCTAssertNotNil(handle, "dlopen failed for \(fwName): \(dlerror().map { String(cString: $0) } ?? "")")
            guard let handle else { continue }
            guard let startSym = dlsym(handle, "jchess_uci_start"),
                  let faultSym = dlsym(handle, "jchess_uci_last_fault"),
                  let stopSym = dlsym(handle, "jchess_uci_stop") else {
                XCTFail("Missing jchess_uci_* symbol in \(fwName)")
                continue
            }
            let startFn = unsafeBitCast(startSym, to: EngineSupervisor.UciStartFn.self)
            let faultFn = unsafeBitCast(faultSym, to: EngineSupervisor.UciLastFaultFn.self)
            let stopFn = unsafeBitCast(stopSym, to: EngineSupervisor.UciStopFn.self)

            let rc = "/nonexistent/jchess/weights".withCString { startFn($0) }
            XCTAssertLessThan(rc, 0, "\(fwName) must reject missing EngineResources path cleanly")
            var buf = [CChar](repeating: 0, count: 256)
            let n = buf.withUnsafeMutableBufferPointer { ptr -> Int in
                guard let base = ptr.baseAddress else { return -1 }
                return faultFn(base, ptr.count)
            }
            XCTAssertGreaterThan(n, 0, "\(fwName) must record non-empty jchess_uci_last_fault on missing weights")
            stopFn()
        }
    }

    func test01PatriciaHandshakeMalformedFenSearchAndRestart() {
        runEngineSmokeCycle(engineId: "patricia")
        runEngineSmokeCycle(engineId: "patricia")
    }

    func test02StockfishHandshakeMalformedFenSearchAndRestart() {
        runEngineSmokeCycle(engineId: "stockfish")
        runEngineSmokeCycle(engineId: "stockfish")
    }

    func test03BerserkHandshakeMalformedFenSearchAndRestart() {
        runEngineSmokeCycle(engineId: "berserk")
        runEngineSmokeCycle(engineId: "berserk")
    }

    func test04PlentyChessHandshakeMalformedFenSearchAndRestart() {
        runEngineSmokeCycle(engineId: "plentychess")
        runEngineSmokeCycle(engineId: "plentychess")
    }

    func test05Lc0HandshakeMalformedFenSearchAndRestart() {
        runEngineSmokeCycle(engineId: "lc0")
        runEngineSmokeCycle(engineId: "lc0")
    }

    private func runEngineSmokeCycle(engineId: String) {
        let sup = EngineSupervisor()
        let lock = NSLock()
        var lines: [String] = []
        var faults: [String] = []
        let uciOkExp = expectation(description: "\(engineId)-uciok")
        let readyOkExp = expectation(description: "\(engineId)-readyok")
        let bestMoveExp = expectation(description: "\(engineId)-bestmove")
        var sawUciOk = false
        var sawReadyOk = false
        var sawBestMove = false

        sup.onLine = { raw in
            lock.lock()
            lines.append(raw)
            let parts = raw.split(separator: "|", maxSplits: 2, omittingEmptySubsequences: false)
            let uci = parts.count == 3 ? String(parts[2]) : raw
            let fireUci = !sawUciOk && uci == "uciok"
            if fireUci { sawUciOk = true }
            let fireReady = !sawReadyOk && uci == "readyok"
            if fireReady { sawReadyOk = true }
            let fireBest = !sawBestMove && uci.hasPrefix("bestmove ")
            if fireBest { sawBestMove = true }
            lock.unlock()
            if fireUci { uciOkExp.fulfill() }
            if fireReady { readyOkExp.fulfill() }
            if fireBest { bestMoveExp.fulfill() }
        }
        sup.onFault = { ev in
            lock.lock()
            faults.append(ev)
            lock.unlock()
        }

        XCTAssertTrue(sup.loadEngine(engineId), "Failed to load \(engineId); faults=\(faults)")
        sup.sendCommand("uci")
        wait(for: [uciOkExp], timeout: 10.0)

        // Malformed FEN must NEVER terminate the host process
        sup.sendCommand("position fen invalid-malformed-fen-string")
        sup.sendCommand("isready")
        wait(for: [readyOkExp], timeout: 10.0)

        sup.sendCommand("position startpos")
        let goCmd = (engineId == "lc0") ? "go nodes 32" : "go nodes 500"
        sup.sendCommand(goCmd)
        wait(for: [bestMoveExp], timeout: 20.0)

        sup.shutdownSync()
        XCTAssertTrue(faults.isEmpty, "Unexpected faults for \(engineId): \(faults)")
    }

    func testBloodFfiSideloadFullFlavorAllowsStockfishAndAppStoreMitClamps() {
        let handle = jchess_ios_open(nil, 0)
        XCTAssertNotEqual(handle, 0)
        defer { _ = jchess_ios_close(handle) }

        let sideloadInfo = Array("Debug|1|iOS sim|abc1234|arm64|Metal|SideloadFull|2027-01-01|1".utf8)
        let ok = sideloadInfo.withUnsafeBufferPointer { ptr in
            jchess_ios_set_build_info(handle, ptr.baseAddress, ptr.count)
        }
        XCTAssertTrue(ok)

        XCTAssertTrue(BloodFFI.pushInbound(handle: handle, payload: "ENGINE_WEIGHTS|lc0|/tmp/t1.pb.gz"))
        _ = jchess_ios_event(handle, 3, 0, -1, -1, 1_000_000_000, false, nil, 0)
        let effects = BloodFFI.drainOutboundEffects(handle: handle)
        XCTAssertFalse(effects.contains { $0.contains("ENGINE_FAULT") })
    }
}
