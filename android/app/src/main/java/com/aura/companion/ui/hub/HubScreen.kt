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
import java.util.Calendar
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
                title = {
                    Text(
                        text = "Trung tâm Yuna",
                        style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold),
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(AuraIcons.ArrowBack, contentDescription = "Back")
                    }
                },
                actions = {
                    Surface(
                        shape = RoundedCornerShape(16.dp),
                        color = if (showSystemSpecs) {
                            MaterialTheme.colorScheme.primary
                        } else {
                            MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.72f)
                        },
                        border = androidx.compose.foundation.BorderStroke(
                            0.75.dp,
                            MaterialTheme.colorScheme.primary.copy(alpha = 0.35f),
                        ),
                        modifier = Modifier
                            .clickable { showSystemSpecs = !showSystemSpecs }
                            .padding(end = 4.dp),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .background(
                                        if (showSystemSpecs) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.primary,
                                        CircleShape,
                                    )
                            )
                            Text(
                                text = if (showSystemSpecs) "ĐÓNG SPECS" else "HỆ THỐNG",
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 10.sp,
                                ),
                                color = if (showSystemSpecs) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onPrimaryContainer,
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
                    item(key = "hero") {
                        HeroCard(
                            headline = headline,
                            version = state.server.config.app.version
                                .ifBlank { state.server.version },
                            state = state,
                            reduced = reduced,
                        )
                    }

                    item(key = "ribbon") {
                        StatusRibbon(
                            tiles = hubTiles(state),
                            reduced = reduced,
                            onOpen = onOpenSection,
                        )
                    }
                } else {
                    // Default: Clean Warm Yuna Sanctuary Hero
                    item(key = "living_room_hero") {
                        CompanionLivingRoomHero(
                            state = state,
                            headline = headline,
                            onOpenChat = onOpenChat,
                            onVoiceClick = { onOpenSection(HubRoutes.VOICE) },
                            onVisionClick = { onOpenSection(HubRoutes.VISION) },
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
 * "Is Yuna up, and who is answering me?"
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
    val shape = RoundedCornerShape(20.dp)

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 1.dp,
    ) {
        Column(
            modifier = Modifier
                .background(brush = auraHeroBrush())
                .padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // Honest System Header Strip
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .background(headline.tone.contentColour(), CircleShape)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = "YUNA · SYSTEM TELEMETRY",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 0.8.sp,
                        ),
                        color = MaterialTheme.colorScheme.primary,
                    )
                }

                val activeProvider = state.server.config.llm.provider
                if (activeProvider.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = MaterialTheme.colorScheme.secondaryContainer,
                    ) {
                        Text(
                            text = activeProvider.uppercase(),
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontFamily = FontFamily.Monospace,
                                fontSize = 9.sp,
                                fontWeight = FontWeight.Bold,
                            ),
                            color = MaterialTheme.colorScheme.onSecondaryContainer,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                        )
                    }
                }
            }

            // Dual Device Telemetry Matrix
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                val isWindows = state.hostTelemetry?.os?.contains("Windows", ignoreCase = true) == true
                val hostIcon = if (isWindows) AuraIcons.Laptop else AuraIcons.Cloud
                val hostTitle = when {
                    state.hostTelemetry != null && state.hostTelemetry.model.isNotBlank() && state.hostTelemetry.model != "Standard PC" -> state.hostTelemetry.model
                    isWindows -> "Host PC"
                    else -> "Server"
                }
                val hostSub = when {
                    state.hostTelemetry != null -> "CPU ${state.hostTelemetry.cpuPercent.toInt()}% • RAM ${state.hostTelemetry.ramUsedPercent.toInt()}%"
                    isWindows -> "Windows"
                    else -> "Local / Cloud"
                }

                val nodeShape = RoundedCornerShape(12.dp)

                Surface(
                    shape = nodeShape,
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.weight(1f),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = hostIcon,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.secondary,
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
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = hostSub,
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }

                // Latency Bridge
                Row(
                    modifier = Modifier.padding(horizontal = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.Center,
                ) {
                    Text(
                        text = if (state.pingMs > 0) "${state.pingMs}ms" else "LINK",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 9.sp,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = MaterialTheme.colorScheme.primary,
                        maxLines = 1,
                        softWrap = false,
                    )
                }

                // Phone Node
                Surface(
                    shape = nodeShape,
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.weight(1f),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = AuraIcons.DeviceMobile,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.tertiary,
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
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = state.phoneTelemetry?.let { "${it.networkType} • A${it.androidVersion.replace("Android ", "")}" } ?: "Android",
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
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
                        color = MaterialTheme.colorScheme.onSurface,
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
                            text = "Yuna Core v$version",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                fontFamily = FontFamily.Monospace,
                            ),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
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
    val shape = RoundedCornerShape(12.dp)
    val colour = animateColorAsState(
        targetValue = tile.tone.contentColour(),
        animationSpec = tween(AuraMotion.scaled(AuraMotion.Standard, reduced)),
        label = "chipTone",
    ).value

    Surface(
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = Modifier.clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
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
        title = "Yuna của bạn",
        subtitle = "Chế độ AI, cách trò chuyện và giọng nói",
        entries = listOf(
            HubEntry(
                "AI & Mô hình", "Chọn chế độ AI, model và tài khoản",
                AuraIcons.Brain, HubRoutes.MODELS,
            ),
            HubEntry(
                "Cách Yuna trò chuyện", "Xưng hô, độ chi tiết, giọng điệu và emoji",
                AuraIcons.Face, HubRoutes.PERSONA,
            ),
            HubEntry(
                "Giọng nói", "Gọi Yuna, đọc câu trả lời và wake word",
                AuraIcons.VolumeUp, HubRoutes.VOICE,
            ),
        ),
    ),
    HubGroup(
        title = "Ngữ cảnh & Chủ động",
        subtitle = "Thị giác, quan sát màn hình và nhắc việc tự động",
        entries = listOf(
            HubEntry(
                "Thị giác", "Gửi ảnh và phân tích hình ảnh",
                AuraIcons.Vision, HubRoutes.VISION,
            ),
            HubEntry(
                "Nhận thức ngữ cảnh", "Quan sát màn hình theo quyền Android",
                AuraIcons.Monitor, HubRoutes.AWARENESS,
            ),
            HubEntry(
                "Chủ động", "Nhắc nhẹ theo lịch và giờ yên lặng",
                AuraIcons.Bolt, HubRoutes.PROACTIVE,
            ),
        ),
    ),
    HubGroup(
        title = "Thiết bị & Thông báo",
        subtitle = "Thông báo và quyền trên điện thoại",
        entries = listOf(
            HubEntry(
                "Thông báo", "Kênh thông báo và quyền hệ thống",
                AuraIcons.Notifications, HubRoutes.NOTIFICATIONS,
            ),
            HubEntry(
                "Báo thức Yuna", "Giờ nhắc và lịch lặp trên máy",
                AuraIcons.Alarm, HubRoutes.ALARMS,
            ),
        ),
    ),
    HubGroup(
        title = "Dữ liệu & Quyền riêng tư",
        subtitle = "Trí nhớ, luồng dữ liệu và quyền công cụ",
        entries = listOf(
            HubEntry(
                "Trí nhớ & Tri thức", "Xem, sửa và quên điều Yuna đang nhớ",
                AuraIcons.Memory, HubRoutes.MEMORY,
            ),
            HubEntry(
                "Quyền riêng tư", "Dữ liệu lưu ở đâu và gửi tới đâu theo chế độ AI",
                AuraIcons.Shield, HubRoutes.PRIVACY,
            ),
            HubEntry(
                "Yuna được phép làm gì?", "Phê duyệt thao tác thiết bị và công cụ",
                AuraIcons.Build, HubRoutes.TOOLS,
            ),
            HubEntry(
                "Đồng bộ dữ liệu", "Trạng thái đồng bộ nhiều thiết bị",
                AuraIcons.Sync, HubRoutes.SYNC,
            ),
        ),
    ),
    HubGroup(
        title = "Giao diện",
        subtitle = "Chế độ sáng/tối và thiết lập chung",
        entries = listOf(
            HubEntry(
                "Giao diện & Chung", "Theo hệ thống, sáng/tối và quản lý cài đặt",
                AuraIcons.Palette, HubRoutes.GENERAL,
            ),
        ),
    ),
    HubGroup(
        title = "Nâng cao & Trợ giúp",
        subtitle = "Máy chủ tùy chọn, trạng thái và chẩn đoán",
        entries = listOf(
            HubEntry(
                "Trạng thái Yuna", "Chế độ đang dùng, khả năng và phiên bản",
                AuraIcons.Info, HubRoutes.AURA,
            ),
            HubEntry(
                "Máy chủ tùy chọn (Server Core)", "Địa chỉ Server URL và mã xác thực",
                AuraIcons.WifiTethering, HubRoutes.CONNECTION,
            ),
            HubEntry(
                "Chẩn đoán kết nối", "Kiểm tra thành phần và bước khắc phục",
                AuraIcons.MonitorHeart, HubRoutes.DIAGNOSTICS,
            ),
        ),
    ),
)

// ----------------------------------------------------------------------
// Shared surfaces
// ----------------------------------------------------------------------

/**
 * Clean adaptive hub card surface used across every Hub sub-screen.
 */
@Composable
fun SurfaceCard(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val shape = RoundedCornerShape(18.dp)

    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 1.dp,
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
// YUNA SANCTUARY: Adaptive Warm Companion Components
// ----------------------------------------------------------------------

@Composable
private fun CompanionLivingRoomHero(
    state: HubUiState,
    headline: HubHeadline,
    onOpenChat: () -> Unit,
    onVoiceClick: () -> Unit,
    onVisionClick: () -> Unit,
    reduced: Boolean,
) {
    val infiniteTransition = rememberInfiniteTransition(label = "orbPulse")
    val scale = if (!reduced) {
        infiniteTransition.animateFloat(
            initialValue = 0.95f,
            targetValue = 1.05f,
            animationSpec = infiniteRepeatable(
                animation = tween(1600),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "orbScale",
        ).value
    } else 1.0f

    val hour = remember { Calendar.getInstance().get(Calendar.HOUR_OF_DAY) }
    val greeting = when (hour) {
        in 5..11 -> "Chào buổi sáng"
        in 12..17 -> "Chào buổi chiều"
        else -> "Chào buổi tối"
    }

    val statusTint = headline.tone.contentColour()
    val activeProvider = state.server.config.llm.provider
    val statusText = when {
        state.device.isDirectOpenAi -> "OpenAI • ${state.device.directOpenAiModel}"
        state.device.isDirectGeminiWeb -> "Gemini Web • 1M Context"
        state.device.isDirectWeb -> "Direct Web • 0 Server"
        state.device.isOnDevice -> "On-Device • Offline"
        state.connected && activeProvider.isNotBlank() ->
            "Sẵn sàng • $activeProvider"
        state.connected -> "Đã kết nối với Yuna"
        else -> headline.title
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 1.dp,
    ) {
        Column(
            modifier = Modifier
                .background(auraHeroBrush())
                .padding(horizontal = 22.dp, vertical = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // Warm Breathing Terracotta Orb
            Box(
                modifier = Modifier
                    .size(84.dp)
                    .clickable(onClick = onVoiceClick),
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    modifier = Modifier
                        .size(84.dp)
                        .scale(scale)
                        .background(MaterialTheme.colorScheme.primary.copy(alpha = 0.12f), CircleShape)
                )
                Box(
                    modifier = Modifier
                        .size(66.dp)
                        .scale(scale * 0.98f)
                        .background(MaterialTheme.colorScheme.primary.copy(alpha = 0.22f), CircleShape)
                )
                Box(
                    modifier = Modifier
                        .size(50.dp)
                        .background(
                            MaterialTheme.colorScheme.primary,
                            CircleShape,
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "✦",
                        style = MaterialTheme.typography.titleLarge.copy(
                            fontSize = 20.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = MaterialTheme.colorScheme.onPrimary,
                    )
                }
            }

            // Editorial Greeting
            Text(
                text = greeting,
                style = MaterialTheme.typography.headlineSmall.copy(
                    fontWeight = FontWeight.Bold,
                ),
                color = MaterialTheme.colorScheme.onSurface,
            )

            Text(
                text = "Yuna đang đồng hành cùng bạn — trò chuyện, ghi nhớ ngữ cảnh và hỗ trợ thiết bị.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )

            // Honest Live Status Pill
            Surface(
                shape = RoundedCornerShape(14.dp),
                color = statusTint.copy(alpha = 0.12f),
                border = androidx.compose.foundation.BorderStroke(0.75.dp, statusTint.copy(alpha = 0.35f)),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .background(statusTint, CircleShape)
                    )
                    Text(
                        text = statusText,
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                        ),
                        color = statusTint,
                    )
                }
            }

            // Integrated Primary Quick Actions Row
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Surface(
                    modifier = Modifier.size(44.dp),
                    shape = CircleShape,
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    onClick = onVisionClick,
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = AuraIcons.Camera,
                            contentDescription = "Thị giác",
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }

                Surface(
                    modifier = Modifier
                        .weight(1f)
                        .height(44.dp),
                    shape = RoundedCornerShape(22.dp),
                    color = MaterialTheme.colorScheme.primary,
                    onClick = onOpenChat,
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 16.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.Center,
                    ) {
                        Icon(
                            imageVector = AuraIcons.ChatBubble,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onPrimary,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = "Nhắn cho Yuna",
                            style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.onPrimary,
                        )
                    }
                }

                Surface(
                    modifier = Modifier.size(44.dp),
                    shape = CircleShape,
                    color = MaterialTheme.colorScheme.primaryContainer,
                    border = androidx.compose.foundation.BorderStroke(
                        1.dp,
                        MaterialTheme.colorScheme.primary.copy(alpha = 0.25f),
                    ),
                    onClick = onVoiceClick,
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = AuraIcons.Mic,
                            contentDescription = "Nói chuyện",
                            tint = MaterialTheme.colorScheme.onPrimaryContainer,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CompanionThoughtSparksSection(
    onOpenChat: () -> Unit,
    onOpenMemory: () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 1.dp,
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "LỐI TẮT NHANH",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 10.sp,
                        letterSpacing = 0.8.sp,
                    ),
                    color = MaterialTheme.colorScheme.primary,
                )
                Text(
                    text = "YUNA WORKSPACE",
                    style = MaterialTheme.typography.labelSmall.copy(fontSize = 9.sp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onOpenChat),
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.surfaceContainerLow,
                border = androidx.compose.foundation.BorderStroke(0.75.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            text = "Tiếp tục cuộc trò chuyện với Yuna",
                            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Text(
                            text = "Mở khung chat, hỏi nhanh hoặc kiểm tra hệ thống",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Icon(
                        imageVector = AuraIcons.ChevronRight,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }

            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onOpenMemory),
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.surfaceContainerLow,
                border = androidx.compose.foundation.BorderStroke(0.75.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(
                            text = "Kho trí nhớ & sự thật đã lưu",
                            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Text(
                            text = "Xem hoặc cập nhật hồ sơ, thực thể và ký ức",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Icon(
                        imageVector = AuraIcons.ChevronRight,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.secondary,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
        }
    }
}

/** Route constants for the hub's navigation graph. */
object HubRoutes {
    const val HUB = "hub"
    const val AURA = "hub/aura"
    const val MODELS = "hub/models"
    const val PERSONA = "hub/persona"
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
