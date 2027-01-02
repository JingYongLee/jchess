// Standalone deterministic unit tests for native/macos_ble_bridge_core.swift.
// Compiles and runs on headless macos-15 CI without Bluetooth hardware or XCTest.

import Foundation

private func check(_ cond: Bool, _ msg: String) {
    if !cond {
        fputs("FAIL: \(msg)\n", stderr)
        exit(1)
    }
}

private func testCommandParsing() {
    check(parseBleBridgeCommand("CHECK_PREFLIGHT\r\n") == .checkPreflight, "CHECK_PREFLIGHT CRLF")
    check(parseBleBridgeCommand("PREFLIGHT") == .checkPreflight, "PREFLIGHT alias")
    check(parseBleBridgeCommand("REQ_PERM") == .checkPreflight, "REQ_PERM alias")
    check(parseBleBridgeCommand("ENABLE_BT\n") == .enableBluetooth, "ENABLE_BT")
    check(parseBleBridgeCommand("SCAN") == .scan, "SCAN")
    check(parseBleBridgeCommand("STOP") == .stop, "STOP")
    check(parseBleBridgeCommand("DISCONNECT") == .stop, "DISCONNECT")
    check(parseBleBridgeCommand("HOST|Alice|5+0|std|white\n") == .host(info: "Alice|5+0|std|white"), "HOST payload")
    check(parseBleBridgeCommand("HOST|") == .host(info: BleBridgeConstants.defaultHostChallenge), "HOST default fallback")
    check(parseBleBridgeCommand("CONNECT|2") == .connect(index: 2), "CONNECT index")
    check(parseBleBridgeCommand("CONNECT|-1") == nil, "CONNECT negative rejected")
    check(parseBleBridgeCommand("CONNECT|abc") == nil, "CONNECT non-int rejected")
    check(parseBleBridgeCommand("SEND|BLE_MOVE|e2e4\r\n") == .send(payload: "BLE_MOVE|e2e4"), "SEND payload")
    check(parseBleBridgeCommand("   \n") == nil || parseBleBridgeCommand("") == nil, "Empty line ignored")
    check(parseBleBridgeCommand("UNKNOWN_CMD") == nil, "Unknown command ignored")
}

private func testPreflightAndEnableMapping() {
    check(preflightEvent(auth: .allowedAlways, radio: .poweredOn) == "BLE_PREFLIGHT|READY", "READY")
    check(preflightEvent(auth: .allowedAlways, radio: .poweredOff) == "BLE_PREFLIGHT|BT_OFF", "BT_OFF")
    check(preflightEvent(auth: .denied, radio: .poweredOn) == "BLE_PREFLIGHT|PERM", "Denied -> PERM")
    check(preflightEvent(auth: .restricted, radio: .poweredOn) == "BLE_PREFLIGHT|PERM", "Restricted -> PERM")
    check(preflightEvent(auth: .notDetermined, radio: .unauthorized) == "BLE_PREFLIGHT|PERM", "Unauthorized -> PERM")
    check(preflightEvent(auth: .allowedAlways, radio: .unsupported) == "BLE_PREFLIGHT|No Bluetooth adapter found", "Unsupported")
    check(preflightEvent(auth: .notDetermined, radio: .unknown, timedOutUnknown: false) == nil, "Unknown defers")
    check(
        preflightEvent(auth: .notDetermined, radio: .unknown, timedOutUnknown: true) == "BLE_PREFLIGHT|No Bluetooth adapter found",
        "Unknown timeout fallback emits deterministically"
    )
    check(
        enableBluetoothEvents(auth: .allowedAlways, radio: .poweredOff) == ["BLE_PREFLIGHT|BT_OFF", "BLE_STATUS|Turn on Bluetooth first"],
        "ENABLE_BT off status"
    )
}

private func testHostPeerIsolationAndResumeWindow() {
    let core = BleHostSessionCore()
    core.beginHosting(info: "Alice|3+2|std|white")
    let peerA = UUID()
    let peerB = UUID()

    // First central binds cleanly
    let evA = core.onSubscribe(centralId: peerA, maxUpdateLen: 185)
    check(evA == ["BLE_LINK_RECONNECTED", "BLE_STATUS|Challenger connected · Waiting for accept"], "Peer A subscribe")
    check(core.acceptedCentralId == peerA && core.isAcceptedSubscribed, "Peer A bound")

    // Competing central B is rejected for subscribe, read rxTx, and write rxTx
    check(core.onSubscribe(centralId: peerB, maxUpdateLen: 185).isEmpty, "Peer B subscribe ignored")
    check(core.onRead(charKind: .rxTx, centralId: peerB, offset: 0) == .readNotPermitted, "Peer B rxTx read rejected")
    check(
        core.onWrite(charKind: .rxTx, centralId: peerB, offset: 0, data: Data("BLE_MOVE|e2e4".utf8)) == .writeNotPermitted,
        "Peer B rxTx write rejected"
    )
    // Challenge read is still allowed with valid offset
    check(core.onRead(charKind: .challenge, centralId: peerB, offset: 0) == .ok(Data("Alice|3+2|std|white".utf8)), "Challenge read ok")
    check(core.onRead(charKind: .challenge, centralId: peerB, offset: 999) == .invalidOffset, "Challenge offset guard")

    // Peer A write succeeds; oversized or nonzero-offset write rejected
    check(
        core.onWrite(charKind: .rxTx, centralId: peerA, offset: 0, data: Data("BLE_MOVE|e2e4\r\n".utf8)) == .ok(emittedLine: "BLE_MOVE|e2e4"),
        "Peer A write ok"
    )
    check(
        core.onWrite(charKind: .rxTx, centralId: peerA, offset: 1, data: Data("x".utf8)) == .invalidOffset,
        "Nonzero write offset rejected"
    )
    check(
        core.onWrite(charKind: .rxTx, centralId: peerA, offset: 0, data: Data(repeating: 65, count: 512)) == .invalidAttributeValueLength,
        "512-byte write rejected"
    )

    // Peer A disconnects transiently -> emits gatt_disc but retains peerA binding across 60s RESUME window
    check(core.onUnsubscribe(centralId: peerA) == ["BLE_LINK_LOST|gatt_disc"], "Peer A unsubscribe")
    check(core.acceptedCentralId == peerA && !core.isAcceptedSubscribed, "Peer A identity retained")
    check(core.onSubscribe(centralId: peerB, maxUpdateLen: 185).isEmpty, "Peer B still rejected during RESUME")

    // Peer A reconnects -> emits BLE_LINK_RECONNECTED
    check(core.onSubscribe(centralId: peerA, maxUpdateLen: 185) == ["BLE_LINK_RECONNECTED"], "Peer A reconnect")

    // Outbound MTU + queue cap enforcement
    let big = String(repeating: "x", count: 200)
    if case .errorStatus(let msg) = core.enqueueOutbound(big) {
        check(msg.contains("Packet too large for BLE MTU"), "MTU guard")
    } else {
        check(false, "Expected MTU error for 200 > 185")
    }
    for i in 0..<BleBridgeConstants.maxQueueDepth {
        if case .queued = core.enqueueOutbound("J2|\(i)") {} else {
            check(false, "Expected queue slot \(i) accepted")
        }
    }
    if case .errorStatus(let msg) = core.enqueueOutbound("J2|overflow") {
        check(msg.contains("queue full"), "Queue cap 64 enforced")
    } else {
        check(false, "Expected queue full on 65th item")
    }

    // Explicit stop() clears binding so Peer B can now connect on a fresh session
    core.stop()
    check(core.acceptedCentralId == nil, "stop() clears acceptedCentralId")
    check(!core.onSubscribe(centralId: peerB, maxUpdateLen: 185).isEmpty, "Peer B allowed after stop()")
}

private func testGuestDiscoveryChallengeAndWrites() {
    let guest = BleGuestSessionCore()
    let id1 = UUID(uuidString: "12345678-1234-1234-1234-123456789ABC")!
    check(guest.onDiscovered(id: id1, name: "JChess Desktop") == "BLE_PEER|JChess Desktop (89abc)", "Peer format")
    check(guest.onDiscovered(id: id1, name: "JChess Desktop") == nil, "Duplicate discovery ignored")
    check(guest.selectPeer(index: 0) == id1, "Select index 0")
    check(guest.selectPeer(index: 1) == nil, "Select OOB rejected")

    // Challenge delivered once (real value cancels later fallback)
    check(guest.deliverChallenge("Bob|5+0|std|black\n") == "BLE_CHALLENGE|Bob|5+0|std|black", "Challenge delivered")
    check(guest.deliverChallenge(nil) == nil, "Fallback ignored after delivery")

    // Write queue drains one at a time
    if case .queued = guest.enqueueWrite("BLE_MOVE|e2e4", maxWriteLen: 185) {} else {
        check(false, "Write 1 queued")
    }
    if case .queued = guest.enqueueWrite("BLE_MOVE|e7e5", maxWriteLen: 185) {} else {
        check(false, "Write 2 queued")
    }
    check(guest.takeNextWriteForSend() == Data("BLE_MOVE|e2e4".utf8), "Take write 1")
    check(guest.takeNextWriteForSend() == nil, "In-flight write serializes queue")
    guest.completeWriteInFlight()
    check(guest.takeNextWriteForSend() == Data("BLE_MOVE|e7e5".utf8), "Take write 2")
}

@main
enum MacBleBridgeTests {
    static func main() {
        testCommandParsing()
        testPreflightAndEnableMapping()
        testHostPeerIsolationAndResumeWindow()
        testGuestDiscoveryChallengeAndWrites()
        print("OK: macos_ble_bridge_tests passed all protocol, peer-isolation, MTU & queue assertions")
    }
}
