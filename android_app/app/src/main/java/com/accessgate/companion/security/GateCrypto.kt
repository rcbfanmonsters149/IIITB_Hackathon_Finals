package com.accessgate.companion.security

import java.nio.ByteBuffer
import java.nio.ByteOrder
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

object GateCrypto {
    private const val HMAC_ALGO = "HmacSHA256"

    fun hexToBytes(hex: String): ByteArray {
        val clean = hex.trim().replace(" ", "").replace(":", "")
        require(clean.length % 2 == 0) { "Hex string must have even length." }
        return ByteArray(clean.length / 2) { i ->
            clean.substring(i * 2, i * 2 + 2).toInt(16).toByte()
        }
    }

    fun bytesToHex(bytes: ByteArray): String {
        val sb = StringBuilder(bytes.size * 2)
        for (b in bytes) {
            sb.append("%02x".format(b.toInt() and 0xFF))
        }
        return sb.toString()
    }

    fun hmacSha256(secretHex: String, message: String): ByteArray {
        val mac = Mac.getInstance(HMAC_ALGO)
        mac.init(SecretKeySpec(hexToBytes(secretHex), HMAC_ALGO))
        return mac.doFinal(message.toByteArray(Charsets.UTF_8))
    }

    /**
     * Exact match with python/proximity.py compute_rotating_ble_token():
     * [user_id: 2B big-endian][step_index: 4B big-endian][hmac_sha256(secret, "$userId:$step")[0:8]]
     */
    fun computeRotatingBleToken(
        userId: Int,
        bleSecretHex: String,
        epochSeconds: Long,
        stepSeconds: Long = 30L,
    ): ByteArray {
        require(userId in 0..65535) { "userId out of uint16 range: $userId" }
        val stepIndex = epochSeconds / stepSeconds
        val digest = hmacSha256(bleSecretHex, "$userId:$stepIndex")
        return ByteBuffer.allocate(14)
            .order(ByteOrder.BIG_ENDIAN)
            .putShort(userId.toShort())
            .putInt(stepIndex.toInt())
            .put(digest, 0, 8)
            .array()
    }

    /**
     * Matches python/main.py _verify_phone_request():
     * HMAC-SHA256(secret, "$METHOD:$path:$timestampSec")
     */
    fun signPhoneApiRequest(
        method: String,
        path: String,
        bleSecretHex: String,
        timestampSec: Long,
    ): String {
        val normalizedPath = if (path.startsWith("/")) path else "/$path"
        val msg = "${method.uppercase()}:$normalizedPath:$timestampSec"
        return bytesToHex(hmacSha256(bleSecretHex, msg))
    }

    /**
     * Matches python/main.py api_phone_challenge():
     * HMAC-SHA256(secret, "challenge:$userId:$timestampSec")
     */
    fun signChallengeRequest(
        userId: Int,
        bleSecretHex: String,
        timestampSec: Long,
    ): String {
        val msg = "challenge:$userId:$timestampSec"
        return bytesToHex(hmacSha256(bleSecretHex, msg))
    }
}
