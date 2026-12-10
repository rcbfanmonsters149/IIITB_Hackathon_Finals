package com.accessgate.companion.ui

import android.app.Application
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.accessgate.companion.ble.BleAdvertiserManager
import com.accessgate.companion.ble.BleBroadcastStatus
import com.accessgate.companion.data.AccessLogItem
import com.accessgate.companion.data.AccessLogSummary
import com.accessgate.companion.data.GateSettingsSnapshot
import com.accessgate.companion.data.PairingPayload
import com.accessgate.companion.data.PairingPayloadParser
import com.accessgate.companion.data.PhoneStatusResponse
import com.accessgate.companion.data.UserProfileInfo
import com.accessgate.companion.network.ApiResult
import com.accessgate.companion.network.GateApiClient
import com.accessgate.companion.security.CredentialStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

enum class MainTab {
    GATE_KEY,
    PROFILE,
    LOGS,
}

enum class LogFilter {
    ALL,
    GRANTED,
    DENIED,
}

data class GateUiState(
    val pairing: PairingPayload? = null,
    val selectedTab: MainTab = MainTab.GATE_KEY,
    val isDarkTheme: Boolean = true,
    val toastMessage: String? = null,

    // Onboarding
    val onboardingBusy: Boolean = false,
    val onboardingError: String? = null,

    // 15-second Gate Key session
    val countdownTotalMs: Long = 15_000L,
    val remainingMs: Long = 0L,
    val isBroadcasting: Boolean = false,
    val bleStatus: BleBroadcastStatus = BleBroadcastStatus.Idle,
    val activeNonceHex: String? = null,
    val offlineModeNote: String? = null,
    val biometricError: String? = null,
    val liveStatus: PhoneStatusResponse? = null,
    val doorUnlockedConfirmed: Boolean = false,

    // Profile
    val profileLoading: Boolean = false,
    val profileError: String? = null,
    val serverProfile: UserProfileInfo? = null,
    val gateSettings: GateSettingsSnapshot? = null,
    val photoBitmap: Bitmap? = null,
    val baseUrlMessage: String? = null,

    // Logs
    val logsLoading: Boolean = false,
    val logsError: String? = null,
    val logs: List<AccessLogItem> = emptyList(),
    val logSummary: AccessLogSummary = AccessLogSummary(),
    val logFilter: LogFilter = LogFilter.ALL,
)

class GateViewModel(application: Application) : AndroidViewModel(application) {
    private val credentialStore = CredentialStore(application)
    private val apiClient = GateApiClient(credentialStore)
    val bleManager = BleAdvertiserManager(application)

    private val _uiState = MutableStateFlow(GateUiState(pairing = credentialStore.loadPairing()))
    val uiState: StateFlow<GateUiState> = _uiState.asStateFlow()

    private var countdownJob: Job? = null
    private var challengeJob: Job? = null
    private var statusPollJob: Job? = null

    init {
        if (_uiState.value.pairing != null) {
            refreshAllData()
        }
    }

    fun toggleTheme() {
        _uiState.update { it.copy(isDarkTheme = !it.isDarkTheme) }
    }

    fun dismissToast() {
        _uiState.update { it.copy(toastMessage = null) }
    }

    fun selectTab(tab: MainTab) {
        _uiState.update { it.copy(selectedTab = tab) }
        val pairing = _uiState.value.pairing ?: return
        when (tab) {
            MainTab.GATE_KEY -> if (!_uiState.value.isBroadcasting) refreshLiveStatusOnce(pairing)
            MainTab.PROFILE -> if (_uiState.value.serverProfile == null) refreshProfile()
            MainTab.LOGS -> if (_uiState.value.logs.isEmpty()) refreshLogs()
        }
    }

    fun clearOnboardingError() {
        _uiState.update { it.copy(onboardingError = null) }
    }

    fun pairFromJson(rawJson: String, baseUrlOverride: String? = null) {
        viewModelScope.launch {
            _uiState.update { it.copy(onboardingBusy = true, onboardingError = null) }
            val parsed = runCatching {
                val base = PairingPayloadParser.parse(rawJson)
                val cleanOverride = baseUrlOverride?.trim().orEmpty()
                if (cleanOverride.isNotEmpty()) {
                    base.copy(baseUrl = PairingPayloadParser.normalizeBaseUrl(cleanOverride))
                } else {
                    base
                }
            }.getOrElse { exc ->
                _uiState.update {
                    it.copy(
                        onboardingBusy = false,
                        onboardingError = exc.message ?: "Invalid pairing QR payload.",
                    )
                }
                return@launch
            }

            // Verify credentials against UNO Q if reachable; still allow offline save if LAN URL blank or unreachable
            var verifyNotice: String? = null
            if (parsed.baseUrl.isNotEmpty()) {
                when (val profRes = apiClient.fetchProfile(parsed)) {
                    is ApiResult.HttpFailure -> {
                        if (profRes.code == 401 || profRes.code == 403 || profRes.code == 404) {
                            _uiState.update {
                                it.copy(
                                    onboardingBusy = false,
                                    onboardingError = "Gate rejected pairing (${profRes.code}): ${profRes.message}",
                                )
                            }
                            return@launch
                        }
                    }
                    is ApiResult.TlsMismatch -> {
                        _uiState.update {
                            it.copy(onboardingBusy = false, onboardingError = profRes.message)
                        }
                        return@launch
                    }
                    is ApiResult.NetworkFailure -> {
                        verifyNotice = "Paired offline (${profRes.message}). Profile & logs sync once on Gate Wi-Fi."
                    }
                    is ApiResult.Success -> Unit
                }
            }

            credentialStore.savePairing(parsed)
            _uiState.update { prev ->
                GateUiState(
                    pairing = parsed,
                    selectedTab = MainTab.GATE_KEY,
                    isDarkTheme = prev.isDarkTheme,
                    toastMessage = "Phone key paired",
                    offlineModeNote = verifyNotice,
                )
            }
            refreshAllData()
        }
    }

    fun start15SecondWindow() {
        val pairing = _uiState.value.pairing ?: return
        stopKeyBroadcast(clearMessages = false)

        _uiState.update {
            it.copy(
                isBroadcasting = true,
                remainingMs = GATE_WINDOW_MS,
                countdownTotalMs = GATE_WINDOW_MS,
                activeNonceHex = null,
                offlineModeNote = null,
                biometricError = null,
                doorUnlockedConfirmed = false,
                bleStatus = BleBroadcastStatus.Starting,
                toastMessage = "15s BLE Gate Key active",
            )
        }

        // Start offline rotating HMAC BLE broadcast immediately (no network delay)
        bleManager.startOrRefreshBroadcast(pairing, challengeNonceHex = null) { st ->
            _uiState.update { it.copy(bleStatus = st) }
        }

        // Asynchronously fetch 1-time Wi-Fi challenge nonce if LAN reachable
        challengeJob = viewModelScope.launch {
            if (pairing.baseUrl.isEmpty()) {
                _uiState.update { it.copy(offlineModeNote = "Offline BLE Mode — Rotating HMAC active") }
                return@launch
            }
            when (val res = apiClient.requestChallenge(pairing)) {
                is ApiResult.Success -> {
                    val nonce = res.data.nonceHex
                    if (_uiState.value.isBroadcasting) {
                        _uiState.update { it.copy(activeNonceHex = nonce, offlineModeNote = null) }
                        bleManager.startOrRefreshBroadcast(pairing, challengeNonceHex = nonce) { st ->
                            _uiState.update { it.copy(bleStatus = st) }
                        }
                    }
                }
                is ApiResult.HttpFailure -> {
                    _uiState.update {
                        it.copy(offlineModeNote = "Wi-Fi challenge skipped (${res.code}) — Offline HMAC active")
                    }
                }
                is ApiResult.TlsMismatch -> {
                    _uiState.update { it.copy(offlineModeNote = res.message) }
                }
                is ApiResult.NetworkFailure -> {
                    _uiState.update {
                        it.copy(offlineModeNote = "Offline BLE Mode — Rotating HMAC active")
                    }
                }
            }

            // Notify UNO Q 30s pending verification session that user tapped the phone button
            when (val tapRes = apiClient.sendProximityTap(pairing)) {
                is ApiResult.Success -> {
                    if (_uiState.value.isBroadcasting) {
                        if (tapRes.data.unlocked) {
                            _uiState.update {
                                it.copy(doorUnlockedConfirmed = true, offlineModeNote = null)
                            }
                        } else if (tapRes.data.detail.isNotBlank() &&
                            tapRes.data.reason != "NO_PENDING_VERIFICATION"
                        ) {
                            _uiState.update { it.copy(offlineModeNote = tapRes.data.detail) }
                        }
                    }
                }
                is ApiResult.HttpFailure -> {
                    if (_uiState.value.isBroadcasting) {
                        _uiState.update {
                            it.copy(offlineModeNote = "Gate rejected phone tap (${tapRes.code}): ${tapRes.message}")
                        }
                    }
                }
                is ApiResult.TlsMismatch -> {
                    if (_uiState.value.isBroadcasting) {
                        _uiState.update { it.copy(offlineModeNote = tapRes.message) }
                    }
                }
                is ApiResult.NetworkFailure -> Unit
            }
        }

        // High-resolution 15.0s countdown loop (ticks every 50ms, refreshes rotating BLE step cleanly if 30s window rolls)
        countdownJob = viewModelScope.launch {
            val deadline = SystemClock.elapsedRealtime() + GATE_WINDOW_MS
            while (isActive) {
                val rem = (deadline - SystemClock.elapsedRealtime()).coerceAtLeast(0L)
                _uiState.update { it.copy(remainingMs = rem) }
                if (rem <= 0L) {
                    break
                }
                // Check if 30s step boundary rolled over while broadcasting
                val currentPairing = _uiState.value.pairing
                if (currentPairing != null && _uiState.value.bleStatus is BleBroadcastStatus.Active) {
                    bleManager.startOrRefreshBroadcast(
                        currentPairing,
                        challengeNonceHex = _uiState.value.activeNonceHex,
                    ) { st ->
                        _uiState.update { it.copy(bleStatus = st) }
                    }
                }
                delay(50L)
            }
            finishWindowAutomatically()
        }

        // Live UNO Q status polling (~900ms) for real-time RSSI/distance + gate unlock confirmation
        statusPollJob = viewModelScope.launch {
            while (isActive && _uiState.value.isBroadcasting) {
                if (pairing.baseUrl.isNotEmpty()) {
                    when (val res = apiClient.fetchStatus(pairing)) {
                        is ApiResult.Success -> {
                            _uiState.update { st ->
                                val unlocked = st.doorUnlockedConfirmed || res.data.doorCountdown.active
                                st.copy(
                                    liveStatus = res.data,
                                    doorUnlockedConfirmed = unlocked,
                                    offlineModeNote = if (unlocked) null else st.offlineModeNote,
                                )
                            }
                        }
                        is ApiResult.HttpFailure -> {
                            if (res.code == 401 || res.code == 403 || res.code == 404) {
                                _uiState.update {
                                    it.copy(offlineModeNote = "Gate auth error (${res.code}): ${res.message}")
                                }
                            }
                        }
                        else -> Unit
                    }
                }
                delay(900L)
            }
        }
    }

    private fun finishWindowAutomatically() {
        challengeJob?.cancel()
        statusPollJob?.cancel()
        bleManager.stopBroadcast { st ->
            _uiState.update {
                it.copy(
                    isBroadcasting = false,
                    remainingMs = 0L,
                    activeNonceHex = null,
                    bleStatus = st,
                )
            }
        }
        refreshLogs()
    }

    fun stopKeyBroadcast(clearMessages: Boolean = true) {
        countdownJob?.cancel()
        challengeJob?.cancel()
        statusPollJob?.cancel()
        bleManager.stopBroadcast { st ->
            _uiState.update {
                it.copy(
                    isBroadcasting = false,
                    remainingMs = 0L,
                    activeNonceHex = null,
                    bleStatus = st,
                    doorUnlockedConfirmed = if (clearMessages) false else it.doorUnlockedConfirmed,
                    biometricError = if (clearMessages) null else it.biometricError,
                    toastMessage = if (clearMessages) "Gate Key stopped" else it.toastMessage,
                )
            }
        }
    }

    fun reportBiometricError(msg: String) {
        _uiState.update { it.copy(biometricError = msg) }
    }

    fun refreshAllData() {
        val pairing = _uiState.value.pairing ?: return
        refreshLiveStatusOnce(pairing)
        refreshProfile()
        refreshLogs()
    }

    private fun refreshLiveStatusOnce(pairing: PairingPayload) {
        if (pairing.baseUrl.isEmpty()) return
        viewModelScope.launch {
            when (val res = apiClient.fetchStatus(pairing)) {
                is ApiResult.Success -> _uiState.update { it.copy(liveStatus = res.data) }
                else -> Unit
            }
        }
    }

    fun refreshProfile() {
        val pairing = _uiState.value.pairing ?: return
        if (pairing.baseUrl.isEmpty()) {
            _uiState.update {
                it.copy(profileLoading = false, profileError = "Set Gate Base URL to sync profile from UNO Q.")
            }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(profileLoading = true, profileError = null, baseUrlMessage = null) }
            when (val res = apiClient.fetchProfile(pairing)) {
                is ApiResult.Success -> {
                    val user = res.data.user
                    _uiState.update {
                        it.copy(
                            profileLoading = false,
                            serverProfile = user,
                            gateSettings = res.data.gateSettings,
                            profileError = null,
                        )
                    }
                    if (user.hasPhoto) {
                        loadPhoto(pairing)
                    }
                }
                is ApiResult.HttpFailure -> {
                    _uiState.update {
                        it.copy(profileLoading = false, profileError = "HTTP ${res.code}: ${res.message}")
                    }
                }
                is ApiResult.TlsMismatch -> {
                    _uiState.update { it.copy(profileLoading = false, profileError = res.message) }
                }
                is ApiResult.NetworkFailure -> {
                    _uiState.update {
                        it.copy(
                            profileLoading = false,
                            profileError = "Offline — could not reach UNO Q (${res.message})",
                        )
                    }
                }
            }
        }
    }

    private fun loadPhoto(pairing: PairingPayload) {
        viewModelScope.launch {
            when (val photoRes = apiClient.fetchUserPhoto(pairing)) {
                is ApiResult.Success -> {
                    val bmp = withContext(Dispatchers.Default) {
                        BitmapFactory.decodeByteArray(photoRes.data, 0, photoRes.data.size)
                    }
                    if (bmp != null) {
                        _uiState.update { it.copy(photoBitmap = bmp) }
                    }
                }
                else -> Unit
            }
        }
    }

    fun refreshLogs() {
        val pairing = _uiState.value.pairing ?: return
        if (pairing.baseUrl.isEmpty()) {
            _uiState.update {
                it.copy(logsLoading = false, logsError = "Set Gate Base URL to load entry history.")
            }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(logsLoading = true, logsError = null) }
            when (val res = apiClient.fetchLogs(pairing, limit = 50)) {
                is ApiResult.Success -> {
                    _uiState.update {
                        it.copy(
                            logsLoading = false,
                            logs = res.data.logs,
                            logSummary = res.data.summary,
                            logsError = null,
                        )
                    }
                }
                is ApiResult.HttpFailure -> {
                    _uiState.update {
                        it.copy(logsLoading = false, logsError = "HTTP ${res.code}: ${res.message}")
                    }
                }
                is ApiResult.TlsMismatch -> {
                    _uiState.update { it.copy(logsLoading = false, logsError = res.message) }
                }
                is ApiResult.NetworkFailure -> {
                    _uiState.update {
                        it.copy(logsLoading = false, logsError = "Offline (${res.message})")
                    }
                }
            }
        }
    }

    fun setLogFilter(filter: LogFilter) {
        _uiState.update { it.copy(logFilter = filter) }
    }

    fun updateBaseUrl(newUrl: String) {
        val updated = credentialStore.updateBaseUrl(newUrl) ?: return
        _uiState.update {
            it.copy(
                pairing = updated,
                baseUrlMessage = "Updated Gate URL to ${updated.baseUrl.ifBlank { "(none)" }}. Syncing...",
            )
        }
        refreshAllData()
    }

    fun clearPinnedTlsCert() {
        val url = _uiState.value.pairing?.baseUrl?.toHttpUrlOrNull() ?: return
        credentialStore.clearTrustedCert("${url.host}:${url.port}")
        apiClient.evictConnections()
        _uiState.update {
            it.copy(baseUrlMessage = "Cleared saved TLS certificate pin for ${url.host}:${url.port}. Retrying...")
        }
        refreshAllData()
    }

    fun unpairDevice() {
        stopKeyBroadcast()
        credentialStore.clearPairing()
        val keepDark = _uiState.value.isDarkTheme
        _uiState.value = GateUiState(pairing = null, isDarkTheme = keepDark)
    }

    override fun onCleared() {
        stopKeyBroadcast()
        super.onCleared()
    }

    companion object {
        const val GATE_WINDOW_MS = 15_000L
    }
}
