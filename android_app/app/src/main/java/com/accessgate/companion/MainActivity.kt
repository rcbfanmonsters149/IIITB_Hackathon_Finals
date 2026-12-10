package com.accessgate.companion

import android.graphics.Color as AndroidColor
import android.os.Bundle
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.accessgate.companion.ui.GateKeyScreen
import com.accessgate.companion.ui.GateViewModel
import com.accessgate.companion.ui.LogsScreen
import com.accessgate.companion.ui.MainTab
import com.accessgate.companion.ui.OnboardingScreen
import com.accessgate.companion.ui.ProfileScreen
import com.accessgate.companion.ui.components.HoviraFloatingTabBar
import com.accessgate.companion.ui.components.HoviraTabItem
import com.accessgate.companion.ui.components.HoviraToastPill
import com.accessgate.companion.ui.components.HoviraTopBar
import com.accessgate.companion.ui.theme.AccessGateTheme
import com.accessgate.companion.ui.theme.HoviraBackdrop
import kotlinx.coroutines.delay

class MainActivity : FragmentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(AndroidColor.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(AndroidColor.TRANSPARENT),
        )
        setContent {
            val vm: GateViewModel = viewModel()
            val uiState by vm.uiState.collectAsStateWithLifecycle()

            LaunchedEffect(uiState.isDarkTheme) {
                if (uiState.isDarkTheme) {
                    enableEdgeToEdge(
                        statusBarStyle = SystemBarStyle.dark(AndroidColor.TRANSPARENT),
                        navigationBarStyle = SystemBarStyle.dark(AndroidColor.TRANSPARENT),
                    )
                } else {
                    enableEdgeToEdge(
                        statusBarStyle = SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT),
                        navigationBarStyle = SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT),
                    )
                }
            }

            LaunchedEffect(uiState.toastMessage) {
                if (uiState.toastMessage != null) {
                    delay(3000L)
                    vm.dismissToast()
                }
            }

            AccessGateTheme(darkTheme = uiState.isDarkTheme) {
                HoviraBackdrop {
                    val pairing = uiState.pairing
                    if (pairing == null) {
                        OnboardingScreen(
                            uiState = uiState,
                            onSubmitPairingJson = vm::pairFromJson,
                            onClearError = vm::clearOnboardingError,
                            onToggleTheme = vm::toggleTheme,
                        )
                    } else {
                        val unlocked = uiState.doorUnlockedConfirmed ||
                            (uiState.liveStatus?.doorCountdown?.active == true)
                        val topSubtitle = when {
                            unlocked -> "Door unlocked · Key #${pairing.userId}"
                            uiState.isBroadcasting -> "BLE key active · Key #${pairing.userId}"
                            uiState.liveStatus?.proximity?.scannerOnline == true -> "UNO Q online · Key #${pairing.userId}"
                            else -> "${pairing.role} · Key #${pairing.userId}"
                        }
                        val isRefreshing = when (uiState.selectedTab) {
                            MainTab.GATE_KEY -> false
                            MainTab.PROFILE -> uiState.profileLoading
                            MainTab.LOGS -> uiState.logsLoading
                        }
                        val onTopRefresh: () -> Unit = when (uiState.selectedTab) {
                            MainTab.GATE_KEY -> vm::refreshAllData
                            MainTab.PROFILE -> vm::refreshProfile
                            MainTab.LOGS -> vm::refreshLogs
                        }

                        val tabItems = listOf(
                            HoviraTabItem(
                                id = MainTab.GATE_KEY,
                                label = "Gate Key",
                                icon = Icons.Rounded.Key,
                                showLiveDot = uiState.isBroadcasting || unlocked,
                            ),
                            HoviraTabItem(
                                id = MainTab.PROFILE,
                                label = "Profile",
                                icon = Icons.Rounded.Person,
                            ),
                            HoviraTabItem(
                                id = MainTab.LOGS,
                                label = "Logs",
                                icon = Icons.Rounded.History,
                            ),
                        )

                        Scaffold(
                            containerColor = Color.Transparent,
                            topBar = {
                                HoviraTopBar(
                                    title = pairing.name,
                                    subtitle = topSubtitle,
                                    isLive = uiState.isBroadcasting || unlocked,
                                    isDarkTheme = uiState.isDarkTheme,
                                    onToggleTheme = vm::toggleTheme,
                                    onRefresh = onTopRefresh,
                                    isRefreshing = isRefreshing,
                                )
                            },
                            bottomBar = {
                                HoviraFloatingTabBar(
                                    items = tabItems,
                                    selected = uiState.selectedTab,
                                    onSelect = vm::selectTab,
                                )
                            },
                        ) { innerPadding ->
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .padding(innerPadding),
                            ) {
                                when (uiState.selectedTab) {
                                    MainTab.GATE_KEY -> GateKeyScreen(
                                        uiState = uiState,
                                        bleManager = vm.bleManager,
                                        onAuthenticatedStartKey = vm::start15SecondWindow,
                                        onStopKey = { vm.stopKeyBroadcast() },
                                        onBiometricError = vm::reportBiometricError,
                                    )
                                    MainTab.PROFILE -> ProfileScreen(
                                        uiState = uiState,
                                        onRefresh = vm::refreshProfile,
                                        onUpdateBaseUrl = vm::updateBaseUrl,
                                        onClearTlsPin = vm::clearPinnedTlsCert,
                                        onUnpair = vm::unpairDevice,
                                    )
                                    MainTab.LOGS -> LogsScreen(
                                        uiState = uiState,
                                        onRefresh = vm::refreshLogs,
                                        onFilterChange = vm::setLogFilter,
                                    )
                                }

                                AnimatedVisibility(
                                    visible = uiState.toastMessage != null,
                                    enter = fadeIn() + slideInVertically { it / 2 },
                                    exit = fadeOut() + slideOutVertically { it / 2 },
                                    modifier = Modifier
                                        .align(Alignment.BottomCenter)
                                        .padding(horizontal = 20.dp, vertical = 10.dp),
                                ) {
                                    uiState.toastMessage?.let { msg ->
                                        HoviraToastPill(
                                            message = msg,
                                            onDismiss = vm::dismissToast,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
