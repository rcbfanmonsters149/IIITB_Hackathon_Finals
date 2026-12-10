package com.accessgate.companion.ui

import android.content.Context
import android.content.ContextWrapper
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.BluetoothDisabled
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Fingerprint
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.LockOpen
import androidx.compose.material.icons.rounded.MyLocation
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material.icons.rounded.WifiOff
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.fragment.app.FragmentActivity
import com.accessgate.companion.ble.BleAdvertiserManager
import com.accessgate.companion.ble.BleBroadcastStatus
import com.accessgate.companion.security.BiometricGateAuthenticator
import com.accessgate.companion.ui.components.HoviraButtonStyle
import com.accessgate.companion.ui.components.HoviraExtraRow
import com.accessgate.companion.ui.components.HoviraGlassCard
import com.accessgate.companion.ui.components.HoviraHeroTile
import com.accessgate.companion.ui.components.HoviraMiniTile
import com.accessgate.companion.ui.components.HoviraPillButton
import com.accessgate.companion.ui.components.HoviraStatusBadge
import com.accessgate.companion.ui.components.HoviraSwitch
import com.accessgate.companion.ui.components.HoviraTileFoot
import com.accessgate.companion.ui.theme.LocalHoviraPalette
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
    val p = LocalHoviraPalette.current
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
    val isActive = uiState.isBroadcasting
    val isBleError = uiState.bleStatus is BleBroadcastStatus.Error

    val progress = if (isActive && uiState.countdownTotalMs > 0L) {
        (uiState.remainingMs.toFloat() / uiState.countdownTotalMs.toFloat()).coerceIn(0f, 1f)
    } else if (unlocked) {
        val total = (live?.doorCountdown?.totalMs ?: 5000L).coerceAtLeast(1L)
        val rem = (live?.doorCountdown?.remainingMs ?: total).coerceIn(0L, total)
        (rem.toFloat() / total.toFloat()).coerceIn(0f, 1f)
    } else {
        0f
    }

    val statusLine = when (val bs = uiState.bleStatus) {
        is BleBroadcastStatus.Active -> bs.authLabel
        is BleBroadcastStatus.Starting -> "Starting BLE advertiser..."
        is BleBroadcastStatus.Error -> bs.message
        BleBroadcastStatus.Idle -> "Biometric confirmation starts a 15-second rotating BLE broadcast"
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 14.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Hero Gate Key Card — adapts between Glass (Standby), Cobalt (Key Active), and Mint Green (Door Unlocked)
        when {
            unlocked -> {
                val ink = p.tileGreenInk
                val doorLeft = live?.doorCountdown?.remainingMs ?: 0L
                val footerText = if (doorLeft > 0L) {
                    String.format(Locale.US, "Relay open for %.1fs remaining", doorLeft / 1000.0)
                } else {
                    "Entry verified by face + BLE proximity"
                }

                HoviraHeroTile(backgroundColor = p.tileGreen) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                text = "Gate Unlocked!",
                                color = ink,
                                fontSize = 18.sp,
                                fontWeight = FontWeight.Bold,
                            )
                            Text(
                                text = "${pairing.role} · Key #${pairing.userId}",
                                color = ink.copy(alpha = 0.72f),
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.Medium,
                            )
                        }
                        HoviraSwitch(
                            checked = true,
                            onCheckedChange = { onStopKey() },
                            onColoredTile = true,
                        )
                    }

                    Spacer(Modifier.height(18.dp))

                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .size(164.dp)
                            .align(Alignment.CenterHorizontally),
                    ) {
                        Canvas(modifier = Modifier.fillMaxSize()) {
                            val stroke = 10.dp.toPx()
                            drawArc(
                                color = ink.copy(alpha = 0.16f),
                                startAngle = -90f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                            drawArc(
                                color = ink,
                                startAngle = -90f,
                                sweepAngle = (if (progress > 0f) progress else 1f) * 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                        }
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(
                                imageVector = Icons.Rounded.LockOpen,
                                contentDescription = null,
                                tint = ink,
                                modifier = Modifier.size(30.dp),
                            )
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = if (doorLeft > 0L) {
                                    String.format(Locale.US, "%.1fs", doorLeft / 1000.0)
                                } else {
                                    "OPEN"
                                },
                                color = ink,
                                fontSize = 30.sp,
                                fontWeight = FontWeight.Bold,
                                style = TextStyle(fontFeatureSettings = "tnum", letterSpacing = (-1).sp),
                            )
                            Text(
                                text = "ACCESS GRANTED",
                                color = ink.copy(alpha = 0.72f),
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 0.6.sp,
                            )
                        }
                    }

                    Spacer(Modifier.height(16.dp))

                    HoviraTileFoot(backgroundColor = Color(0x47FFFFFF)) {
                        if (isActive) {
                            Text(
                                text = footerText,
                                color = ink,
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                style = TextStyle(fontFeatureSettings = "tnum"),
                                modifier = Modifier.weight(1f),
                            )
                        } else {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                modifier = Modifier
                                    .weight(1f)
                                    .clip(CircleShape)
                                    .clickable { requestUnlockFlow() }
                                    .padding(vertical = 4.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.Refresh,
                                    contentDescription = null,
                                    tint = ink,
                                    modifier = Modifier.size(16.dp),
                                )
                                Text(
                                    text = "Unlock again (15s)",
                                    color = ink,
                                    fontSize = 13.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                            }
                        }
                        Box(
                            modifier = Modifier
                                .size(34.dp)
                                .clip(CircleShape)
                                .background(Color(0x24000000))
                                .clickable { onStopKey() },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Close,
                                contentDescription = if (isActive) "Stop Key" else "Reset",
                                tint = ink,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    }
                }
            }

            isActive -> {
                val ink = p.onAccent
                HoviraHeroTile(backgroundColor = p.accent) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                text = "Gate Key Active",
                                color = ink,
                                fontSize = 18.sp,
                                fontWeight = FontWeight.Bold,
                            )
                            Text(
                                text = "${pairing.role} · Key #${pairing.userId}",
                                color = ink.copy(alpha = 0.78f),
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.Medium,
                            )
                        }
                        HoviraSwitch(
                            checked = true,
                            onCheckedChange = { onStopKey() },
                            onColoredTile = true,
                        )
                    }

                    Spacer(Modifier.height(18.dp))

                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .size(182.dp)
                            .align(Alignment.CenterHorizontally),
                    ) {
                        Canvas(modifier = Modifier.fillMaxSize()) {
                            val stroke = 11.dp.toPx()
                            drawArc(
                                color = ink.copy(alpha = 0.22f),
                                startAngle = -90f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                            drawArc(
                                color = ink,
                                startAngle = -90f,
                                sweepAngle = progress * 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                        }
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(
                                text = String.format(Locale.US, "%.1fs", uiState.remainingMs / 1000.0),
                                color = ink,
                                fontSize = 42.sp,
                                fontWeight = FontWeight.SemiBold,
                                style = TextStyle(fontFeatureSettings = "tnum", letterSpacing = (-1.5).sp),
                            )
                            Text(
                                text = "BLE WINDOW ACTIVE",
                                color = ink.copy(alpha = 0.85f),
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 0.8.sp,
                            )
                        }
                    }

                    Spacer(Modifier.height(12.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = if (isBleError) Icons.Rounded.BluetoothDisabled else Icons.Rounded.Bluetooth,
                            contentDescription = null,
                            tint = ink,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.size(6.dp))
                        Text(
                            text = statusLine,
                            color = ink.copy(alpha = 0.9f),
                            fontSize = 12.5.sp,
                            fontWeight = FontWeight.Medium,
                            textAlign = TextAlign.Center,
                        )
                    }

                    if (uiState.offlineModeNote != null) {
                        Spacer(Modifier.height(6.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.Center,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.WifiOff,
                                contentDescription = null,
                                tint = p.tileAmber,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(Modifier.size(6.dp))
                            Text(
                                text = uiState.offlineModeNote,
                                color = p.tileAmber,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }

                    Spacer(Modifier.height(16.dp))

                    // Frosted capsule footer matching Hovira's `.tile__foot`
                    HoviraTileFoot(backgroundColor = Color(0x38FFFFFF)) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier
                                .weight(1f)
                                .clip(CircleShape)
                                .clickable { requestUnlockFlow() }
                                .padding(vertical = 4.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Refresh,
                                contentDescription = null,
                                tint = ink,
                                modifier = Modifier.size(16.dp),
                            )
                            Text(
                                text = "Re-verify 15s window",
                                color = ink,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                        Box(
                            modifier = Modifier
                                .clip(CircleShape)
                                .background(Color(0xB3000000))
                                .clickable { onStopKey() }
                                .padding(horizontal = 14.dp, vertical = 8.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = "Stop",
                                color = Color.White,
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.Bold,
                            )
                        }
                    }
                }
            }

            else -> {
                HoviraGlassCard {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                text = "Gate Key",
                                color = p.ink,
                                fontSize = 17.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                            Text(
                                text = "${pairing.role} · Key #${pairing.userId}",
                                color = p.muted,
                                fontSize = 12.5.sp,
                            )
                        }
                        HoviraSwitch(
                            checked = false,
                            onCheckedChange = { requestUnlockFlow() },
                        )
                    }

                    Spacer(Modifier.height(18.dp))

                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .size(182.dp)
                            .align(Alignment.CenterHorizontally)
                            .clip(CircleShape)
                            .background(p.well),
                    ) {
                        Canvas(modifier = Modifier.fillMaxSize()) {
                            val stroke = 11.dp.toPx()
                            drawArc(
                                color = p.line,
                                startAngle = -90f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = Stroke(width = stroke, cap = StrokeCap.Round),
                            )
                        }
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(
                                imageVector = Icons.Rounded.Lock,
                                contentDescription = null,
                                tint = p.muted,
                                modifier = Modifier.size(38.dp),
                            )
                            Spacer(Modifier.height(6.dp))
                            Text(
                                text = "15s KEY LOCKED",
                                color = p.muted,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 0.8.sp,
                            )
                        }
                    }

                    Spacer(Modifier.height(14.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.BluetoothDisabled,
                            contentDescription = null,
                            tint = if (isBleError) p.bad else p.muted,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.size(6.dp))
                        Text(
                            text = statusLine,
                            color = if (isBleError) p.bad else p.muted,
                            fontSize = 12.5.sp,
                            textAlign = TextAlign.Center,
                        )
                    }

                    if (uiState.biometricError != null) {
                        Spacer(Modifier.height(12.dp))
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(14.dp))
                                .background(p.bad.copy(alpha = 0.16f))
                                .padding(12.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.ErrorOutline,
                                contentDescription = null,
                                tint = p.bad,
                                modifier = Modifier.size(18.dp),
                            )
                            Text(
                                text = uiState.biometricError,
                                color = p.ink,
                                fontSize = 12.5.sp,
                            )
                        }
                    }

                    Spacer(Modifier.height(16.dp))

                    HoviraPillButton(
                        text = "Verify & Unlock Key (15s)",
                        onClick = { requestUnlockFlow() },
                        style = HoviraButtonStyle.PRIMARY,
                        height = 52.dp,
                        icon = Icons.Rounded.Fingerprint,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
        }

        // Live Gate Proximity 2-column Bento Mini Tiles (`.mini` from Hovira `/home/kitchen`)
        val rangeLimitText = prox?.maxProximityM?.let {
            String.format(Locale.US, "Limit %.1fm", it)
        } ?: "Limit 1.5m"
        val distValueText = prox?.distanceM?.let {
            String.format(Locale.US, "%.2f m", it)
        } ?: "--"
        val rssiValueText = prox?.smoothRssi?.let { "${it.toInt()} dBm" } ?: "--"
        val scannerSubText = when {
            live == null -> "Awaiting Wi-Fi"
            prox?.scannerOnline == true -> "Scanner Online"
            else -> "Scanner Offline"
        }
        val inRangeFresh = prox != null && prox.inRange && prox.fresh

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            HoviraMiniTile(
                title = "Distance",
                valueText = distValueText,
                subtitle = rangeLimitText,
                icon = Icons.Rounded.MyLocation,
                active = inRangeFresh,
                modifier = Modifier.weight(1f),
            )
            HoviraMiniTile(
                title = "Smooth RSSI",
                valueText = rssiValueText,
                subtitle = scannerSubText,
                icon = if (live != null) Icons.Rounded.Wifi else Icons.Rounded.WifiOff,
                active = false,
                modifier = Modifier.weight(1f),
            )
        }

        // Compact `.extra` Gate Status Bar
        HoviraExtraRow(
            title = "Gate Proximity Status",
            subtitle = if (prox != null) {
                "${prox.reason}${prox.authMethod?.let { " ($it)" } ?: ""}"
            } else {
                "Waiting for UNO Q scanner telemetry"
            },
            icon = if (inRangeFresh) Icons.Rounded.CheckCircle else Icons.Rounded.Lock,
            iconTint = if (inRangeFresh) p.good else p.muted,
        ) {
            HoviraStatusBadge(
                label = when {
                    unlocked -> "OPEN"
                    inRangeFresh -> "IN RANGE"
                    isActive -> "ACTIVE"
                    else -> "STANDBY"
                },
                color = when {
                    unlocked || inRangeFresh -> p.good
                    isActive -> p.accentText
                    else -> p.muted
                },
                showDot = unlocked || inRangeFresh || isActive,
            )
        }
    }
}
