package com.accessgate.companion.security

import android.content.Context
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

sealed interface BiometricCheckResult {
    data object Ready : BiometricCheckResult
    data class Unavailable(val message: String) : BiometricCheckResult
}

object BiometricGateAuthenticator {
    private const val ALLOWED_AUTHENTICATORS = BIOMETRIC_STRONG or DEVICE_CREDENTIAL

    fun checkAvailability(context: Context): BiometricCheckResult {
        val bm = BiometricManager.from(context)
        return when (bm.canAuthenticate(ALLOWED_AUTHENTICATORS)) {
            BiometricManager.BIOMETRIC_SUCCESS -> BiometricCheckResult.Ready
            BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED ->
                BiometricCheckResult.Unavailable(
                    "No fingerprint, face unlock, or screen lock PIN is set on this phone. Configure a lock screen in Android Settings first."
                )
            BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE ->
                BiometricCheckResult.Unavailable("This device lacks biometric or credential unlock hardware.")
            BiometricManager.BIOMETRIC_ERROR_HW_UNAVAILABLE ->
                BiometricCheckResult.Unavailable("Biometric sensor is currently busy or unavailable.")
            else ->
                BiometricCheckResult.Unavailable("Unable to verify device security state.")
        }
    }

    fun authenticate(
        activity: FragmentActivity,
        title: String = "Unlock 15-Second Gate Key",
        subtitle: String = "Confirm fingerprint, face, or device PIN to activate BLE proximity broadcast.",
        onSuccess: () -> Unit,
        onError: (String) -> Unit,
    ) {
        when (val status = checkAvailability(activity)) {
            is BiometricCheckResult.Unavailable -> {
                onError(status.message)
                return
            }
            BiometricCheckResult.Ready -> Unit
        }

        val executor = ContextCompat.getMainExecutor(activity)
        val callback = object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                super.onAuthenticationSucceeded(result)
                onSuccess()
            }

            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                super.onAuthenticationError(errorCode, errString)
                val cancelled = errorCode == BiometricPrompt.ERROR_USER_CANCELED ||
                    errorCode == BiometricPrompt.ERROR_NEGATIVE_BUTTON ||
                    errorCode == BiometricPrompt.ERROR_CANCELED
                if (cancelled) {
                    onError("Verification cancelled.")
                } else {
                    onError(errString.toString())
                }
            }

            override fun onAuthenticationFailed() {
                super.onAuthenticationFailed()
                // BiometricPrompt stays open and shows retry feedback automatically
            }
        }

        val promptInfo = BiometricPrompt.PromptInfo.Builder()
            .setTitle(title)
            .setSubtitle(subtitle)
            .setAllowedAuthenticators(ALLOWED_AUTHENTICATORS)
            .setConfirmationRequired(false)
            .build()

        BiometricPrompt(activity, executor, callback).authenticate(promptInfo)
    }
}
