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

    var onEvent: ((String) -> Void)?

    private var central: CBCentralManager?
    private var peripheralMgr: CBPeripheralManager?
    private var discovered: [(peripheral: CBPeripheral, name: String)] = []
    private var connectedPeripheral: CBPeripheral?
    private var rxTxChar: CBCharacteristic?
    private var hostRxTxChar: CBMutableCharacteristic?
    private var hostChallengeInfo: String = "Nearby Host|5+0|std|white"
    private var pendingHostStart: Bool = false
    private var pendingScanStart: Bool = false
    private var subscribedCentrals: [CBCentral] = []

    func handleCommand(_ cmd: String) {
        if cmd == "PREFLIGHT" || cmd == "CHECK_PREFLIGHT" {
            ensureCentral()
            emitPreflight()
        } else if cmd.hasPrefix("HOST:") || cmd.hasPrefix("HOST|") {
            let info = String(cmd.dropFirst(5))
            if !info.isEmpty { hostChallengeInfo = info }
            startHosting()
        } else if cmd == "SCAN" {
            startScanning()
        } else if cmd.hasPrefix("CONNECT:") || cmd.hasPrefix("CONNECT|") {
            let idxStr = String(cmd.dropFirst(8))
            if let idx = Int(idxStr), idx >= 0, idx < discovered.count {
                connectPeer(index: idx)
            }
        } else if cmd.hasPrefix("J2:") || cmd.hasPrefix("BLE_MOVE") {
            sendPacket(cmd)
        } else if cmd == "STOP" || cmd == "DISCONNECT" {
            stop()
        }
    }

    func sendPacket(_ payload: String) {
        let data = Data((payload + "\n").utf8)
        if let p = connectedPeripheral, let ch = rxTxChar {
            let maxLen = max(20, p.maximumWriteValueLength(for: .withResponse))
            var offset = 0
            while offset < data.count {
                let end = min(offset + maxLen, data.count)
                p.writeValue(data.subdata(in: offset..<end), for: ch, type: .withResponse)
                offset = end
            }
        } else if let pm = peripheralMgr, let ch = hostRxTxChar, !subscribedCentrals.isEmpty {
            _ = pm.updateValue(data, for: ch, onSubscribedCentrals: nil)
        }
    }

    func stop() {
        central?.stopScan()
        if let p = connectedPeripheral {
            central?.cancelPeripheralConnection(p)
        }
        connectedPeripheral = nil
        rxTxChar = nil
        peripheralMgr?.stopAdvertising()
        peripheralMgr?.removeAllServices()
        subscribedCentrals.removeAll()
        pendingHostStart = false
        pendingScanStart = false
    }

    private func ensureCentral() {
        if central == nil {
            central = CBCentralManager(delegate: self, queue: .main)
        }
    }

    private func emitPreflight() {
        guard let c = central else { return }
        switch c.state {
        case .poweredOn: onEvent?("BLE_PREFLIGHT|READY")
        case .poweredOff: onEvent?("BLE_PREFLIGHT|Turn on Bluetooth first")
        case .unauthorized: onEvent?("BLE_PREFLIGHT|Bluetooth permission denied")
        case .unsupported: onEvent?("BLE_PREFLIGHT|Bluetooth unavailable")
        default: onEvent?("BLE_PREFLIGHT|Checking Bluetooth...")
        }
    }

    private func startHosting() {
        stop()
        pendingHostStart = true
        if peripheralMgr == nil {
            peripheralMgr = CBPeripheralManager(delegate: self, queue: .main)
        } else if peripheralMgr?.state == .poweredOn {
            publishServiceAndAdvertise()
        }
    }

    private func publishServiceAndAdvertise() {
        guard let pm = peripheralMgr, pm.state == .poweredOn else { return }
        let rxTx = CBMutableCharacteristic(
            type: Self.rxTxCharUUID,
            properties: [.write, .writeWithoutResponse, .notify],
            value: nil,
            permissions: [.writeable]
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
        pm.add(svc)
        pm.startAdvertising([
            CBAdvertisementDataServiceUUIDsKey: [Self.serviceUUID],
            CBAdvertisementDataLocalNameKey: "JChess",
        ])
        onEvent?("BLE_HOSTING|\(hostChallengeInfo)")
    }

    private func startScanning() {
        ensureCentral()
        discovered.removeAll()
        pendingScanStart = true
        if central?.state == .poweredOn {
            central?.scanForPeripherals(withServices: [Self.serviceUUID], options: [CBCentralManagerScanOptionAllowDuplicatesKey: false])
        }
    }

    private func connectPeer(index: Int) {
        guard let c = central, index < discovered.count else { return }
        c.stopScan()
        let p = discovered[index].peripheral
        p.delegate = self
        connectedPeripheral = p
        c.connect(p, options: nil)
    }

    // MARK: - CBCentralManagerDelegate

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        emitPreflight()
        if central.state == .poweredOn && pendingScanStart {
            pendingScanStart = false
            central.scanForPeripherals(withServices: [Self.serviceUUID], options: nil)
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any], rssi RSSI: NSNumber) {
        if discovered.contains(where: { $0.peripheral.identifier == peripheral.identifier }) { return }
        let name = (advertisementData[CBAdvertisementDataLocalNameKey] as? String) ?? peripheral.name ?? "Nearby Player"
        discovered.append((peripheral, name))
        let names = discovered.enumerated().map { "\($0.offset)~\($0.element.name)" }.joined(separator: "|")
        onEvent?("BLE_PEERS|\(names)")
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        peripheral.discoverServices([Self.serviceUUID])
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        onEvent?("BLE_DISCONNECTED")
    }

    // MARK: - CBPeripheralDelegate

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard let svcs = peripheral.services else { return }
        for s in svcs where s.uuid == Self.serviceUUID {
            peripheral.discoverCharacteristics([Self.rxTxCharUUID, Self.challengeCharUUID], for: s)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        guard let chars = service.characteristics else { return }
        for ch in chars {
            if ch.uuid == Self.rxTxCharUUID {
                rxTxChar = ch
                peripheral.setNotifyValue(true, for: ch)
                onEvent?("BLE_CONNECTED|\(peripheral.name ?? "Nearby Host")")
            } else if ch.uuid == Self.challengeCharUUID {
                peripheral.readValue(for: ch)
            }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard let data = characteristic.value, let msg = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines), !msg.isEmpty else { return }
        if characteristic.uuid == Self.challengeCharUUID {
            onEvent?("BLE_CHALLENGE|\(msg)")
        } else {
            onEvent?(msg)
        }
    }

    // MARK: - CBPeripheralManagerDelegate

    func peripheralManagerDidUpdateState(_ peripheral: CBPeripheralManager) {
        if peripheral.state == .poweredOn && pendingHostStart {
            pendingHostStart = false
            publishServiceAndAdvertise()
        }
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didSubscribeTo characteristic: CBCharacteristic) {
        if !subscribedCentrals.contains(where: { $0.identifier == central.identifier }) {
            subscribedCentrals.append(central)
        }
        onEvent?("BLE_CONNECTED|Nearby Guest")
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, central: CBCentral, didUnsubscribeFrom characteristic: CBCharacteristic) {
        subscribedCentrals.removeAll { $0.identifier == central.identifier }
        onEvent?("BLE_DISCONNECTED")
    }

    func peripheralManager(_ peripheral: CBPeripheralManager, didReceiveWrite requests: [CBATTRequest]) {
        for req in requests {
            if let data = req.value, let msg = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines), !msg.isEmpty {
                onEvent?(msg)
            }
            peripheral.respond(to: req, withResult: .success)
        }
    }
}
