package com.accessgate.companion.ui.theme

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// Core Hovira design system color constants (also preserved as aliases for existing callers)
val Cobalt = Color(0xFF3563EA)
val CobaltHi = Color(0xFF4973EC)
val Emerald = Color(0xFF63CC87)
val EmeraldSoft = Color(0xFF0B2415)
val Coral = Color(0xFFF39A7C)
val Amber = Color(0xFFF3C35C)
val Crimson = Color(0xFFFF8F86)
val LiveDot = Color(0xFFFF5A4F)
val SunGold = Color(0xFFF4B63F)

val SlateBg = Color(0xFF1D1B19)
val SlateSurface = Color(0xE018181B)
val SlateCard = Color(0x14FFFFFF)
val SlateBorder = Color(0x24FFFFFF)
val TextPrimary = Color(0xFFF5F5F7)
val TextMuted = Color(0xFFB2B2BA)

@Immutable
data class HoviraPalette(
    val isDark: Boolean,
    val ground: Color,
    val backdropWarm: Color,
    val backdropCool: Color,
    val scrim: Color,
    val glassWindow: Color,
    val card: Color,
    val card2: Color,
    val chrome: Color,
    val well: Color,
    val line: Color,
    val edge: Color,
    val solid: Color,
    val ink: Color,
    val ink2: Color,
    val muted: Color,
    val accent: Color,
    val accentHi: Color,
    val onAccent: Color,
    val accentText: Color,
    val tileGreen: Color,
    val tileGreenInk: Color,
    val tileCoral: Color,
    val tileCoralInk: Color,
    val tileAmber: Color,
    val tileAmberInk: Color,
    val good: Color,
    val warn: Color,
    val bad: Color,
    val live: Color,
    val sun: Color,
)

val DarkHoviraPalette = HoviraPalette(
    isDark = true,
    ground = Color(0xFF1D1B19),
    backdropWarm = Color(0xFF3A3530),
    backdropCool = Color(0xFF2E3237),
    scrim = Color(0x610C0B0A),
    glassWindow = Color(0xA81E1E21),
    card = Color(0x14FFFFFF),
    card2 = Color(0x21FFFFFF),
    chrome = Color(0xEB18181B),
    well = Color(0x3D000000),
    line = Color(0x24FFFFFF),
    edge = Color(0x29FFFFFF),
    solid = Color(0xFF2A2A2E),
    ink = Color(0xFFF5F5F7),
    ink2 = Color(0xFFE1E1E6),
    muted = Color(0xFFB2B2BA),
    accent = Color(0xFF3563EA),
    accentHi = Color(0xFF4973EC),
    onAccent = Color.White,
    accentText = Color(0xFF8FADFF),
    tileGreen = Color(0xFF63CC87),
    tileGreenInk = Color(0xFF0B2415),
    tileCoral = Color(0xFFF39A7C),
    tileCoralInk = Color(0xFF3B150A),
    tileAmber = Color(0xFFF3C35C),
    tileAmberInk = Color(0xFF33230A),
    good = Color(0xFF6FDC98),
    warn = Color(0xFFF3C55A),
    bad = Color(0xFFFF8F86),
    live = Color(0xFFFF5A4F),
    sun = Color(0xFFF4B63F),
)

val LightHoviraPalette = HoviraPalette(
    isDark = false,
    ground = Color(0xFFD9D4CC),
    backdropWarm = Color(0xFFDAD3C7),
    backdropCool = Color(0xFFCDD2D8),
    scrim = Color(0x38FFFFFF),
    glassWindow = Color(0xA8F7F7F9),
    card = Color(0x9EFFFFFF),
    card2 = Color(0xCCFFFFFF),
    chrome = Color(0xEEFAFAFC),
    well = Color(0x1214141E),
    line = Color(0x1F17171A),
    edge = Color(0xB3FFFFFF),
    solid = Color(0xFFF8F8FA),
    ink = Color(0xFF17171A),
    ink2 = Color(0xFF2C2C33),
    muted = Color(0xFF595962),
    accent = Color(0xFF3563EA),
    accentHi = Color(0xFF4973EC),
    onAccent = Color.White,
    accentText = Color(0xFF2C55D0),
    tileGreen = Color(0xFF63CC87),
    tileGreenInk = Color(0xFF0B2415),
    tileCoral = Color(0xFFF39A7C),
    tileCoralInk = Color(0xFF3B150A),
    tileAmber = Color(0xFFF3C35C),
    tileAmberInk = Color(0xFF33230A),
    good = Color(0xFF17733D),
    warn = Color(0xFF855700),
    bad = Color(0xFFB3261E),
    live = Color(0xFFFF5A4F),
    sun = Color(0xFFF4B63F),
)

val LocalHoviraPalette = staticCompositionLocalOf { DarkHoviraPalette }

private val DarkColorScheme = darkColorScheme(
    primary = DarkHoviraPalette.accent,
    onPrimary = DarkHoviraPalette.onAccent,
    secondary = DarkHoviraPalette.tileGreen,
    onSecondary = DarkHoviraPalette.tileGreenInk,
    tertiary = DarkHoviraPalette.tileAmber,
    background = DarkHoviraPalette.ground,
    onBackground = DarkHoviraPalette.ink,
    surface = DarkHoviraPalette.solid,
    onSurface = DarkHoviraPalette.ink,
    surfaceVariant = DarkHoviraPalette.card2,
    onSurfaceVariant = DarkHoviraPalette.muted,
    outline = DarkHoviraPalette.line,
    error = DarkHoviraPalette.bad,
    onError = Color(0xFF2B0B09),
)

private val LightColorScheme = lightColorScheme(
    primary = LightHoviraPalette.accent,
    onPrimary = LightHoviraPalette.onAccent,
    secondary = LightHoviraPalette.tileGreen,
    onSecondary = LightHoviraPalette.tileGreenInk,
    tertiary = LightHoviraPalette.tileAmber,
    background = LightHoviraPalette.ground,
    onBackground = LightHoviraPalette.ink,
    surface = LightHoviraPalette.solid,
    onSurface = LightHoviraPalette.ink,
    surfaceVariant = LightHoviraPalette.card2,
    onSurfaceVariant = LightHoviraPalette.muted,
    outline = LightHoviraPalette.line,
    error = LightHoviraPalette.bad,
    onError = Color.White,
)

private val HoviraTypography = Typography(
    displayLarge = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 46.sp,
        lineHeight = 48.sp,
        letterSpacing = (-1.6).sp,
        fontFeatureSettings = "tnum",
    ),
    headlineMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 28.sp,
        lineHeight = 31.sp,
        letterSpacing = (-0.7).sp,
    ),
    titleLarge = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 20.sp,
        lineHeight = 24.sp,
        letterSpacing = (-0.3).sp,
    ),
    titleMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 17.sp,
        lineHeight = 21.sp,
        letterSpacing = (-0.17).sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.Medium,
        fontSize = 14.sp,
        lineHeight = 20.sp,
    ),
    labelMedium = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontWeight = FontWeight.SemiBold,
        fontSize = 12.sp,
        lineHeight = 16.sp,
    ),
)

@Composable
fun AccessGateTheme(
    darkTheme: Boolean = true,
    content: @Composable () -> Unit,
) {
    val palette = if (darkTheme) DarkHoviraPalette else LightHoviraPalette
    val colorScheme = if (darkTheme) DarkColorScheme else LightColorScheme
    CompositionLocalProvider(LocalHoviraPalette provides palette) {
        MaterialTheme(
            colorScheme = colorScheme,
            typography = HoviraTypography,
            content = content,
        )
    }
}

/**
 * Full-bleed blurred room-inspired ambient backdrop + scrim matching Hovira's `.backdrop` layer.
 */
@Composable
fun HoviraBackdrop(
    modifier: Modifier = Modifier,
    content: @Composable BoxScope.() -> Unit,
) {
    val p = LocalHoviraPalette.current
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(p.ground),
    ) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height

            // Warm interior light glow (top-left)
            drawRect(
                brush = Brush.radialGradient(
                    colors = listOf(
                        if (p.isDark) Color(0xFF4C3E30) else Color(0xFFE7D9C6),
                        Color.Transparent,
                    ),
                    center = Offset(w * 0.16f, h * 0.14f),
                    radius = w * 1.15f,
                ),
            )
            // Cool glass depth glow (top-right / center)
            drawRect(
                brush = Brush.radialGradient(
                    colors = listOf(
                        if (p.isDark) Color(0xFF28344B) else Color(0xFFD0DBE9),
                        Color.Transparent,
                    ),
                    center = Offset(w * 0.88f, h * 0.28f),
                    radius = w * 1.05f,
                ),
            )
            // Subtle warm floor reflection (bottom-center)
            drawRect(
                brush = Brush.radialGradient(
                    colors = listOf(
                        if (p.isDark) Color(0xFF3A3029) else Color(0xFFDCD3C5),
                        Color.Transparent,
                    ),
                    center = Offset(w * 0.45f, h * 0.92f),
                    radius = w * 0.95f,
                ),
            )
            // Contrast scrim
            drawRect(color = p.scrim)
        }
        content()
    }
}
