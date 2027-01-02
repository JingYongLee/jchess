// Pure Swift CoreBluetooth bridge protocol & state core for JChess macOS Desktop.
// Wire-compatible with native/bluez_ble_bridge.c and ios/Services/BleChessTransport.swift.
// Imports Foundation ONLY so it compiles & unit-tests deterministically without Bluetooth hardware.

import Foundation

enum BleBridgeConstants {
    static let serviceUUID = "9b2d0001-6a63-6865-7373-626c65676174"
    static let rxTxCharUUID = "9b2d0002-6a63-6865-7373-626c65676174"
    static let challengeCharUUID = "9b2d0003-6a63-6865-7373-626c65676174"
    static let advertisingLocalName = "JChess Desktop"
    static let defaultHostChallenge = "Player|5+0|std|white"
    static let fallbackRemoteChallenge = "Nearby Host|5+0|std|white"
    static let maxWirePayloadBytes = 511
    static let maxQueueDepth = 64
    static let unknownPreflightTimeoutSec: TimeInterval = 2.0
    static let challengeFallbackTimeoutSec: TimeInterval = 2.0
}

enum MacBleCommand: Equatable {
    case checkPreflight
    case enableBluetooth
    case host(info: String)
    case scan
    case connect(index: Int)
    case send(payload: String)
    case stop
}

enum BleAuthState: Equatable {
    case allowedAlways
    case notDetermined
    case denied
    case restricted
}

enum BleRadioState: Equatable {
    case unknown
    case resetting
    case unsupported
    case unauthorized
    case poweredOff
    case poweredOn
}

enum BleGattCharKind: Equatable {
    case rxTx
    case challenge
    case other
}

enum BleReadDecision: Equatable {
    case ok(Data)
    case readNotPermitted
    case invalidOffset
    case attributeNotFound
}

enum BleWriteDecision: Equatable {
    case ok(emittedLine: String)
    case writeNotPermitted
    case invalidOffset
    case invalidAttributeValueLength
}

enum BleEnqueueResult: Equatable {
    case queued(Data)
    case ignoredEmpty
    case errorStatus(String)
}

func trimWireLine(_ raw: String) -> String {
    var scalars = raw.unicodeScalars
    while let last = scalars.last, last == "\n" || last == "\r" {
        scalars.removeLast()
    }
    return String(scalars)
}

func parseBleBridgeCommand(_ rawLine: String) -> MacBleCommand? {
    let line = trimWireLine(rawLine)
    if line.isEmpty {
        return nil
    }
    if line == "CHECK_PREFLIGHT" || line == "PREFLIGHT" || line == "REQ_PERM" {
        return .checkPreflight
    }
    if line == "ENABLE_BT" {
        return .enableBluetooth
    }
    if line == "STOP" || line == "DISCONNECT" {
        return .stop
    }
    if line == "SCAN" {
        return .scan
    }
    if line.hasPrefix("HOST|") {
        let info = String(line.dropFirst(5))
        return .host(info: info.isEmpty ? BleBridgeConstants.defaultHostChallenge : info)
    }
    if line.hasPrefix("CONNECT|") {
        let idxStr = String(line.dropFirst(8)).trimmingCharacters(in: .whitespaces)
        if let idx = Int(idxStr), idx >= 0 {
            return .connect(index: idx)
        }
        return nil
    }
    if line.hasPrefix("SEND|") {
        return .send(payload: String(line.dropFirst(5)))
    }
    return nil
}

func preflightEvent(
    auth: BleAuthState,
    radio: BleRadioState,
    timedOutUnknown: Bool = false
) -> String? {
    if auth == .denied || auth == .restricted || radio == .unauthorized {
        return "BLE_PREFLIGHT|PERM"
    }
    switch radio {
    case .poweredOn:
        return "BLE_PREFLIGHT|READY"
    case .poweredOff:
        return "BLE_PREFLIGHT|BT_OFF"
    case .unsupported:
        return "BLE_PREFLIGHT|No Bluetooth adapter found"
    case .unauthorized:
        return "BLE_PREFLIGHT|PERM"
    case .unknown, .resetting:
        return timedOutUnknown ? "BLE_PREFLIGHT|No Bluetooth adapter found" : nil
    }
}

func enableBluetoothEvents(auth: BleAuthState, radio: BleRadioState) -> [String] {
    if auth == .denied || auth == .restricted || radio == .unauthorized {
        return ["BLE_PREFLIGHT|PERM", "BLE_STATUS|Bluetooth permission denied"]
    }
    switch radio {
    case .poweredOn:
        return ["BLE_PREFLIGHT|READY"]
    case .poweredOff:
        return ["BLE_PREFLIGHT|BT_OFF", "BLE_STATUS|Turn on Bluetooth first"]
    case .unsupported:
        return ["BLE_PREFLIGHT|No Bluetooth adapter found", "BLE_STATUS|No Bluetooth adapter found"]
    case .unauthorized:
        return ["BLE_PREFLIGHT|PERM", "BLE_STATUS|Bluetooth permission denied"]
    case .unknown, .resetting:
        return []
    }
}

func formatPeerLine(name: String, identifier: UUID) -> String {
    let cleanName = name.trimmingCharacters(in: .whitespacesAndNewlines)
    let display = cleanName.isEmpty ? "Nearby Table" : cleanName
    let compact = identifier.uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    let suffix = String(compact.suffix(5))
    return "BLE_PEER|\(display) (\(suffix))"
}

final class BleHostSessionCore {
    private(set) var hostChallengeInfo: String = BleBridgeConstants.defaultHostChallenge
    private(set) var acceptedCentralId: UUID? = nil
    private(set) var isAcceptedSubscribed: Bool = false
    private(set) var acceptedMaxUpdateLen: Int = 20
    private(set) var lastNotifyValue: Data? = nil
    private(set) var notifyQueue: [Data] = []

    func beginHosting(info: String) {
        stop()
        let cleaned = trimWireLine(info)
        hostChallengeInfo = cleaned.isEmpty ? BleBridgeConstants.defaultHostChallenge : cleaned
    }

    func stop() {
        acceptedCentralId = nil
        isAcceptedSubscribed = false
        acceptedMaxUpdateLen = 20
        lastNotifyValue = nil
        notifyQueue.removeAll()
    }

    /// Binds first subscribed central and rejects any competing central until explicit `stop()`.
    /// Returns events to emit to stdout.
    func onSubscribe(centralId: UUID, maxUpdateLen: Int) -> [String] {
        let clampedMtu = max(20, maxUpdateLen)
        if let existing = acceptedCentralId {
            if existing != centralId {
                return []
            }
            let wasSubscribed = isAcceptedSubscribed
            isAcceptedSubscribed = true
            acceptedMaxUpdateLen = clampedMtu
            return wasSubscribed ? [] : ["BLE_LINK_RECONNECTED"]
        }
        acceptedCentralId = centralId
        isAcceptedSubscribed = true
        acceptedMaxUpdateLen = clampedMtu
        return [
            "BLE_LINK_RECONNECTED",
            "BLE_STATUS|Challenger connected · Waiting for accept",
        ]
    }

    /// Clears live subscription/queue while preserving `acceptedCentralId` across the 60s RESUME window.
    func onUnsubscribe(centralId: UUID) -> [String] {
        guard acceptedCentralId == centralId else { return [] }
        let wasSubscribed = isAcceptedSubscribed
        isAcceptedSubscribed = false
        acceptedMaxUpdateLen = 20
        lastNotifyValue = nil
        notifyQueue.removeAll()
        return wasSubscribed ? ["BLE_LINK_LOST|gatt_disc"] : []
    }

    func onRead(charKind: BleGattCharKind, centralId: UUID, offset: Int) -> BleReadDecision {
        if offset < 0 {
            return .invalidOffset
        }
        switch charKind {
        case .challenge:
            let bytes = Data(hostChallengeInfo.utf8)
            if offset > bytes.count {
                return .invalidOffset
            }
            return .ok(bytes.subdata(in: offset..<bytes.count))
        case .rxTx:
            guard acceptedCentralId == centralId, isAcceptedSubscribed else {
                return .readNotPermitted
            }
            let bytes = lastNotifyValue ?? Data()
            if offset > bytes.count {
                return .invalidOffset
            }
            return .ok(bytes.subdata(in: offset..<bytes.count))
        case .other:
            return .attributeNotFound
        }
    }

    func onWrite(charKind: BleGattCharKind, centralId: UUID, offset: Int, data: Data) -> BleWriteDecision {
        guard charKind == .rxTx else {
            return .writeNotPermitted
        }
        guard acceptedCentralId == centralId, isAcceptedSubscribed else {
            return .writeNotPermitted
        }
        if offset != 0 {
            return .invalidOffset
        }
        if data.count > BleBridgeConstants.maxWirePayloadBytes {
            return .invalidAttributeValueLength
        }
        guard let text = String(data: data, encoding: .utf8) else {
            return .invalidAttributeValueLength
        }
        let cleaned = trimWireLine(text)
        return .ok(emittedLine: cleaned)
    }

    func enqueueOutbound(_ rawPayload: String) -> BleEnqueueResult {
        let cleaned = trimWireLine(rawPayload)
        if cleaned.isEmpty {
            return .ignoredEmpty
        }
        let data = Data(cleaned.utf8)
        if data.count > BleBridgeConstants.maxWirePayloadBytes {
            return .errorStatus("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(BleBridgeConstants.maxWirePayloadBytes))")
        }
        if isAcceptedSubscribed && data.count > acceptedMaxUpdateLen {
            return .errorStatus("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(acceptedMaxUpdateLen))")
        }
        if notifyQueue.count >= BleBridgeConstants.maxQueueDepth {
            return .errorStatus("BLE_STATUS|BLE outbound queue full")
        }
        lastNotifyValue = data
        notifyQueue.append(data)
        return .queued(data)
    }

    func peekNextNotify() -> Data? {
        return notifyQueue.first
    }

    func popNextNotify() {
        if !notifyQueue.isEmpty {
            notifyQueue.removeFirst()
        }
    }
}

final class BleGuestSessionCore {
    private(set) var discoveredIds: [UUID] = []
    private(set) var connectedPeerId: UUID? = nil
    private(set) var challengeDelivered: Bool = false
    private(set) var writeQueue: [Data] = []
    private(set) var writeInFlight: Bool = false

    func reset() {
        discoveredIds.removeAll()
        connectedPeerId = nil
        challengeDelivered = false
        writeQueue.removeAll()
        writeInFlight = false
    }

    func onDiscovered(id: UUID, name: String) -> String? {
        if discoveredIds.contains(id) {
            return nil
        }
        discoveredIds.append(id)
        return formatPeerLine(name: name, identifier: id)
    }

    func selectPeer(index: Int) -> UUID? {
        guard index >= 0, index < discoveredIds.count else { return nil }
        let id = discoveredIds[index]
        connectedPeerId = id
        challengeDelivered = false
        writeQueue.removeAll()
        writeInFlight = false
        return id
    }

    func deliverChallenge(_ raw: String?) -> String? {
        if challengeDelivered {
            return nil
        }
        challengeDelivered = true
        let cleaned = trimWireLine(raw ?? "").trimmingCharacters(in: .whitespaces)
        let body = cleaned.isEmpty ? BleBridgeConstants.fallbackRemoteChallenge : cleaned
        return "BLE_CHALLENGE|\(body)"
    }

    func enqueueWrite(_ rawPayload: String, maxWriteLen: Int) -> BleEnqueueResult {
        let cleaned = trimWireLine(rawPayload)
        if cleaned.isEmpty {
            return .ignoredEmpty
        }
        let data = Data(cleaned.utf8)
        let cap = min(BleBridgeConstants.maxWirePayloadBytes, max(20, maxWriteLen))
        if data.count > cap {
            return .errorStatus("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(cap))")
        }
        if writeQueue.count >= BleBridgeConstants.maxQueueDepth {
            return .errorStatus("BLE_STATUS|BLE outbound queue full")
        }
        writeQueue.append(data)
        return .queued(data)
    }

    func takeNextWriteForSend() -> Data? {
        if writeInFlight || writeQueue.isEmpty {
            return nil
        }
        writeInFlight = true
        return writeQueue.removeFirst()
    }

    func completeWriteInFlight() {
        writeInFlight = false
    }
}
