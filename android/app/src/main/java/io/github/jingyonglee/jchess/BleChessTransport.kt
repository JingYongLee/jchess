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
import java.util.UUID

/**
 * Offline peer-to-peer BLE GATT transport for 2-player chess (zero Wi-Fi, zero internet).
 * Supports rich challenge metadata (`CHALLENGE_CHAR_UUID`), CCCD (`0x2902`) notification setup,
 * explicit Accept/Decline handshake before match start, and versioned move/clock/draw/rematch packets.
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

    private var gattServer: BluetoothGattServer? = null
    private var serverChar: BluetoothGattCharacteristic? = null
    private var hostChallengeInfo: String = "Player|5+0|std|white"
    private var connectedGuest: BluetoothDevice? = null
    private var clientGatt: BluetoothGatt? = null
    private var clientChar: BluetoothGattCharacteristic? = null
    private val discoveredDevices = mutableListOf<BluetoothDevice>()
    private var advertising = false
    private var scanning = false

    private val advertiseCb = object : AdvertiseCallback() {
        override fun onStartSuccess(settingsInEffect: AdvertiseSettings?) {
            advertising = true
            onEvent("BLE_STATUS|Hosting · Waiting for challenger")
        }

        override fun onStartFailure(errorCode: Int) {
            advertising = false
            onEvent("BLE_STATUS|Advertise failed ($errorCode)")
        }
    }

    private val scanCb = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult?) {
            val dev = result?.device ?: return
            if (discoveredDevices.none { it.address == dev.address }) {
                discoveredDevices.add(dev)
                val name = result.scanRecord?.deviceName ?: dev.name ?: "Nearby Table"
                val suffix = dev.address.takeLast(5)
                onEvent("BLE_PEER|$name ($suffix)")
            }
        }

        override fun onScanFailed(errorCode: Int) {
            scanning = false
            onEvent("BLE_STATUS|Scan failed ($errorCode)")
        }
    }

    fun startHost(challengeInfo: String) {
        stop()
        val ad = adapter
        if (ad == null || !ad.isEnabled) {
            onEvent("BLE_STATUS|Turn on Bluetooth first")
            return
        }
        hostChallengeInfo = challengeInfo.ifBlank { "Player|5+0|std|white" }
        val mgr = btManager ?: return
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
            override fun onConnectionStateChange(device: BluetoothDevice, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    connectedGuest = device
                    onEvent("BLE_STATUS|Challenger connected · Waiting for accept")
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    connectedGuest = null
                    onEvent("BLE_STATUS|Peer disconnected")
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
                if (responseNeeded) {
                    gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, null)
                }
                val msg = value?.toString(StandardCharsets.UTF_8)?.trim().orEmpty()
                if (msg.isNotEmpty()) onEvent(msg)
            }
        })
        gattServer?.addService(svc)

        val adv = ad.bluetoothLeAdvertiser
        if (adv == null) {
            onEvent("BLE_STATUS|BLE advertising unsupported")
            return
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

    fun startScan() {
        stop()
        val ad = adapter
        if (ad == null || !ad.isEnabled) {
            onEvent("BLE_STATUS|Turn on Bluetooth first")
            return
        }
        val scanner = ad.bluetoothLeScanner
        if (scanner == null) {
            onEvent("BLE_STATUS|BLE scanner unavailable")
            return
        }
        discoveredDevices.clear()
        val filter = ScanFilter.Builder().setServiceUuid(ParcelUuid(SERVICE_UUID)).build()
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        scanning = true
        scanner.startScan(listOf(filter), settings, scanCb)
        onEvent("BLE_STATUS|Scanning nearby...")
    }

    fun connectPeer(index: Int) {
        val dev = discoveredDevices.getOrNull(index) ?: return
        stopScanOnly()
        onEvent("BLE_STATUS|Connecting...")
        @Suppress("DEPRECATION")
        clientGatt = dev.connectGatt(context, false, object : BluetoothGattCallback() {
            override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    if (!gatt.requestMtu(247)) {
                        gatt.discoverServices()
                    }
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    onEvent("BLE_STATUS|Disconnected")
                }
            }

            override fun onMtuChanged(gatt: BluetoothGatt, mtu: Int, status: Int) {
                gatt.discoverServices()
            }

            override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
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

            override fun onDescriptorWrite(
                gatt: BluetoothGatt,
                descriptor: BluetoothGattDescriptor,
                status: Int,
            ) {
                val chalCh = gatt.getService(SERVICE_UUID)?.getCharacteristic(CHALLENGE_CHAR_UUID)
                if (chalCh != null) {
                    gatt.readCharacteristic(chalCh)
                } else {
                    onEvent("BLE_CHALLENGE|Nearby Host|5+0|std|white")
                }
            }

            override fun onCharacteristicRead(
                gatt: BluetoothGatt,
                characteristic: BluetoothGattCharacteristic,
                value: ByteArray,
                status: Int,
            ) {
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
                val msg = value.toString(StandardCharsets.UTF_8).trim()
                if (msg.isNotEmpty()) onEvent(msg)
            }

            @Deprecated("Deprecated in API 33")
            @Suppress("DEPRECATION")
            override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return
                val msg = characteristic.value?.toString(StandardCharsets.UTF_8)?.trim().orEmpty()
                if (msg.isNotEmpty()) onEvent(msg)
            }
        }, BluetoothDevice.TRANSPORT_LE, BluetoothDevice.PHY_LE_1M_MASK, null)
    }

    fun sendPacket(payload: String) {
        val bytes = payload.toByteArray(StandardCharsets.UTF_8)
        val guest = connectedGuest
        val sChar = serverChar
        if (guest != null && sChar != null) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                gattServer?.notifyCharacteristicChanged(guest, sChar, false, bytes)
            } else {
                @Suppress("DEPRECATION")
                sChar.value = bytes
                @Suppress("DEPRECATION")
                gattServer?.notifyCharacteristicChanged(guest, sChar, false)
            }
            return
        }
        val cGatt = clientGatt
        val cChar = clientChar
        if (cGatt != null && cChar != null) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                cGatt.writeCharacteristic(cChar, bytes, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT)
            } else {
                @Suppress("DEPRECATION")
                cChar.value = bytes
                @Suppress("DEPRECATION")
                cGatt.writeCharacteristic(cChar)
            }
        }
    }

    private fun stopScanOnly() {
        if (scanning) {
            try {
                adapter?.bluetoothLeScanner?.stopScan(scanCb)
            } catch (_: Exception) {
            }
            scanning = false
        }
    }

    fun stop() {
        stopScanOnly()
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
    }
}
