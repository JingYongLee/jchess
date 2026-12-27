package io.github.jingyonglee.jchess

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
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
 * Compatible with Android <-> Android today and Android <-> iOS (CoreBluetooth) using the same UUIDs.
 */
@SuppressLint("MissingPermission")
class BleChessTransport(
    private val context: Context,
    private val onEvent: (String) -> Unit,
) {
    companion object {
        val SERVICE_UUID: UUID = UUID.fromString("9b2d0001-6a63-6865-7373-626c65676174")
        val MOVE_CHAR_UUID: UUID = UUID.fromString("9b2d0002-6a63-6865-7373-626c65676174")
    }

    private val btManager: BluetoothManager? =
        context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
    private val adapter: BluetoothAdapter? get() = btManager?.adapter

    private var gattServer: BluetoothGattServer? = null
    private var serverChar: BluetoothGattCharacteristic? = null
    private var connectedGuest: BluetoothDevice? = null
    private var clientGatt: BluetoothGatt? = null
    private var clientChar: BluetoothGattCharacteristic? = null
    private val discoveredDevices = mutableListOf<BluetoothDevice>()
    private var advertising = false
    private var scanning = false

    private val advertiseCb = object : AdvertiseCallback() {
        override fun onStartSuccess(settingsInEffect: AdvertiseSettings?) {
            advertising = true
            onEvent("BLE_STATUS|Hosting · Waiting for peer")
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
                val name = dev.name ?: "Nearby Player (${dev.address.takeLast(5)})"
                onEvent("BLE_PEER|$name")
            }
        }

        override fun onScanFailed(errorCode: Int) {
            scanning = false
            onEvent("BLE_STATUS|Scan failed ($errorCode)")
        }
    }

    fun startHost(tcLabel: String) {
        stop()
        val ad = adapter
        if (ad == null || !ad.isEnabled) {
            onEvent("BLE_STATUS|Turn on Bluetooth first")
            return
        }
        val mgr = btManager ?: return
        val ch = BluetoothGattCharacteristic(
            MOVE_CHAR_UUID,
            BluetoothGattCharacteristic.PROPERTY_READ or
                BluetoothGattCharacteristic.PROPERTY_WRITE or
                BluetoothGattCharacteristic.PROPERTY_NOTIFY,
            BluetoothGattCharacteristic.PERMISSION_READ or BluetoothGattCharacteristic.PERMISSION_WRITE,
        )
        serverChar = ch
        val svc = BluetoothGattService(SERVICE_UUID, BluetoothGattService.SERVICE_TYPE_PRIMARY).apply {
            addCharacteristic(ch)
        }
        gattServer = mgr.openGattServer(context, object : BluetoothGattServerCallback() {
            override fun onConnectionStateChange(device: BluetoothDevice, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    connectedGuest = device
                    onEvent("BLE_START|white")
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    connectedGuest = null
                    onEvent("BLE_STATUS|Peer disconnected")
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
        val data = AdvertiseData.Builder()
            .setIncludeDeviceName(true)
            .addServiceUuid(ParcelUuid(SERVICE_UUID))
            .build()
        adv.startAdvertising(settings, data, advertiseCb)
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
                    gatt.discoverServices()
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    onEvent("BLE_STATUS|Disconnected")
                }
            }

            override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                val ch = gatt.getService(SERVICE_UUID)?.getCharacteristic(MOVE_CHAR_UUID)
                if (ch != null) {
                    clientChar = ch
                    gatt.setCharacteristicNotification(ch, true)
                    onEvent("BLE_START|black")
                } else {
                    onEvent("BLE_STATUS|Chess service not found")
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
