package com.accessgate.companion.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.DarkMode
import androidx.compose.material.icons.rounded.LightMode
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Shield
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.accessgate.companion.ui.theme.LocalHoviraPalette

/**
 * Translucent glass bento card matching Hovira's `.card` (`22dp` radius + `1dp` hairline edge).
 */
@Composable
fun HoviraGlassCard(
    modifier: Modifier = Modifier,
    radius: Dp = 22.dp,
    containerColor: Color? = null,
    borderColor: Color? = null,
    contentPadding: PaddingValues = PaddingValues(horizontal = 20.dp, vertical = 18.dp),
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = LocalHoviraPalette.current
    val shape = RoundedCornerShape(radius)
    Surface(
        modifier = modifier,
        shape = shape,
        color = containerColor ?: p.card,
        border = BorderStroke(1.dp, borderColor ?: p.line),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(contentPadding),
            content = content,
        )
    }
}

/**
 * High-contrast solid pastel or accent hero tile matching Hovira's `.tile--green` / `.tile--coral`.
 */
@Composable
fun HoviraHeroTile(
    backgroundColor: Color,
    modifier: Modifier = Modifier,
    radius: Dp = 22.dp,
    contentPadding: PaddingValues = PaddingValues(horizontal = 18.dp, vertical = 16.dp),
    content: @Composable ColumnScope.() -> Unit,
) {
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(radius),
        color = backgroundColor,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(contentPadding),
            content = content,
        )
    }
}

/**
 * Frosted pill footer bar inside hero tiles matching Hovira's `.tile__foot` (`#FFFFFF47`).
 */
@Composable
fun HoviraTileFoot(
    modifier: Modifier = Modifier,
    backgroundColor: Color = Color(0x47FFFFFF),
    content: @Composable RowScope.() -> Unit,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 44.dp)
            .clip(CircleShape)
            .background(backgroundColor)
            .padding(start = 14.dp, end = 6.dp, top = 5.dp, bottom = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
        content = content,
    )
}

/**
 * Compact square-ish bento tile matching Hovira's `.mini` (flips to solid Cobalt `#3563EA` when active).
 */
@Composable
fun HoviraMiniTile(
    title: String,
    valueText: String,
    subtitle: String,
    icon: ImageVector,
    active: Boolean,
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
) {
    val p = LocalHoviraPalette.current
    val bg by animateColorAsState(if (active) p.accent else p.card, label = "miniBg")
    val ink = if (active) p.onAccent else p.ink
    val subInk = if (active) p.onAccent.copy(alpha = 0.82f) else p.muted
    val iconWell = if (active) Color(0x3DFFFFFF) else p.card2

    Surface(
        modifier = modifier
            .clip(RoundedCornerShape(22.dp))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        shape = RoundedCornerShape(22.dp),
        color = bg,
        border = if (active) null else BorderStroke(1.dp, p.line),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(iconWell),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(icon, contentDescription = null, tint = ink, modifier = Modifier.size(20.dp))
                }
                Text(
                    text = subtitle,
                    color = subInk,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    text = valueText,
                    color = ink,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.SemiBold,
                    style = TextStyle(fontFeatureSettings = "tnum"),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = title,
                    color = subInk,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/**
 * Compact horizontal row matching Hovira's `.extra` card (`18dp` radius, `40dp` circular icon well).
 */
@Composable
fun HoviraExtraRow(
    title: String,
    subtitle: String? = null,
    icon: ImageVector,
    iconTint: Color? = null,
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    trailing: @Composable () -> Unit = {},
) {
    val p = LocalHoviraPalette.current
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        shape = RoundedCornerShape(18.dp),
        color = p.card,
        border = BorderStroke(1.dp, p.line),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(CircleShape)
                    .background(p.card2),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = iconTint ?: p.ink,
                    modifier = Modifier.size(20.dp),
                )
            }
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = title,
                    color = p.ink,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (!subtitle.isNullOrBlank()) {
                    Text(
                        text = subtitle,
                        color = p.muted,
                        fontSize = 12.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            trailing()
        }
    }
}

/**
 * Exact Hovira `.switch`: `52x30dp` pill with vertical `I` bar on ON state and dark track option on colored tiles.
 */
@Composable
fun HoviraSwitch(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    onColoredTile: Boolean = false,
) {
    val p = LocalHoviraPalette.current
    val offTrack = when {
        onColoredTile -> Color(0xC7000000)
        p.isDark -> Color(0x6B000000)
        else -> Color(0x2E14141E)
    }
    val onTrack = if (onColoredTile) Color(0xFF141416) else p.accent
    val trackColor by animateColorAsState(if (checked) onTrack else offTrack, label = "switchTrack")
    val thumbOffset by animateDpAsState(
        targetValue = if (checked) 25.dp else 3.dp,
        animationSpec = spring(stiffness = Spring.StiffnessMediumLow),
        label = "switchThumb",
    )

    Box(
        modifier = modifier
            .size(width = 52.dp, height = 30.dp)
            .clip(CircleShape)
            .background(trackColor)
            .then(
                if (!checked && !onColoredTile) Modifier.border(1.dp, p.line, CircleShape) else Modifier
            )
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
            ) { onCheckedChange(!checked) },
    ) {
        if (checked) {
            Box(
                modifier = Modifier
                    .offset(x = 13.dp, y = 10.dp)
                    .size(width = 2.dp, height = 10.dp)
                    .clip(CircleShape)
                    .background(Color.White.copy(alpha = 0.92f)),
            )
        }
        Box(
            modifier = Modifier
                .offset(x = thumbOffset, y = 3.dp)
                .size(24.dp)
                .shadow(3.dp, CircleShape)
                .clip(CircleShape)
                .background(Color.White),
        )
    }
}

enum class HoviraButtonStyle {
    PRIMARY,
    SECONDARY,
    DANGER,
    GHOST,
}

/**
 * Full-pill Hovira button (`999dp` radius, `34/42/52dp` heights).
 */
@Composable
fun HoviraPillButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    style: HoviraButtonStyle = HoviraButtonStyle.PRIMARY,
    height: Dp = 44.dp,
    enabled: Boolean = true,
    loading: Boolean = false,
    icon: ImageVector? = null,
) {
    val p = LocalHoviraPalette.current
    val container = when (style) {
        HoviraButtonStyle.PRIMARY -> p.accent
        HoviraButtonStyle.SECONDARY -> p.card2
        HoviraButtonStyle.DANGER -> p.bad.copy(alpha = 0.16f)
        HoviraButtonStyle.GHOST -> Color.Transparent
    }
    val contentColor = when (style) {
        HoviraButtonStyle.PRIMARY -> p.onAccent
        HoviraButtonStyle.SECONDARY -> p.ink
        HoviraButtonStyle.DANGER -> p.bad
        HoviraButtonStyle.GHOST -> p.ink2
    }
    val border = when (style) {
        HoviraButtonStyle.SECONDARY -> BorderStroke(1.dp, p.line)
        HoviraButtonStyle.DANGER -> BorderStroke(1.dp, p.bad.copy(alpha = 0.45f))
        else -> null
    }

    Button(
        onClick = onClick,
        enabled = enabled && !loading,
        shape = CircleShape,
        colors = ButtonDefaults.buttonColors(
            containerColor = container,
            contentColor = contentColor,
            disabledContainerColor = container.copy(alpha = 0.45f),
            disabledContentColor = contentColor.copy(alpha = 0.55f),
        ),
        border = border,
        contentPadding = PaddingValues(horizontal = 18.dp),
        modifier = modifier.height(height),
    ) {
        if (loading) {
            CircularProgressIndicator(
                color = contentColor,
                strokeWidth = 2.dp,
                modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.width(8.dp))
        } else if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
        }
        Text(
            text = text,
            fontSize = if (height >= 50.dp) 15.sp else 13.5.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/**
 * Recessed pill segmented control matching Hovira's `.seg` (`.well` tray + elevated active `.seg__thumb`).
 */
@Composable
fun <T> HoviraSegmentedControl(
    options: List<Pair<T, String>>,
    selected: T,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalHoviraPalette.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(CircleShape)
            .background(p.well)
            .border(1.dp, p.line, CircleShape)
            .padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        options.forEach { (value, label) ->
            val isSelected = value == selected
            val pillBg by animateColorAsState(
                targetValue = if (isSelected) (if (p.isDark) p.card2 else Color.White) else Color.Transparent,
                label = "segPill",
            )
            Box(
                modifier = Modifier
                    .weight(1f)
                    .height(36.dp)
                    .clip(CircleShape)
                    .background(pillBg)
                    .then(
                        if (isSelected) Modifier.border(1.dp, p.line, CircleShape) else Modifier
                    )
                    .clickable { onSelect(value) },
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = label,
                    color = if (isSelected) p.ink else p.muted,
                    fontSize = 12.5.sp,
                    fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/**
 * Glass pill input field styled on Hovira's recessed `--well` surface.
 */
@Composable
fun HoviraTextField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    placeholder: String,
    modifier: Modifier = Modifier,
    singleLine: Boolean = true,
    minLines: Int = 1,
    maxLines: Int = if (singleLine) 1 else 6,
    monospace: Boolean = false,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
) {
    val p = LocalHoviraPalette.current
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = label,
            color = p.muted,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
        )
        OutlinedTextField(
            value = value,
            onValueChange = onValueChange,
            placeholder = {
                Text(
                    text = placeholder,
                    color = p.muted.copy(alpha = 0.65f),
                    fontSize = 13.sp,
                    fontFamily = if (monospace) FontFamily.Monospace else FontFamily.Default,
                )
            },
            singleLine = singleLine,
            minLines = minLines,
            maxLines = maxLines,
            textStyle = TextStyle(
                color = p.ink,
                fontSize = 13.5.sp,
                fontFamily = if (monospace) FontFamily.Monospace else FontFamily.Default,
            ),
            keyboardOptions = keyboardOptions,
            shape = RoundedCornerShape(16.dp),
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = p.well,
                unfocusedContainerColor = p.well,
                focusedBorderColor = p.accent,
                unfocusedBorderColor = p.line,
                cursorColor = p.accent,
            ),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

/**
 * Full-pill status badge with optional live indicator dot matching Hovira status pills.
 */
@Composable
fun HoviraStatusBadge(
    label: String,
    color: Color,
    modifier: Modifier = Modifier,
    showDot: Boolean = false,
    filled: Boolean = false,
) {
    Surface(
        modifier = modifier,
        color = if (filled) color else color.copy(alpha = 0.16f),
        shape = CircleShape,
        border = if (filled) null else BorderStroke(1.dp, color.copy(alpha = 0.35f)),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (showDot) {
                Box(
                    modifier = Modifier
                        .size(6.dp)
                        .clip(CircleShape)
                        .background(if (filled) Color.White else color),
                )
            }
            Text(
                text = label,
                color = if (filled) Color.White else color,
                fontSize = 11.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 0.3.sp,
                maxLines = 1,
            )
        }
    }
}

/**
 * Hovira-style key-value row matching `.drawer` `<dl class="facts">` hairline spec rows.
 */
@Composable
fun HoviraFactRow(
    label: String,
    value: String,
    mono: Boolean = false,
    showDivider: Boolean = true,
) {
    val p = LocalHoviraPalette.current
    Column(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(text = label, color = p.muted, fontSize = 12.5.sp)
            Spacer(Modifier.width(12.dp))
            Text(
                text = value,
                color = p.ink,
                fontSize = if (mono) 11.5.sp else 12.5.sp,
                fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
                fontWeight = FontWeight.SemiBold,
                style = TextStyle(fontFeatureSettings = "tnum"),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (showDivider) {
            HorizontalDivider(thickness = 1.dp, color = p.line)
        }
    }
}

/**
 * Compact mobile frosted header bar matching Hovira `.ptop` / `.whdr`.
 */
@Composable
fun HoviraTopBar(
    title: String,
    subtitle: String,
    isLive: Boolean,
    isDarkTheme: Boolean,
    onToggleTheme: () -> Unit,
    onRefresh: (() -> Unit)? = null,
    isRefreshing: Boolean = false,
    modifier: Modifier = Modifier,
) {
    val p = LocalHoviraPalette.current
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .statusBarsPadding()
            .padding(horizontal = 12.dp, vertical = 8.dp),
        shape = RoundedCornerShape(24.dp),
        color = p.chrome,
        border = BorderStroke(1.dp, p.edge),
        shadowElevation = 6.dp,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.weight(1f),
            ) {
                Box(modifier = Modifier.size(40.dp)) {
                    Box(
                        modifier = Modifier
                            .size(40.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(p.accent.copy(alpha = 0.2f))
                            .border(1.dp, p.line, RoundedCornerShape(12.dp)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Shield,
                            contentDescription = null,
                            tint = p.tileGreen,
                            modifier = Modifier.size(22.dp),
                        )
                    }
                    Box(
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .size(12.dp)
                            .clip(CircleShape)
                            .background(p.chrome)
                            .padding(2.dp)
                            .clip(CircleShape)
                            .background(if (isLive) p.live else p.accent),
                    )
                }

                Column(verticalArrangement = Arrangement.spacedBy(1.dp)) {
                    Text(
                        text = title,
                        color = p.ink,
                        fontSize = 15.5.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(6.dp)
                                .clip(CircleShape)
                                .background(if (isLive) p.live else p.good),
                        )
                        Text(
                            text = subtitle,
                            color = p.muted,
                            fontSize = 11.5.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (onRefresh != null) {
                    HoviraCircleIconButton(
                        onClick = onRefresh,
                        enabled = !isRefreshing,
                    ) {
                        if (isRefreshing) {
                            CircularProgressIndicator(
                                color = p.accent,
                                strokeWidth = 2.dp,
                                modifier = Modifier.size(16.dp),
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Rounded.Refresh,
                                contentDescription = "Sync",
                                tint = p.ink2,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    }
                }
                HoviraCircleIconButton(onClick = onToggleTheme) {
                    Icon(
                        imageVector = if (isDarkTheme) Icons.Rounded.LightMode else Icons.Rounded.DarkMode,
                        contentDescription = if (isDarkTheme) "Switch to light mode" else "Switch to dark mode",
                        tint = if (isDarkTheme) p.sun else p.accent,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
        }
    }
}

@Composable
fun HoviraCircleIconButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    size: Dp = 38.dp,
    content: @Composable BoxScope.() -> Unit,
) {
    val p = LocalHoviraPalette.current
    Box(
        modifier = modifier
            .size(size)
            .clip(CircleShape)
            .background(p.card2)
            .border(1.dp, p.line, CircleShape)
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
        content = content,
    )
}

data class HoviraTabItem<T>(
    val id: T,
    val label: String,
    val icon: ImageVector,
    val showLiveDot: Boolean = false,
)

/**
 * Floating 24dp-radius glass bottom pill tabbar matching Hovira's mobile `.tabbar`.
 */
@Composable
fun <T> HoviraFloatingTabBar(
    items: List<HoviraTabItem<T>>,
    selected: T,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalHoviraPalette.current
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .navigationBarsPadding()
            .padding(horizontal = 12.dp, vertical = 10.dp),
        shape = RoundedCornerShape(24.dp),
        color = p.chrome,
        border = BorderStroke(1.dp, p.edge),
        shadowElevation = 14.dp,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(6.dp),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            items.forEach { item ->
                val isSelected = item.id == selected
                val pillColor by animateColorAsState(
                    targetValue = if (isSelected) p.accent else Color.Transparent,
                    label = "tabPill",
                )
                val itemColor = if (isSelected) p.onAccent else p.muted
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .height(54.dp)
                        .clip(RoundedCornerShape(18.dp))
                        .background(pillColor)
                        .clickable { onSelect(item.id) },
                    contentAlignment = Alignment.Center,
                ) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(2.dp),
                    ) {
                        Box {
                            Icon(
                                imageVector = item.icon,
                                contentDescription = item.label,
                                tint = itemColor,
                                modifier = Modifier.size(20.dp),
                            )
                            if (item.showLiveDot) {
                                Box(
                                    modifier = Modifier
                                        .align(Alignment.TopEnd)
                                        .offset(x = 4.dp, y = (-2).dp)
                                        .size(7.dp)
                                        .clip(CircleShape)
                                        .background(p.live),
                                )
                            }
                        }
                        Text(
                            text = item.label,
                            color = itemColor,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                        )
                    }
                }
            }
        }
    }
}

/**
 * Hovira mobile drawer/sheet dialog (`26dp` radius, `--solid` surface `#2A2A2E` / `#F8F8FA`).
 */
@Composable
fun HoviraModalSheetDialog(
    title: String,
    body: String,
    confirmText: String,
    dismissText: String = "Cancel",
    confirmDanger: Boolean = true,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val p = LocalHoviraPalette.current
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 20.dp),
            contentAlignment = Alignment.BottomCenter,
        ) {
            Surface(
                shape = RoundedCornerShape(26.dp),
                color = p.solid,
                border = BorderStroke(1.dp, p.line),
                shadowElevation = 20.dp,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(22.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    Text(
                        text = title,
                        color = p.ink,
                        fontSize = 20.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = body,
                        color = p.muted,
                        fontSize = 13.5.sp,
                        lineHeight = 20.sp,
                    )
                    HorizontalDivider(thickness = 1.dp, color = p.line)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        HoviraPillButton(
                            text = dismissText,
                            onClick = onDismiss,
                            style = HoviraButtonStyle.SECONDARY,
                            modifier = Modifier.weight(1f),
                        )
                        HoviraPillButton(
                            text = confirmText,
                            onClick = onConfirm,
                            style = if (confirmDanger) HoviraButtonStyle.DANGER else HoviraButtonStyle.PRIMARY,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }
    }
}

/**
 * High-contrast inverted floating toast matching Hovira `.toast` (`#F4F4F6` on dark / `#1C1C20` on light).
 */
@Composable
fun HoviraToastPill(
    message: String,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalHoviraPalette.current
    val bg = if (p.isDark) Color(0xFFF4F4F6) else Color(0xFF1C1C20)
    val fg = if (p.isDark) Color(0xFF17171A) else Color(0xFFF5F5F7)
    val checkColor = if (p.isDark) Color(0xFF17733D) else Color(0xFF6FDC98)

    Surface(
        modifier = modifier,
        shape = CircleShape,
        color = bg,
        shadowElevation = 10.dp,
    ) {
        Row(
            modifier = Modifier.padding(start = 14.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.CheckCircle,
                contentDescription = null,
                tint = checkColor,
                modifier = Modifier.size(18.dp),
            )
            Text(
                text = message,
                color = fg,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
            Surface(
                shape = CircleShape,
                color = fg.copy(alpha = 0.12f),
                modifier = Modifier.clickable(onClick = onDismiss),
            ) {
                Text(
                    text = "OK",
                    color = fg,
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                )
            }
        }
    }
}
