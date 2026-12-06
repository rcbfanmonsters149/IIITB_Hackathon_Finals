package com.accessgate.companion.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.accessgate.companion.ui.theme.Amber
import com.accessgate.companion.ui.theme.Cobalt
import com.accessgate.companion.ui.theme.Crimson
import com.accessgate.companion.ui.theme.Emerald
import com.accessgate.companion.ui.theme.SlateBg
import com.accessgate.companion.ui.theme.SlateCard
import com.accessgate.companion.ui.theme.TextMuted
import com.accessgate.companion.ui.theme.TextPrimary

@Composable
fun ProfileScreen(
    uiState: GateUiState,
    onRefresh: () -> Unit,
    onUpdateBaseUrl: (String) -> Unit,
    onClearTlsPin: () -> Unit,
    onUnpair: () -> Unit,
) {
    val pairing = uiState.pairing ?: return
    val serverUser = uiState.serverProfile
    val gateSettings = uiState.gateSettings

    var urlDraft by remember(pairing.baseUrl) { mutableStateOf(pairing.baseUrl) }
    var showUnpairConfirm by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(SlateBg)
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("My Access Profile", color = TextPrimary, fontSize = 20.sp, fontWeight = FontWeight.Bold)
            IconButton(onClick = onRefresh, enabled = !uiState.profileLoading) {
                if (uiState.profileLoading) {
                    CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = Cobalt)
                } else {
                    Icon(Icons.Rounded.Refresh, contentDescription = "Refresh Profile", tint = Cobalt)
                }
            }
        }

        // Identity Card
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                modifier = Modifier.padding(16.dp),
                horizontalArrangement = Arrangement.spacedBy(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                val bmp = uiState.photoBitmap
                if (bmp != null) {
                    Image(
                        bitmap = bmp.asImageBitmap(),
                        contentDescription = "User portrait",
                        contentScale = ContentScale.Crop,
                        modifier = Modifier
                            .size(68.dp)
                            .clip(CircleShape),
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
                            .size(68.dp)
                            .clip(CircleShape)
                            .background(Cobalt.copy(alpha = 0.25f)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(initials, color = Cobalt, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    }
                }

                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = serverUser?.name ?: pairing.name,
                        color = TextPrimary,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        StatusBadge(label = serverUser?.role ?: pairing.role, color = Cobalt)
                        val active = serverUser?.isActive ?: true
                        StatusBadge(
                            label = if (active) "ACTIVE" else "DISABLED",
                            color = if (active) Emerald else Crimson,
                        )
                    }
                    Text(
                        text = "User ID #${pairing.userId} • ${serverUser?.sampleCount ?: "-"} face sample(s)",
                        color = TextMuted,
                        fontSize = 12.sp,
                    )
                }
            }
        }

        if (uiState.profileError != null) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Amber.copy(alpha = 0.14f)),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(modifier = Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.WarningAmber, contentDescription = null, tint = Amber, modifier = Modifier.size(18.dp))
                    Text(text = uiState.profileError, color = TextPrimary, fontSize = 12.5.sp)
                }
            }
        }

        // BLE Credentials & Gate Policy
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Key & Gate Configuration", color = TextPrimary, fontWeight = FontWeight.SemiBold, fontSize = 14.5.sp)
                ProfileRow("Calibrated 1m RSSI", "${(serverUser?.txPower1m ?: pairing.txPower1m).toInt()} dBm")
                ProfileRow("Static Token", serverUser?.bleToken ?: pairing.token.ifBlank { "-" }, mono = true)
                ProfileRow("Service UUID", pairing.uuid, mono = true)
                ProfileRow("Enrolled Since", TimeUtils.formatServerTimestamp(serverUser?.createdAt))
                if (gateSettings != null) {
                    ProfileRow("BLE 2FA Required", if (gateSettings.bleRequired) "Enabled" else "Off")
                    ProfileRow(
                        "Strict Dynamic HMAC",
                        if (gateSettings.bleStrictDynamic) "Strict (App Only)" else "Compatible",
                    )
                    ProfileRow("Proximity Threshold", "${gateSettings.maxProximityM} m")
                    ProfileRow("Unlock Duration", "${gateSettings.unlockDurationMs / 1000.0} s")
                }
            }
        }

        // Gate Connection Card
        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("UNO Q LAN Endpoint", color = TextPrimary, fontWeight = FontWeight.SemiBold, fontSize = 14.5.sp)
                OutlinedTextField(
                    value = urlDraft,
                    onValueChange = { urlDraft = it },
                    label = { Text("Gate Base URL") },
                    placeholder = { Text("https://192.168.1.42:7000") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                if (uiState.baseUrlMessage != null) {
                    Text(text = uiState.baseUrlMessage, color = Cobalt, fontSize = 12.sp)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    Button(
                        onClick = { onUpdateBaseUrl(urlDraft) },
                        colors = ButtonDefaults.buttonColors(containerColor = Cobalt),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Save & Sync")
                    }
                    OutlinedButton(
                        onClick = onClearTlsPin,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Reset TLS Pin", color = TextMuted)
                    }
                }
            }
        }

        // Unpair Danger Zone
        OutlinedButton(
            onClick = { showUnpairConfirm = true },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Icon(Icons.Rounded.DeleteOutline, contentDescription = null, tint = Crimson, modifier = Modifier.size(18.dp))
            Spacer(Modifier.size(8.dp))
            Text("Unpair Phone & Wipe Secret Key", color = Crimson, fontWeight = FontWeight.SemiBold)
        }
    }

    if (showUnpairConfirm) {
        AlertDialog(
            onDismissRequest = { showUnpairConfirm = false },
            title = { Text("Unpair Companion Phone?") },
            text = {
                Text(
                    "This erases your encrypted HMAC secret key from this phone. You will need to scan a new Pairing QR from UNO Q Personnel to re-register."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        showUnpairConfirm = false
                        onUnpair()
                    },
                ) {
                    Text("Unpair & Wipe", color = Crimson, fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showUnpairConfirm = false }) {
                    Text("Cancel")
                }
            },
        )
    }
}

@Composable
private fun ProfileRow(label: String, value: String, mono: Boolean = false) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = label, color = TextMuted, fontSize = 12.5.sp)
        Text(
            text = value,
            color = TextPrimary,
            fontSize = if (mono) 11.5.sp else 12.5.sp,
            fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
            fontWeight = FontWeight.Medium,
        )
    }
}
