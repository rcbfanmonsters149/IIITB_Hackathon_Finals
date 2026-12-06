package com.accessgate.companion.security

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.accessgate.companion.data.GateJson
import com.accessgate.companion.data.PairingPayload
import com.accessgate.companion.data.PairingPayloadParser

class CredentialStore(context: Context) {
    private val prefs: SharedPreferences by lazy {
        val masterKey = MasterKey.Builder(context.applicationContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            context.applicationContext,
            PREFS_FILE,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    fun loadPairing(): PairingPayload? {
        val raw = prefs.getString(KEY_PAIRING_JSON, null) ?: return null
        return runCatching { GateJson.decodeFromString(PairingPayload.serializer(), raw) }.getOrNull()
    }

    fun savePairing(payload: PairingPayload) {
        val encoded = GateJson.encodeToString(PairingPayload.serializer(), payload)
        prefs.edit().putString(KEY_PAIRING_JSON, encoded).apply()
    }

    fun updateBaseUrl(newBaseUrl: String): PairingPayload? {
        val current = loadPairing() ?: return null
        val updated = current.copy(baseUrl = PairingPayloadParser.normalizeBaseUrl(newBaseUrl))
        savePairing(updated)
        return updated
    }

    fun getTrustedCertSha256(hostKey: String): String? =
        prefs.getString(KEY_CERT_PREFIX + hostKey.lowercase(), null)

    fun saveTrustedCertSha256(hostKey: String, sha256Hex: String) {
        prefs.edit().putString(KEY_CERT_PREFIX + hostKey.lowercase(), sha256Hex.lowercase()).apply()
    }

    fun clearTrustedCert(hostKey: String) {
        prefs.edit().remove(KEY_CERT_PREFIX + hostKey.lowercase()).apply()
    }

    fun clearPairing() {
        prefs.edit().clear().apply()
    }

    companion object {
        private const val PREFS_FILE = "access_gate_encrypted_creds"
        private const val KEY_PAIRING_JSON = "pairing_payload_json"
        private const val KEY_CERT_PREFIX = "trusted_tls_sha256_"
    }
}
