package com.accessgate.companion.network

import com.accessgate.companion.data.ChallengeRequest
import com.accessgate.companion.data.ChallengeResponse
import com.accessgate.companion.data.GateJson
import com.accessgate.companion.data.PairingPayload
import com.accessgate.companion.data.PhoneLogsResponse
import com.accessgate.companion.data.PhoneProfileResponse
import com.accessgate.companion.data.PhoneStatusResponse
import com.accessgate.companion.data.ProximityTapResponse
import com.accessgate.companion.security.CredentialStore
import com.accessgate.companion.security.GateCrypto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

sealed interface ApiResult<out T> {
    data class Success<T>(val data: T) : ApiResult<T>
    data class HttpFailure(val code: Int, val message: String) : ApiResult<Nothing>
    data class TlsMismatch(val message: String) : ApiResult<Nothing>
    data class NetworkFailure(val message: String) : ApiResult<Nothing>
}

@Serializable
private data class ErrorDetailBody(val detail: String = "")

private class CertificatePinMismatchException(message: String) : CertificateException(message)

class GateApiClient(private val credentialStore: CredentialStore) {
    private val systemTrustManager: X509TrustManager by lazy {
        val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        tmf.init(null as KeyStore?)
        tmf.trustManagers.filterIsInstance<X509TrustManager>().first()
    }

    private val baseClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(4, TimeUnit.SECONDS)
            .readTimeout(6, TimeUnit.SECONDS)
            .writeTimeout(6, TimeUnit.SECONDS)
            .build()
    }

    @Volatile
    private var cachedBaseUrl: String? = null

    @Volatile
    private var cachedClient: OkHttpClient? = null

    fun evictConnections() {
        baseClient.connectionPool.evictAll()
    }

    @Synchronized
    private fun clientForBaseUrl(baseUrl: String): OkHttpClient {
        if (cachedBaseUrl == baseUrl && cachedClient != null) {
            return cachedClient!!
        }
        val parsed = baseUrl.toHttpUrlOrNull()
        val host = parsed?.host ?: ""
        val hostKey = if (parsed != null) "${parsed.host}:${parsed.port}" else ""

        val tofuTrustManager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>, authType: String) {
                systemTrustManager.checkClientTrusted(chain, authType)
            }

            override fun checkServerTrusted(chain: Array<out X509Certificate>, authType: String) {
                require(chain.isNotEmpty()) { "Empty server certificate chain." }
                try {
                    systemTrustManager.checkServerTrusted(chain, authType)
                    return
                } catch (_: CertificateException) {
                    // Fallback to scoped TOFU pin only for configured UNO Q host
                }
                if (hostKey.isEmpty()) {
                    throw CertificateException("No paired gate host configured for TLS verification.")
                }
                val leafDigest = sha256Hex(chain[0].encoded)
                val pinned = credentialStore.getTrustedCertSha256(hostKey)
                if (pinned == null) {
                    credentialStore.saveTrustedCertSha256(hostKey, leafDigest)
                } else if (!pinned.equals(leafDigest, ignoreCase = true)) {
                    throw CertificatePinMismatchException(
                        "Gate HTTPS certificate fingerprint changed for $hostKey. Verify your UNO Q device or reset the pinned certificate in Profile."
                    )
                }
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> =
                systemTrustManager.acceptedIssuers
        }

        val sslContext = SSLContext.getInstance("TLS")
        sslContext.init(null, arrayOf(tofuTrustManager), null)

        val defaultVerifier = HttpsURLConnection.getDefaultHostnameVerifier()
        val scopedVerifier = HostnameVerifier { reqHost, session ->
            if (defaultVerifier.verify(reqHost, session)) {
                true
            } else {
                host.isNotEmpty() && reqHost.equals(host, ignoreCase = true)
            }
        }

        val client = baseClient.newBuilder()
            .sslSocketFactory(sslContext.socketFactory, tofuTrustManager)
            .hostnameVerifier(scopedVerifier)
            .build()
        cachedBaseUrl = baseUrl
        cachedClient = client
        return client
    }

    suspend fun fetchProfile(pairing: PairingPayload): ApiResult<PhoneProfileResponse> =
        executeSignedGet(pairing, "/api/phone/profile") { bytes ->
            GateJson.decodeFromString(PhoneProfileResponse.serializer(), bytes.toString(Charsets.UTF_8))
        }

    suspend fun fetchUserPhoto(pairing: PairingPayload): ApiResult<ByteArray> =
        executeSignedGet(pairing, "/api/phone/photo") { bytes -> bytes }

    suspend fun fetchLogs(pairing: PairingPayload, limit: Int = 50): ApiResult<PhoneLogsResponse> =
        executeSignedGet(
            pairing = pairing,
            signPath = "/api/phone/logs",
            querySuffix = "?limit=$limit",
        ) { bytes ->
            GateJson.decodeFromString(PhoneLogsResponse.serializer(), bytes.toString(Charsets.UTF_8))
        }

    suspend fun fetchStatus(pairing: PairingPayload): ApiResult<PhoneStatusResponse> =
        executeSignedGet(pairing, "/api/phone/status") { bytes ->
            GateJson.decodeFromString(PhoneStatusResponse.serializer(), bytes.toString(Charsets.UTF_8))
        }

    suspend fun requestChallenge(pairing: PairingPayload): ApiResult<ChallengeResponse> =
        withContext(Dispatchers.IO) {
            val base = pairing.baseUrl.trimEnd('/')
            if (base.isEmpty()) {
                return@withContext ApiResult.NetworkFailure("No Gate URL configured.")
            }
            val ts = System.currentTimeMillis() / 1000L
            val sig = GateCrypto.signChallengeRequest(pairing.userId, pairing.secret, ts)
            val bodyJson = GateJson.encodeToString(
                ChallengeRequest.serializer(),
                ChallengeRequest(userId = pairing.userId, timestamp = ts, signature = sig),
            )
            val req = Request.Builder()
                .url("$base/api/phone/challenge")
                .post(bodyJson.toRequestBody(JSON_MEDIA))
                .build()
            executeRequest(base, req) { bytes ->
                GateJson.decodeFromString(ChallengeResponse.serializer(), bytes.toString(Charsets.UTF_8))
            }
        }

    suspend fun sendProximityTap(pairing: PairingPayload): ApiResult<ProximityTapResponse> =
        withContext(Dispatchers.IO) {
            val base = pairing.baseUrl.trimEnd('/')
            if (base.isEmpty()) {
                return@withContext ApiResult.NetworkFailure("No Gate URL configured.")
            }
            val signPath = "/api/phone/proximity-tap"
            val ts = System.currentTimeMillis() / 1000L
            val sig = GateCrypto.signPhoneApiRequest("POST", signPath, pairing.secret, ts)
            val req = Request.Builder()
                .url("$base$signPath")
                .post("{}".toRequestBody(JSON_MEDIA))
                .header("X-Phone-User-Id", pairing.userId.toString())
                .header("X-Phone-Timestamp", ts.toString())
                .header("X-Phone-Signature", sig)
                .build()
            try {
                val client = clientForBaseUrl(base)
                client.newCall(req).execute().use { resp ->
                    val rawBytes = resp.body?.bytes() ?: ByteArray(0)
                    if (resp.isSuccessful || resp.code == 409) {
                        ApiResult.Success(
                            GateJson.decodeFromString(
                                ProximityTapResponse.serializer(),
                                rawBytes.toString(Charsets.UTF_8),
                            )
                        )
                    } else {
                        val detail = parseDetail(rawBytes) ?: resp.message.ifBlank { "HTTP ${resp.code}" }
                        ApiResult.HttpFailure(resp.code, detail)
                    }
                }
            } catch (exc: SSLHandshakeException) {
                if (exc.cause is CertificatePinMismatchException ||
                    exc.message?.contains("fingerprint changed", ignoreCase = true) == true
                ) {
                    ApiResult.TlsMismatch(exc.cause?.message ?: exc.message ?: "TLS fingerprint changed.")
                } else {
                    ApiResult.NetworkFailure("TLS handshake failed: ${exc.localizedMessage ?: "error"}")
                }
            } catch (exc: CertificatePinMismatchException) {
                ApiResult.TlsMismatch(exc.message ?: "TLS certificate fingerprint changed.")
            } catch (exc: Exception) {
                ApiResult.NetworkFailure(exc.localizedMessage ?: "Cannot reach Gate server.")
            }
        }

    private suspend fun <T> executeSignedGet(
        pairing: PairingPayload,
        signPath: String,
        querySuffix: String = "",
        decode: (ByteArray) -> T,
    ): ApiResult<T> = withContext(Dispatchers.IO) {
        val base = pairing.baseUrl.trimEnd('/')
        if (base.isEmpty()) {
            return@withContext ApiResult.NetworkFailure("No Gate URL configured.")
        }
        val ts = System.currentTimeMillis() / 1000L
        val sig = GateCrypto.signPhoneApiRequest("GET", signPath, pairing.secret, ts)
        val req = Request.Builder()
            .url("$base$signPath$querySuffix")
            .get()
            .header("X-Phone-User-Id", pairing.userId.toString())
            .header("X-Phone-Timestamp", ts.toString())
            .header("X-Phone-Signature", sig)
            .build()
        executeRequest(base, req, decode)
    }

    private fun <T> executeRequest(
        baseUrl: String,
        req: Request,
        decode: (ByteArray) -> T,
    ): ApiResult<T> {
        return try {
            val client = clientForBaseUrl(baseUrl)
            client.newCall(req).execute().use { resp ->
                val rawBytes = resp.body?.bytes() ?: ByteArray(0)
                if (resp.isSuccessful) {
                    ApiResult.Success(decode(rawBytes))
                } else {
                    val detail = parseDetail(rawBytes) ?: resp.message.ifBlank { "HTTP ${resp.code}" }
                    ApiResult.HttpFailure(resp.code, detail)
                }
            }
        } catch (exc: SSLHandshakeException) {
            if (exc.cause is CertificatePinMismatchException ||
                exc.message?.contains("fingerprint changed", ignoreCase = true) == true
            ) {
                ApiResult.TlsMismatch(exc.cause?.message ?: exc.message ?: "TLS fingerprint changed.")
            } else {
                ApiResult.NetworkFailure("TLS handshake failed: ${exc.localizedMessage ?: "error"}")
            }
        } catch (exc: CertificatePinMismatchException) {
            ApiResult.TlsMismatch(exc.message ?: "TLS certificate fingerprint changed.")
        } catch (exc: Exception) {
            ApiResult.NetworkFailure(exc.localizedMessage ?: "Cannot reach Gate server.")
        }
    }

    private fun parseDetail(bytes: ByteArray): String? {
        if (bytes.isEmpty()) return null
        return runCatching {
            GateJson.decodeFromString(ErrorDetailBody.serializer(), bytes.toString(Charsets.UTF_8)).detail
                .takeIf { it.isNotBlank() }
        }.getOrNull()
    }

    private fun sha256Hex(bytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
        return GateCrypto.bytesToHex(digest)
    }

    companion object {
        private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
    }
}
