package com.accessgate.companion.ui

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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AdminPanelSettings
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.accessgate.companion.data.AccessLogItem
import com.accessgate.companion.ui.components.HoviraGlassCard
import com.accessgate.companion.ui.components.HoviraHeroTile
import com.accessgate.companion.ui.components.HoviraSegmentedControl
import com.accessgate.companion.ui.components.HoviraStatusBadge
import com.accessgate.companion.ui.theme.LocalHoviraPalette
import kotlin.math.roundToInt

@Composable
fun LogsScreen(
    uiState: GateUiState,
    onRefresh: () -> Unit,
    onFilterChange: (LogFilter) -> Unit,
) {
    val p = LocalHoviraPalette.current
    val filtered = remember(uiState.logs, uiState.logFilter) {
        when (uiState.logFilter) {
            LogFilter.ALL -> uiState.logs
            LogFilter.GRANTED -> uiState.logs.filter { it.decision.startsWith("GRANTED", ignoreCase = true) }
            LogFilter.DENIED -> uiState.logs.filter { it.decision.startsWith("DENIED", ignoreCase = true) }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 14.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 4.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.Bottom,
        ) {
            Text(
                text = "My Entry History",
                color = p.ink,
                fontSize = 22.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "Last: ${TimeUtils.formatServerTimestamp(uiState.logSummary.lastGrantedAt, short = true)}",
                color = p.muted,
                fontSize = 11.5.sp,
                style = TextStyle(fontFeatureSettings = "tnum"),
            )
        }

        // Hovira `/energy`-style Colored Pastel KPI Summary Tiles
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            KpiHeroTile(
                label = "Entries Granted",
                value = uiState.logSummary.totalGranted.toString(),
                bg = p.tileGreen,
                ink = p.tileGreenInk,
                modifier = Modifier.weight(1f),
            )
            val hasDenied = uiState.logSummary.totalDenied > 0
            if (hasDenied) {
                KpiHeroTile(
                    label = "Denied Attempts",
                    value = uiState.logSummary.totalDenied.toString(),
                    bg = p.tileCoral,
                    ink = p.tileCoralInk,
                    modifier = Modifier.weight(1f),
                )
            } else {
                HoviraGlassCard(
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        text = "Denied Attempts",
                        color = p.muted,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = "0",
                        color = p.ink,
                        fontSize = 28.sp,
                        fontWeight = FontWeight.SemiBold,
                        style = TextStyle(fontFeatureSettings = "tnum"),
                    )
                }
            }
        }

        HoviraSegmentedControl(
            options = listOf(
                LogFilter.ALL to "All (${uiState.logs.size})",
                LogFilter.GRANTED to "Granted",
                LogFilter.DENIED to "Denied",
            ),
            selected = uiState.logFilter,
            onSelect = onFilterChange,
        )

        if (uiState.logsError != null) {
            HoviraGlassCard(
                radius = 18.dp,
                containerColor = p.warn.copy(alpha = 0.14f),
                borderColor = p.warn.copy(alpha = 0.4f),
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.WarningAmber,
                        contentDescription = null,
                        tint = p.warn,
                        modifier = Modifier.size(18.dp),
                    )
                    Text(text = uiState.logsError, color = p.ink, fontSize = 12.5.sp)
                }
            }
        }

        if (filtered.isEmpty() && !uiState.logsLoading) {
            HoviraGlassCard {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        modifier = Modifier
                            .size(40.dp)
                            .clip(CircleShape)
                            .background(p.card2),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.History,
                            contentDescription = null,
                            tint = p.muted,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    Text(
                        text = "No access events recorded for your account yet.",
                        color = p.muted,
                        fontSize = 13.sp,
                    )
                }
            }
        } else {
            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                items(filtered, key = { it.id }) { item ->
                    LogEntryCard(item)
                }
            }
        }
    }
}

@Composable
private fun KpiHeroTile(
    label: String,
    value: String,
    bg: Color,
    ink: Color,
    modifier: Modifier = Modifier,
) {
    HoviraHeroTile(
        backgroundColor = bg,
        modifier = modifier,
    ) {
        Text(
            text = label,
            color = ink.copy(alpha = 0.78f),
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(4.dp))
        Text(
            text = value,
            color = ink,
            fontSize = 28.sp,
            fontWeight = FontWeight.Bold,
            style = TextStyle(fontFeatureSettings = "tnum", letterSpacing = (-0.8).sp),
        )
    }
}

@Composable
private fun LogEntryCard(item: AccessLogItem) {
    val p = LocalHoviraPalette.current
    val granted = item.decision.startsWith("GRANTED", ignoreCase = true)
    val badgeColor = if (granted) p.good else p.bad
    val sourceIcon = when (item.source.lowercase()) {
        "admin_override" -> Icons.Rounded.AdminPanelSettings
        "web_camera", "web_verify" -> Icons.Rounded.Computer
        else -> Icons.Rounded.Videocam
    }

    HoviraGlassCard(radius = 18.dp) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(CircleShape)
                    .background(p.card2),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = sourceIcon,
                    contentDescription = null,
                    tint = if (granted) p.good else p.bad,
                    modifier = Modifier.size(20.dp),
                )
            }

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    HoviraStatusBadge(
                        label = item.decision.uppercase(),
                        color = badgeColor,
                        showDot = true,
                    )
                    Text(
                        text = TimeUtils.formatServerTimestamp(item.createdAt, short = true),
                        color = p.muted,
                        fontSize = 11.5.sp,
                        style = TextStyle(fontFeatureSettings = "tnum"),
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = TimeUtils.formatSourceLabel(item.source),
                        color = p.ink,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    val pct = (item.confidence * 100.0).roundToInt()
                    Text(
                        text = "Face match $pct%",
                        color = p.muted,
                        fontSize = 12.sp,
                        style = TextStyle(fontFeatureSettings = "tnum"),
                    )
                }

                if (!item.detail.isNullOrBlank()) {
                    Text(
                        text = item.detail,
                        color = p.accentText,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}
