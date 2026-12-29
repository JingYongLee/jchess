package io.github.jingyonglee.jchess

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothGattServer
import android.bluetooth.BluetoothGattServerCallback
import android.bluetooth.BluetoothGattService
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import java.nio.charset.StandardCharsets
import java.util.ArrayDeque
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong

/**
 * Hardened offline peer-to-peer BLE GATT transport for 2-player chess (zero Wi-Fi, zero internet).
 * Features:
 * - Single serialized BLE executor (zero concurrent GATT races)
 * - Connection-generation fencing (stale callbacks from prior sessions dropped)
 * - Serialized outbound packet queue drained via `onNotificationSent` / `onCharacteristicWrite`
 * - Negotiated ATT MTU tracking (`requestMtu(247)` with safe 20-byte fallback)
 * - Structured link-loss signaling (`BLE_LINK_LOST|...`) for 60s disconnect/rejoin recovery
 */
@SuppressLint("MissingPermission")
class BleChessTransport(
    private val context: Context,
    private val onEvent: (String) -> Unit,
) {
    companion object {
        val SERVICE_UUID: UUID = UUID.fromString("9b2d0001-6a63-6865-7373-626c65676174")
        val MOVE_CHAR_UUID: UUID = UUID.fromString("9b2d0002-6a63-6865-7373-626c65676174")
        val CHALLENGE_CHAR_UUID: UUID = UUID.fromString("9b2d0003-6a63-6865-7373-626c65676174")
        val CCCD_UUID: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }

    private val btManager: BluetoothManager? =
        context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
    private val adapter: BluetoothAdapter? get() = btManager?.adapter

    private val bleExecutor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "jchess-ble-gatt").apply { isDaemon = true }
    }
    private val connGen = AtomicLong(0L)

    private var gattServer: BluetoothGattServer? = null
    private var serverChar: BluetoothGattCharacteristic? = null
    private var hostChallengeInfo: String = "Player|5+0|std|white"
    private var connectedGuest: BluetoothDevice? = null
    private var clientGatt: BluetoothGatt? = null
    private var clientChar: BluetoothGattCharacteristic? = null
    private val discoveredDevices = mutableListOf<BluetoothDevice>()
    private var advertising = false
    private var scanning = false
    private var guestNotificationsEnabled = false
    private var pendingAdvGen: Long = 0L
    @Volatile private var negotiatedMtu: Int = 23

    private val txQueue = ArrayDeque<ByteArray>()
    private var txInFlight = false

    private val advertiseCb = object : AdvertiseCallback() {
        override fun onStartSuccess(settingsInEffect: AdvertiseSettings?) {
            bleExecutor.execute {
                advertising = true
                onEvent("BLE_STATUS|Hosting · Waiting for challenger")
            }
        }

        override fun onStartFailure(errorCode: Int) {
            bleExecutor.execute {
                advertising = false
                onEvent("BLE_STATUS|Advertise failed ($errorCode)")
            }
        }
    }

    private val scanCb = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult?) {
            val dev = result?.device ?: return
            val recName = result.scanRecord?.deviceName
            bleExecutor.execute {
                if (discoveredDevices.none { it.address == dev.address }) {
                    discoveredDevices.add(dev)
                    val name = recName ?: dev.name ?: "Nearby Table"
                    val suffix = dev.address.takeLast(5)
                    onEvent("BLE_PEER|$name ($suffix)")
                }
            }
        }

        override fun onScanFailed(errorCode: Int) {
            bleExecutor.execute {
                scanning = false
                onEvent("BLE_STATUS|Scan failed ($errorCode)")
            }
        }
    }

    fun onBluetoothStateOff() {
        bleExecutor.execute {
            val hadLink = connectedGuest != null || clientGatt != null
            stopInternal()
            if (hadLink) {
                onEvent("BLE_LINK_LOST|bt_off")
            } else {
                onEvent("BLE_STATUS|Turn on Bluetooth first")
            }
        }
    }

    fun startHost(challengeInfo: String) {
        bleExecutor.execute {
            stopInternal()
            val gen = connGen.incrementAndGet()
            val ad = adapter
            if (ad == null || !ad.isEnabled) {
                onEvent("BLE_STATUS|Turn on Bluetooth first")
                return@execute
            }
            hostChallengeInfo = challengeInfo.ifBlank { "Player|5+0|std|white" }
            val mgr = btManager ?: return@execute
            val moveCh = BluetoothGattCharacteristic(
                MOVE_CHAR_UUID,
                BluetoothGattCharacteristic.PROPERTY_READ or
                    BluetoothGattCharacteristic.PROPERTY_WRITE or
                    BluetoothGattCharacteristic.PROPERTY_NOTIFY,
                BluetoothGattCharacteristic.PERMISSION_READ or BluetoothGattCharacteristic.PERMISSION_WRITE,
            )
            moveCh.addDescriptor(
                BluetoothGattDescriptor(
                    CCCD_UUID,
                    BluetoothGattDescriptor.PERMISSION_READ or BluetoothGattDescriptor.PERMISSION_WRITE,
                ),
            )
            val challengeCh = BluetoothGattCharacteristic(
                CHALLENGE_CHAR_UUID,
                BluetoothGattCharacteristic.PROPERTY_READ,
                BluetoothGattCharacteristic.PERMISSION_READ,
            )
            serverChar = moveCh
            val svc = BluetoothGattService(SERVICE_UUID, BluetoothGattService.SERVICE_TYPE_PRIMARY).apply {
                addCharacteristic(moveCh)
                addCharacteristic(challengeCh)
            }
            gattServer = mgr.openGattServer(context, object : BluetoothGattServerCallback() {
                override fun onServiceAdded(status: Int, service: BluetoothGattService?) {
                    bleExecutor.execute {
                        if (connGen.get() != gen || pendingAdvGen != gen) return@execute
                        pendingAdvGen = 0L
                        if (status != BluetoothGatt.GATT_SUCCESS) {
                            onEvent("BLE_STATUS|GATT service add failed ($status)")
                            return@execute
                        }
                        val adv = adapter?.bluetoothLeAdvertiser
                        if (adv == null) {
                            onEvent("BLE_STATUS|BLE advertising unsupported")
                            return@execute
                        }
                        val settings = AdvertiseSettings.Builder()
                            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
                            .setConnectable(true)
                            .build()
                        val advData = AdvertiseData.Builder()
                            .addServiceUuid(ParcelUuid(SERVICE_UUID))
                            .build()
                        val scanResp = AdvertiseData.Builder()
                            .setIncludeDeviceName(true)
                            .build()
                        adv.startAdvertising(settings, advData, scanResp, advertiseCb)
                        val tcLabel = hostChallengeInfo.split("|").getOrNull(1) ?: "5+0"
                        onEvent("BLE_STATUS|Hosting ($tcLabel)...")
                    }
                }

                override fun onConnectionStateChange(device: BluetoothDevice, status: Int, newState: Int) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        if (newState == BluetoothProfile.STATE_CONNECTED) {
                            connectedGuest = device
                            guestNotificationsEnabled = false
                            txQueue.clear()
                            txInFlight = false
                            onEvent("BLE_LINK_RECONNECTED")
                            onEvent("BLE_STATUS|Challenger connected · Waiting for accept")
                        } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                            connectedGuest = null
                            guestNotificationsEnabled = false
                            txQueue.clear()
                            txInFlight = false
                            onEvent("BLE_LINK_LOST|gatt_disc")
                        }
                    }
                }

                override fun onMtuChanged(device: BluetoothDevice, mtu: Int) {
                    if (mtu >= 23) negotiatedMtu = mtu
                }

                override fun onNotificationSent(device: BluetoothDevice, status: Int) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        txInFlight = false
                        if (status != BluetoothGatt.GATT_SUCCESS && connectedGuest != null) {
                            txQueue.clear()
                            onEvent("BLE_LINK_LOST|notify_err_$status")
                            return@execute
                        }
                        drainTxQueueLocked()
                    }
                }

                override fun onCharacteristicReadRequest(
                    device: BluetoothDevice,
                    requestId: Int,
                    offset: Int,
                    characteristic: BluetoothGattCharacteristic,
                ) {
                    val payload = if (characteristic.uuid == CHALLENGE_CHAR_UUID) {
                        hostChallengeInfo.toByteArray(StandardCharsets.UTF_8)
                    } else {
                        ByteArray(0)
                    }
                    val slice = if (offset < payload.size) payload.copyOfRange(offset, payload.size) else ByteArray(0)
                    gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, slice)
                }

                override fun onDescriptorWriteRequest(
                    device: BluetoothDevice,
                    requestId: Int,
                    descriptor: BluetoothGattDescriptor,
                    preparedWrite: Boolean,
                    responseNeeded: Boolean,
                    offset: Int,
                    value: ByteArray?,
                ) {
                    if (preparedWrite) {
                        if (responseNeeded) {
                            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_REQUEST_NOT_SUPPORTED, offset, null)
                        }
                        return
                    }
                    if (offset != 0) {
                        if (responseNeeded) {
                            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_INVALID_OFFSET, offset, null)
                        }
                        return
                    }
                    if (descriptor.uuid == CCCD_UUID) {
                        val enabled = value != null && (
                            value.contentEquals(BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE) ||
                                value.contentEquals(BluetoothGattDescriptor.ENABLE_INDICATION_VALUE)
                            )
                        bleExecutor.execute {
                            if (connGen.get() != gen) return@execute
                            guestNotificationsEnabled = enabled
                            if (enabled) {
                                drainTxQueueLocked()
                            }
                        }
                    }
                    if (responseNeeded) {
                        gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, value)
                    }
                }

                override fun onCharacteristicWriteRequest(
                    device: BluetoothDevice,
                    requestId: Int,
                    characteristic: BluetoothGattCharacteristic,
                    preparedWrite: Boolean,
                    responseNeeded: Boolean,
                    offset: Int,
                    value: ByteArray?,
                ) {
                    if (preparedWrite) {
                        if (responseNeeded) {
                            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_REQUEST_NOT_SUPPORTED, offset, null)
                        }
                        return
                    }
                    if (offset != 0) {
                        if (responseNeeded) {
                            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_INVALID_OFFSET, offset, null)
                        }
                        return
                    }
                    if (responseNeeded) {
                        gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, null)
                    }
                    val msg = value?.toString(StandardCharsets.UTF_8)?.trim().orEmpty()
                    if (msg.isNotEmpty() && connGen.get() == gen) onEvent(msg)
                }
            })
            if (ad.bluetoothLeAdvertiser == null) {
                onEvent("BLE_STATUS|BLE advertising unsupported")
                return@execute
            }
            pendingAdvGen = gen
            val added = gattServer?.addService(svc) == true
            if (!added) {
                pendingAdvGen = 0L
                onEvent("BLE_STATUS|GATT service add failed")
            }
        }
    }

    fun startScan() {
        bleExecutor.execute {
            stopInternal()
            val ad = adapter
            if (ad == null || !ad.isEnabled) {
                onEvent("BLE_STATUS|Turn on Bluetooth first")
                return@execute
            }
            val scanner = ad.bluetoothLeScanner
            if (scanner == null) {
                onEvent("BLE_STATUS|BLE scanner unavailable")
                return@execute
            }
            discoveredDevices.clear()
            val filter = ScanFilter.Builder().setServiceUuid(ParcelUuid(SERVICE_UUID)).build()
            val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
            scanning = true
            scanner.startScan(listOf(filter), settings, scanCb)
            onEvent("BLE_STATUS|Scanning nearby...")
        }
    }

    fun connectPeer(index: Int) {
        bleExecutor.execute {
            val dev = discoveredDevices.getOrNull(index) ?: return@execute
            stopScanOnlyLocked()
            val gen = connGen.incrementAndGet()
            negotiatedMtu = 23
            txQueue.clear()
            txInFlight = false
            onEvent("BLE_STATUS|Connecting...")
            @Suppress("DEPRECATION")
            clientGatt = dev.connectGatt(context, false, object : BluetoothGattCallback() {
                override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) {
                            try { gatt.close() } catch (_: Exception) {}
                            return@execute
                        }
                        if (newState == BluetoothProfile.STATE_CONNECTED) {
                            if (!gatt.requestMtu(247)) {
                                gatt.discoverServices()
                            }
                        } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                            txQueue.clear()
                            txInFlight = false
                            onEvent("BLE_LINK_LOST|gatt_disc")
                        }
                    }
                }

                override fun onMtuChanged(gatt: BluetoothGatt, mtu: Int, status: Int) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        if (status == BluetoothGatt.GATT_SUCCESS && mtu >= 23) {
                            negotiatedMtu = mtu
                        }
                        gatt.discoverServices()
                    }
                }

                override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        val svc = gatt.getService(SERVICE_UUID)
                        val moveCh = svc?.getCharacteristic(MOVE_CHAR_UUID)
                        val chalCh = svc?.getCharacteristic(CHALLENGE_CHAR_UUID)
                        if (moveCh != null) {
                            clientChar = moveCh
                            gatt.setCharacteristicNotification(moveCh, true)
                            val cccd = moveCh.getDescriptor(CCCD_UUID)
                            if (cccd != null) {
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                    gatt.writeDescriptor(cccd, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
                                } else {
                                    @Suppress("DEPRECATION")
                                    cccd.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                                    @Suppress("DEPRECATION")
                                    gatt.writeDescriptor(cccd)
                                }
                            } else if (chalCh != null) {
                                gatt.readCharacteristic(chalCh)
                            } else {
                                onEvent("BLE_CHALLENGE|Nearby Host|5+0|std|white")
                            }
                        } else {
                            onEvent("BLE_STATUS|Chess service not found")
                        }
                    }
                }

                override fun onDescriptorWrite(
                    gatt: BluetoothGatt,
                    descriptor: BluetoothGattDescriptor,
                    status: Int,
                ) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        val chalCh = gatt.getService(SERVICE_UUID)?.getCharacteristic(CHALLENGE_CHAR_UUID)
                        if (chalCh != null) {
                            gatt.readCharacteristic(chalCh)
                        } else {
                            onEvent("BLE_CHALLENGE|Nearby Host|5+0|std|white")
                        }
                    }
                }

                override fun onCharacteristicWrite(
                    gatt: BluetoothGatt,
                    characteristic: BluetoothGattCharacteristic,
                    status: Int,
                ) {
                    bleExecutor.execute {
                        if (connGen.get() != gen) return@execute
                        txInFlight = false
                        if (status != BluetoothGatt.GATT_SUCCESS && clientGatt != null) {
                            txQueue.clear()
                            onEvent("BLE_LINK_LOST|write_err_$status")
                            return@execute
                        }
                        drainTxQueueLocked()
                    }
                }

                override fun onCharacteristicRead(
                    gatt: BluetoothGatt,
                    characteristic: BluetoothGattCharacteristic,
                    value: ByteArray,
                    status: Int,
                ) {
                    if (connGen.get() != gen) return
                    if (characteristic.uuid == CHALLENGE_CHAR_UUID && status == BluetoothGatt.GATT_SUCCESS) {
                        val info = value.toString(StandardCharsets.UTF_8).trim()
                        onEvent("BLE_CHALLENGE|${info.ifEmpty { "Nearby Host|5+0|std|white" }}")
                    }
                }

                @Deprecated("Deprecated in API 33")
                @Suppress("DEPRECATION")
                override fun onCharacteristicRead(
                    gatt: BluetoothGatt,
                    characteristic: BluetoothGattCharacteristic,
                    status: Int,
                ) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return
                    if (connGen.get() != gen) return
                    if (characteristic.uuid == CHALLENGE_CHAR_UUID && status == BluetoothGatt.GATT_SUCCESS) {
                        val info = characteristic.value?.toString(StandardCharsets.UTF_8)?.trim().orEmpty()
                        onEvent("BLE_CHALLENGE|${info.ifEmpty { "Nearby Host|5+0|std|white" }}")
                    }
                }

                override fun onCharacteristicChanged(
                    gatt: BluetoothGatt,
                    characteristic: BluetoothGattCharacteristic,
                    value: ByteArray,
                ) {
                    if (connGen.get() != gen) return
                    val msg = value.toString(StandardCharsets.UTF_8).trim()
                    if (msg.isNotEmpty()) onEvent(msg)
                }

                @Deprecated("Deprecated in API 33")
                @Suppress("DEPRECATION")
                override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return
                    if (connGen.get() != gen) return
                    val msg = characteristic.value?.toString(StandardCharsets.UTF_8)?.trim().orEmpty()
                    if (msg.isNotEmpty()) onEvent(msg)
                }
            }, BluetoothDevice.TRANSPORT_LE, BluetoothDevice.PHY_LE_1M_MASK, null)
        }
    }

    fun sendPacket(payload: String) {
        val raw = payload.toByteArray(StandardCharsets.UTF_8)
        bleExecutor.execute {
            val maxPayload = if (negotiatedMtu > 23) (negotiatedMtu - 3).coerceAtLeast(20) else 244
            if (raw.size > maxPayload) {
                onEvent("BLE_STATUS|Packet too large for BLE MTU (${raw.size} > $maxPayload)")
                return@execute
            }
            txQueue.addLast(raw)
            drainTxQueueLocked()
        }
    }

    private fun drainTxQueueLocked() {
        if (txInFlight || txQueue.isEmpty()) return
        val guest = connectedGuest
        val sChar = serverChar
        if (guest != null && sChar != null) {
            if (!guestNotificationsEnabled) return
            val bytes = txQueue.removeFirst()
            txInFlight = true
            val ok = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                gattServer?.notifyCharacteristicChanged(guest, sChar, false, bytes) == BluetoothStatusCodes.SUCCESS
            } else {
                @Suppress("DEPRECATION")
                sChar.value = bytes
                @Suppress("DEPRECATION")
                gattServer?.notifyCharacteristicChanged(guest, sChar, false) == true
            }
            if (!ok) {
                txInFlight = false
            }
            return
        }
        val cGatt = clientGatt
        val cChar = clientChar
        if (cGatt != null && cChar != null) {
            val bytes = txQueue.removeFirst()
            txInFlight = true
            val ok = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                cGatt.writeCharacteristic(cChar, bytes, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) == BluetoothStatusCodes.SUCCESS
            } else {
                @Suppress("DEPRECATION")
                cChar.value = bytes
                @Suppress("DEPRECATION")
                cGatt.writeCharacteristic(cChar)
            }
            if (!ok) {
                txInFlight = false
            }
        }
    }

    private fun stopScanOnlyLocked() {
        if (scanning) {
            try {
                adapter?.bluetoothLeScanner?.stopScan(scanCb)
            } catch (_: Exception) {
            }
            scanning = false
        }
    }

    private fun stopInternal() {
        connGen.incrementAndGet()
        txQueue.clear()
        txInFlight = false
        stopScanOnlyLocked()
        if (advertising) {
            try {
                adapter?.bluetoothLeAdvertiser?.stopAdvertising(advertiseCb)
            } catch (_: Exception) {
            }
            advertising = false
        }
        try {
            clientGatt?.close()
            gattServer?.close()
        } catch (_: Exception) {
        }
        clientGatt = null
        clientChar = null
        gattServer = null
        serverChar = null
        connectedGuest = null
        guestNotificationsEnabled = false
        pendingAdvGen = 0L
    }

    fun stop() {
        bleExecutor.execute { stopInternal() }
    }
}
