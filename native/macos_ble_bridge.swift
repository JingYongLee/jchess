// macOS CoreBluetooth CLI bridge (`jchess-ble-bridge`) for JChess Desktop.
// Wire-compatible with native/bluez_ble_bridge.c and pkg/app_desktop/src/host_effects.blood.
// Compiles alongside native/macos_ble_bridge_core.swift with embedded Info.plist.

import CoreBluetooth
import Foundation

private final class MacBleBridgeController: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate, CBPeripheralManagerDelegate {
    private let serviceCBUUID = CBUUID(string: BleBridgeConstants.serviceUUID)
    private let rxTxCBUUID = CBUUID(string: BleBridgeConstants.rxTxCharUUID)
    private let challengeCBUUID = CBUUID(string: BleBridgeConstants.challengeCharUUID)

    private let hostCore = BleHostSessionCore()
    private let guestCore = BleGuestSessionCore()

    private var centralManager: CBCentralManager? = nil
    private var peripheralManager: CBPeripheralManager? = nil

    private var discoveredPeripherals: [UUID: CBPeripheral] = [:]
    private var connectedPeripheral: CBPeripheral? = nil
    private var remoteRxTxChar: CBCharacteristic? = nil
    private var remoteChallengeChar: CBCharacteristic? = nil

    private var hostRxTxChar: CBMutableCharacteristic? = nil
    private var hostChallengeChar: CBMutableCharacteristic? = nil
    private var acceptedCentral: CBCentral? = nil

    private var pendingPreflight: Bool = false
    private var pendingEnableBt: Bool = false
    private var pendingScan: Bool = false
    private var pendingHostInfo: String? = nil
    private var isHosting: Bool = false
    private var isScanning: Bool = false

    private var preflightTimeoutItem: DispatchWorkItem? = nil
    private var challengeFallbackItem: DispatchWorkItem? = nil
    private var reconnectTimerItem: DispatchWorkItem? = nil
    private var guestShouldReconnect: Bool = false

    private var stdinSource: DispatchSourceRead? = nil
    private var stdinBuffer = Data()

    func start() {
        signal(SIGPIPE, SIG_IGN)
        let flags = fcntl(STDIN_FILENO, F_GETFL)
        if flags >= 0 {
            _ = fcntl(STDIN_FILENO, F_SETFL, flags | O_NONBLOCK)
        }
        let src = DispatchSource.makeReadSource(fileDescriptor: STDIN_FILENO, queue: .main)
        src.setEventHandler { [weak self] in
            self?.drainStdin()
        }
        src.resume()
        stdinSource = src
    }

    private func emit(_ line: String) {
        let out = line + "\n"
        out.withCString { ptr in
            _ = fputs(ptr, stdout)
            fflush(stdout)
        }
    }

    private func drainStdin() {
        var chunk = [UInt8](repeating: 0, count: 4096)
        while true {
            let n = read(STDIN_FILENO, &chunk, chunk.count)
            if n > 0 {
                stdinBuffer.append(contentsOf: chunk[0..<n])
                processStdinLines()
            } else if n == 0 {
                processStdinLines(flushRemainder: true)
                stopAll()
                exit(0)
            } else {
                if errno == EAGAIN || errno == EWOULDBLOCK {
                    return
                }
                stopAll()
                exit(0)
            }
        }
    }

    private func processStdinLines(flushRemainder: Bool = false) {
        while let nlIdx = stdinBuffer.firstIndex(of: 0x0A) {
            let lineData = stdinBuffer.subdata(in: 0..<nlIdx)
            stdinBuffer.removeSubrange(0...nlIdx)
            if let line = String(data: lineData, encoding: .utf8) {
                handleCommandLine(line)
            }
        }
        if flushRemainder && !stdinBuffer.isEmpty {
            if let line = String(data: stdinBuffer, encoding: .utf8) {
                handleCommandLine(line)
            }
            stdinBuffer.removeAll()
        }
    }

    private func currentAuth() -> BleAuthState {
        switch CBManager.authorization {
        case .allowedAlways: return .allowedAlways
        case .notDetermined: return .notDetermined
        case .denied: return .denied
        case .restricted: return .restricted
        @unknown default: return .notDetermined
        }
    }

    private func mapState(_ state: CBManagerState) -> BleRadioState {
        switch state {
        case .unknown: return .unknown
        case .resetting: return .resetting
        case .unsupported: return .unsupported
        case .unauthorized: return .unauthorized
        case .poweredOff: return .poweredOff
        case .poweredOn: return .poweredOn
        @unknown default: return .unknown
        }
    }

    private func ensureCentral() -> CBCentralManager {
        if let cm = centralManager {
            return cm
        }
        let cm = CBCentralManager(
            delegate: self,
            queue: .main,
            options: [CBCentralManagerOptionShowPowerAlertKey: false]
        )
        centralManager = cm
        return cm
    }

    private func ensurePeripheral() -> CBPeripheralManager {
        if let pm = peripheralManager {
            return pm
        }
        let pm = CBPeripheralManager(
            delegate: self,
            queue: .main,
            options: [CBPeripheralManagerOptionShowPowerAlertKey: false]
        )
        peripheralManager = pm
        return pm
    }

    private func cancelPreflightTimeout() {
        preflightTimeoutItem?.cancel()
        preflightTimeoutItem = nil
    }

    private func scheduleUnknownPreflightFallback() {
        cancelPreflightTimeout()
        let item = DispatchWorkItem { [weak self] in
            guard let self = self, self.pendingPreflight else { return }
            self.pendingPreflight = false
            let auth = self.currentAuth()
            let radio = self.centralManager.map { self.mapState($0.state) } ?? .unknown
            if let ev = preflightEvent(auth: auth, radio: radio, timedOutUnknown: true) {
                self.emit(ev)
            }
        }
        preflightTimeoutItem = item
        DispatchQueue.main.asyncAfter(deadline: .now() + BleBridgeConstants.unknownPreflightTimeoutSec, execute: item)
    }

    private func handleCommandLine(_ raw: String) {
        guard let cmd = parseBleBridgeCommand(raw) else { return }
        switch cmd {
        case .checkPreflight:
            handlePreflight()
        case .enableBluetooth:
            handleEnableBt()
        case .host(let info):
            handleHost(info: info)
        case .scan:
            handleScan()
        case .connect(let idx):
            handleConnect(index: idx)
        case .send(let payload):
            handleSend(payload: payload)
        case .stop:
            stopAll()
        }
    }

    private func handlePreflight() {
        let auth = currentAuth()
        if auth == .denied || auth == .restricted {
            emit("BLE_PREFLIGHT|PERM")
            return
        }
        let cm = ensureCentral()
        let radio = mapState(cm.state)
        if let ev = preflightEvent(auth: auth, radio: radio) {
            pendingPreflight = false
            cancelPreflightTimeout()
            emit(ev)
        } else {
            pendingPreflight = true
            scheduleUnknownPreflightFallback()
        }
    }

    private func handleEnableBt() {
        let auth = currentAuth()
        let cm = ensureCentral()
        let radio = mapState(cm.state)
        let evs = enableBluetoothEvents(auth: auth, radio: radio)
        if evs.isEmpty {
            pendingEnableBt = true
        } else {
            pendingEnableBt = false
            for e in evs { emit(e) }
        }
    }

    private func handleHost(info: String) {
        stopAll()
        hostCore.beginHosting(info: info)
        isHosting = true
        let auth = currentAuth()
        if auth == .denied || auth == .restricted {
            emit("BLE_PREFLIGHT|PERM")
            emit("BLE_STATUS|Bluetooth permission denied")
            stopAll()
            return
        }
        let pm = ensurePeripheral()
        let radio = mapState(pm.state)
        switch radio {
        case .poweredOn:
            publishHostService(on: pm)
        case .poweredOff:
            emit("BLE_PREFLIGHT|BT_OFF")
            emit("BLE_STATUS|Turn on Bluetooth first")
            stopAll()
        case .unauthorized:
            emit("BLE_PREFLIGHT|PERM")
            emit("BLE_STATUS|Bluetooth permission denied")
            stopAll()
        case .unsupported:
            emit("BLE_PREFLIGHT|No Bluetooth adapter found")
            emit("BLE_STATUS|No Bluetooth adapter found")
            stopAll()
        case .unknown, .resetting:
            pendingHostInfo = info
        }
    }

    private func publishHostService(on pm: CBPeripheralManager) {
        pendingHostInfo = nil
        pm.stopAdvertising()
        pm.removeAllServices()
        let rxTx = CBMutableCharacteristic(
            type: rxTxCBUUID,
            properties: [.read, .write, .notify],
            value: nil,
            permissions: [.readable, .writeable]
        )
        let challenge = CBMutableCharacteristic(
            type: challengeCBUUID,
            properties: [.read],
            value: Data(hostCore.hostChallengeInfo.utf8),
            permissions: [.readable]
        )
        hostRxTxChar = rxTx
        hostChallengeChar = challenge
        let svc = CBMutableService(type: serviceCBUUID, primary: true)
        svc.characteristics = [rxTx, challenge]
        pm.add(svc)
    }

    private func handleScan() {
        stopAll()
        let auth = currentAuth()
        if auth == .denied || auth == .restricted {
            emit("BLE_PREFLIGHT|PERM")
            emit("BLE_STATUS|Bluetooth permission denied")
            return
        }
        let cm = ensureCentral()
        let radio = mapState(cm.state)
        switch radio {
        case .poweredOn:
            startCentralScan(on: cm)
        case .poweredOff:
            emit("BLE_PREFLIGHT|BT_OFF")
            emit("BLE_STATUS|Turn on Bluetooth first")
        case .unauthorized:
            emit("BLE_PREFLIGHT|PERM")
            emit("BLE_STATUS|Bluetooth permission denied")
        case .unsupported:
            emit("BLE_PREFLIGHT|No Bluetooth adapter found")
            emit("BLE_STATUS|No Bluetooth adapter found")
        case .unknown, .resetting:
            pendingScan = true
        }
    }

    private func startCentralScan(on cm: CBCentralManager) {
        pendingScan = false
        guestCore.reset()
        discoveredPeripherals.removeAll()
        isScanning = true
        emit("BLE_STATUS|Scanning nearby...")
        cm.scanForPeripherals(
            withServices: [serviceCBUUID],
            options: [CBCentralManagerScanOptionAllowDuplicatesKey: false]
        )
    }

    private func handleConnect(index: Int) {
        guard let targetId = guestCore.selectPeer(index: index),
              let peripheral = discoveredPeripherals[targetId],
              let cm = centralManager else {
            return
        }
        if isScanning {
            cm.stopScan()
            isScanning = false
        }
        connectedPeripheral = peripheral
        guestShouldReconnect = true
        reconnectTimerItem?.cancel()
        reconnectTimerItem = nil
        remoteRxTxChar = nil
        remoteChallengeChar = nil
        peripheral.delegate = self
        emit("BLE_STATUS|Connecting...")
        cm.connect(peripheral, options: nil)
    }

    private func handleSend(payload: String) {
        if isHosting {
            switch hostCore.enqueueOutbound(payload) {
            case .queued:
                drainHostNotifyQueue()
            case .errorStatus(let msg):
                emit(msg)
            case .ignoredEmpty:
                break
            }
            return
        }
        if let p = connectedPeripheral, remoteRxTxChar != nil {
            let maxLen = p.maximumWriteValueLength(for: .withResponse)
            switch guestCore.enqueueWrite(payload, maxWriteLen: maxLen) {
            case .queued:
                drainGuestWriteQueue()
            case .errorStatus(let msg):
                emit(msg)
            case .ignoredEmpty:
                break
            }
        }
    }

    private func drainHostNotifyQueue() {
        guard let pm = peripheralManager,
              let rxTx = hostRxTxChar,
              let target = acceptedCentral,
              hostCore.isAcceptedSubscribed else {
            return
        }
        let maxLen = target.maximumUpdateValueLength
        while let next = hostCore.peekNextNotify() {
            if maxLen > 0 && next.count > maxLen {
                hostCore.popNextNotify()
                emit("BLE_STATUS|Payload exceeds Bluetooth MTU (\(next.count) > \(maxLen))")
                continue
            }
            if pm.updateValue(next, for: rxTx, onSubscribedCentrals: [target]) {
                hostCore.popNextNotify()
            } else {
                return
            }
        }
    }

    private func drainGuestWriteQueue() {
        guard let p = connectedPeripheral, let rxTx = remoteRxTxChar else { return }
        if let next = guestCore.takeNextWriteForSend() {
            p.writeValue(next, for: rxTx, type: .withResponse)
        }
    }

    private func scheduleChallengeFallback() {
        challengeFallbackItem?.cancel()
        let item = DispatchWorkItem { [weak self] in
            guard let self = self else { return }
            if let ev = self.guestCore.deliverChallenge(nil) {
                self.emit(ev)
            }
        }
        challengeFallbackItem = item
        DispatchQueue.main.asyncAfter(deadline: .now() + BleBridgeConstants.challengeFallbackTimeoutSec, execute: item)
    }

    private func scheduleGuestReconnect(on central: CBCentralManager, peripheral: CBPeripheral) {
        reconnectTimerItem?.cancel()
        let item = DispatchWorkItem { [weak self, weak central, weak peripheral] in
            guard let self = self,
                  let cm = central,
                  let p = peripheral,
                  self.guestShouldReconnect,
                  self.connectedPeripheral?.identifier == p.identifier,
                  cm.state == .poweredOn else {
                return
            }
            p.delegate = self
            cm.connect(p, options: nil)
        }
        reconnectTimerItem = item
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: item)
    }

    private func stopAll() {
        pendingScan = false
        pendingHostInfo = nil
        pendingEnableBt = false
        guestShouldReconnect = false
        reconnectTimerItem?.cancel()
        reconnectTimerItem = nil
        challengeFallbackItem?.cancel()
        challengeFallbackItem = nil

        if let cm = centralManager {
            if isScanning {
                cm.stopScan()
            }
            if let p = connectedPeripheral {
                cm.cancelPeripheralConnection(p)
            }
        }
        isScanning = false
        connectedPeripheral = nil
        remoteRxTxChar = nil
        remoteChallengeChar = nil
        discoveredPeripherals.removeAll()
        guestCore.reset()

        if let pm = peripheralManager {
            pm.stopAdvertising()
            pm.removeAllServices()
        }
        isHosting = false
        hostRxTxChar = nil
        hostChallengeChar = nil
        acceptedCentral = nil
        hostCore.stop()
    }

    // MARK: - CBCentralManagerDelegate

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        let auth = currentAuth()
        let radio = mapState(central.state)
        cancelPreflightTimeout()

        if pendingPreflight {
            if let ev = preflightEvent(auth: auth, radio: radio) {
                pendingPreflight = false
                emit(ev)
            }
        }
        if pendingEnableBt {
            let evs = enableBluetoothEvents(auth: auth, radio: radio)
            if !evs.isEmpty {
                pendingEnableBt = false
                for e in evs { emit(e) }
            }
        }
        if radio == .poweredOff && connectedPeripheral != nil {
            reconnectTimerItem?.cancel()
            reconnectTimerItem = nil
            emit("BLE_PREFLIGHT|BT_OFF")
            emit("BLE_LINK_LOST|bt_off")
            if !guestShouldReconnect {
                stopAll()
            }
            return
        }
        if radio == .poweredOn && guestShouldReconnect, let p = connectedPeripheral, remoteRxTxChar == nil {
            scheduleGuestReconnect(on: central, peripheral: p)
        }
        if pendingScan {
            if radio == .poweredOn {
                startCentralScan(on: central)
            } else if radio != .unknown && radio != .resetting {
                pendingScan = false
                if let ev = preflightEvent(auth: auth, radio: radio) {
                    emit(ev)
                }
                if radio == .poweredOff {
                    emit("BLE_STATUS|Turn on Bluetooth first")
                } else if radio == .unauthorized {
                    emit("BLE_STATUS|Bluetooth permission denied")
                } else {
                    emit("BLE_STATUS|No Bluetooth adapter found")
                }
            }
        }
    }

    func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        guard isScanning else { return }
        let advName = advertisementData[CBAdvertisementDataLocalNameKey] as? String
        let name = advName ?? peripheral.name ?? "Nearby Table"
        discoveredPeripherals[peripheral.identifier] = peripheral
        if let line = guestCore.onDiscovered(id: peripheral.identifier, name: name) {
            emit(line)
        }
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        reconnectTimerItem?.cancel()
        reconnectTimerItem = nil
        peripheral.discoverServices([serviceCBUUID])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        let desc = error?.localizedDescription ?? "unknown error"
        challengeFallbackItem?.cancel()
        challengeFallbackItem = nil
        remoteRxTxChar = nil
        remoteChallengeChar = nil
        guestCore.reset()
        if guestShouldReconnect && central.state == .poweredOn {
            emit("BLE_STATUS|Reconnect failed: \(desc); retrying...")
            scheduleGuestReconnect(on: central, peripheral: peripheral)
        } else {
            connectedPeripheral = nil
            emit("BLE_STATUS|Connect failed: \(desc)")
        }
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        let reason = (central.state == .poweredOff) ? "bt_off" : "gatt_disc"
        challengeFallbackItem?.cancel()
        challengeFallbackItem = nil
        remoteRxTxChar = nil
        remoteChallengeChar = nil
        guestCore.reset()
        emit("BLE_LINK_LOST|\(reason)")
        if guestShouldReconnect {
            if central.state == .poweredOn {
                scheduleGuestReconnect(on: central, peripheral: peripheral)
            }
        } else {
            connectedPeripheral = nil
        }
    }

    // MARK: - CBPeripheralDelegate

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        if error != nil {
            emit("BLE_STATUS|Chess service not found")
            return
        }
        guard let svc = peripheral.services?.first(where: { $0.uuid == serviceCBUUID }) else {
            emit("BLE_STATUS|Chess service not found")
            return
        }
        peripheral.discoverCharacteristics([rxTxCBUUID, challengeCBUUID], for: svc)
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        if error != nil {
            emit("BLE_STATUS|Chess service not found")
            return
        }
        for ch in service.characteristics ?? [] {
            if ch.uuid == rxTxCBUUID {
                remoteRxTxChar = ch
            } else if ch.uuid == challengeCBUUID {
                remoteChallengeChar = ch
            }
        }
        guard let rxTx = remoteRxTxChar else {
            emit("BLE_STATUS|Chess service not found")
            return
        }
        peripheral.setNotifyValue(true, for: rxTx)
        if let ch = remoteChallengeChar {
            scheduleChallengeFallback()
            peripheral.readValue(for: ch)
        } else if let ev = guestCore.deliverChallenge(nil) {
            emit(ev)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        if characteristic.uuid == challengeCBUUID {
            challengeFallbackItem?.cancel()
            challengeFallbackItem = nil
            let raw = (error == nil) ? characteristic.value.flatMap { String(data: $0, encoding: .utf8) } : nil
            if let ev = guestCore.deliverChallenge(raw) {
                emit(ev)
            }
            return
        }
        if characteristic.uuid == rxTxCBUUID, error == nil, let data = characteristic.value,
           let text = String(data: data, encoding: .utf8) {
            let cleaned = trimWireLine(text)
            if !cleaned.isEmpty {
                emit(cleaned)
            }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        guestCore.completeWriteInFlight()
        if let err = error {
            emit("BLE_STATUS|Write failed: \(err.localizedDescription)")
        }
        drainGuestWriteQueue()
    }

    // MARK: - CBPeripheralManagerDelegate

    func peripheralManagerDidUpdateState(_ peripheral: CBPeripheralManager) {
        let auth = currentAuth()
        let radio = mapState(peripheral.state)
        if radio == .poweredOff && isHosting {
            emit("BLE_PREFLIGHT|BT_OFF")
            emit("BLE_LINK_LOST|bt_off")
            stopAll()
            return
        }
        if pendingHostInfo != nil {
            if radio == .poweredOn {
                publishHostService(on: peripheral)
            } else if radio != .unknown && radio != .resetting {
                pendingHostInfo = nil
                if let ev = preflightEvent(auth: auth, radio: radio) {
                    emit(ev)
                }
                if radio == .poweredOff {
                    emit("BLE_STATUS|Turn on Bluetooth first")
                } else if radio == .unauthorized {
                    emit("BLE_STATUS|Bluetooth permission denied")
                } else {
                    emit("BLE_STATUS|No Bluetooth adapter found")
                }
                stopAll()
            }
        }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didAdd service: CBService, error: Error?) {
        guard isHosting else { return }
        if let err = error {
            emit("BLE_STATUS|GATT register failed: \(err.localizedDescription)")
            stopAll()
            return
        }
        peripheral.startAdvertising([
            CBAdvertisementDataServiceUUIDsKey: [serviceCBUUID],
            CBAdvertisementDataLocalNameKey: BleBridgeConstants.advertisingLocalName,
        ])
    }

    func peripheralManagerDidStartAdvertising(_ peripheral: CBPeripheralManager, error: Error?) {
        guard isHosting else { return }
        if let err = error {
            emit("BLE_STATUS|BLE advertise failed: \(err.localizedDescription)")
            stopAll()
            return
        }
        emit("BLE_STATUS|Hosting · Waiting for challenger")
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didSubscribeTo characteristic: CBCharacteristic) {
        guard isHosting, characteristic.uuid == rxTxCBUUID else { return }
        let evs = hostCore.onSubscribe(centralId: central.identifier, maxUpdateLen: central.maximumUpdateValueLength)
        if hostCore.acceptedCentralId == central.identifier {
            acceptedCentral = central
        }
        for e in evs { emit(e) }
        drainHostNotifyQueue()
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didUnsubscribeFrom characteristic: CBCharacteristic) {
        guard isHosting, characteristic.uuid == rxTxCBUUID else { return }
        let evs = hostCore.onUnsubscribe(centralId: central.identifier)
        if hostCore.acceptedCentralId == central.identifier {
            acceptedCentral = nil
        }
        for e in evs { emit(e) }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didReceiveRead request: CBATTRequest) {
        let kind: BleGattCharKind
        if request.characteristic.uuid == rxTxCBUUID {
            kind = .rxTx
        } else if request.characteristic.uuid == challengeCBUUID {
            kind = .challenge
        } else {
            kind = .other
        }
        switch hostCore.onRead(charKind: kind, centralId: request.central.identifier, offset: request.offset) {
        case .ok(let data):
            request.value = data
            peripheral.respond(to: request, withResult: .success)
        case .readNotPermitted:
            peripheral.respond(to: request, withResult: .readNotPermitted)
        case .invalidOffset:
            peripheral.respond(to: request, withResult: .invalidOffset)
        case .attributeNotFound:
            peripheral.respond(to: request, withResult: .attributeNotFound)
        }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didReceiveWrite requests: [CBATTRequest]) {
        guard let first = requests.first else { return }
        var emittedLines: [String] = []
        for req in requests {
            let kind: BleGattCharKind = (req.characteristic.uuid == rxTxCBUUID) ? .rxTx : .other
            let data = req.value ?? Data()
            switch hostCore.onWrite(charKind: kind, centralId: req.central.identifier, offset: req.offset, data: data) {
            case .ok(let line):
                if !line.isEmpty {
                    emittedLines.append(line)
                }
            case .writeNotPermitted:
                peripheral.respond(to: first, withResult: .writeNotPermitted)
                return
            case .invalidOffset:
                peripheral.respond(to: first, withResult: .invalidOffset)
                return
            case .invalidAttributeValueLength:
                peripheral.respond(to: first, withResult: .invalidAttributeValueLength)
                return
            }
        }
        peripheral.respond(to: first, withResult: .success)
        for line in emittedLines {
            emit(line)
        }
    }

    func peripheralManagerIsReady(toUpdateSubscribers peripheral: CBPeripheralManager) {
        drainHostNotifyQueue()
    }
}

@main
enum MacBleBridgeCLI {
    private static let controller = MacBleBridgeController()

    static func main() {
        controller.start()
        RunLoop.main.run()
    }
}
