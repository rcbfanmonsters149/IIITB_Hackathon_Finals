package com.accessgate.companion.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.QrCodeScanner
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.accessgate.companion.ui.components.HoviraButtonStyle
import com.accessgate.companion.ui.components.HoviraGlassCard
import com.accessgate.companion.ui.components.HoviraPillButton
import com.accessgate.companion.ui.components.HoviraSegmentedControl
import com.accessgate.companion.ui.components.HoviraTextField
import com.accessgate.companion.ui.components.HoviraTopBar
import com.accessgate.companion.ui.theme.LocalHoviraPalette

@Composable
fun OnboardingScreen(
    uiState: GateUiState,
    onSubmitPairingJson: (rawJson: String, baseUrlOverride: String?) -> Unit,
    onClearError: () -> Unit,
    onToggleTheme: () -> Unit = {},
) {
    val context = LocalContext.current
    val p = LocalHoviraPalette.current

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
            .navigationBarsPadding(),
    ) {
        HoviraTopBar(
            title = "Register Phone Key",
            subtitle = "One-time QR hardware pairing",
            isLive = false,
            isDarkTheme = uiState.isDarkTheme,
            onToggleTheme = onToggleTheme,
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            HoviraSegmentedControl(
                options = listOf(
                    true to "Scan Pairing QR",
                    false to "Paste Pairing JSON",
                ),
                selected = scanMode,
                onSelect = { wantScan ->
                    if (wantScan) scannerError = null
                    onClearError()
                    scanMode = wantScan
                },
            )

            if (scanMode) {
                if (hasCameraPerm) {
                    QrScannerView(
                        paused = uiState.onboardingBusy,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(310.dp),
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
                    HoviraGlassCard {
                        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(40.dp)
                                        .clip(CircleShape)
                                        .background(p.card2),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        imageVector = Icons.Rounded.QrCodeScanner,
                                        contentDescription = null,
                                        tint = p.accentText,
                                        modifier = Modifier.size(20.dp),
                                    )
                                }
                                Text(
                                    text = "Camera permission needed to scan your UNO Q Pairing QR.",
                                    color = p.ink,
                                    fontSize = 14.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                            }
                            HoviraPillButton(
                                text = "Grant Camera Permission",
                                onClick = { camPermLauncher.launch(Manifest.permission.CAMERA) },
                                style = HoviraButtonStyle.PRIMARY,
                            )
                        }
                    }
                }
            } else {
                HoviraGlassCard {
                    HoviraTextField(
                        value = pastedJson,
                        onValueChange = {
                            pastedJson = it
                            onClearError()
                        },
                        label = "Pairing JSON from UNO Q Personnel -> BLE -> Show Pairing QR",
                        placeholder = "{\"v\":1,\"user_id\":1,\"name\":\"...\",\"secret\":\"...\"}",
                        singleLine = false,
                        minLines = 4,
                        maxLines = 7,
                        monospace = true,
                    )
                }
            }

            HoviraGlassCard {
                HoviraTextField(
                    value = baseUrlOverride,
                    onValueChange = { baseUrlOverride = it },
                    label = "Optional Gate URL Override (leave blank to use QR value)",
                    placeholder = "https://192.168.1.42:7000",
                    singleLine = true,
                )
            }

            val errMsg = uiState.onboardingError ?: scannerError
            if (errMsg != null) {
                HoviraGlassCard(
                    radius = 18.dp,
                    containerColor = p.bad.copy(alpha = 0.16f),
                    borderColor = p.bad.copy(alpha = 0.45f),
                ) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ErrorOutline,
                            contentDescription = null,
                            tint = p.bad,
                            modifier = Modifier.size(20.dp),
                        )
                        Text(
                            text = errMsg,
                            color = p.ink,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Medium,
                        )
                    }
                }
            }

            if (!scanMode || pastedJson.isNotBlank()) {
                HoviraPillButton(
                    text = if (uiState.onboardingBusy) "Verifying Pairing..." else "Activate Companion Phone Key",
                    onClick = { onSubmitPairingJson(pastedJson, baseUrlOverride.ifBlank { null }) },
                    enabled = pastedJson.isNotBlank(),
                    loading = uiState.onboardingBusy,
                    height = 52.dp,
                    icon = Icons.Rounded.Key,
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            HoviraGlassCard {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = "How First-Time Setup Works",
                        color = p.ink,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    SetupStepRow(
                        step = "1",
                        text = "Open UNO Q Dashboard -> Personnel -> click BLE on your user -> Show Pairing QR.",
                    )
                    SetupStepRow(
                        step = "2",
                        text = "Scan once with this app. Your secret key is saved inside Android Keystore hardware encryption.",
                    )
                    SetupStepRow(
                        step = "3",
                        text = "Every time you enter, toggle or tap Verify & Unlock Key for a 15-second rotating BLE countdown.",
                    )
                }
            }
        }
    }
}

@Composable
private fun SetupStepRow(step: String, text: String) {
    val p = LocalHoviraPalette.current
    Row(
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Box(
            modifier = Modifier
                .size(22.dp)
                .clip(CircleShape)
                .background(p.accent.copy(alpha = 0.2f)),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = step,
                color = p.accentText,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Bold,
            )
        }
        Text(
            text = text,
            color = p.muted,
            fontSize = 12.5.sp,
            lineHeight = 18.sp,
            modifier = Modifier.weight(1f),
        )
    }
}
