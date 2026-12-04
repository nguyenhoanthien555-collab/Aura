package com.aura.companion.ui.theme

import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.unit.dp

/**
 * Yuna Crystal Editorial Surfaces — Atmospheric mist gradients & hairline glass.
 *
 * Inspired by PRISMA v3.0: quiet negative space, restrained alpha depth (0.04–0.14),
 * and crisp 1dp hairline borders that adapt cleanly between Shiori Light and Aetheria Dark.
 */

@Composable
fun isDarkSurfaceTheme(): Boolean = MaterialTheme.colorScheme.background.red < 0.5f

@Composable
fun prismaSakuraAccent(): Color = if (isDarkSurfaceTheme()) PrismaDarkAccent else PrismaLightAccent

@Composable
fun prismaWarnAccent(): Color = if (isDarkSurfaceTheme()) PrismaDarkWarn else PrismaLightWarn

/**
 * The app's serene atmospheric canvas: a subtle vertical zenith veil tinted by
 * Amethyst Lavender fading effortlessly into the base surface.
 */
@Composable
fun auraBackgroundBrush(): Brush {
    val scheme = MaterialTheme.colorScheme
    val dark = isDarkSurfaceTheme()
    val zenithTint = scheme.primary.copy(alpha = if (dark) 0.085f else 0.055f).compositeOn(scheme.background)
    val horizonTint = scheme.secondary.copy(alpha = if (dark) 0.045f else 0.035f).compositeOn(scheme.background)

    return Brush.verticalGradient(
        listOf(
            zenithTint,
            scheme.background,
            horizonTint,
        )
    )
}

/**
 * The luminous atmospheric wash behind Yuna's Hub hero & feature panels:
 * Lavender → Cerulean Sky → Soft Sakura at whispered editorial opacity.
 */
@Composable
fun auraHeroBrush(): Brush {
    val scheme = MaterialTheme.colorScheme
    val dark = isDarkSurfaceTheme()
    val sakura = prismaSakuraAccent()

    return Brush.linearGradient(
        listOf(
            scheme.primary.copy(alpha = if (dark) 0.16f else 0.10f),
            scheme.secondary.copy(alpha = if (dark) 0.11f else 0.07f),
            sakura.copy(alpha = if (dark) 0.10f else 0.07f),
        )
    )
}

/** A quiet tonal wash for compact telemetry tiles. */
@Composable
fun auraTileBrush(): Brush {
    val scheme = MaterialTheme.colorScheme

    return Brush.verticalGradient(
        listOf(
            scheme.surfaceVariant.copy(alpha = 0.50f),
            scheme.surfaceVariant.copy(alpha = 0.25f),
        )
    )
}

/**
 * Frosted editorial surface with a 1dp hairline edge.
 */
@Composable
fun Modifier.auraGlass(
    shape: Shape,
    tint: Color = MaterialTheme.colorScheme.surface.copy(alpha = 0.86f),
): Modifier = this
    .background(color = tint, shape = shape)
    .border(
        width = 1.dp,
        color = MaterialTheme.colorScheme.outlineVariant,
        shape = shape,
    )

/** Hairline border matching PRISMA's architectural panel edges. */
@Composable
fun Modifier.auraGlassEdge(shape: Shape): Modifier = border(
    width = 1.dp,
    color = MaterialTheme.colorScheme.outlineVariant,
    shape = shape,
)

/**
 * Elevated frosted surface with restrained shadow and crisp hairline edge.
 */
@Composable
fun Modifier.auraGlassBlur(
    shape: Shape,
    tint: Color = MaterialTheme.colorScheme.surface.copy(alpha = 0.94f),
    elevation: androidx.compose.ui.unit.Dp = 2.dp,
    @Suppress("UNUSED_PARAMETER") blurRadius: Float = 24f,
): Modifier {
    return this
        .shadow(elevation = elevation, shape = shape, clip = false)
        .background(color = tint, shape = shape)
        .border(
            width = 1.dp,
            color = MaterialTheme.colorScheme.outlineVariant,
            shape = shape,
        )
}

@Composable
fun rememberReducedMotion(): Boolean {
    if (LocalInspectionMode.current) return false

    val context = LocalContext.current

    return remember(context) {
        runCatching {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f,
            ) == 0f
        }.getOrDefault(false)
    }
}

private fun Color.compositeOn(background: Color): Color = Color(
    red = red * alpha + background.red * (1f - alpha),
    green = green * alpha + background.green * (1f - alpha),
    blue = blue * alpha + background.blue * (1f - alpha),
    alpha = 1f,
)
