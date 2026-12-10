package com.accessgate.companion.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.util.UUID

val GateJson: Json = Json {
    ignoreUnknownKeys = true
    isLenient = true
    encodeDefaults = true
}

@Serializable
data class PairingPayload(
    val v: Int = 1,
    @SerialName("user_id") val userId: Int,
    val name: String,
    val role: String = "Resident",
    val uuid: String,
    val token: String = "",
    val secret: String,
    @SerialName("tx_power_1m") val txPower1m: Double = -59.0,
    @SerialName("base_url") val baseUrl: String = "",
)

object PairingPayloadParser {
    private val HEX_REGEX = Regex("^[0-9a-fA-F]{16,}$")

    fun parse(rawJson: String): PairingPayload {
        val trimmed = rawJson.trim()
        require(trimmed.isNotEmpty()) { "Pairing JSON is empty." }
        val payload = GateJson.decodeFromString(PairingPayload.serializer(), trimmed)
        require(payload.userId in 1..65535) { "user_id must be between 1 and 65535." }
        require(payload.name.isNotBlank()) { "User name is missing in pairing payload." }
        require(HEX_REGEX.matches(payload.secret) && payload.secret.length % 2 == 0) {
            "Invalid HMAC secret format."
        }
        try {
            UUID.fromString(payload.uuid)
        } catch (exc: IllegalArgumentException) {
            throw IllegalArgumentException("Invalid BLE service UUID in pairing payload.", exc)
        }
        val cleanUrl = normalizeBaseUrl(payload.baseUrl)
        return payload.copy(
            secret = payload.secret.lowercase(),
            uuid = payload.uuid.lowercase(),
            baseUrl = cleanUrl,
        )
    }

    fun normalizeBaseUrl(rawUrl: String): String {
        val cleaned = rawUrl.trim().trimEnd('/')
        if (cleaned.isEmpty()) return ""
        return if (cleaned.startsWith("http://", ignoreCase = true) ||
            cleaned.startsWith("https://", ignoreCase = true)
        ) {
            cleaned
        } else {
            "https://$cleaned"
        }
    }
}

@Serializable
data class GateSettingsSnapshot(
    @SerialName("ble_required") val bleRequired: Boolean = false,
    @SerialName("ble_strict_dynamic") val bleStrictDynamic: Boolean = false,
    @SerialName("max_proximity_m") val maxProximityM: Double = 1.5,
    @SerialName("proximity_ttl_sec") val proximityTtlSec: Double = 6.0,
    @SerialName("unlock_duration_ms") val unlockDurationMs: Int = 5000,
)

@Serializable
data class UserProfileInfo(
    val id: Int,
    val name: String,
    val role: String,
    @SerialName("is_active") val isActive: Boolean = true,
    @SerialName("tx_power_1m") val txPower1m: Double = -59.0,
    @SerialName("ble_mac") val bleMac: String? = null,
    @SerialName("ble_token") val bleToken: String? = null,
    @SerialName("has_photo") val hasPhoto: Boolean = false,
    @SerialName("sample_count") val sampleCount: Int = 0,
    @SerialName("created_at") val createdAt: String = "",
    @SerialName("photo_url") val photoUrl: String? = null,
)

@Serializable
data class PhoneProfileResponse(
    val user: UserProfileInfo,
    @SerialName("service_uuid") val serviceUuid: String = "",
    @SerialName("gate_settings") val gateSettings: GateSettingsSnapshot = GateSettingsSnapshot(),
)

@Serializable
data class AccessLogItem(
    val id: Int,
    @SerialName("user_id") val userId: Int? = null,
    @SerialName("detected_name") val detectedName: String = "",
    val confidence: Double = 0.0,
    val source: String = "",
    val decision: String = "",
    val detail: String? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class AccessLogSummary(
    @SerialName("total_granted") val totalGranted: Int = 0,
    @SerialName("total_denied") val totalDenied: Int = 0,
    @SerialName("last_granted_at") val lastGrantedAt: String? = null,
)

@Serializable
data class PhoneLogsResponse(
    @SerialName("user_id") val userId: Int,
    val name: String = "",
    val logs: List<AccessLogItem> = emptyList(),
    val summary: AccessLogSummary = AccessLogSummary(),
)

@Serializable
data class ProximitySnapshot(
    val registered: Boolean = false,
    val detected: Boolean = false,
    val fresh: Boolean = false,
    @SerialName("in_range") val inRange: Boolean = false,
    @SerialName("distance_m") val distanceM: Double? = null,
    @SerialName("smooth_rssi") val smoothRssi: Double? = null,
    @SerialName("raw_rssi") val rawRssi: Double? = null,
    @SerialName("age_sec") val ageSec: Double? = null,
    @SerialName("auth_method") val authMethod: String? = null,
    @SerialName("last_seen_utc") val lastSeenUtc: String? = null,
    @SerialName("scanner_online") val scannerOnline: Boolean = false,
    @SerialName("max_proximity_m") val maxProximityM: Double = 1.5,
    @SerialName("proximity_ttl_sec") val proximityTtlSec: Double = 6.0,
    val reason: String = "PHONE_NOT_DETECTED",
)

@Serializable
data class DoorCountdownSnapshot(
    val active: Boolean = false,
    val phase: String = "LOCKED",
    @SerialName("remaining_ms") val remainingMs: Long = 0L,
    @SerialName("total_ms") val totalMs: Long = 0L,
    @SerialName("intro_remaining_ms") val introRemainingMs: Int = 0,
    @SerialName("countdown_remaining_sec") val countdownRemainingSec: Int = 0,
    val name: String? = null,
)

@Serializable
data class PhoneStatusResponse(
    @SerialName("user_id") val userId: Int,
    val name: String = "",
    @SerialName("ble_required") val bleRequired: Boolean = false,
    @SerialName("ble_strict_dynamic") val bleStrictDynamic: Boolean = false,
    @SerialName("unlock_duration_ms") val unlockDurationMs: Int = 5000,
    val proximity: ProximitySnapshot = ProximitySnapshot(),
    @SerialName("door_countdown") val doorCountdown: DoorCountdownSnapshot = DoorCountdownSnapshot(),
    @SerialName("server_time_utc") val serverTimeUtc: String = "",
)

@Serializable
data class ChallengeResponse(
    @SerialName("user_id") val userId: Int,
    @SerialName("nonce_hex") val nonceHex: String,
    @SerialName("ascii_payload") val asciiPayload: String = "",
    @SerialName("service_uuid") val serviceUuid: String = "",
    @SerialName("expires_in_sec") val expiresInSec: Double = 25.0,
)

@Serializable
data class ChallengeRequest(
    @SerialName("user_id") val userId: Int,
    val timestamp: Long,
    val signature: String,
)

@Serializable
data class ProximityTapResponse(
    val ok: Boolean = false,
    val unlocked: Boolean = false,
    val decision: String = "",
    val reason: String = "",
    val detail: String = "",
    @SerialName("ble_distance_m") val bleDistanceM: Double? = null,
    @SerialName("smooth_rssi") val smoothRssi: Double? = null,
)
