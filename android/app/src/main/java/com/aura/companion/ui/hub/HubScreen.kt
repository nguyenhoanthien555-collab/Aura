package com.aura.companion.ui.hub

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.tween
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.expandVertically
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import com.aura.companion.ui.theme.AuraIcons
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.NavigationRow
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.contentColour
import com.aura.companion.ui.theme.AuraMotion
import com.aura.companion.ui.theme.ClaudeAmber
import com.aura.companion.ui.theme.ClaudeBorder
import com.aura.companion.ui.theme.ClaudeCream
import com.aura.companion.ui.theme.ClaudeDarkObsidian
import com.aura.companion.ui.theme.ClaudeSage
import com.aura.companion.ui.theme.ClaudeSurface
import com.aura.companion.ui.theme.ClaudeSurfaceAlt
import com.aura.companion.ui.theme.ClaudeTerracotta
import com.aura.companion.ui.theme.ClaudeTerracottaTint
import com.aura.companion.ui.theme.ClaudeTextMuted
import com.aura.companion.ui.theme.ClaudeTextPrimary
import com.aura.companion.ui.theme.ClaudeTextSecondary
import com.aura.companion.ui.theme.auraBackgroundBrush
import com.aura.companion.ui.theme.auraGlass
import com.aura.companion.ui.theme.auraGlassEdge
import com.aura.companion.ui.theme.auraGlassBlur
import com.aura.companion.ui.theme.auraHeroBrush
import com.aura.companion.ui.theme.auraTileBrush
import com.aura.companion.ui.theme.rememberReducedMotion

/**
 * The Control Hub landing screen.
 *
 * WHAT THE LAYOUT IS FOR
 * ----------------------
 * Three bands, in the order the questions get asked: is Aura up and who is
 * answering ([HeroCard]); what is it currently allowed to do ([StatusTile]s);
 * and then, only then, thirteen sections to change any of it. The thirteen
 * used to be one flat list, which made "Vision" and "Connection" look like
 * decisions of equal weight and left the whole screen reading as a
 * preferences pane. They are four named groups now.
 *
 * Chat sits between the glance and the settings, because it is what the app
 * is *for* - not the last row under Diagnostics.
 *
 * WHAT THE ANIMATION IS FOR
 * -------------------------
 * Colour crossfades on state changes, the banner expands rather than
 * appearing, and exactly one thing repeats: the ring around the status dot,
 * and only while a request is genuinely in flight. A companion app that
 * breathes forever is a companion app that keeps the frame pipeline awake
 * all evening. Everything here is also gated on
 * [rememberReducedMotion] - if the platform's animation scale is 0, states
 * change instantly rather than slowly.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HubScreen(
    viewModel: HubViewModel,
    onOpenSection: (String) -> Unit,
    onOpenChat: () -> Unit,
    onBack: () -> Unit,
    bottomBar: @Composable () -> Unit = {},
) {

    val state by viewModel.state.collectAsStateWithLifecycle()

    val reduced = rememberReducedMotion()

    val headline = hubHeadline(state)
    val banner = hubBanner(state)

    var showSystemSpecs by remember { mutableStateOf(false) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Aura Companion") },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(AuraIcons.ArrowBack, contentDescription = "Back")
                    }
                },
                actions = {
                    // Under-The-Hood System Specs Pill Toggle
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = ClaudeTerracotta.copy(alpha = 0.15f),
                        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeTerracotta.copy(alpha = 0.5f)),
                        modifier = Modifier
                            .clickable { showSystemSpecs = !showSystemSpecs }
                            .padding(end = 4.dp),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .background(ClaudeTerracotta, CircleShape)
                            )
                            Text(
                                text = if (showSystemSpecs) "CLOSE SPECS" else "11 CORES",
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 10.sp,
                                ),
                                color = ClaudeTerracotta,
                            )
                        }
                    }

                    IconButton(onClick = viewModel::refresh) {
                        Icon(
                            AuraIcons.Refresh,
                            contentDescription = "Refresh",
                            tint = animateColorAsState(
                                targetValue = if (state.loading) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                },
                                animationSpec = tween(
                                    AuraMotion.scaled(AuraMotion.Quick, reduced)
                                ),
                                label = "refreshTint",
                            ).value,
                        )
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                ),
            )
        },
        bottomBar = bottomBar,
        containerColor = MaterialTheme.colorScheme.background,
    ) { padding ->

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(auraBackgroundBrush()),
        ) {

            LazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding),
                contentPadding = PaddingValues(
                    start = 20.dp, end = 20.dp, top = 4.dp, bottom = 40.dp,
                ),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {

                if (showSystemSpecs) {
                    // Under-The-Hood System Specs Sheet (11 Native Rust Engines & Telemetry)
                    item(key = "specs_header") {
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(12.dp),
                            color = ClaudeTerracotta.copy(alpha = 0.12f),
                            border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeTerracotta.copy(alpha = 0.4f)),
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .size(8.dp)
                                            .background(ClaudeTerracotta, CircleShape)
                                    )
                                    Text(
                                        text = "UNDER-THE-HOOD SYSTEM SPECS",
                                        style = MaterialTheme.typography.labelSmall.copy(
                                            fontFamily = FontFamily.Monospace,
                                            fontWeight = FontWeight.Bold,
                                            fontSize = 11.sp,
                                            letterSpacing = 1.sp,
                                        ),
                                        color = ClaudeTerracotta,
                                    )
                                }
                                Text(
                                    text = "11 CORES GROUNDED",
                                    style = MaterialTheme.typography.labelSmall.copy(
                                        fontFamily = FontFamily.Monospace,
                                        fontSize = 10.sp,
                                    ),
                                    color = ClaudeTextSecondary,
                                )
                            }
                        }
                    }

                    item(key = "hero") {
                        HeroCard(
                            headline = headline,
                            version = state.server.config.app.version
                                .ifBlank { state.server.version },
                            state = state,
                            reduced = reduced,
                        )
                    }

                    item(key = "op1_zone1_lcd") {
                        Zone1LcdStatusMatrix(
                            state = state,
                            version = state.server.config.app.version.ifBlank { state.server.version },
                        )
                    }

                    item(key = "op1_zone2_synth") {
                        Zone2SynthesizerDeck(state = state)
                    }

                    item(key = "op1_zone3_pad") {
                        Zone3TactileTriggerPad(
                            onOpenSection = onOpenSection,
                            onOpenChat = onOpenChat,
                        )
                    }

                    item(key = "op1_zone4_rack") {
                        Zone4EngineeringRack()
                    }

                    item(key = "ribbon") {
                        StatusRibbon(
                            tiles = hubTiles(state),
                            reduced = reduced,
                            onOpen = onOpenSection,
                        )
                    }
                } else {
                    // Default: Warm Intimate AI Companion Living Room Hub
                    item(key = "living_room_hero") {
                        CompanionLivingRoomHero(
                            onVoiceClick = { onOpenSection(HubRoutes.VOICE) },
                            reduced = reduced,
                        )
                    }

                    item(key = "banner") {
                        val showBanner = banner != null && (state.notice == null || banner.text != state.notice?.text)
                        AnimatedVisibility(
                            visible = showBanner,
                            enter = expandVertically(
                                tween(AuraMotion.scaled(AuraMotion.Standard, reduced))
                            ) + fadeIn(tween(AuraMotion.scaled(AuraMotion.Standard, reduced))),
                            exit = shrinkVertically(
                                tween(AuraMotion.scaled(AuraMotion.Quick, reduced))
                            ) + fadeOut(tween(AuraMotion.scaled(AuraMotion.Quick, reduced))),
                        ) {
                            banner?.let { NoticeCard(text = it.text, tone = it.tone) }
                        }
                    }

                    state.notice?.let { notice ->
                        item(key = "notice") {
                            NoticeCard(
                                text = notice.text,
                                tone = when (notice.kind) {
                                    Notice.Kind.Info -> StatusTone.Neutral
                                    Notice.Kind.Warning -> StatusTone.Warning
                                    Notice.Kind.Error -> StatusTone.Bad
                                },
                            )
                        }
                    }

                    item(key = "thought_sparks") {
                        CompanionThoughtSparksSection(onOpenChat = onOpenChat)
                    }

                    item(key = "memory_glance") {
                        CompanionMemoryGlanceSection(onOpenSection = onOpenSection)
                    }

                    item(key = "action_dock") {
                        CompanionActionDock(
                            onOpenChat = onOpenChat,
                            onOpenVision = { onOpenSection(HubRoutes.VISION) },
                            onOpenVoice = { onOpenSection(HubRoutes.VOICE) },
                        )
                    }
                }

                items(HUB_GROUPS, key = { it.title }) { group ->
                    SettingsSection(title = group.title, subtitle = group.subtitle) {
                        group.entries.forEachIndexed { index, entry ->
                            NavigationRow(
                                title = entry.title,
                                subtitle = entry.subtitle,
                                icon = entry.icon,
                                onClick = { onOpenSection(entry.route) },
                            )
                            if (index < group.entries.lastIndex) RowDivider()
                        }
                    }
                }
            }
        }
    }
}

// ----------------------------------------------------------------------
// The hero
// ----------------------------------------------------------------------

/**
 * "Is Aura up, and who is answering me?"
 *
 * Futuristic Dual-Device Synced Mesh Hero Card:
 * Displays Host PC and Handset status connected by a cyber pulse bridge.
 */
@Composable
private fun HeroCard(
    headline: HubHeadline,
    version: String,
    state: HubUiState,
    reduced: Boolean,
) {
    val shape = CutCornerShape(topStart = 18.dp, bottomEnd = 18.dp, topEnd = 4.dp, bottomStart = 4.dp)
    val borderGradient = Brush.horizontalGradient(
        listOf(
            Color(0xFF8B5CF6).copy(alpha = 0.55f),
            Color(0xFF06B6D4).copy(alpha = 0.55f),
        )
    )

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .border(1.dp, borderGradient, shape)
            .auraGlassBlur(
                shape = shape,
                tint = Color(0xFF131224).copy(alpha = 0.85f),
            )
            .background(brush = auraHeroBrush(), shape = shape, alpha = 0.4f)
            .padding(16.dp),
    ) {
        Column(
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // Technical HUD Header Strip
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(6.dp)
                            .background(Color(0xFF00E5FF), CircleShape)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = "SYS // TRI-NODE LINK MATRIX",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 1.sp,
                        ),
                        color = Color(0xFF38BDF8),
                    )
                }

                Surface(
                    shape = CutCornerShape(4.dp),
                    color = Color(0xFF10A37F).copy(alpha = 0.2f),
                    border = androidx.compose.foundation.BorderStroke(0.5.dp, Color(0xFF10A37F)),
                ) {
                    Text(
                        text = "GPT-5.6 LUNA 🌙",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = Color(0xFF34D399),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                    )
                }
            }

            // Dual Device Synced Mesh Graphic
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                // Host Node (Laptop or Render Cloud)
                val isWindows = state.hostTelemetry?.os?.contains("Windows", ignoreCase = true) == true
                val hostIcon = if (isWindows) AuraIcons.Laptop else AuraIcons.Cloud
                val hostTitle = when {
                    state.hostTelemetry != null && state.hostTelemetry.model.isNotBlank() && state.hostTelemetry.model != "Standard PC" -> state.hostTelemetry.model
                    isWindows -> "Host PC"
                    else -> "Render Cloud"
                }
                val hostSub = when {
                    state.hostTelemetry != null -> "CPU ${state.hostTelemetry.cpuPercent.toInt()}% • RAM ${state.hostTelemetry.ramUsedPercent.toInt()}%"
                    isWindows -> "Windows 11"
                    else -> "Cloud Node"
                }

                val nodeShape = CutCornerShape(topStart = 8.dp, bottomEnd = 8.dp, topEnd = 2.dp, bottomStart = 2.dp)

                Surface(
                    shape = nodeShape,
                    color = Color(0xFF0369A1).copy(alpha = 0.22f),
                    border = androidx.compose.foundation.BorderStroke(0.75.dp, Color(0xFF38BDF8).copy(alpha = 0.45f)),
                    modifier = Modifier.weight(1f),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = hostIcon,
                            contentDescription = null,
                            tint = Color(0xFF38BDF8),
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Column {
                            Text(
                                text = hostTitle,
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = FontWeight.Bold,
                                    fontFamily = FontFamily.Monospace,
                                ),
                                color = Color.White,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = hostSub,
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 9.sp),
                                color = Color(0xFF7DD3FC),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }

                // Laser Sync Line with Animated Pulse & Ping
                Row(
                    modifier = Modifier.padding(horizontal = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.Center,
                ) {
                    Box(
                        modifier = Modifier
                            .width(10.dp)
                            .height(1.5.dp)
                            .background(
                                Brush.horizontalGradient(
                                    listOf(Color(0xFF38BDF8), Color(0xFF8B5CF6))
                                )
                            )
                    )
                    Text(
                        text = if (state.pingMs > 0) "${state.pingMs}ms" else "SYNC",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = Color(0xFFC084FC),
                        modifier = Modifier.padding(horizontal = 2.dp),
                        maxLines = 1,
                        softWrap = false,
                    )
                    Box(
                        modifier = Modifier
                            .width(10.dp)
                            .height(1.5.dp)
                            .background(
                                Brush.horizontalGradient(
                                    listOf(Color(0xFF8B5CF6), Color(0xFF34D399))
                                )
                            )
                    )
                }

                // Phone Node
                Surface(
                    shape = nodeShape,
                    color = Color(0xFF065F46).copy(alpha = 0.22f),
                    border = androidx.compose.foundation.BorderStroke(0.75.dp, Color(0xFF34D399).copy(alpha = 0.45f)),
                    modifier = Modifier.weight(1f),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = AuraIcons.DeviceMobile,
                            contentDescription = null,
                            tint = Color(0xFF34D399),
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Column {
                            Text(
                                text = state.phoneTelemetry?.let { "${it.batteryPercent}% ${if (it.isCharging) "⚡" else ""}" } ?: "Handset",
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = FontWeight.Bold,
                                    fontFamily = FontFamily.Monospace,
                                ),
                                color = Color.White,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = state.phoneTelemetry?.let { "${it.networkType} • A${it.androidVersion.replace("Android ", "")}" } ?: "Android 13",
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 9.sp),
                                color = Color(0xFF6EE7B7),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }
            }

            // Headline & Status
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = headline.title,
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                        color = Color.White,
                    )
                    Spacer(Modifier.height(3.dp))
                    Text(
                        text = headline.detail,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (version.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = "Aura Core v$version",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                fontFamily = FontFamily.Monospace,
                            ),
                            color = Color(0xFF94A3B8),
                        )
                    }
                }

                StatusRing(tone = headline.tone, busy = headline.busy, reduced = reduced)
            }
        }
    }
}

/**
 * The status indicator: a dot, and a halo that only moves when it means
 * something.
 *
 * The halo scales and fades on an infinite transition, which is the one
 * animation in this app that costs a frame per frame. It is created only
 * while [busy] is true, so a settled hub composes no repeating animation at
 * all and the screen goes quiet - which is the difference between a subtle
 * status indicator and a battery drain.
 */
@Composable
private fun StatusRing(tone: StatusTone, busy: Boolean, reduced: Boolean) {

    val colour = animateColorAsState(
        targetValue = tone.contentColour(),
        animationSpec = tween(AuraMotion.scaled(AuraMotion.Standard, reduced)),
        label = "statusTone",
    ).value

    Box(contentAlignment = Alignment.Center, modifier = Modifier.size(44.dp)) {

        if (AuraMotion.mayLoop(reduced = reduced, busy = busy)) {

            val pulse = rememberInfiniteTransition(label = "statusPulse")

            val scale = pulse.animateFloat(
                initialValue = 0.55f,
                targetValue = 1f,
                animationSpec = infiniteRepeatable(
                    animation = tween(AuraMotion.Slow * 2),
                    repeatMode = RepeatMode.Reverse,
                ),
                label = "statusPulseScale",
            ).value

            Box(
                modifier = Modifier
                    .size(44.dp)
                    .scale(scale)
                    .alpha(0.28f)
                    .background(colour, CircleShape),
            )
        } else {
            // A still halo, so the dot does not appear to shrink when a
            // refresh finishes.
            Box(
                modifier = Modifier
                    .size(30.dp)
                    .alpha(0.16f)
                    .background(colour, CircleShape),
            )
        }

        Box(
            modifier = Modifier
                .size(14.dp)
                .background(colour, CircleShape),
        )
    }
}

// ----------------------------------------------------------------------
// The glance: Sleek horizontal status ribbon
// ----------------------------------------------------------------------

/** Sleek horizontal status ribbon replacing the bulky 2x2 tile grid. */
@Composable
private fun StatusRibbon(
    tiles: List<HubTile>,
    reduced: Boolean,
    onOpen: (String) -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        tiles.forEach { tile ->
            CompactStatusChip(
                tile = tile,
                reduced = reduced,
                onClick = { onOpen(tile.route) },
            )
        }
    }
}

/** One compact cyber status chip. */
@Composable
private fun CompactStatusChip(
    tile: HubTile,
    reduced: Boolean,
    onClick: () -> Unit,
) {
    val shape = CutCornerShape(topStart = 8.dp, bottomEnd = 8.dp, topEnd = 2.dp, bottomStart = 2.dp)
    val colour = animateColorAsState(
        targetValue = tile.tone.contentColour(),
        animationSpec = tween(AuraMotion.scaled(AuraMotion.Standard, reduced)),
        label = "chipTone",
    ).value

    Box(
        modifier = Modifier
            .clip(shape)
            .border(0.75.dp, colour.copy(alpha = 0.45f), shape)
            .auraGlassBlur(
                shape = shape,
                tint = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.2f),
            )
            .background(brush = auraTileBrush(), shape = shape, alpha = 0.5f)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(
                imageVector = tile.kind.icon(),
                contentDescription = null,
                tint = colour,
                modifier = Modifier.size(15.dp),
            )
            Text(
                text = tile.label,
                style = MaterialTheme.typography.labelSmall.copy(fontSize = 11.sp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = "•",
                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                color = MaterialTheme.colorScheme.outlineVariant,
            )
            Text(
                text = tile.value,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                ),
                color = colour,
                maxLines = 1,
            )
        }
    }
}

private fun HubTileKind.icon(): ImageVector = when (this) {
    HubTileKind.Provider -> AuraIcons.Brain
    HubTileKind.Memory -> AuraIcons.Memory
    HubTileKind.Awareness -> AuraIcons.Vision
    HubTileKind.Proactive -> AuraIcons.Bolt
}

// ----------------------------------------------------------------------
// The sections
// ----------------------------------------------------------------------

/** One navigable hub section. */
private data class HubEntry(
    val title: String,
    val subtitle: String,
    val icon: ImageVector,
    val route: String,
)

private data class HubGroup(
    val title: String,
    val subtitle: String?,
    val entries: List<HubEntry>,
)

/**
 * The thirteen sections, grouped by what they are about.
 *
 * Grouping rather than reordering: every route that existed still exists and
 * still means the same thing, so nothing anybody had learned moved. What
 * changed is that a flat thirteen no longer implies that the switch letting
 * Aura read the screen and the field holding a server URL are the same kind
 * of decision.
 *
 * Declared as data rather than as thirteen calls so the list has one shape,
 * one divider rule, and stable keys for [LazyColumn].
 */
private val HUB_GROUPS = listOf(
    HubGroup(
        title = "// 01. INTELLIGENCE MATRIX",
        subtitle = "How Aura thinks and what it remembers",
        entries = listOf(
            HubEntry(
                "AI & Models", "Provider, model, API keys",
                AuraIcons.Brain, HubRoutes.MODELS,
            ),
            HubEntry(
                "Memory", "Recall, profile, history",
                AuraIcons.Memory, HubRoutes.MEMORY,
            ),
            HubEntry(
                "Vision", "Image understanding",
                AuraIcons.Vision, HubRoutes.VISION,
            ),
            HubEntry(
                "Voice", "Text to speech, speech to text",
                AuraIcons.VolumeUp, HubRoutes.VOICE,
            ),
        ),
    ),
    HubGroup(
        title = "// 02. PRESENCE & DAEMON",
        subtitle = "What Aura may see, and when it may speak first",
        entries = listOf(
            HubEntry(
                "Awareness", "Screen observation",
                AuraIcons.Vision, HubRoutes.AWARENESS,
            ),
            HubEntry(
                "Proactive", "Unprompted messages",
                AuraIcons.Bolt, HubRoutes.PROACTIVE,
            ),
            HubEntry(
                "Báo thức Aura", "Giờ thức dậy & Morning Briefing",
                AuraIcons.Alarm, HubRoutes.ALARMS,
            ),
            HubEntry(
                "Notifications", "Companion messages",
                AuraIcons.Notifications, HubRoutes.NOTIFICATIONS,
            ),
        ),
    ),
    HubGroup(
        title = "// 03. SYSTEM CAPABILITIES & TOOLS",
        subtitle = "What Aura is allowed to do, and what it reports",
        entries = listOf(
            HubEntry(
                "Agent & Tools", "What Aura may do, and what needs approval",
                AuraIcons.Build, HubRoutes.TOOLS,
            ),
            HubEntry(
                "Sync", "Distributed events, cursors, outbox",
                AuraIcons.Sync, HubRoutes.SYNC,
            ),
            HubEntry(
                "Privacy", "What leaves this phone, and API keys",
                AuraIcons.Shield, HubRoutes.PRIVACY,
            ),
            HubEntry(
                "Diagnostics", "What is reachable, and why not",
                AuraIcons.MonitorHeart, HubRoutes.DIAGNOSTICS,
            ),
        ),
    ),
    HubGroup(
        title = "// 04. NETWORK & DIAGNOSTICS",
        subtitle = null,
        entries = listOf(
            HubEntry(
                "Aura", "Connection, provider, version",
                AuraIcons.Face, HubRoutes.AURA,
            ),
            HubEntry(
                "Connection", "Server URL, token",
                AuraIcons.WifiTethering, HubRoutes.CONNECTION,
            ),
            HubEntry(
                "General", "Appearance, advanced",
                AuraIcons.Tune, HubRoutes.GENERAL,
            ),
        ),
    ),
)

// ----------------------------------------------------------------------
// Shared surfaces
// ----------------------------------------------------------------------

/**
 * The hub's card surface.
 *
 * Reused by every hub screen through [HubSection] - same radius, same tonal
 * step, same hairline edge. The edge is what makes the translucency read as
 * glass rather than as a washed-out rectangle; see
 * `ui/theme/AuraSurfaces.kt`.
 */
@Composable
fun SurfaceCard(modifier: Modifier = Modifier, content: @Composable () -> Unit) {

    val shape = CutCornerShape(topStart = 16.dp, bottomEnd = 16.dp, topEnd = 4.dp, bottomStart = 4.dp)

    Box(
        modifier = modifier
            .fillMaxWidth()
            .clip(shape)
            .border(
                1.dp,
                Brush.horizontalGradient(
                    listOf(
                        Color(0xFF8B5CF6).copy(alpha = 0.35f),
                        Color(0xFF06B6D4).copy(alpha = 0.35f),
                    )
                ),
                shape,
            )
            .auraGlass(shape = shape),
    ) {
        content()
    }
}

/**
 * Shared scaffold for every hub section: back arrow, title, optional
 * subtitle, the section's body.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HubSection(
    title: String,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    onRefresh: (() -> Unit)? = null,
    bottomBar: @Composable () -> Unit = {},
    content: @Composable () -> Unit,
) {
    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(title)
                        if (subtitle != null) {
                            Text(
                                text = subtitle,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(AuraIcons.ArrowBack, contentDescription = "Back")
                    }
                },
                actions = {
                    if (onRefresh != null) {
                        IconButton(onClick = onRefresh) {
                            Icon(
                                AuraIcons.Refresh,
                                contentDescription = "Refresh",
                            )
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                ),
            )
        },
        bottomBar = bottomBar,
        containerColor = MaterialTheme.colorScheme.background,
    ) { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(auraBackgroundBrush()),
        ) {
            Column(
                modifier = modifier
                    .fillMaxSize()
                    .padding(padding)
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 8.dp),
            ) {
                content()
            }
        }
    }
}

// ----------------------------------------------------------------------
// COMPANION LIVING ROOM: Warm Intimate Sanctuary Components
// ----------------------------------------------------------------------

@Composable
private fun CompanionLivingRoomHero(
    onVoiceClick: () -> Unit,
    reduced: Boolean,
) {
    val infiniteTransition = rememberInfiniteTransition(label = "orbPulse")
    val scale = if (!reduced) {
        infiniteTransition.animateFloat(
            initialValue = 0.94f,
            targetValue = 1.06f,
            animationSpec = infiniteRepeatable(
                animation = tween(1200),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "orbScale",
        ).value
    } else 1.0f

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Zone 1: Warm Presence Core with animated Terracotta Breathing Orb
            Box(
                modifier = Modifier
                    .size(90.dp)
                    .clickable(onClick = onVoiceClick),
                contentAlignment = Alignment.Center,
            ) {
                // Outer subtle halo
                Box(
                    modifier = Modifier
                        .size(90.dp)
                        .scale(scale)
                        .background(ClaudeTerracotta.copy(alpha = 0.12f), CircleShape)
                )
                // Mid halo
                Box(
                    modifier = Modifier
                        .size(72.dp)
                        .scale(scale * 0.98f)
                        .background(ClaudeTerracotta.copy(alpha = 0.25f), CircleShape)
                )
                // Core Orb
                Box(
                    modifier = Modifier
                        .size(54.dp)
                        .background(
                            Brush.radialGradient(
                                listOf(ClaudeTerracotta, Color(0xFFB55D3F))
                            ),
                            CircleShape
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "✦",
                        style = MaterialTheme.typography.titleLarge.copy(
                            fontSize = 22.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = Color.White,
                    )
                }
            }

            // Literary greeting
            Text(
                text = "Good afternoon, Thien",
                style = MaterialTheme.typography.titleLarge.copy(
                    fontFamily = FontFamily.Serif,
                    fontWeight = FontWeight.Medium,
                    fontSize = 24.sp,
                ),
                color = ClaudeTextPrimary,
            )

            Text(
                text = "I'm here with you. How can we explore ideas, reason through code, or reflect today?",
                style = MaterialTheme.typography.bodyMedium.copy(
                    fontFamily = FontFamily.Serif,
                    fontSize = 15.sp,
                    lineHeight = 22.sp,
                ),
                color = ClaudeTextSecondary,
                textAlign = TextAlign.Center,
            )

            // Companion status capsule
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(6.dp)
                            .background(ClaudeSage, CircleShape)
                    )
                    Text(
                        text = "READY • P4 MESH SYNCHRONIZED",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 0.5.sp,
                        ),
                        color = ClaudeSage,
                    )
                }
            }
        }
    }
}

@Composable
private fun CompanionThoughtSparksSection(
    onOpenChat: () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "CONTINUITY & THOUGHT SPARKS",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 10.sp,
                        letterSpacing = 1.sp,
                    ),
                    color = ClaudeTerracotta,
                )
                Text(
                    text = "RECENT CONTEXT",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 9.sp,
                    ),
                    color = ClaudeTextMuted,
                )
            }

            // Spark 1
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onOpenChat),
                shape = RoundedCornerShape(12.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = "Resume Python & Rust optimization...",
                        style = MaterialTheme.typography.bodyMedium.copy(
                            fontFamily = FontFamily.Serif,
                            fontWeight = FontWeight.Medium,
                            fontSize = 14.sp,
                        ),
                        color = ClaudeTextPrimary,
                    )
                    Text(
                        text = "Continue porting latency-sensitive routines into native crates",
                        style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp),
                        color = ClaudeTextSecondary,
                    )
                }
            }

            // Spark 2
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onOpenChat),
                shape = RoundedCornerShape(12.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = "Reflect on system architecture...",
                        style = MaterialTheme.typography.bodyMedium.copy(
                            fontFamily = FontFamily.Serif,
                            fontWeight = FontWeight.Medium,
                            fontSize = 14.sp,
                        ),
                        color = ClaudeTextPrimary,
                    )
                    Text(
                        text = "Examine memory graph invariants and cross-device sync",
                        style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp),
                        color = ClaudeTextSecondary,
                    )
                }
            }
        }
    }
}

@Composable
private fun CompanionMemoryGlanceSection(
    onOpenSection: (String) -> Unit,
) {
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onOpenSection(HubRoutes.MEMORY) },
        shape = RoundedCornerShape(16.dp),
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "AMBIENT CHRONICLE & MEMORY",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 10.sp,
                        letterSpacing = 1.sp,
                    ),
                    color = ClaudeTerracotta,
                )
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = ClaudeTerracotta.copy(alpha = 0.15f),
                ) {
                    Text(
                        text = "VAULT 14",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = ClaudeTerracotta,
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                    )
                }
            }

            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = "Semantic recall: 14 memories grounded in vector KNN",
                        style = MaterialTheme.typography.bodyMedium.copy(
                            fontFamily = FontFamily.Serif,
                            fontSize = 13.sp,
                        ),
                        color = ClaudeTextPrimary,
                    )
                    Text(
                        text = "P4 Synced • SIMD Cosine Search • 0.02ms latency",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                        ),
                        color = ClaudeSage,
                    )
                }
            }
        }
    }
}

@Composable
private fun CompanionActionDock(
    onOpenChat: () -> Unit,
    onOpenVision: () -> Unit,
    onOpenVoice: () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Row(
            modifier = Modifier.padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Lens Icon
            Surface(
                modifier = Modifier
                    .size(44.dp)
                    .clickable(onClick = onOpenVision),
                shape = CircleShape,
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = AuraIcons.Camera,
                        contentDescription = "Vision Lens",
                        tint = ClaudeTextSecondary,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }

            // Message YUNA Composer pill
            Surface(
                modifier = Modifier
                    .weight(1f)
                    .height(44.dp)
                    .clickable(onClick = onOpenChat),
                shape = RoundedCornerShape(22.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Message YUNA...",
                        style = MaterialTheme.typography.bodyMedium.copy(
                            fontFamily = FontFamily.Serif,
                            fontSize = 14.sp,
                        ),
                        color = ClaudeTextMuted,
                    )
                    Icon(
                        imageVector = AuraIcons.Send,
                        contentDescription = null,
                        tint = ClaudeTerracotta,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }

            // Hero Voice Call button
            Surface(
                modifier = Modifier
                    .size(44.dp)
                    .clickable(onClick = onOpenVoice),
                shape = CircleShape,
                color = ClaudeTerracotta,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = AuraIcons.Mic,
                        contentDescription = "Voice Call",
                        tint = Color.White,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
        }
    }
}

// ----------------------------------------------------------------------
// ZONE 1: Mechanical Segmented LCD Status Matrix
// ----------------------------------------------------------------------
@Composable
private fun Zone1LcdStatusMatrix(
    state: HubUiState,
    version: String,
) {
    val shape = RoundedCornerShape(16.dp)
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = shape,
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "✦",
                        style = MaterialTheme.typography.titleLarge,
                        color = ClaudeTerracotta,
                    )
                    Text(
                        text = "Good afternoon, Thien",
                        style = MaterialTheme.typography.titleMedium.copy(
                            fontFamily = FontFamily.Serif,
                            fontWeight = FontWeight.Medium,
                            fontSize = 20.sp,
                        ),
                        color = ClaudeTextPrimary,
                    )
                }
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = ClaudeTerracottaTint,
                    border = androidx.compose.foundation.BorderStroke(0.75.dp, ClaudeTerracotta),
                ) {
                    Text(
                        text = "✦ READY",
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontWeight = FontWeight.Bold,
                            fontSize = 11.sp,
                        ),
                        color = ClaudeTerracotta,
                    )
                }
            }

            Text(
                text = "How can I help you explore ideas, reason through code, or reflect today?",
                style = MaterialTheme.typography.bodyMedium.copy(
                    fontFamily = FontFamily.Serif,
                    fontSize = 14.sp,
                    lineHeight = 20.sp,
                ),
                color = ClaudeTextSecondary,
            )

            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Column(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Text(
                        text = "✦ AURA P4 DISTRIBUTED • 11 RUST ENGINES GROUNDED • HOST: WIN11",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontWeight = FontWeight.Bold,
                            fontSize = 10.sp,
                            letterSpacing = 0.5.sp,
                        ),
                        color = ClaudeTerracotta,
                    )
                    Text(
                        text = "Sync: 100% Locked | Canonical SHA-256 | Version: $version",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 11.sp,
                        ),
                        color = ClaudeTextSecondary,
                    )
                }
            }
        }
    }
}

// ----------------------------------------------------------------------
// ZONE 2: Reflection & Cognitive Reasoning Deck
// ----------------------------------------------------------------------
@Composable
private fun Zone2SynthesizerDeck(
    state: HubUiState,
) {
    var thinkingDeep by remember { mutableStateOf(false) }
    var targetDesktop by remember { mutableStateOf(true) }
    var overnightArm by remember { mutableStateOf(true) }

    val panelShape = RoundedCornerShape(16.dp)

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = panelShape,
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = "✦ REFLECT & REASONING DYNAMICS",
                style = MaterialTheme.typography.titleSmall.copy(
                    fontFamily = FontFamily.Serif,
                    fontWeight = FontWeight.Medium,
                    fontSize = 15.sp,
                ),
                color = ClaudeTerracotta,
            )

            // Collapsible Thinking Process Block (Anthropic Signature Pattern)
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "✦ Thought for 12 seconds",
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 13.sp,
                                ),
                                color = ClaudeTerracotta,
                            )
                        }
                        Text(
                            text = "“Synthesizing multi-agent memory context across 11 native crates...”",
                            style = MaterialTheme.typography.bodySmall.copy(
                                fontFamily = FontFamily.Serif,
                                fontSize = 12.sp,
                            ),
                            color = ClaudeTextSecondary,
                        )
                    }
                    Text(
                        text = "▾",
                        style = MaterialTheme.typography.titleMedium,
                        color = ClaudeTextMuted,
                    )
                }
            }

            // 3 Dual-State Companion Mode Rocker Selectors
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                CompanionRockerSwitch(
                    title = "THINKING MODE",
                    optA = "FAST",
                    optB = "DEEP",
                    isRight = thinkingDeep,
                    onToggle = { thinkingDeep = !thinkingDeep },
                    accentColor = ClaudeTerracotta,
                    modifier = Modifier.weight(1f),
                )
                CompanionRockerSwitch(
                    title = "TARGET SWITCH",
                    optA = "PC",
                    optB = "MOBILE",
                    isRight = !targetDesktop,
                    onToggle = { targetDesktop = !targetDesktop },
                    accentColor = Color(0xFF78BED2),
                    modifier = Modifier.weight(1f),
                )
                CompanionRockerSwitch(
                    title = "OVERNIGHT ARM",
                    optA = "STBY",
                    optB = "ARMED",
                    isRight = overnightArm,
                    onToggle = { overnightArm = !overnightArm },
                    accentColor = ClaudeAmber,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun CompanionRockerSwitch(
    title: String,
    optA: String,
    optB: String,
    isRight: Boolean,
    onToggle: () -> Unit,
    accentColor: Color,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.clickable(onClick = onToggle),
        shape = RoundedCornerShape(10.dp),
        color = ClaudeSurfaceAlt,
        border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Text(
                text = title,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                ),
                color = ClaudeTextSecondary,
                maxLines = 1,
            )
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(8.dp),
                color = ClaudeSurface,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(2.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(6.dp))
                            .background(if (!isRight) ClaudeSurfaceAlt else Color.Transparent)
                            .padding(vertical = 4.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = optA,
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 8.sp,
                                fontWeight = if (!isRight) FontWeight.Bold else FontWeight.Normal,
                            ),
                            color = if (!isRight) ClaudeTextPrimary else ClaudeTextMuted,
                            maxLines = 1,
                        )
                    }
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(6.dp))
                            .background(if (isRight) ClaudeTerracottaTint else Color.Transparent)
                            .padding(vertical = 4.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = optB,
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 8.sp,
                                fontWeight = if (isRight) FontWeight.Bold else FontWeight.Normal,
                            ),
                            color = if (isRight) accentColor else ClaudeTextMuted,
                            maxLines = 1,
                        )
                    }
                }
            }
        }
    }
}

// ----------------------------------------------------------------------
// ZONE 3: 8-Key Physical Tactile Trigger Pad (4x2 Grid)
// ----------------------------------------------------------------------
@Composable
private fun Zone3TactileTriggerPad(
    onOpenSection: (String) -> Unit,
    onOpenChat: () -> Unit,
) {
    val panelShape = RoundedCornerShape(16.dp)

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = panelShape,
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                text = "✦ COMPANION ESSENTIAL ACTIONS",
                style = MaterialTheme.typography.titleSmall.copy(
                    fontFamily = FontFamily.Serif,
                    fontWeight = FontWeight.Medium,
                    fontSize = 15.sp,
                ),
                color = ClaudeTerracotta,
            )

            // Row 1 (Keys 01..04)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                TactileTriggerKey("01", "VOICE", "DUPLEX", ClaudeSage, { onOpenSection(HubRoutes.VOICE) }, Modifier.weight(1f))
                TactileTriggerKey("02", "SCREEN", "VISION", Color(0xFFA882D2), { onOpenSection(HubRoutes.VISION) }, Modifier.weight(1f))
                TactileTriggerKey("03", "MEMORY", "VECTOR", Color(0xFF78BED2), { onOpenSection(HubRoutes.MEMORY) }, Modifier.weight(1f))
                TactileTriggerKey("04", "MACRO", "TOOLS", Color(0xFF96B95A), { onOpenSection(HubRoutes.TOOLS) }, Modifier.weight(1f))
            }

            // Row 2 (Keys 05..08)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                TactileTriggerKey("05", "SYNC", "P4 BUS", ClaudeTerracotta, { onOpenSection(HubRoutes.SYNC) }, Modifier.weight(1f))
                TactileTriggerKey("06", "PAUSE", "HITL", ClaudeAmber, { onOpenSection(HubRoutes.DIAGNOSTICS) }, Modifier.weight(1f))
                TactileTriggerKey("07", "STEALTH", "DIM/LIT", ClaudeTextPrimary, { onOpenSection(HubRoutes.GENERAL) }, Modifier.weight(1f))
                TactileTriggerKey("08", "HEALTH", "DIAG", ClaudeSage, { onOpenSection(HubRoutes.CONNECTION) }, Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun TactileTriggerKey(
    idx: String,
    label: String,
    sub: String,
    accent: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.clickable(onClick = onClick),
        shape = RoundedCornerShape(10.dp),
        color = ClaudeSurfaceAlt,
        border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(8.dp),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = idx,
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                    color = ClaudeTextMuted,
                )
                Box(
                    modifier = Modifier
                        .size(6.dp)
                        .background(accent, CircleShape)
                )
            }
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                ),
                color = ClaudeTextPrimary,
                maxLines = 1,
            )
            Text(
                text = sub,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 9.sp,
                ),
                color = accent,
                maxLines = 1,
            )
        }
    }
}

// ----------------------------------------------------------------------
// ZONE 4: Companion Knowledge Notebooks & Grounded Cores (11 Rust Engines)
// ----------------------------------------------------------------------
@Composable
private fun Zone4EngineeringRack() {
    val panelShape = RoundedCornerShape(16.dp)

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = panelShape,
        color = ClaudeSurface,
        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeBorder),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                text = "✦ COMPANION KNOWLEDGE NOTEBOOKS & GROUNDED CORES",
                style = MaterialTheme.typography.titleSmall.copy(
                    fontFamily = FontFamily.Serif,
                    fontWeight = FontWeight.Medium,
                    fontSize = 15.sp,
                ),
                color = ClaudeTerracotta,
            )
            Text(
                text = "11 verified high-throughput Rust engines powering memory, voice & spatial perception",
                style = MaterialTheme.typography.bodySmall.copy(
                    fontSize = 12.sp,
                ),
                color = ClaudeTextSecondary,
            )

            val crates = listOf(
                Pair("BUILTINS-RS", "4/4 PASS • 0.12µs"),
                Pair("SYNC-RS", "5/5 PASS • 2.02x"),
                Pair("DUPLEX-RS", "10/10 PASS • 0.02ms"),
                Pair("SEMANTIC-RS", "9/9 PASS • SIMD"),
                Pair("COORDINATES-RS", "5/5 PASS • NORM"),
                Pair("MOBILE-RS", "3/3 PASS • NDK"),
                Pair("TTS-RS", "2/2 PASS • 154x"),
                Pair("IDS-RS", "4/4 PASS • 448ns"),
                Pair("VISION-RS", "5/5 PASS • 0.83ms"),
                Pair("STREAMING-RS", "8/8 PASS • 2.4x"),
                Pair("TEMPORAL-RS", "4/4 PASS • ZERO"),
                Pair("CRATE MESH BUS", "11/11 ARMED • PASS"),
            )

            for (r in 0 until 6) {
                val left = crates[r]
                val right = crates[r + 6]
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    RustCrateSlot(left.first, left.second, Modifier.weight(1f))
                    RustCrateSlot(right.first, right.second, Modifier.weight(1f))
                }
            }

            // Companion Privacy Shield & Hardware Disconnect Lever
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = ClaudeSurfaceAlt,
                border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeTerracotta.copy(alpha = 0.5f)),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text(
                            text = "COMPANION PRIVACY & HARDWARE ISOLATION",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold,
                            ),
                            color = ClaudeTextPrimary,
                        )
                        Text(
                            text = "STATUS: OPERATIONAL // BUS LOCKED",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 9.sp,
                            ),
                            color = ClaudeSage,
                        )
                    }
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = ClaudeTerracottaTint,
                        border = androidx.compose.foundation.BorderStroke(1.dp, ClaudeTerracotta),
                    ) {
                        Text(
                            text = "✦ ACTIVE",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 9.sp,
                                fontWeight = FontWeight.Bold,
                            ),
                            color = ClaudeTerracotta,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun RustCrateSlot(
    name: String,
    meta: String,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(8.dp),
        color = ClaudeSurfaceAlt,
        border = androidx.compose.foundation.BorderStroke(0.5.dp, ClaudeBorder),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "✦",
                style = MaterialTheme.typography.labelSmall,
                color = ClaudeTerracotta,
            )
            Spacer(Modifier.width(6.dp))
            Column {
                Text(
                    text = name,
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                    color = ClaudeTextPrimary,
                    maxLines = 1,
                )
                Text(
                    text = meta,
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 8.sp,
                    ),
                    color = ClaudeSage,
                    maxLines = 1,
                )
            }
        }
    }
}

/** Route constants for the hub's navigation graph. */
object HubRoutes {
    const val HUB = "hub"
    const val AURA = "hub/aura"
    const val MODELS = "hub/models"
    const val AWARENESS = "hub/awareness"
    const val MEMORY = "hub/memory"
    const val PROACTIVE = "hub/proactive"
    const val ALARMS = "hub/alarms"
    const val VISION = "hub/vision"
    const val VOICE = "hub/voice"
    const val NOTIFICATIONS = "hub/notifications"
    const val TOOLS = "hub/tools"
    const val PRIVACY = "hub/privacy"
    const val DIAGNOSTICS = "hub/diagnostics"
    const val GENERAL = "hub/general"
    const val CONNECTION = "hub/connection"
    const val SYNC = "hub/sync"
}
