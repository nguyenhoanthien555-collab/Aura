package com.aura.companion.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.aura.companion.ui.theme.isDarkSurfaceTheme
import com.aura.companion.ui.theme.prismaSakuraAccent

/**
 * Yuna's signature Crystal Crest emblem — directly harmonizing with PRISMA's
 * Japanese geometric crystal aesthetic:
 *  - Open orbital ring with a Lavender → Sky → Sakura gradient stroke
 *  - Delicate inner hairline ring
 *  - Faceted 4-point starlight prism with specular center fold
 *  - Fluid aurora sine wave & luminous core glint
 *
 * Crisp at every scale: 24dp header mark, 56dp Hub crest, 76dp Chat anchor, 160dp Live Call core.
 */
@Composable
fun YunaCrystalCrest(
    size: Dp = 56.dp,
    modifier: Modifier = Modifier,
    pulseScale: Float = 1f,
    accentOverride: Color? = null,
) {
    val scheme = MaterialTheme.colorScheme
    val dark = isDarkSurfaceTheme()
    val primary = accentOverride ?: scheme.primary
    val secondary = scheme.secondary
    val sakura = prismaSakuraAccent()

    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val cx = w / 2f
        val cy = h / 2f
        val r = (minOf(w, h) / 2f) * pulseScale.coerceIn(0.85f, 1.15f)

        val ringBrush = Brush.linearGradient(
            colors = listOf(primary, secondary, sakura),
            start = Offset(w * 0.12f, h * 0.10f),
            end = Offset(w * 0.88f, h * 0.90f),
        )

        val facetBrush = Brush.verticalGradient(
            colors = listOf(
                Color.White.copy(alpha = if (dark) 0.90f else 0.96f),
                primary.copy(alpha = if (dark) 0.34f else 0.24f),
            ),
            startY = cy - r * 0.68f,
            endY = cy + r * 0.68f,
        )

        // Soft ambient halo glow behind the crystal
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(
                    primary.copy(alpha = if (dark) 0.20f else 0.14f),
                    secondary.copy(alpha = if (dark) 0.08f else 0.05f),
                    Color.Transparent,
                ),
                center = Offset(cx, cy),
                radius = r * 1.02f,
            ),
            radius = r * 1.02f,
            center = Offset(cx, cy),
        )

        // Outer open orbital arc (matches PRISMA crest sweep)
        val outerR = r * 0.88f
        val outerStroke = (r * 0.058f).coerceAtLeast(1.4f)
        drawArc(
            brush = ringBrush,
            startAngle = -68f,
            sweepAngle = 308f,
            useCenter = false,
            topLeft = Offset(cx - outerR, cy - outerR),
            size = Size(outerR * 2f, outerR * 2f),
            style = Stroke(width = outerStroke, cap = StrokeCap.Round),
        )

        // Inner hairline orbital ring
        val innerR = r * 0.72f
        drawCircle(
            brush = ringBrush,
            radius = innerR,
            center = Offset(cx, cy),
            alpha = 0.38f,
            style = Stroke(width = (r * 0.022f).coerceAtLeast(0.8f)),
        )

        // Delicate fluid aurora wave crossing behind the prism
        val wavePath = Path().apply {
            moveTo(cx - r * 0.66f, cy + r * 0.04f)
            quadraticTo(cx - r * 0.32f, cy - r * 0.24f, cx, cy + r * 0.02f)
            quadraticTo(cx + r * 0.32f, cy + r * 0.26f, cx + r * 0.66f, cy - r * 0.04f)
        }
        drawPath(
            path = wavePath,
            brush = ringBrush,
            alpha = 0.72f,
            style = Stroke(
                width = (r * 0.046f).coerceAtLeast(1.2f),
                cap = StrokeCap.Round,
            ),
        )

        // Faceted crystalline diamond / starlight prism
        val prismPath = Path().apply {
            moveTo(cx, cy - r * 0.64f)
            lineTo(cx + r * 0.44f, cy + r * 0.18f)
            lineTo(cx, cy + r * 0.56f)
            lineTo(cx - r * 0.44f, cy + r * 0.18f)
            close()
        }
        drawPath(path = prismPath, brush = facetBrush)
        drawPath(
            path = prismPath,
            brush = ringBrush,
            style = Stroke(
                width = (r * 0.048f).coerceAtLeast(1.3f),
                join = StrokeJoin.Round,
            ),
        )

        // Vertical crystalline facet spine highlight
        drawLine(
            color = Color.White.copy(alpha = if (dark) 0.70f else 0.85f),
            start = Offset(cx, cy - r * 0.62f),
            end = Offset(cx, cy + r * 0.54f),
            strokeWidth = (r * 0.024f).coerceAtLeast(0.9f),
        )

        // Luminous core glint
        drawCircle(
            color = Color.White,
            radius = (r * 0.085f).coerceAtLeast(2f),
            center = Offset(cx, cy + r * 0.02f),
        )
    }
}
