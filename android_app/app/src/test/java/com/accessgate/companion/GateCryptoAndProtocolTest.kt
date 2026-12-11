package com.accessgate.companion

import com.accessgate.companion.data.GateJson
import com.accessgate.companion.data.PairingPayloadParser
import com.accessgate.companion.data.PhoneLogsResponse
import com.accessgate.companion.data.PhoneProfileResponse
import com.accessgate.companion.data.PhoneStatusResponse
import com.accessgate.companion.data.ProximityTapResponse
import com.accessgate.companion.security.GateCrypto
import com.accessgate.companion.ui.TimeUtils
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class GateCryptoAndProtocolTest {
    private val testSecret = "c3d512b28ccf2fd14ff1563738a74fab"

    @Test
    fun rotatingBleTokenMatchesPythonServerVector() {
        val epoch = 1796500000L
        val payload = GateCrypto.computeRotatingBleToken(
            userId = 1,
            bleSecretHex = testSecret,
            epochSeconds = epoch,
        )
        assertEquals(14, payload.size)
        assertEquals(
            "00010391bf4508dbbe5af51d64ec",
            GateCrypto.bytesToHex(payload),
        )
    }

    @Test
    fun phoneApiAndChallengeSignaturesMatchPythonServerVectors() {
        val epoch = 1796500000L
        val apiSig = GateCrypto.signPhoneApiRequest(
            method = "GET",
            path = "/api/phone/logs",
            bleSecretHex = testSecret,
            timestampSec = epoch,
        )
        assertEquals(
            "71776da4db9cb45be2a1ac6b4672b0d34bfda346636de5fdc33def68119bf586",
            apiSig,
        )

        val chalSig = GateCrypto.signChallengeRequest(
            userId = 1,
            bleSecretHex = testSecret,
            timestampSec = epoch,
        )
        assertEquals(
            "36d49f592169af7f9ca1be78b85ce9542ca6f6befa88859147b43ba5ffea531d",
            chalSig,
        )
    }

    @Test
    fun pairingPayloadParserValidatesAndNormalizesFields() {
        val json = """
            {
              "v": 1,
              "user_id": 7,
              "name": "Siddharth S",
              "role": "Resident",
              "uuid": "6E400001-B5A3-F393-E0A9-E50E24DCCA9E",
              "token": "2C2787D4BEB1",
              "secret": "C3D512B28CCF2FD14FF1563738A74FAB",
              "tx_power_1m": -59.0,
              "base_url": "https://192.168.1.42:7000/"
            }
        """.trimIndent()

        val parsed = PairingPayloadParser.parse(json)
        assertEquals(7, parsed.userId)
        assertEquals("Siddharth S", parsed.name)
        assertEquals("6e400001-b5a3-f393-e0a9-e50e24dcca9e", parsed.uuid)
        assertEquals(testSecret, parsed.secret)
        assertEquals("https://192.168.1.42:7000", parsed.baseUrl)
    }

    @Test
    fun pairingPayloadParserRejectsMalformedInput() {
        val badSecret = """{"v":1,"user_id":1,"name":"A","uuid":"6e400001-b5a3-f393-e0a9-e50e24dcca9e","secret":"short"}"""
        assertThrows(IllegalArgumentException::class.java) {
            PairingPayloadParser.parse(badSecret)
        }

        val badUuid = """{"v":1,"user_id":1,"name":"A","uuid":"not-a-uuid","secret":"$testSecret"}"""
        assertThrows(IllegalArgumentException::class.java) {
            PairingPayloadParser.parse(badUuid)
        }
    }

    @Test
    fun apiResponseModelsDecodeBackendJsonCleanly() {
        val profileJson = """
            {
              "user": {
                "id": 1,
                "name": "Ananya",
                "role": "Resident",
                "is_active": true,
                "tx_power_1m": -61.0,
                "ble_token": "2C2787D4BEB1",
                "has_photo": true,
                "sample_count": 3,
                "created_at": "2026-12-06T12:00:00+00:00",
                "photo_url": "/api/phone/photo"
              },
              "service_uuid": "6e400001-b5a3-f393-e0a9-e50e24dcca9e",
              "gate_settings": {
                "ble_required": true,
                "ble_strict_dynamic": true,
                "max_proximity_m": 1.5,
                "proximity_ttl_sec": 6.0,
                "unlock_duration_ms": 5000
              }
            }
        """.trimIndent()
        val prof = GateJson.decodeFromString(PhoneProfileResponse.serializer(), profileJson)
        assertEquals("Ananya", prof.user.name)
        assertTrue(prof.gateSettings.bleStrictDynamic)

        val logsJson = """
            {
              "user_id": 1,
              "name": "Ananya",
              "logs": [
                {"id": 9, "user_id": 1, "detected_name": "Ananya", "confidence": 0.78, "source": "usb_camera", "decision": "GRANTED", "detail": "BLE 0.85m", "created_at": "2026-12-06T12:01:00+00:00"}
              ],
              "summary": {"total_granted": 1, "total_denied": 0, "last_granted_at": "2026-12-06T12:01:00+00:00"}
            }
        """.trimIndent()
        val logs = GateJson.decodeFromString(PhoneLogsResponse.serializer(), logsJson)
        assertEquals(1, logs.logs.size)
        assertEquals(1, logs.summary.totalGranted)

        val statusJson = """
            {
              "user_id": 1,
              "name": "Ananya",
              "ble_required": true,
              "ble_strict_dynamic": true,
              "unlock_duration_ms": 5000,
              "proximity": {
                "registered": true,
                "detected": true,
                "fresh": true,
                "in_range": true,
                "distance_m": 0.85,
                "smooth_rssi": -58.2,
                "scanner_online": true,
                "max_proximity_m": 1.5,
                "reason": "OK"
              },
              "door_countdown": {
                "active": false,
                "phase": "LOCKED",
                "intro_remaining_ms": 0,
                "countdown_remaining_sec": 0,
                "remaining_ms": 0,
                "total_ms": 0,
                "name": null
              }
            }
        """.trimIndent()
        val st = GateJson.decodeFromString(PhoneStatusResponse.serializer(), statusJson)
        assertTrue(st.proximity.inRange)
        assertFalse(st.doorCountdown.active)

        val activeStatusJson = """
            {
              "user_id": 1,
              "name": "Ananya",
              "ble_required": true,
              "ble_strict_dynamic": true,
              "unlock_duration_ms": 12000,
              "proximity": {"registered": true, "detected": true, "fresh": true, "in_range": true, "reason": "OK"},
              "door_countdown": {
                "active": true,
                "phase": "ANIMATING",
                "intro_remaining_ms": 2800,
                "countdown_remaining_sec": 12,
                "remaining_ms": 15200,
                "total_ms": 17035,
                "name": "Ananya"
              }
            }
        """.trimIndent()
        val activeSt = GateJson.decodeFromString(PhoneStatusResponse.serializer(), activeStatusJson)
        assertTrue(activeSt.doorCountdown.active)
        assertEquals(15200L, activeSt.doorCountdown.remainingMs)
        assertEquals(12, activeSt.doorCountdown.countdownRemainingSec)
        assertEquals("Ananya", activeSt.doorCountdown.name)
    }

    @Test
    fun sourceLabelsMatchPythonBackendValues() {
        assertEquals("Face + Phone BLE", TimeUtils.formatSourceLabel("face+ble"))
        assertEquals("Phone Tap + BLE", TimeUtils.formatSourceLabel("phone_tap+ble"))
        assertEquals("UNO Q Camera", TimeUtils.formatSourceLabel("usb_camera"))
        assertEquals("Web Camera", TimeUtils.formatSourceLabel("web_camera"))
        assertEquals("Web Camera", TimeUtils.formatSourceLabel("web_verify"))
        assertEquals("Admin Override", TimeUtils.formatSourceLabel("admin_override"))
    }

    @Test
    fun proximityTapResponseDecodesUnlockedAndWaitPayloads() {
        val waitJson = """
            {
              "ok": false,
              "unlocked": false,
              "reason": "WAITING_NEW_SIGNAL",
              "detail": "Phone token verified; awaiting fresh BLE RSSI measurement on hci0 within 1.50m."
            }
        """.trimIndent()
        val waitResp = GateJson.decodeFromString(ProximityTapResponse.serializer(), waitJson)
        assertFalse(waitResp.unlocked)
        assertEquals("WAITING_NEW_SIGNAL", waitResp.reason)

        val okJson = """
            {
              "ok": true,
              "unlocked": true,
              "decision": "GRANTED",
              "ble_distance_m": 0.85,
              "smooth_rssi": -58.0
            }
        """.trimIndent()
        val okResp = GateJson.decodeFromString(ProximityTapResponse.serializer(), okJson)
        assertTrue(okResp.unlocked)
        assertEquals("GRANTED", okResp.decision)
    }
}
