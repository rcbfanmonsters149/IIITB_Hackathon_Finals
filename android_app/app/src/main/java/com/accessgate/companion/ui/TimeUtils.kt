package com.accessgate.companion.ui

import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

object TimeUtils {
    private val OUT_FMT = DateTimeFormatter.ofPattern("dd MMM yyyy, hh:mm:ss a", Locale.getDefault())
    private val SHORT_FMT = DateTimeFormatter.ofPattern("dd MMM, hh:mm a", Locale.getDefault())

    fun formatServerTimestamp(raw: String?, short: Boolean = false): String {
        if (raw.isNullOrBlank()) return "Never"
        val instant = runCatching { OffsetDateTime.parse(raw).toInstant() }
            .recoverCatching { Instant.parse(raw) }
            .getOrNull() ?: return raw
        val fmt = if (short) SHORT_FMT else OUT_FMT
        return instant.atZone(ZoneId.systemDefault()).format(fmt)
    }

    fun formatSourceLabel(source: String): String = when (source.lowercase()) {
        "face+ble" -> "Face + Phone BLE"
        "phone_tap+ble" -> "Phone Tap + BLE"
        "usb_camera" -> "UNO Q Camera"
        "web_camera", "web_verify" -> "Web Camera"
        "admin_override" -> "Admin Override"
        else -> source.ifBlank { "Gate" }
    }
}
