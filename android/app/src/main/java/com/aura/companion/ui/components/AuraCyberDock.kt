package com.aura.companion.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.ui.hub.HubRoutes
import com.aura.companion.ui.theme.AuraIcons

/**
 * Yuna's PRISMA Crystal Editorial Bottom Navigation Dock.
 *
 * Grounded edge-to-edge frosted surface anchored by a crisp 1dp top hairline,
 * replacing the bulky floating capsule. Clean 10dp active wash + delicate jewel bar.
 * Automatically tucks away when the soft keyboard opens.
 */
@Composable
fun AuraCyberDock(
    currentRoute: String,
    onNavigate: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val density = LocalDensity.current
    val isKeyboardOpen = WindowInsets.ime.getBottom(density) > 0

    AnimatedVisibility(
        visible = !isKeyboardOpen,
        enter = fadeIn(tween(150)) + expandVertically(expandFrom = Alignment.Bottom),
        exit = fadeOut(tween(120)) + shrinkVertically(shrinkTowards = Alignment.Bottom),
        modifier = modifier,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            color = MaterialTheme.colorScheme.surface.copy(alpha = 0.96f),
            tonalElevation = 0.dp,
            shadowElevation = 0.dp,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .navigationBarsPadding(),
            ) {
                // Crisp 1dp PRISMA top architectural hairline
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(MaterialTheme.colorScheme.outlineVariant),
                )

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 10.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DockTabItem(
                        label = "Trò chuyện",
                        icon = AuraIcons.ChatBubble,
                        selected = currentRoute == "chat" || currentRoute.isEmpty(),
                        onClick = { onNavigate("chat") },
                        modifier = Modifier.weight(1f),
                    )
                    DockTabItem(
                        label = "Báo thức",
                        icon = AuraIcons.Alarm,
                        selected = currentRoute == HubRoutes.ALARMS,
                        onClick = { onNavigate(HubRoutes.ALARMS) },
                        modifier = Modifier.weight(1f),
                    )
                    DockTabItem(
                        label = "Trí nhớ",
                        icon = AuraIcons.KnowledgeGraph,
                        selected = currentRoute == HubRoutes.MEMORY,
                        onClick = { onNavigate(HubRoutes.MEMORY) },
                        modifier = Modifier.weight(1f),
                    )
                    DockTabItem(
                        label = "Trung tâm",
                        icon = AuraIcons.Settings,
                        selected = currentRoute == HubRoutes.HUB ||
                            currentRoute == HubRoutes.TOOLS ||
                            currentRoute == HubRoutes.DIAGNOSTICS ||
                            currentRoute == HubRoutes.AURA,
                        onClick = { onNavigate(HubRoutes.HUB) },
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }
    }
}

@Composable
private fun DockTabItem(
    label: String,
    icon: ImageVector,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val haptic = LocalHapticFeedback.current
    val shape = RoundedCornerShape(10.dp)

    val contentColor by animateColorAsState(
        targetValue = if (selected) {
            MaterialTheme.colorScheme.primary
        } else {
            MaterialTheme.colorScheme.onSurfaceVariant
        },
        animationSpec = tween(160),
        label = "dockTabColor",
    )

    val backgroundAlpha by animateFloatAsState(
        targetValue = if (selected) 0.12f else 0.0f,
        animationSpec = tween(160),
        label = "dockTabBgAlpha",
    )

    val indicatorWidth by animateDpAsState(
        targetValue = if (selected) 16.dp else 0.dp,
        animationSpec = tween(180),
        label = "dockIndicatorWidth",
    )

    Column(
        modifier = modifier
            .clip(shape)
            .background(
                color = MaterialTheme.colorScheme.primary.copy(alpha = backgroundAlpha),
                shape = shape,
            )
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onClick()
                },
            )
            .padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = label,
            tint = contentColor,
            modifier = Modifier.size(19.dp),
        )

        Spacer(modifier = Modifier.height(3.dp))

        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(
                fontSize = 10.5.sp,
                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                letterSpacing = 0.1.sp,
            ),
            color = contentColor,
            maxLines = 1,
        )

        Spacer(modifier = Modifier.height(3.dp))

        Box(
            modifier = Modifier
                .width(indicatorWidth)
                .height(2.dp)
                .background(
                    color = MaterialTheme.colorScheme.primary,
                    shape = CircleShape,
                ),
        )
    }
}
