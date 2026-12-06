package com.accessgate.companion.ui

import android.content.Context
import android.content.ContextWrapper
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.BluetoothDisabled
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Fingerprint
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.LockOpen
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material.icons.rounded.WifiOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.fragment.app.FragmentActivity
import com.accessgate.companion.ble.BleAdvertiserManager
import com.accessgate.companion.ble.BleBroadcastStatus
import com.accessgate.companion.security.BiometricGateAuthenticator
import com.accessgate.companion.ui.theme.Amber
import com.accessgate.companion.ui.theme.Cobalt
import com.accessgate.companion.ui.theme.Crimson
import com.accessgate.companion.ui.theme.Emerald
import com.accessgate.companion.ui.theme.SlateBg
import com.accessgate.companion.ui.theme.SlateBorder
import com.accessgate.companion.ui.theme.SlateCard
import com.accessgate.companion.ui.theme.TextMuted
import com.accessgate.companion.ui.theme.TextPrimary
import java.util.Locale

private tailrec fun Context.findFragmentActivity(): FragmentActivity? = when (this) {
    is FragmentActivity -> this
    is ContextWrapper -> baseContext.findFragmentActivity()
    else -> null
}

@Composable
fun GateKeyScreen(
    uiState: GateUiState,
    bleManager: BleAdvertiserManager,
    onAuthenticatedStartKey: () -> Unit,
    onStopKey: () -> Unit,
    onBiometricError: (String) -> Unit,
) {
    val pairing = uiState.pairing ?: return
    val context = LocalContext.current
    val activity = remember(context) { context.findFragmentActivity() }

    val triggerBiometricUnlock = remember(activity) {
        {
            if (activity == null) {
                onBiometricError("Unable to locate Activity host for BiometricPrompt.")
            } else {
                BiometricGateAuthenticator.authenticate(
                    activity = activity,
                    onSuccess = onAuthenticatedStartKey,
                    onError = onBiometricError,
                )
            }
        }
    }

    val blePermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grants ->
        val allGranted = grants.values.all { it }
        if (allGranted && bleManager.hasBlePermissions()) {
            triggerBiometricUnlock()
        } else {
            onBiometricError("Bluetooth Advertise permission was denied.")
        }
    }

    fun requestUnlockFlow() {
        if (!bleManager.hasBlePermissions()) {
            val perms = bleManager.requiredPermissions()
            if (perms.isNotEmpty()) {
                blePermissionLauncher.launch(perms)
                return
            }
        }
        triggerBiometricUnlock()
    }

    val live = uiState.liveStatus
    val prox = live?.proximity
    val unlocked = uiState.doorUnlockedConfirmed || (live?.doorCountdown?.active == true)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(SlateBg)
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // User & Gate Header
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = pairing.name,
                        color = TextPrimary,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = "${pairing.role} • Key #${pairing.userId}",
                        color = TextMuted,
                        fontSize = 13.sp,
                    )
                }
                StatusBadge(
                    label = when {
                        unlocked -> "DOOR UNLOCKED"
                        uiState.isBroadcasting -> "KEY ACTIVE"
                        else -> "STANDBY"
                    },
                    color = when {
                        unlocked -> Emerald
                        uiState.isBroadcasting -> Cobalt
                        else -> TextMuted
                    },
                )
            }
        }

        // Door Unlocked Confirmation Banner
        if (unlocked) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Emerald.copy(alpha = 0.2f)),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Rounded.LockOpen, contentDescription = null, tint = Emerald, modifier = Modifier.size(28.dp))
                    Column {
                        Text(
                            text = "Gate Unlocked!",
                            color = Emerald,
                            fontWeight = FontWeight.Bold,
                            fontSize = 15.sp,
                        )
                        val doorLeft = live?.doorCountdown?.remainingMs ?: 0L
                        Text(
                            text = if (doorLeft > 0L) {
                                String.format(Locale.US, "Relay open for %.1fs remaining", doorLeft / 1000.0)
                            } else {
                                "Entry verified by face + BLE proximity."
                            },
                            color = TextPrimary,
                            fontSize = 12.5.sp,
                        )
                    }
                }
            }
        }

        // 15-Second Countdown Ring Card
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(22.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 24.dp, horizontal = 16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                val progress = if (uiState.isBroadcasting && uiState.countdownTotalMs > 0L) {
                    (uiState.remainingMs.toFloat() / uiState.countdownTotalMs.toFloat()).coerceIn(0f, 1f)
                } else {
                    0f
                }
                val ringColor = when {
                    unlocked -> Emerald
                    uiState.isBroadcasting -> Cobalt
                    else -> SlateBorder
                }

                Box(
                    contentAlignment = Alignment.Center,
                    modifier = Modifier.size(210.dp),
                ) {
                    Canvas(modifier = Modifier.fillMaxSize()) {
                        val stroke = 14.dp.toPx()
                        drawArc(
                            color = SlateBorder.copy(alpha = 0.45f),
                            startAngle = -90f,
                            sweepAngle = 360f,
                            useCenter = false,
                            style = Stroke(width = stroke, cap = StrokeCap.Round),
                        )
                        if (uiState.isBroadcasting) {
                            drawArc(
                                color = ringColor,
                                startAngle = -90f,
                                sweepAngle = progress * 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                        }
                    }

                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        if (uiState.isBroadcasting) {
                            val secText = String.format(Locale.US, "%.1fs", uiState.remainingMs / 1000.0)
                            Text(
                                text = secText,
                                color = TextPrimary,
                                fontSize = 42.sp,
                                fontWeight = FontWeight.Bold,
                                fontFamily = FontFamily.Monospace,
                            )
                            Text(
                                text = "BLE WINDOW ACTIVE",
                                color = ringColor,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                letterSpacing = 1.sp,
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Rounded.Lock,
                                contentDescription = null,
                                tint = TextMuted,
                                modifier = Modifier.size(44.dp),
                            )
                            Spacer(Modifier.height(6.dp))
                            Text(
                                text = "15s KEY LOCKED",
                                color = TextMuted,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.SemiBold,
                                letterSpacing = 0.8.sp,
                            )
                        }
                    }
                }

                // BLE Auth Sub-status
                val statusLine = when (val bs = uiState.bleStatus) {
                    is BleBroadcastStatus.Active -> bs.authLabel
                    is BleBroadcastStatus.Starting -> "Starting BLE advertiser..."
                    is BleBroadcastStatus.Error -> bs.message
                    BleBroadcastStatus.Idle -> "Biometric confirmation starts a 15-second rotating BLE broadcast"
                }
                val isBleError = uiState.bleStatus is BleBroadcastStatus.Error
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = if (uiState.isBroadcasting && !isBleError) {
                            Icons.Rounded.Bluetooth
                        } else {
                            Icons.Rounded.BluetoothDisabled
                        },
                        contentDescription = null,
                        tint = if (isBleError) Crimson else if (uiState.isBroadcasting) Emerald else TextMuted,
                        modifier = Modifier.size(18.dp),
                    )
                    Text(
                        text = statusLine,
                        color = if (isBleError) Crimson else TextMuted,
                        fontSize = 12.5.sp,
                        textAlign = TextAlign.Center,
                    )
                }

                if (uiState.offlineModeNote != null) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(Icons.Rounded.WifiOff, contentDescription = null, tint = Amber, modifier = Modifier.size(15.dp))
                        Text(text = uiState.offlineModeNote, color = Amber, fontSize = 12.sp)
                    }
                }

                if (uiState.biometricError != null) {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = Crimson.copy(alpha = 0.16f)),
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            modifier = Modifier.padding(10.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Rounded.ErrorOutline, contentDescription = null, tint = Crimson, modifier = Modifier.size(18.dp))
                            Text(text = uiState.biometricError, color = TextPrimary, fontSize = 12.5.sp)
                        }
                    }
                }

                // Primary Actions
                if (!uiState.isBroadcasting) {
                    Button(
                        onClick = { requestUnlockFlow() },
                        colors = ButtonDefaults.buttonColors(containerColor = Emerald, contentColor = Color(0xFF022C22)),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(54.dp),
                    ) {
                        Icon(Icons.Rounded.Fingerprint, contentDescription = null, modifier = Modifier.size(22.dp))
                        Spacer(Modifier.size(10.dp))
                        Text("Verify & Unlock Key (15s)", fontSize = 15.5.sp, fontWeight = FontWeight.Bold)
                    }
                } else {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Button(
                            onClick = { requestUnlockFlow() },
                            colors = ButtonDefaults.buttonColors(containerColor = Cobalt),
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier
                                .weight(1f)
                                .height(48.dp),
                        ) {
                            Text("Re-verify (15s)", fontWeight = FontWeight.SemiBold)
                        }
                        OutlinedButton(
                            onClick = onStopKey,
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier
                                .weight(1f)
                                .height(48.dp),
                        ) {
                            Text("Stop Key", color = Crimson, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }
        }

        // Live Proximity Telemetry from UNO Q (over Wi-Fi when available)
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Live Gate Proximity", color = TextPrimary, fontWeight = FontWeight.SemiBold, fontSize = 14.5.sp)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        Icon(
                            imageVector = if (live != null) Icons.Rounded.Wifi else Icons.Rounded.WifiOff,
                            contentDescription = null,
                            tint = if (prox?.scannerOnline == true) Emerald else TextMuted,
                            modifier = Modifier.size(15.dp),
                        )
                        Text(
                            text = when {
                                live == null -> "Awaiting Wi-Fi"
                                prox?.scannerOnline == true -> "UNO Q Scanner Online"
                                else -> "Scanner Offline"
                            },
                            color = if (prox?.scannerOnline == true) Emerald else TextMuted,
                            fontSize = 12.sp,
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    MetricBox(
                        label = "Distance",
                        value = prox?.distanceM?.let { String.format(Locale.US, "%.2f m", it) } ?: "--",
                        accent = if (prox?.inRange == true) Emerald else TextPrimary,
                        modifier = Modifier.weight(1f),
                    )
                    MetricBox(
                        label = "Smooth RSSI",
                        value = prox?.smoothRssi?.let { "${it.toInt()} dBm" } ?: "--",
                        accent = TextPrimary,
                        modifier = Modifier.weight(1f),
                    )
                    MetricBox(
                        label = "Range Limit",
                        value = prox?.maxProximityM?.let { String.format(Locale.US, "%.1f m", it) } ?: "1.5 m",
                        accent = Cobalt,
                        modifier = Modifier.weight(1f),
                    )
                }

                if (prox != null) {
                    val rangeOk = prox.inRange && prox.fresh
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Icon(
                            imageVector = if (rangeOk) Icons.Rounded.CheckCircle else Icons.Rounded.Lock,
                            contentDescription = null,
                            tint = if (rangeOk) Emerald else TextMuted,
                            modifier = Modifier.size(16.dp),
                        )
                        Text(
                            text = "Gate status: ${prox.reason}${prox.authMethod?.let { " ($it)" } ?: ""}",
                            color = if (rangeOk) Emerald else TextMuted,
                            fontSize = 12.sp,
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun StatusBadge(label: String, color: Color) {
    Surface(
        color = color.copy(alpha = 0.16f),
        shape = RoundedCornerShape(999.dp),
    ) {
        Text(
            text = label,
            color = color,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
        )
    }
}

@Composable
private fun MetricBox(
    label: String,
    value: String,
    accent: Color,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = SlateBg,
        shape = RoundedCornerShape(12.dp),
        modifier = modifier,
    ) {
        Column(
            modifier = Modifier.padding(vertical = 10.dp, horizontal = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(text = label, color = TextMuted, fontSize = 11.sp)
            Spacer(Modifier.height(2.dp))
            Text(text = value, color = accent, fontSize = 15.sp, fontWeight = FontWeight.Bold)
        }
    }
}
