package com.accessgate.companion.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val SlateBg = Color(0xFF0B1220)
val SlateSurface = Color(0xFF131D31)
val SlateCard = Color(0xFF19263F)
val SlateBorder = Color(0xFF283858)
val Emerald = Color(0xFF10B981)
val EmeraldSoft = Color(0xFF064E3B)
val Cobalt = Color(0xFF3B82F6)
val Amber = Color(0xFFF59E0B)
val Crimson = Color(0xFFEF4444)
val TextPrimary = Color(0xFFF8FAFC)
val TextMuted = Color(0xFF94A3B8)

private val AccessGateColorScheme = darkColorScheme(
    primary = Cobalt,
    onPrimary = Color.White,
    secondary = Emerald,
    onSecondary = Color(0xFF022C22),
    tertiary = Amber,
    background = SlateBg,
    onBackground = TextPrimary,
    surface = SlateSurface,
    onSurface = TextPrimary,
    surfaceVariant = SlateCard,
    onSurfaceVariant = TextMuted,
    outline = SlateBorder,
    error = Crimson,
    onError = Color.White,
)

@Composable
fun AccessGateTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = AccessGateColorScheme,
        content = content,
    )
}
