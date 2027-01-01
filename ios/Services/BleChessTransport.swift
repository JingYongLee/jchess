import CoreBluetooth
import Foundation

/// Mockable protocol for CoreBluetooth Nearby Match transport (tested on macOS/iOS CI without BT hardware).
protocol BleChessTransportProtocol: AnyObject {
    var onEvent: ((String) -> Void)? { get set }
    func handleCommand(_ cmd: String)
    func sendPacket(_ payload: String)
    func stop()
}

/// CoreBluetooth GATT Central + Peripheral transport matching Android (`BleChessTransport.kt`)
/// and Linux BlueZ (`bluez_ble_bridge.c`) UUIDs and J2 wire framing.
final class BleChessTransport: NSObject, BleChessTransportProtocol, CBCentralManagerDelegate, CBPeripheralDelegate, CBPeripheralManagerDelegate {
    static let serviceUUID = CBUUID(string: "9b2d0001-6a63-6865-7373-626c65676174")
    static let rxTxCharUUID = CBUUID(string: "9b2d0002-6a63-6865-7373-626c65676174")
    static let challengeCharUUID = CBUUID(string: "9b2d0003-6a63-6865-7373-626c65676174")

    private static let defaultHostChallenge = "Player|5+0|std|white"
    private static let fallbackGuestChallenge = "Nearby Host|5+0|std|white"
    private static let maxWirePayloadBytes = 511
    private static let maxQueuedPackets = 64

    var onEvent: ((String) -> Void)?

    private var central: CBCentralManager?
    private var peripheralMgr: CBPeripheralManager?
    private var discovered: [(peripheral: CBPeripheral, name: String)] = []
    private var connectedPeripheral: CBPeripheral?
    private var rxTxChar: CBCharacteristic?
    private var hostRxTxChar: CBMutableCharacteristic?
    private var hostChallengeInfo: String = defaultHostChallenge
    private var lastNotifyValue: Data = Data()

    private var pendingEnableBt: Bool = false
    private var pendingReqPerm: Bool = false
    private var pendingHostStart: Bool = false
    private var pendingScanStart: Bool = false
    private var isHosting: Bool = false

    private var acceptedCentral: CBCentral?
    /// Bound match peer identity retained across transient unsubscribes until explicit `stop()`,
    /// preventing a second central from hijacking the 60s `RESUME` sync window.
    private var acceptedCentralIdentifier: UUID?
    private var isAcceptedPeerSubscribed: Bool = false
    private var acceptedPeerMaxUpdateLength: Int?
    private var pendingNotifyQueue: [Data] = []
    private var pendingWriteQueue: [Data] = []
    private var writeInFlight: Bool = false

    /// Internal test hook intercepting host notifications `(payload, targetCentralUUID) -> Bool`.
    internal var hostNotifySinkForTesting: ((Data, UUID) -> Bool)?

    private var challengeEmitted: Bool = false
    private var challengeFallbackWork: DispatchWorkItem?

    func handleCommand(_ cmd: String) {
        if cmd == "PREFLIGHT" || cmd == "CHECK_PREFLIGHT" {
            ensureCentral()
            handlePreflightRequest()
        } else if cmd == "REQ_PERM" {
            ensureCentral()
            handlePermissionRequest()
        } else if cmd == "ENABLE_BT" {
            ensureCentral()
            handleEnableBluetoothRequest()
        } else if cmd.hasPrefix("HOST:") || cmd.hasPrefix("HOST|") {
            let info = String(cmd.dropFirst(5))
            hostChallengeInfo = info.isEmpty ? Self.defaultHostChallenge : info
            startHosting()
        } else if cmd == "SCAN" {
            startScanning()
        } else if cmd.hasPrefix("CONNECT:") || cmd.hasPrefix("CONNECT|") {
            let idxStr = String(cmd.dropFirst(8))
            if let idx = Int(idxStr), idx >= 0, idx < discovered.count {
                connectPeer(index: idx)
            }
        } else if cmd.hasPrefix("J2:") {
            sendPacket(String(cmd.dropFirst(3)))
        } else if cmd.hasPrefix("ACCEPT:") {
            sendPacket("BLE_ACCEPT|\(cmd.dropFirst(7))")
        } else if cmd.hasPrefix("READY:") {
            sendPacket("BLE_READY|\(cmd.dropFirst(6))")
        } else if cmd == "DECLINE" {
            sendPacket("BLE_DECLINE")
            stop()
        } else if cmd == "DRAW_OFFER"
            || cmd == "DRAW_ACCEPT"
            || cmd == "DRAW_DECLINE"
            || cmd == "DRAW_REVOKE"
            || cmd == "TAKEBACK_REQ"
            || cmd == "TAKEBACK_ACCEPT"
            || cmd == "RESIGN"
            || cmd == "REMATCH"
        {
            sendPacket("BLE_\(cmd)")
        } else if cmd.hasPrefix("BLE_MOVE") {
            sendPacket(cmd)
        } else if cmd == "STOP" || cmd == "DISCONNECT" {
            stop()
        }
    }

    func sendPacket(_ payload: String) {
        let trimmed = payload.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let data = Data(trimmed.utf8)
        guard data.count <= Self.maxWirePayloadBytes else {
            onEvent?("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(Self.maxWirePayloadBytes))")
            return
        }

        if let p = connectedPeripheral, let ch = rxTxChar {
            let maxLen = p.maximumWriteValueLength(for: .withResponse)
            if maxLen > 0 && data.count > maxLen {
                onEvent?("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(maxLen))")
                return
            }
            if pendingWriteQueue.count >= Self.maxQueuedPackets {
                pendingWriteQueue.removeFirst()
            }
            pendingWriteQueue.append(data)
            drainWriteQueue(peripheral: p, characteristic: ch)
        } else if isAcceptedPeerSubscribed, let targetId = acceptedCentralIdentifier {
            let negotiated = acceptedCentral?.maximumUpdateValueLength ?? acceptedPeerMaxUpdateLength ?? 0
            let effectiveLimit = negotiated > 0
                ? min(Self.maxWirePayloadBytes, negotiated)
                : Self.maxWirePayloadBytes
            guard data.count <= effectiveLimit else {
                onEvent?("BLE_STATUS|Packet too large for BLE MTU (\(data.count) > \(effectiveLimit))")
                return
            }
            lastNotifyValue = data
            if pendingNotifyQueue.count >= Self.maxQueuedPackets {
                pendingNotifyQueue.removeFirst()
            }
            pendingNotifyQueue.append(data)
            if let pm = peripheralMgr, let ch = hostRxTxChar, let target = acceptedCentral {
                drainNotifyQueue(peripheralManager: pm, characteristic: ch, target: target)
            } else if hostNotifySinkForTesting != nil {
                drainNotifyQueueForTesting(targetId: targetId)
            }
        }
    }

    func stop() {
        central?.stopScan()
        if let p = connectedPeripheral {
            central?.cancelPeripheralConnection(p)
        }
        cancelChallengeFallback()
        connectedPeripheral = nil
        rxTxChar = nil
        challengeEmitted = false
        pendingWriteQueue.removeAll()
        writeInFlight = false

        peripheralMgr?.stopAdvertising()
        peripheralMgr?.removeAllServices()
        hostRxTxChar = nil
        acceptedCentral = nil
        acceptedCentralIdentifier = nil
        isAcceptedPeerSubscribed = false
        acceptedPeerMaxUpdateLength = nil
        pendingNotifyQueue.removeAll()
        lastNotifyValue = Data()
        isHosting = false
        pendingHostStart = false
        pendingScanStart = false
    }

    // MARK: - Preflight & Manager Setup

    private func ensureCentral() {
        if central == nil {
            central = CBCentralManager(
                delegate: self,
                queue: .main,
                options: [CBCentralManagerOptionShowPowerAlertKey: false]
            )
        }
    }

    private func ensurePeripheralManager() {
        if peripheralMgr == nil {
            peripheralMgr = CBPeripheralManager(
                delegate: self,
                queue: .main,
                options: [CBPeripheralManagerOptionShowPowerAlertKey: false]
            )
        }
    }

    private func isAuthorizationDenied() -> Bool {
        let auth = CBManager.authorization
        return auth == .denied || auth == .restricted
    }

    private func handlePreflightRequest() {
        if isAuthorizationDenied() {
            onEvent?("BLE_PREFLIGHT|PERM")
            return
        }
        guard let c = central else { return }
        if c.state == .unknown || c.state == .resetting {
            // Defer emission until centralManagerDidUpdateState reports a settled state.
            return
        }
        emitPreflight(for: c.state)
    }

    private func handlePermissionRequest() {
        if isAuthorizationDenied() {
            pendingReqPerm = false
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
            return
        }
        guard let c = central else { return }
        if c.state == .unknown || c.state == .resetting {
            pendingReqPerm = true
            return
        }
        pendingReqPerm = false
        emitPreflight(for: c.state)
        if c.state == .unauthorized {
            onEvent?("BLE_STATUS|Bluetooth permission denied")
        }
    }

    private func handleEnableBluetoothRequest() {
        if isAuthorizationDenied() {
            pendingEnableBt = false
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
            return
        }
        guard let c = central else { return }
        if c.state == .unknown || c.state == .resetting {
            pendingEnableBt = true
            return
        }
        pendingEnableBt = false
        switch c.state {
        case .poweredOn:
            onEvent?("BLE_PREFLIGHT|READY")
        case .poweredOff:
            onEvent?("BLE_PREFLIGHT|BT_OFF")
            onEvent?("BLE_STATUS|Turn on Bluetooth first")
        case .unauthorized:
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
        case .unsupported:
            onEvent?("BLE_PREFLIGHT|No Bluetooth adapter found")
            onEvent?("BLE_STATUS|No Bluetooth adapter found")
        default:
            break
        }
    }

    private func emitPreflight(for state: CBManagerState) {
        switch state {
        case .poweredOn:
            onEvent?("BLE_PREFLIGHT|READY")
        case .poweredOff:
            onEvent?("BLE_PREFLIGHT|BT_OFF")
        case .unauthorized:
            onEvent?("BLE_PREFLIGHT|PERM")
        case .unsupported:
            onEvent?("BLE_PREFLIGHT|No Bluetooth adapter found")
        case .unknown, .resetting:
            // Wait for settled CoreBluetooth state before emitting preflight.
            break
        @unknown default:
            break
        }
    }

    // MARK: - Hosting & Scanning

    private func startHosting() {
        stop()
        if isAuthorizationDenied() {
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
            return
        }
        pendingHostStart = true
        ensurePeripheralManager()
        guard let pm = peripheralMgr else { return }
        switch pm.state {
        case .poweredOn:
            pendingHostStart = false
            publishService()
        case .poweredOff:
            pendingHostStart = false
            onEvent?("BLE_PREFLIGHT|BT_OFF")
            onEvent?("BLE_STATUS|Turn on Bluetooth first")
        case .unauthorized:
            pendingHostStart = false
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
        case .unsupported:
            pendingHostStart = false
            onEvent?("BLE_PREFLIGHT|No Bluetooth adapter found")
            onEvent?("BLE_STATUS|BLE advertising unsupported")
        case .unknown, .resetting:
            break
        @unknown default:
            break
        }
    }

    private func publishService() {
        guard let pm = peripheralMgr, pm.state == .poweredOn else { return }
        pm.removeAllServices()
        let rxTx = CBMutableCharacteristic(
            type: Self.rxTxCharUUID,
            properties: [.read, .write, .notify],
            value: nil,
            permissions: [.readable, .writeable]
        )
        let challenge = CBMutableCharacteristic(
            type: Self.challengeCharUUID,
            properties: [.read],
            value: Data(hostChallengeInfo.utf8),
            permissions: [.readable]
        )
        let svc = CBMutableService(type: Self.serviceUUID, primary: true)
        svc.characteristics = [rxTx, challenge]
        hostRxTxChar = rxTx
        isHosting = true
        pm.add(svc)
    }

    private func startScanning() {
        stop()
        if isAuthorizationDenied() {
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
            return
        }
        ensureCentral()
        discovered.removeAll()
        pendingScanStart = true
        guard let c = central else { return }
        switch c.state {
        case .poweredOn:
            pendingScanStart = false
            beginCentralScan(c)
        case .poweredOff:
            pendingScanStart = false
            onEvent?("BLE_PREFLIGHT|BT_OFF")
            onEvent?("BLE_STATUS|Turn on Bluetooth first")
        case .unauthorized:
            pendingScanStart = false
            onEvent?("BLE_PREFLIGHT|PERM")
            onEvent?("BLE_STATUS|Bluetooth permission denied")
        case .unsupported:
            pendingScanStart = false
            onEvent?("BLE_PREFLIGHT|No Bluetooth adapter found")
            onEvent?("BLE_STATUS|BLE scanner unavailable")
        case .unknown, .resetting:
            break
        @unknown default:
            break
        }
    }

    private func beginCentralScan(_ c: CBCentralManager) {
        c.scanForPeripherals(
            withServices: [Self.serviceUUID],
            options: [CBCentralManagerScanOptionAllowDuplicatesKey: false]
        )
        onEvent?("BLE_STATUS|Scanning nearby...")
    }

    private func connectPeer(index: Int) {
        guard let c = central, index >= 0, index < discovered.count else { return }
        c.stopScan()
        cancelChallengeFallback()
        challengeEmitted = false
        rxTxChar = nil
        pendingWriteQueue.removeAll()
        writeInFlight = false
        let p = discovered[index].peripheral
        p.delegate = self
        connectedPeripheral = p
        onEvent?("BLE_STATUS|Connecting...")
        c.connect(p, options: nil)
    }

    // MARK: - Queue Draining & Challenge Fallback

    private func drainWriteQueue(peripheral: CBPeripheral, characteristic: CBCharacteristic) {
        guard !writeInFlight, !pendingWriteQueue.isEmpty else { return }
        writeInFlight = true
        let next = pendingWriteQueue.removeFirst()
        peripheral.writeValue(next, for: characteristic, type: .withResponse)
    }

    private func drainNotifyQueue(
        peripheralManager: CBPeripheralManager,
        characteristic: CBMutableCharacteristic,
        target: CBCentral
    ) {
        while !pendingNotifyQueue.isEmpty {
            let next = pendingNotifyQueue[0]
            let limit = target.maximumUpdateValueLength
            if limit > 0 && next.count > limit {
                pendingNotifyQueue.removeFirst()
                onEvent?("BLE_STATUS|Packet too large for BLE MTU (\(next.count) > \(limit))")
                continue
            }
            // Target notifications EXCLUSIVELY to the accepted central (never broadcast via nil).
            let sent = peripheralManager.updateValue(next, for: characteristic, onSubscribedCentrals: [target])
            if sent {
                pendingNotifyQueue.removeFirst()
            } else {
                // CoreBluetooth transmit queue is full; wait for peripheralManagerIsReady(toUpdateSubscribers:).
                break
            }
        }
    }

    private func drainNotifyQueueForTesting(targetId: UUID) {
        guard let sink = hostNotifySinkForTesting else { return }
        while !pendingNotifyQueue.isEmpty {
            let next = pendingNotifyQueue[0]
            if sink(next, targetId) {
                pendingNotifyQueue.removeFirst()
            } else {
                break
            }
        }
    }

    // MARK: - Internal Host Peer Isolation Helpers (shared by delegate & XCTest)

    internal func handleHostSubscribePeer(id: UUID, maxUpdateValueLength: Int, central: CBCentral? = nil) {
        if acceptedCentralIdentifier == nil {
            acceptedCentral = central
            acceptedCentralIdentifier = id
            isAcceptedPeerSubscribed = true
            acceptedPeerMaxUpdateLength = maxUpdateValueLength
            onEvent?("BLE_LINK_RECONNECTED")
            onEvent?("BLE_STATUS|Challenger connected · Waiting for accept")
        } else if acceptedCentralIdentifier == id {
            acceptedCentral = central
            acceptedPeerMaxUpdateLength = maxUpdateValueLength
            if !isAcceptedPeerSubscribed {
                isAcceptedPeerSubscribed = true
                onEvent?("BLE_LINK_RECONNECTED")
            }
        }
        // Reject/ignore any second central attempting to subscribe while a match peer is bound
        // (including during transient disconnect / RESUME recovery windows).
    }

    internal func handleHostUnsubscribePeer(id: UUID) {
        guard acceptedCentralIdentifier == id, isAcceptedPeerSubscribed else { return }
        // Retain `acceptedCentralIdentifier` until explicit match end / stop() so only the
        // original peer can reconnect and receive RESUME sync state.
        acceptedCentral = nil
        isAcceptedPeerSubscribed = false
        acceptedPeerMaxUpdateLength = nil
        pendingNotifyQueue.removeAll()
        lastNotifyValue = Data()
        onEvent?("BLE_LINK_LOST|gatt_disc")
    }

    internal func handleHostReadRxTx(fromPeerId peerId: UUID, offset: Int) -> (CBATTError.Code, Data?) {
        guard isAcceptedPeerSubscribed, let acceptedId = acceptedCentralIdentifier, peerId == acceptedId else {
            return (.readNotPermitted, nil)
        }
        if offset > lastNotifyValue.count {
            return (.invalidOffset, nil)
        }
        return (.success, lastNotifyValue.subdata(in: offset..<lastNotifyValue.count))
    }

    internal func handleHostWriteRxTx(fromPeerId peerId: UUID, offset: Int, value: Data?) -> CBATTError.Code {
        guard isAcceptedPeerSubscribed, let acceptedId = acceptedCentralIdentifier, peerId == acceptedId else {
            return .writeNotPermitted
        }
        if offset != 0 {
            return .invalidOffset
        }
        if let data = value, data.count > Self.maxWirePayloadBytes {
            return .invalidAttributeValueLength
        }
        if let data = value,
           let msg = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
           !msg.isEmpty
        {
            onEvent?(msg)
        }
        return .success
    }

    private func scheduleChallengeFallback() {
        cancelChallengeFallback()
        let work = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.emitChallengeOnce(Self.fallbackGuestChallenge)
        }
        challengeFallbackWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.0, execute: work)
    }

    private func cancelChallengeFallback() {
        challengeFallbackWork?.cancel()
        challengeFallbackWork = nil
    }

    private func emitChallengeOnce(_ info: String) {
        guard !challengeEmitted else { return }
        challengeEmitted = true
        cancelChallengeFallback()
        let value = info.trimmingCharacters(in: .whitespacesAndNewlines)
        onEvent?("BLE_CHALLENGE|\(value.isEmpty ? Self.fallbackGuestChallenge : value)")
    }

    // MARK: - CBCentralManagerDelegate

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state == .unknown || central.state == .resetting {
            return
        }

        if central.state == .poweredOff && connectedPeripheral != nil {
            onEvent?("BLE_PREFLIGHT|BT_OFF")
            onEvent?("BLE_LINK_LOST|bt_off")
            stop()
            return
        }

        if pendingEnableBt {
            handleEnableBluetoothRequest()
        } else if pendingReqPerm {
            handlePermissionRequest()
        } else {
            emitPreflight(for: central.state)
        }

        if pendingScanStart {
            pendingScanStart = false
            if central.state == .poweredOn {
                beginCentralScan(central)
            } else if central.state == .poweredOff {
                onEvent?("BLE_STATUS|Turn on Bluetooth first")
            } else if central.state == .unauthorized {
                onEvent?("BLE_STATUS|Bluetooth permission denied")
            } else if central.state == .unsupported {
                onEvent?("BLE_STATUS|BLE scanner unavailable")
            }
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any], rssi RSSI: NSNumber) {
        if discovered.contains(where: { $0.peripheral.identifier == peripheral.identifier }) { return }
        let name = (advertisementData[CBAdvertisementDataLocalNameKey] as? String) ?? peripheral.name ?? "Nearby Table"
        let rawId = peripheral.identifier.uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let suffix = String(rawId.suffix(5))
        discovered.append((peripheral, name))
        onEvent?("BLE_PEER|\(name) (\(suffix))")
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        peripheral.discoverServices([Self.serviceUUID])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        if connectedPeripheral?.identifier == peripheral.identifier {
            connectedPeripheral = nil
            rxTxChar = nil
            pendingWriteQueue.removeAll()
            writeInFlight = false
            cancelChallengeFallback()
        }
        onEvent?("BLE_STATUS|Connect failed: \(error?.localizedDescription ?? "unknown")")
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        connectedPeripheral = nil
        rxTxChar = nil
        pendingWriteQueue.removeAll()
        writeInFlight = false
        cancelChallengeFallback()
        let reason = (central.state == .poweredOff) ? "bt_off" : "gatt_disc"
        onEvent?("BLE_LINK_LOST|\(reason)")
    }

    // MARK: - CBPeripheralDelegate

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard error == nil, let svcs = peripheral.services, let svc = svcs.first(where: { $0.uuid == Self.serviceUUID }) else {
            onEvent?("BLE_STATUS|Chess service not found")
            return
        }
        peripheral.discoverCharacteristics([Self.rxTxCharUUID, Self.challengeCharUUID], for: svc)
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        guard error == nil, let chars = service.characteristics else {
            onEvent?("BLE_STATUS|Chess service not found")
            return
        }
        var foundChallenge: CBCharacteristic?
        for ch in chars {
            if ch.uuid == Self.rxTxCharUUID {
                rxTxChar = ch
                peripheral.setNotifyValue(true, for: ch)
            } else if ch.uuid == Self.challengeCharUUID {
                foundChallenge = ch
            }
        }
        if let ch = foundChallenge {
            scheduleChallengeFallback()
            peripheral.readValue(for: ch)
        } else if rxTxChar != nil {
            emitChallengeOnce(Self.fallbackGuestChallenge)
        } else {
            onEvent?("BLE_STATUS|Chess service not found")
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        writeInFlight = false
        if let error {
            onEvent?("BLE_STATUS|Write failed: \(error.localizedDescription)")
        }
        if let p = connectedPeripheral, let ch = rxTxChar, p.identifier == peripheral.identifier {
            drainWriteQueue(peripheral: p, characteristic: ch)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        if characteristic.uuid == Self.challengeCharUUID {
            if error != nil {
                emitChallengeOnce(Self.fallbackGuestChallenge)
                return
            }
            let msg = characteristic.value.flatMap { String(data: $0, encoding: .utf8) } ?? ""
            emitChallengeOnce(msg)
            return
        }

        guard error == nil,
              let data = characteristic.value,
              let msg = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
              !msg.isEmpty
        else { return }
        onEvent?(msg)
    }

    // MARK: - CBPeripheralManagerDelegate

    func peripheralManagerDidUpdateState(_ peripheral: CBPeripheralManager) {
        if peripheral.state == .unknown || peripheral.state == .resetting {
            return
        }

        if peripheral.state == .poweredOff {
            let hadLink = acceptedCentralIdentifier != nil
            let wasHosting = isHosting
            onEvent?("BLE_PREFLIGHT|BT_OFF")
            if hadLink {
                onEvent?("BLE_LINK_LOST|bt_off")
            }
            if wasHosting || hadLink || pendingHostStart {
                if pendingHostStart {
                    onEvent?("BLE_STATUS|Turn on Bluetooth first")
                }
                stop()
            }
            return
        }

        if pendingHostStart {
            pendingHostStart = false
            switch peripheral.state {
            case .poweredOn:
                publishService()
            case .unauthorized:
                onEvent?("BLE_PREFLIGHT|PERM")
                onEvent?("BLE_STATUS|Bluetooth permission denied")
            case .unsupported:
                onEvent?("BLE_PREFLIGHT|No Bluetooth adapter found")
                onEvent?("BLE_STATUS|BLE advertising unsupported")
            default:
                break
            }
        }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didAdd service: CBService, error: Error?) {
        if let error {
            onEvent?("BLE_STATUS|GATT register failed: \(error.localizedDescription)")
            stop()
            return
        }
        peripheral.startAdvertising([
            CBAdvertisementDataServiceUUIDsKey: [Self.serviceUUID],
            CBAdvertisementDataLocalNameKey: "JChess",
        ])
    }

    func peripheralManagerDidStartAdvertising(_ peripheral: CBPeripheralManager, error: Error?) {
        if let error {
            onEvent?("BLE_STATUS|BLE advertise failed: \(error.localizedDescription)")
            stop()
            return
        }
        onEvent?("BLE_STATUS|Hosting · Waiting for challenger")
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didSubscribeTo characteristic: CBCharacteristic) {
        guard characteristic.uuid == Self.rxTxCharUUID else { return }
        handleHostSubscribePeer(
            id: central.identifier,
            maxUpdateValueLength: central.maximumUpdateValueLength,
            central: central
        )
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didUnsubscribeFrom characteristic: CBCharacteristic) {
        guard characteristic.uuid == Self.rxTxCharUUID else { return }
        handleHostUnsubscribePeer(id: central.identifier)
    }

    func peripheralManagerIsReady(toUpdateSubscribers peripheral: CBPeripheralManager) {
        guard let ch = hostRxTxChar, let target = acceptedCentral else { return }
        drainNotifyQueue(peripheralManager: peripheral, characteristic: ch, target: target)
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didReceiveRead request: CBATTRequest) {
        if request.characteristic.uuid == Self.rxTxCharUUID {
            let (code, value) = handleHostReadRxTx(fromPeerId: request.central.identifier, offset: request.offset)
            if code == .success {
                request.value = value
            }
            peripheral.respond(to: request, withResult: code)
        } else if request.characteristic.uuid == Self.challengeCharUUID {
            let challengeData = Data(hostChallengeInfo.utf8)
            if request.offset > challengeData.count {
                peripheral.respond(to: request, withResult: .invalidOffset)
                return
            }
            request.value = challengeData.subdata(in: request.offset..<challengeData.count)
            peripheral.respond(to: request, withResult: .success)
        } else {
            peripheral.respond(to: request, withResult: .attributeNotFound)
        }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didReceiveWrite requests: [CBATTRequest]) {
        guard let first = requests.first else { return }
        for req in requests {
            if req.characteristic.uuid != Self.rxTxCharUUID {
                peripheral.respond(to: first, withResult: .attributeNotFound)
                return
            }
            guard isAcceptedPeerSubscribed, let acceptedId = acceptedCentralIdentifier, req.central.identifier == acceptedId else {
                peripheral.respond(to: first, withResult: .writeNotPermitted)
                return
            }
            if req.offset != 0 {
                peripheral.respond(to: first, withResult: .invalidOffset)
                return
            }
            if let data = req.value, data.count > Self.maxWirePayloadBytes {
                peripheral.respond(to: first, withResult: .invalidAttributeValueLength)
                return
            }
        }
        for req in requests {
            _ = handleHostWriteRxTx(fromPeerId: req.central.identifier, offset: req.offset, value: req.value)
        }
        // CoreBluetooth requires calling respond(to:withResult:) exactly once per callback with requests[0].
        peripheral.respond(to: first, withResult: .success)
    }
}
