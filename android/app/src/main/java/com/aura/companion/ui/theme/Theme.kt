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
 * Yuna Crystal Editorial Theme (PRISMA v3.0 Aesthetic).
 *
 * Airy Japanese Lavender Mist (Light) and Midnight Aetheria Indigo (Dark),
 * pairing refined Amethyst Lavender, Cerulean Mirror Sky, and Soft Sakura Rose
 * with hairline editorial surfaces and calm typographic hierarchy.
 */
private val DarkColors = darkColorScheme(
    primary = PrismaDarkPrimary,
    onPrimary = PrismaDarkOnPrimary,
    primaryContainer = PrismaDarkPrimaryContainer,
    onPrimaryContainer = PrismaDarkOnPrimaryContainer,
    secondary = PrismaDarkSecondary,
    onSecondary = PrismaDarkOnSecondary,
    secondaryContainer = PrismaDarkSecondaryContainer,
    onSecondaryContainer = PrismaDarkOnSecondaryContainer,
    tertiary = PrismaDarkHealthy,
    onTertiary = PrismaDarkOnHealthy,
    tertiaryContainer = PrismaDarkHealthyContainer,
    onTertiaryContainer = PrismaDarkOnHealthyContainer,
    background = PrismaDarkBg,
    onBackground = PrismaDarkText,
    surface = PrismaDarkSurface,
    onSurface = PrismaDarkText,
    surfaceVariant = PrismaDarkElevated,
    onSurfaceVariant = PrismaDarkTextMuted,
    surfaceContainerLowest = PrismaDarkSurfaceLowest,
    surfaceContainerLow = PrismaDarkSurfaceLow,
    surfaceContainer = PrismaDarkSurface,
    surfaceContainerHigh = PrismaDarkSurfaceHigh,
    surfaceContainerHighest = PrismaDarkSurfaceHighest,
    outline = PrismaDarkBorderStrong,
    outlineVariant = PrismaDarkBorder,
    inverseSurface = PrismaDarkText,
    inverseOnSurface = PrismaDarkBg,
    error = PrismaDarkError,
    onError = PrismaDarkOnError,
    errorContainer = PrismaDarkErrorContainer,
    onErrorContainer = PrismaDarkOnErrorContainer,
)

private val LightColors = lightColorScheme(
    primary = PrismaLightPrimary,
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = PrismaLightPrimaryContainer,
    onPrimaryContainer = PrismaLightOnPrimaryContainer,
    secondary = PrismaLightSecondary,
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = PrismaLightSecondaryContainer,
    onSecondaryContainer = PrismaLightOnSecondaryContainer,
    tertiary = PrismaLightHealthy,
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = PrismaLightHealthyContainer,
    onTertiaryContainer = PrismaLightOnHealthyContainer,
    background = PrismaLightBg,
    onBackground = PrismaLightText,
    surface = PrismaLightSurface,
    onSurface = PrismaLightText,
    surfaceVariant = PrismaLightElevated,
    onSurfaceVariant = PrismaLightTextMuted,
    surfaceContainerLowest = PrismaLightSurface,
    surfaceContainerLow = PrismaLightSurfaceLow,
    surfaceContainer = PrismaLightElevated,
    surfaceContainerHigh = PrismaLightSurfaceHigh,
    surfaceContainerHighest = PrismaLightSurfaceHighest,
    outline = PrismaLightBorderStrong,
    outlineVariant = PrismaLightBorder,
    inverseSurface = PrismaLightText,
    inverseOnSurface = PrismaLightBg,
    error = PrismaLightError,
    onError = Color(0xFFFFFFFF),
    errorContainer = PrismaLightErrorContainer,
    onErrorContainer = PrismaLightOnErrorContainer,
)

/**
 * Editorial typographic ramp with generous Vietnamese diacritic clearance
 * and crisp micro-kicker tracking.
 */
private val AuraTypography = Typography(
    displaySmall = TextStyle(fontSize = 32.sp, lineHeight = 40.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.6).sp),
    headlineMedium = TextStyle(fontSize = 25.sp, lineHeight = 33.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.35).sp),
    headlineSmall = TextStyle(fontSize = 21.sp, lineHeight = 29.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
    titleLarge = TextStyle(fontSize = 18.sp, lineHeight = 25.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.15).sp),
    titleMedium = TextStyle(fontSize = 15.5.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp),
    titleSmall = TextStyle(fontSize = 13.5.sp, lineHeight = 19.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 15.5.sp, lineHeight = 23.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 21.sp),
    bodySmall = TextStyle(fontSize = 12.sp, lineHeight = 17.sp, color = Color.Unspecified),
    labelLarge = TextStyle(fontSize = 13.5.sp, lineHeight = 19.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium, letterSpacing = 0.35.sp),
    labelSmall = TextStyle(fontSize = 11.sp, lineHeight = 15.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.5.sp),
)

/**
 * Crisp Japanese editorial corner radii matching PRISMA v3.0:
 * 6dp tags, 8dp chips/tabs, 10-12dp buttons/inputs, 14dp unified glass panels.
 */
private val AuraShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(12.dp),
    large = RoundedCornerShape(14.dp),
    extraLarge = RoundedCornerShape(18.dp),
)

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

@Composable
fun AuraTheme(
    dark: Boolean = isSystemInDarkTheme(),
    dynamic: Boolean = false,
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
