package com.accessgate.companion.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.QrCodeScanner
import androidx.compose.material.icons.rounded.Security
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.accessgate.companion.ui.theme.Cobalt
import com.accessgate.companion.ui.theme.Crimson
import com.accessgate.companion.ui.theme.Emerald
import com.accessgate.companion.ui.theme.SlateBg
import com.accessgate.companion.ui.theme.SlateCard
import com.accessgate.companion.ui.theme.TextMuted
import com.accessgate.companion.ui.theme.TextPrimary

@Composable
fun OnboardingScreen(
    uiState: GateUiState,
    onSubmitPairingJson: (rawJson: String, baseUrlOverride: String?) -> Unit,
    onClearError: () -> Unit,
) {
    val context = LocalContext.current
    var scanMode by remember { mutableStateOf(true) }
    var pastedJson by remember { mutableStateOf("") }
    var baseUrlOverride by remember { mutableStateOf("") }
    var scannerError by remember { mutableStateOf<String?>(null) }

    var hasCameraPerm by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) ==
                PackageManager.PERMISSION_GRANTED
        )
    }

    val camPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        hasCameraPerm = granted
        if (!granted) {
            scanMode = false
        }
    }

    LaunchedEffect(scanMode) {
        if (scanMode && !hasCameraPerm) {
            camPermLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(SlateBg)
            .systemBarsPadding()
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.Security,
                contentDescription = null,
                tint = Emerald,
                modifier = Modifier.size(34.dp),
            )
            Column {
                Text(
                    text = "Register Phone Key",
                    color = TextPrimary,
                    fontSize = 22.sp,
                    fontWeight = FontWeight.Bold,
                )
                Text(
                    text = "One-time QR pairing binds your hardware key & HMAC secret",
                    color = TextMuted,
                    fontSize = 13.sp,
                )
            }
        }

        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            FilterChip(
                selected = scanMode,
                onClick = {
                    scannerError = null
                    onClearError()
                    scanMode = true
                },
                label = { Text("Scan Pairing QR") },
                leadingIcon = {
                    Icon(Icons.Rounded.QrCodeScanner, contentDescription = null, modifier = Modifier.size(18.dp))
                },
            )
            FilterChip(
                selected = !scanMode,
                onClick = {
                    onClearError()
                    scanMode = false
                },
                label = { Text("Paste Pairing JSON") },
                leadingIcon = {
                    Icon(Icons.Rounded.Edit, contentDescription = null, modifier = Modifier.size(18.dp))
                },
            )
        }

        if (scanMode) {
            if (hasCameraPerm) {
                QrScannerView(
                    paused = uiState.onboardingBusy,
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(330.dp),
                    onQrDetected = { raw ->
                        pastedJson = raw
                        onSubmitPairingJson(raw, baseUrlOverride.ifBlank { null })
                    },
                    onScannerError = { err ->
                        scannerError = err
                        scanMode = false
                    },
                )
            } else {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SlateCard),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(18.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Text(
                            text = "Camera permission needed to scan your UNO Q Pairing QR.",
                            color = TextPrimary,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Button(onClick = { camPermLauncher.launch(Manifest.permission.CAMERA) }) {
                            Text("Grant Camera Permission")
                        }
                    }
                }
            }
        } else {
            OutlinedTextField(
                value = pastedJson,
                onValueChange = {
                    pastedJson = it
                    onClearError()
                },
                label = { Text("Pairing JSON from UNO Q Personnel -> BLE -> Show Pairing QR") },
                placeholder = { Text("{\"v\":1,\"user_id\":1,\"name\":\"...\",\"secret\":\"...\"}") },
                minLines = 4,
                maxLines = 7,
                modifier = Modifier.fillMaxWidth(),
            )
        }

        OutlinedTextField(
            value = baseUrlOverride,
            onValueChange = { baseUrlOverride = it },
            label = { Text("Optional Gate URL Override (leave blank to use QR value)") },
            placeholder = { Text("https://192.168.1.42:7000") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )

        val errMsg = uiState.onboardingError ?: scannerError
        if (errMsg != null) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Crimson.copy(alpha = 0.16f)),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Rounded.ErrorOutline, contentDescription = null, tint = Crimson)
                    Text(text = errMsg, color = TextPrimary, fontSize = 13.sp)
                }
            }
        }

        if (!scanMode || pastedJson.isNotBlank()) {
            Button(
                onClick = { onSubmitPairingJson(pastedJson, baseUrlOverride.ifBlank { null }) },
                enabled = !uiState.onboardingBusy && pastedJson.isNotBlank(),
                colors = ButtonDefaults.buttonColors(containerColor = Cobalt),
                modifier = Modifier
                    .fillMaxWidth()
                    .height(50.dp),
            ) {
                if (uiState.onboardingBusy) {
                    CircularProgressIndicator(
                        color = TextPrimary,
                        strokeWidth = 2.dp,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(Modifier.size(10.dp))
                    Text("Verifying Pairing...")
                } else {
                    Text("Activate Companion Phone Key", fontWeight = FontWeight.SemiBold)
                }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = SlateCard),
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("How First-Time Setup Works", color = TextPrimary, fontWeight = FontWeight.SemiBold)
                Text(
                    text = "1. Open UNO Q Dashboard -> Personnel -> click BLE on your user -> Show Pairing QR.\n" +
                        "2. Scan once with this app. Your secret key is saved inside Android Keystore hardware encryption.\n" +
                        "3. Every time you enter, tap Verify & Unlock Key for a 15-second rotating BLE countdown.",
                    color = TextMuted,
                    fontSize = 12.5.sp,
                    lineHeight = 18.sp,
                )
            }
        }
    }
}
