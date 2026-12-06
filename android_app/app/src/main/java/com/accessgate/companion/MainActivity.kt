package com.accessgate.companion

import android.graphics.Color
import android.os.Bundle
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.accessgate.companion.ui.GateKeyScreen
import com.accessgate.companion.ui.GateViewModel
import com.accessgate.companion.ui.LogsScreen
import com.accessgate.companion.ui.MainTab
import com.accessgate.companion.ui.OnboardingScreen
import com.accessgate.companion.ui.ProfileScreen
import com.accessgate.companion.ui.theme.AccessGateTheme
import com.accessgate.companion.ui.theme.Cobalt
import com.accessgate.companion.ui.theme.SlateBg
import com.accessgate.companion.ui.theme.SlateSurface
import com.accessgate.companion.ui.theme.TextMuted
import com.accessgate.companion.ui.theme.TextPrimary

class MainActivity : FragmentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        setContent {
            AccessGateTheme {
                val vm: GateViewModel = viewModel()
                val uiState by vm.uiState.collectAsStateWithLifecycle()

                if (uiState.pairing == null) {
                    OnboardingScreen(
                        uiState = uiState,
                        onSubmitPairingJson = vm::pairFromJson,
                        onClearError = vm::clearOnboardingError,
                    )
                } else {
                    Scaffold(
                        containerColor = SlateBg,
                        bottomBar = {
                            NavigationBar(containerColor = SlateSurface) {
                                val itemColors = NavigationBarItemDefaults.colors(
                                    selectedIconColor = Cobalt,
                                    selectedTextColor = Cobalt,
                                    indicatorColor = Cobalt.copy(alpha = 0.16f),
                                    unselectedIconColor = TextMuted,
                                    unselectedTextColor = TextMuted,
                                )
                                NavigationBarItem(
                                    selected = uiState.selectedTab == MainTab.GATE_KEY,
                                    onClick = { vm.selectTab(MainTab.GATE_KEY) },
                                    icon = { Icon(Icons.Rounded.Key, contentDescription = null) },
                                    label = { Text("Gate Key") },
                                    colors = itemColors,
                                )
                                NavigationBarItem(
                                    selected = uiState.selectedTab == MainTab.PROFILE,
                                    onClick = { vm.selectTab(MainTab.PROFILE) },
                                    icon = { Icon(Icons.Rounded.Person, contentDescription = null) },
                                    label = { Text("Profile") },
                                    colors = itemColors,
                                )
                                NavigationBarItem(
                                    selected = uiState.selectedTab == MainTab.LOGS,
                                    onClick = { vm.selectTab(MainTab.LOGS) },
                                    icon = { Icon(Icons.Rounded.History, contentDescription = null) },
                                    label = { Text("Logs") },
                                    colors = itemColors,
                                )
                            }
                        },
                    ) { innerPadding ->
                        Box(modifier = Modifier.padding(innerPadding)) {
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
                        }
                    }
                }
            }
        }
    }
}
