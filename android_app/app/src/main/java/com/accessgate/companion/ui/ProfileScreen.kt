package com.accessgate.companion.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.accessgate.companion.ui.components.HoviraButtonStyle
import com.accessgate.companion.ui.components.HoviraExtraRow
import com.accessgate.companion.ui.components.HoviraFactRow
import com.accessgate.companion.ui.components.HoviraGlassCard
import com.accessgate.companion.ui.components.HoviraModalSheetDialog
import com.accessgate.companion.ui.components.HoviraPillButton
import com.accessgate.companion.ui.components.HoviraStatusBadge
import com.accessgate.companion.ui.components.HoviraTextField
import com.accessgate.companion.ui.theme.LocalHoviraPalette

@Composable
fun ProfileScreen(
    uiState: GateUiState,
    onRefresh: () -> Unit,
    onUpdateBaseUrl: (String) -> Unit,
    onClearTlsPin: () -> Unit,
    onUnpair: () -> Unit,
) {
    val pairing = uiState.pairing ?: return
    val p = LocalHoviraPalette.current
    val serverUser = uiState.serverProfile
    val gateSettings = uiState.gateSettings

    var urlDraft by remember(pairing.baseUrl) { mutableStateOf(pairing.baseUrl) }
    var showUnpairConfirm by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 14.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(
            text = "My Access Profile",
            color = p.ink,
            fontSize = 22.sp,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(horizontal = 4.dp),
        )

        // Identity Glass Card (matching Hovira `.me` + `.drawer` hero card)
        HoviraGlassCard {
            Row(
                horizontalArrangement = Arrangement.spacedBy(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(modifier = Modifier.size(66.dp)) {
                    val bmp = uiState.photoBitmap
                    if (bmp != null) {
                        Image(
                            bitmap = bmp.asImageBitmap(),
                            contentDescription = "User portrait",
                            contentScale = ContentScale.Crop,
                            modifier = Modifier
                                .size(66.dp)
                                .clip(CircleShape)
                                .border(1.5.dp, p.line, CircleShape),
                        )
                    } else {
                        val initials = (serverUser?.name ?: pairing.name)
                            .split(" ")
                            .filter { it.isNotBlank() }
                            .take(2)
                            .joinToString("") { it.first().uppercase() }
                            .ifBlank { "U" }
                        Box(
                            modifier = Modifier
                                .size(66.dp)
                                .clip(CircleShape)
                                .background(p.accent.copy(alpha = 0.22f))
                                .border(1.5.dp, p.accent.copy(alpha = 0.4f), CircleShape),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = initials,
                                color = p.accentText,
                                fontSize = 22.sp,
                                fontWeight = FontWeight.Bold,
                            )
                        }
                    }

                    val active = serverUser?.isActive ?: true
                    Box(
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .size(16.dp)
                            .clip(CircleShape)
                            .background(p.solid)
                            .padding(2.5.dp)
                            .clip(CircleShape)
                            .background(if (active) p.accent else p.bad),
                    )
                }

                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(
                        text = serverUser?.name ?: pairing.name,
                        color = p.ink,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        HoviraStatusBadge(
                            label = serverUser?.role ?: pairing.role,
                            color = p.accent,
                            filled = true,
                        )
                        val active = serverUser?.isActive ?: true
                        HoviraStatusBadge(
                            label = if (active) "ACTIVE" else "DISABLED",
                            color = if (active) p.good else p.bad,
                            showDot = true,
                        )
                    }
                    Text(
                        text = "User ID #${pairing.userId} · ${serverUser?.sampleCount ?: "-"} face sample(s)",
                        color = p.muted,
                        fontSize = 12.sp,
                    )
                }
            }
        }

        if (uiState.profileError != null) {
            HoviraGlassCard(
                radius = 18.dp,
                containerColor = p.warn.copy(alpha = 0.14f),
                borderColor = p.warn.copy(alpha = 0.4f),
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.WarningAmber,
                        contentDescription = null,
                        tint = p.warn,
                        modifier = Modifier.size(18.dp),
                    )
                    Text(
                        text = uiState.profileError,
                        color = p.ink,
                        fontSize = 12.5.sp,
                    )
                }
            }
        }

        // BLE Credentials & Gate Policy (matching Hovira `.drawer` `<dl class="facts">` hairline rows)
        HoviraGlassCard {
            Text(
                text = "Key & Gate Configuration",
                color = p.ink,
                fontWeight = FontWeight.SemiBold,
                fontSize = 16.sp,
                modifier = Modifier.padding(bottom = 6.dp),
            )
            HoviraFactRow(
                label = "Calibrated 1m RSSI",
                value = "${(serverUser?.txPower1m ?: pairing.txPower1m).toInt()} dBm",
            )
            HoviraFactRow(
                label = "Static Token",
                value = serverUser?.bleToken ?: pairing.token.ifBlank { "-" },
                mono = true,
            )
            HoviraFactRow(
                label = "Service UUID",
                value = pairing.uuid,
                mono = true,
            )
            HoviraFactRow(
                label = "Enrolled Since",
                value = TimeUtils.formatServerTimestamp(serverUser?.createdAt),
                showDivider = gateSettings != null,
            )
            if (gateSettings != null) {
                HoviraFactRow(
                    label = "BLE 2FA Required",
                    value = if (gateSettings.bleRequired) "Enabled" else "Off",
                )
                HoviraFactRow(
                    label = "Strict Dynamic HMAC",
                    value = if (gateSettings.bleStrictDynamic) "Strict (App Only)" else "Compatible",
                )
                HoviraFactRow(
                    label = "Proximity Threshold",
                    value = "${gateSettings.maxProximityM} m",
                )
                HoviraFactRow(
                    label = "Unlock Duration",
                    value = "${gateSettings.unlockDurationMs / 1000.0} s",
                    showDivider = false,
                )
            }
        }

        // Gate Connection Card with Pill Buttons
        HoviraGlassCard {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(
                    text = "UNO Q LAN Endpoint",
                    color = p.ink,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 16.sp,
                )
                HoviraTextField(
                    value = urlDraft,
                    onValueChange = { urlDraft = it },
                    label = "Gate Base URL",
                    placeholder = "https://192.168.1.42:7000",
                    singleLine = true,
                )
                if (uiState.baseUrlMessage != null) {
                    Text(
                        text = uiState.baseUrlMessage,
                        color = p.accentText,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    HoviraPillButton(
                        text = "Save & Sync",
                        onClick = { onUpdateBaseUrl(urlDraft) },
                        style = HoviraButtonStyle.PRIMARY,
                        height = 42.dp,
                        modifier = Modifier.weight(1f),
                    )
                    HoviraPillButton(
                        text = "Reset TLS Pin",
                        onClick = onClearTlsPin,
                        style = HoviraButtonStyle.SECONDARY,
                        height = 42.dp,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }

        // Unpair Danger Zone (`HoviraExtraRow` action item)
        HoviraExtraRow(
            title = "Unpair Phone & Wipe Secret Key",
            subtitle = "Erase encrypted HMAC key from Android Keystore",
            icon = Icons.Rounded.DeleteOutline,
            iconTint = p.bad,
            onClick = { showUnpairConfirm = true },
        ) {
            Icon(
                imageVector = Icons.Rounded.ChevronRight,
                contentDescription = null,
                tint = p.muted,
                modifier = Modifier.size(20.dp),
            )
        }
    }

    if (showUnpairConfirm) {
        HoviraModalSheetDialog(
            title = "Unpair Companion Phone?",
            body = "This erases your encrypted HMAC secret key from this phone. You will need to scan a new Pairing QR from UNO Q Personnel to re-register.",
            confirmText = "Unpair & Wipe",
            dismissText = "Cancel",
            confirmDanger = true,
            onConfirm = {
                showUnpairConfirm = false
                onUnpair()
            },
            onDismiss = { showUnpairConfirm = false },
        )
    }
}
