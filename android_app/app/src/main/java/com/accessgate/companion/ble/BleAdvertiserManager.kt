package com.accessgate.companion.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.BluetoothLeAdvertiser
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.ParcelUuid
import androidx.core.content.ContextCompat
import com.accessgate.companion.data.PairingPayload
import com.accessgate.companion.security.GateCrypto
import java.util.UUID
import java.util.concurrent.atomic.AtomicLong

sealed interface BleBroadcastStatus {
    data object Idle : BleBroadcastStatus
    data object Starting : BleBroadcastStatus
    data class Active(val authLabel: String, val stepIndex: Long) : BleBroadcastStatus
    data class Error(val message: String) : BleBroadcastStatus
}

class BleAdvertiserManager(private val context: Context) {
    private val bluetoothManager: BluetoothManager? =
        context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
    @Volatile
    private var activeAdvertiser: BluetoothLeAdvertiser? = null
    @Volatile
    private var activeCallback: AdvertiseCallback? = null
    @Volatile
    private var lastStepIndex: Long = -1L
    @Volatile
    private var lastChallengeNonceHex: String? = null
    private val broadcastGeneration = AtomicLong(0L)

    fun requiredPermissions(): Array<String> {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(
                android.Manifest.permission.BLUETOOTH_ADVERTISE,
                android.Manifest.permission.BLUETOOTH_CONNECT,
            )
        } else {
            emptyArray()
        }
    }

    fun hasBlePermissions(): Boolean {
        return requiredPermissions().all { perm ->
            ContextCompat.checkSelfPermission(context, perm) == PackageManager.PERMISSION_GRANTED
        }
    }

    fun isBluetoothReady(): Pair<Boolean, String?> {
        if (!hasBlePermissions()) {
            return false to "Bluetooth permission required to broadcast Gate Key."
        }
        val adapter: BluetoothAdapter? = bluetoothManager?.adapter
        if (adapter == null) {
            return false to "This device does not support Bluetooth."
        }
        if (!adapter.isEnabled) {
            return false to "Bluetooth is turned off. Enable Bluetooth to unlock the gate."
        }
        if (adapter.bluetoothLeAdvertiser == null) {
            return false to "BLE Peripheral Advertising is unsupported on this device."
        }
        return true to null
    }

    @Synchronized
    @SuppressLint("MissingPermission")
    fun startOrRefreshBroadcast(
        pairing: PairingPayload,
        challengeNonceHex: String?,
        onStatus: (BleBroadcastStatus) -> Unit,
    ) {
        val (ready, err) = isBluetoothReady()
        if (!ready) {
            onStatus(BleBroadcastStatus.Error(err ?: "Bluetooth unavailable."))
            return
        }

        val epochSec = System.currentTimeMillis() / 1000L
        val stepIndex = epochSec / 30L
        val cleanNonce = challengeNonceHex?.trim()?.takeIf { it.length == 12 }

        // Skip redundant restart if step and nonce haven't changed while already active
        if (activeCallback != null && stepIndex == lastStepIndex && cleanNonce == lastChallengeNonceHex) {
            return
        }

        stopInternal()
        val opGen = broadcastGeneration.incrementAndGet()

        val advertiser = bluetoothManager?.adapter?.bluetoothLeAdvertiser
        if (advertiser == null) {
            onStatus(BleBroadcastStatus.Error("BLE Advertiser unavailable."))
            return
        }

        onStatus(BleBroadcastStatus.Starting)

        val rotatingPayload = GateCrypto.computeRotatingBleToken(
            userId = pairing.userId,
            bleSecretHex = pairing.secret,
            epochSeconds = epochSec,
        )
        val serviceParcelUuid = ParcelUuid(UUID.fromString(pairing.uuid))

        // Primary 31B packet: Flags (3B) + Manufacturer 0xFFFF (18B) = 21B total
        val primaryData = AdvertiseData.Builder()
            .setIncludeDeviceName(false)
            .setIncludeTxPowerLevel(false)
            .addManufacturerData(0xFFFF, rotatingPayload)
            .build()

        // Scan response 31B packet: either 6B Wi-Fi Service Data (24B) OR Service UUID (18B)
        val scanRespBuilder = AdvertiseData.Builder()
            .setIncludeDeviceName(false)
            .setIncludeTxPowerLevel(false)
        val authLabel: String
        if (cleanNonce != null) {
            scanRespBuilder.addServiceData(serviceParcelUuid, GateCrypto.hexToBytes(cleanNonce))
            authLabel = "Offline HMAC + Wi-Fi Nonce"
        } else {
            scanRespBuilder.addServiceUuid(serviceParcelUuid)
            authLabel = "Offline Rotating HMAC"
        }
        val scanResponse = scanRespBuilder.build()

        val settings = AdvertiseSettings.Builder()
            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
            .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_HIGH)
            .setConnectable(false)
            .setTimeout(0)
            .build()

        val callback = object : AdvertiseCallback() {
            override fun onStartSuccess(settingsInEffect: AdvertiseSettings?) {
                if (broadcastGeneration.get() != opGen) {
                    if (hasBlePermissions()) {
                        runCatching { advertiser.stopAdvertising(this) }
                    }
                    return
                }
                lastStepIndex = stepIndex
                lastChallengeNonceHex = cleanNonce
                onStatus(BleBroadcastStatus.Active(authLabel, stepIndex))
            }

            override fun onStartFailure(errorCode: Int) {
                if (broadcastGeneration.get() != opGen) {
                    return
                }
                activeCallback = null
                lastStepIndex = -1L
                onStatus(BleBroadcastStatus.Error(mapAdvertiseError(errorCode)))
            }
        }

        activeAdvertiser = advertiser
        activeCallback = callback
        try {
            advertiser.startAdvertising(settings, primaryData, scanResponse, callback)
        } catch (sec: SecurityException) {
            activeCallback = null
            onStatus(BleBroadcastStatus.Error("Bluetooth permission denied: ${sec.localizedMessage}"))
        } catch (exc: Exception) {
            activeCallback = null
            onStatus(BleBroadcastStatus.Error("Failed to start BLE broadcast: ${exc.localizedMessage}"))
        }
    }

    @Synchronized
    @SuppressLint("MissingPermission")
    fun stopBroadcast(onStatus: ((BleBroadcastStatus) -> Unit)? = null) {
        stopInternal()
        onStatus?.invoke(BleBroadcastStatus.Idle)
    }

    @SuppressLint("MissingPermission")
    private fun stopInternal() {
        broadcastGeneration.incrementAndGet()
        val cb = activeCallback
        val adv = activeAdvertiser
        activeCallback = null
        lastStepIndex = -1L
        lastChallengeNonceHex = null
        if (cb != null && adv != null && hasBlePermissions()) {
            runCatching { adv.stopAdvertising(cb) }
        }
    }

    private fun mapAdvertiseError(code: Int): String = when (code) {
        AdvertiseCallback.ADVERTISE_FAILED_DATA_TOO_LARGE -> "BLE packet exceeded 31-byte limit."
        AdvertiseCallback.ADVERTISE_FAILED_TOO_MANY_ADVERTISERS -> "Too many BLE advertisers active on phone."
        AdvertiseCallback.ADVERTISE_FAILED_INTERNAL_ERROR -> "Bluetooth adapter internal error."
        AdvertiseCallback.ADVERTISE_FAILED_FEATURE_UNSUPPORTED -> "BLE advertising is unsupported on this device."
        else -> "BLE advertise error code $code."
    }
}
