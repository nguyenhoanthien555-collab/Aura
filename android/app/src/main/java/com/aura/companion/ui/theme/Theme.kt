package com.aura.companion.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.data.settings.ThemeMode

/**
 * Aura's colours.
 *
 * The identity is indigo-violet on a deep, cool near-black - the palette the
 * owner signed off on. Violet is the voice (Aura herself), indigo the
 * structure (surfaces, structure, the app around her), and a small cyan
 * accent is reserved for "live / good / connected". They are deliberately not
 * saturated to the edge: this is an app open late at night beside something
 * the owner is actually doing, and a companion that glows should read as
 * depth, not as the brightest thing in the room.
 */
private val YunaPrimaryLight = Color(0xFFC24E2A)
private val YunaPrimaryDark = Color(0xFFE07A57)

private val DarkColors = darkColorScheme(
    primary = YunaPrimaryDark,
    onPrimary = Color(0xFF210E08),
    primaryContainer = Color(0xFF3D2118),
    onPrimaryContainer = Color(0xFFFEDCD0),
    secondary = YunaSlateTealSoft,
    onSecondary = Color(0xFF0A242B),
    secondaryContainer = Color(0xFF1D363D),
    onSecondaryContainer = Color(0xFFCBEBF2),
    tertiary = YunaSageSoft,
    onTertiary = Color(0xFF072916),
    tertiaryContainer = Color(0xFF143825),
    onTertiaryContainer = Color(0xFFCFFCE0),
    background = Color(0xFF121110),
    onBackground = Color(0xFFF5F2EB),
    surface = Color(0xFF1B1917),
    onSurface = Color(0xFFF5F2EB),
    surfaceVariant = Color(0xFF25221F),
    onSurfaceVariant = Color(0xFFA8A298),
    surfaceContainerLowest = Color(0xFF0D0C0B),
    surfaceContainerLow = Color(0xFF161412),
    surfaceContainer = Color(0xFF1B1917),
    surfaceContainerHigh = Color(0xFF25221F),
    surfaceContainerHighest = Color(0xFF2E2A26),
    outline = Color(0xFF47413B),
    outlineVariant = Color(0xFF2E2A26),
    inverseSurface = Color(0xFFF5F2EB),
    inverseOnSurface = Color(0xFF1A1715),
    error = Color(0xFFF87171),
    onError = Color(0xFF450A0A),
    errorContainer = Color(0xFF4D1A1A),
    onErrorContainer = Color(0xFFFEE2E2),
)

private val LightColors = lightColorScheme(
    primary = YunaPrimaryLight,
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFFBE9E2),
    onPrimaryContainer = Color(0xFF6B240F),
    secondary = YunaSlateTeal,
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFE0EFF3),
    onSecondaryContainer = Color(0xFF14353D),
    tertiary = YunaSage,
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFE1F5EA),
    onTertiaryContainer = Color(0xFF0F3D25),
    background = Color(0xFFFAF8F4),
    onBackground = Color(0xFF1A1715),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1A1715),
    surfaceVariant = Color(0xFFF1ECE4),
    onSurfaceVariant = Color(0xFF605952),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFF7F4EE),
    surfaceContainer = Color(0xFFF1ECE4),
    surfaceContainerHigh = Color(0xFFEAE4DA),
    surfaceContainerHighest = Color(0xFFE2DBD0),
    outline = Color(0xFFD1C9BD),
    outlineVariant = Color(0xFFE5DFD5),
    inverseSurface = Color(0xFF1F1D1B),
    inverseOnSurface = Color(0xFFF5F2EB),
    error = Color(0xFFDC2626),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFEE2E2),
    onErrorContainer = Color(0xFF7F1D1D),
)

/**
 * The type scale.
 *
 * A fuller ramp than before, because a rebuilt UI needs real hierarchy - a
 * screen title, a section header, a body line and a caption should each be
 * unmistakably a different rank, and four styles could not carry that. Line
 * heights are generous: Vietnamese stacks diacritics above and below the
 * baseline, and a tight leading clips them.
 */
private val AuraTypography = Typography(
    displaySmall = TextStyle(fontSize = 34.sp, lineHeight = 42.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.5).sp),
    headlineMedium = TextStyle(fontSize = 26.sp, lineHeight = 34.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.25).sp),
    headlineSmall = TextStyle(fontSize = 22.sp, lineHeight = 30.sp, fontWeight = FontWeight.SemiBold),
    titleLarge = TextStyle(fontSize = 19.sp, lineHeight = 26.sp, fontWeight = FontWeight.SemiBold),
    titleMedium = TextStyle(fontSize = 16.sp, lineHeight = 23.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.1.sp),
    titleSmall = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.Medium),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 24.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 21.sp),
    bodySmall = TextStyle(fontSize = 12.sp, lineHeight = 17.sp, color = Color.Unspecified),
    labelLarge = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.Medium),
    labelMedium = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium, letterSpacing = 0.4.sp),
    labelSmall = TextStyle(fontSize = 11.sp, lineHeight = 15.sp, fontWeight = FontWeight.Medium, letterSpacing = 0.4.sp),
)

/**
 * Corner radii.
 *
 * Softer and larger than Material's defaults: the rebuild leans on rounded,
 * pill-ish surfaces for the warm companion feel, so a card is 20dp and a chip
 * is a near-full pill rather than the stock 8/12.
 */
private val AuraShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(22.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

/**
 * Wraps the app, honouring the user's appearance settings.
 *
 * [ThemeMode.System] resolves to the platform's own answer, which is what
 * keeps "Follow system" honest when the phone switches at sunset.
 *
 * `dynamicColour` is a user setting rather than a hard-coded `true` because
 * on Android 12+ wallpaper colour *wins* over the palette below - so
 * without a way to turn it off there is no way to actually see Aura's own
 * violet.
 */
@Composable
fun AuraTheme(
    themeMode: ThemeMode,
    dynamicColour: Boolean,
    content: @Composable () -> Unit,
) {
    AuraTheme(
        dark = when (themeMode) {
            ThemeMode.System -> isSystemInDarkTheme()
            ThemeMode.Light -> false
            ThemeMode.Dark -> true
        },
        dynamic = dynamicColour,
        content = content,
    )
}

/**
 * Wraps the app.
 *
 * Dynamic colour is used where the platform offers it (Android 12+) *and* the
 * user has left it on, so Aura can match the wallpaper. The hand-picked
 * indigo-violet scheme above is both the fallback and, with dynamic colour
 * switched off, Aura's own face.
 */
@Composable
fun AuraTheme(
    dark: Boolean = isSystemInDarkTheme(),
    dynamic: Boolean = true,
    content: @Composable () -> Unit,
) {

    val context = LocalContext.current

    val colors = when {
        dynamic && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)

        dark -> DarkColors
        else -> LightColors
    }

    MaterialTheme(
        colorScheme = colors,
        typography = AuraTypography,
        shapes = AuraShapes,
        content = content,
    )
}
