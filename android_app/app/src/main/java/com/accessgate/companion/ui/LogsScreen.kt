package com.accessgate.companion.ui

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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.accessgate.companion.data.AccessLogItem
import com.accessgate.companion.ui.theme.Amber
import com.accessgate.companion.ui.theme.Cobalt
import com.accessgate.companion.ui.theme.Crimson
import com.accessgate.companion.ui.theme.Emerald
import com.accessgate.companion.ui.theme.SlateBg
import com.accessgate.companion.ui.theme.SlateCard
import com.accessgate.companion.ui.theme.TextMuted
import com.accessgate.companion.ui.theme.TextPrimary
import kotlin.math.roundToInt

@Composable
fun LogsScreen(
    uiState: GateUiState,
    onRefresh: () -> Unit,
    onFilterChange: (LogFilter) -> Unit,
) {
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
            .background(SlateBg)
            .padding(horizontal = 20.dp, vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("My Entry History", color = TextPrimary, fontSize = 20.sp, fontWeight = FontWeight.Bold)
            IconButton(onClick = onRefresh, enabled = !uiState.logsLoading) {
                if (uiState.logsLoading) {
                    CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = Cobalt)
                } else {
                    Icon(Icons.Rounded.Refresh, contentDescription = "Refresh Logs", tint = Cobalt)
                }
            }
        }

        // Summary KPI cards
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            SummaryCard(
                label = "Entries Granted",
                value = uiState.logSummary.totalGranted.toString(),
                accent = Emerald,
                modifier = Modifier.weight(1f),
            )
            SummaryCard(
                label = "Denied Attempts",
                value = uiState.logSummary.totalDenied.toString(),
                accent = if (uiState.logSummary.totalDenied > 0) Crimson else TextMuted,
                modifier = Modifier.weight(1f),
            )
        }

        Text(
            text = "Last Entry: ${TimeUtils.formatServerTimestamp(uiState.logSummary.lastGrantedAt)}",
            color = TextMuted,
            fontSize = 12.sp,
        )

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(
                selected = uiState.logFilter == LogFilter.ALL,
                onClick = { onFilterChange(LogFilter.ALL) },
                label = { Text("All (${uiState.logs.size})") },
            )
            FilterChip(
                selected = uiState.logFilter == LogFilter.GRANTED,
                onClick = { onFilterChange(LogFilter.GRANTED) },
                label = { Text("Granted") },
            )
            FilterChip(
                selected = uiState.logFilter == LogFilter.DENIED,
                onClick = { onFilterChange(LogFilter.DENIED) },
                label = { Text("Denied") },
            )
        }

        if (uiState.logsError != null) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Amber.copy(alpha = 0.14f)),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(modifier = Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.WarningAmber, contentDescription = null, tint = Amber, modifier = Modifier.size(18.dp))
                    Text(text = uiState.logsError, color = TextPrimary, fontSize = 12.5.sp)
                }
            }
        }

        if (filtered.isEmpty() && !uiState.logsLoading) {
            Surface(
                color = SlateCard,
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    text = "No access events recorded for your account yet.",
                    color = TextMuted,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(20.dp),
                )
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
private fun SummaryCard(
    label: String,
    value: String,
    accent: Color,
    modifier: Modifier = Modifier,
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = SlateCard),
        shape = RoundedCornerShape(14.dp),
        modifier = modifier,
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Text(text = label, color = TextMuted, fontSize = 12.sp)
            Spacer(Modifier.height(4.dp))
            Text(text = value, color = accent, fontSize = 24.sp, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun LogEntryCard(item: AccessLogItem) {
    val granted = item.decision.startsWith("GRANTED", ignoreCase = true)
    val badgeColor = if (granted) Emerald else Crimson

    Card(
        colors = CardDefaults.cardColors(containerColor = SlateCard),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StatusBadge(label = item.decision.uppercase(), color = badgeColor)
                Text(
                    text = TimeUtils.formatServerTimestamp(item.createdAt, short = true),
                    color = TextMuted,
                    fontSize = 11.5.sp,
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = TimeUtils.formatSourceLabel(item.source),
                    color = TextPrimary,
                    fontSize = 13.5.sp,
                    fontWeight = FontWeight.Medium,
                )
                val pct = (item.confidence * 100.0).roundToInt()
                Text(
                    text = "Face match $pct%",
                    color = TextMuted,
                    fontSize = 12.5.sp,
                )
            }
            if (!item.detail.isNullOrBlank()) {
                Text(text = item.detail, color = Cobalt, fontSize = 12.sp)
            }
        }
    }
}
