package com.aura.companion.ui.hub

import android.content.Intent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aura.companion.ui.components.ExpandableSection
import com.aura.companion.ui.components.NavigationRow
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.YunaCrystalCrest
import com.aura.companion.ui.components.contentColour
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.ui.theme.AuraMotion
import com.aura.companion.ui.theme.auraBackgroundBrush
import com.aura.companion.ui.theme.auraHeroBrush
import com.aura.companion.ui.theme.prismaSakuraAccent
import com.aura.companion.ui.theme.rememberReducedMotion
import com.aura.companion.voice.LiveDuplexCallActivity
import java.util.Calendar

/**
 * Yuna Control Hub — PRISMA Crystal Editorial Redesign.
 *
 * Calm, decluttered, scannable layout:
 *  1. Clean hairline top bar with Yuna Crystal Crest + subtle telemetry & refresh actions
 *  2. Compact atmospheric Sanctuary Hero (Crest + greeting + live status + 3-stat hairline bar + focused CTAs)
 *  3. Three concise everyday editorial groups + 1 collapsible Advanced & System drawer
 *     (cutting visual scroll clutter in half while keeping every Hub route 1-2 taps away)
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
    val context = LocalContext.current

    val headline = hubHeadline(state)
    val banner = hubBanner(state)

    var showSystemSpecs by remember { mutableStateOf(false) }
    var advancedExpanded by remember { mutableStateOf(false) }

    Scaffold(
        topBar = {
            Column(modifier = Modifier.background(MaterialTheme.colorScheme.surface.copy(alpha = 0.94f))) {
                TopAppBar(
                    title = {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            YunaCrystalCrest(size = 24.dp)
                            Column {
                                Text(
                                    text = "Trung tâm Yuna",
                                    style = MaterialTheme.typography.titleMedium.copy(
                                        fontWeight = FontWeight.Bold,
                                        letterSpacing = (-0.2).sp,
                                    ),
                                    color = MaterialTheme.colorScheme.onSurface,
                                )
                            }
                        }
                    },
                    navigationIcon = {
                        IconButton(onClick = onBack) {
                            Icon(
                                AuraIcons.ArrowBack,
                                contentDescription = "Quay lại",
                                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    },
                    actions = {
                        IconButton(onClick = { showSystemSpecs = !showSystemSpecs }) {
                            Icon(
                                imageVector = AuraIcons.MonitorHeart,
                                contentDescription = if (showSystemSpecs) "Ẩn thông số hệ thống" else "Xem thông số hệ thống",
                                tint = if (showSystemSpecs) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                },
                                modifier = Modifier.size(20.dp),
                            )
                        }

                        IconButton(onClick = viewModel::refresh) {
                            Icon(
                                AuraIcons.Refresh,
                                contentDescription = "Làm mới",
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
                                modifier = Modifier.size(20.dp),
                            )
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = Color.Transparent,
                    ),
                )
                // Crisp PRISMA 1dp bottom hairline
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(MaterialTheme.colorScheme.outlineVariant),
                )
            }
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
                    start = 16.dp, end = 16.dp, top = 14.dp, bottom = 32.dp,
                ),
                verticalArrangement = Arrangement.spacedBy(8.dp),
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
                    item(key = "sanctuary_hero") {
                        YunaSanctuaryHero(
                            state = state,
                            headline = headline,
                            onOpenChat = onOpenChat,
                            onStartCall = {
                                context.startActivity(Intent(context, LiveDuplexCallActivity::class.java))
                            },
                            onOpenModels = { onOpenSection(HubRoutes.MODELS) },
                            onOpenPersona = { onOpenSection(HubRoutes.PERSONA) },
                            onOpenVoice = { onOpenSection(HubRoutes.VOICE) },
                            onOpenVision = { onOpenSection(HubRoutes.VISION) },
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

                items(HUB_PRIMARY_GROUPS, key = { it.title }) { group ->
                    SettingsSection(title = group.title) {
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

                item(key = "advanced_system") {
                    ExpandableSection(
                        title = "Hệ thống & Kết nối nâng cao",
                        subtitle = "Trạng thái, Server Core, đồng bộ và chẩn đoán",
                        expanded = advancedExpanded,
                        onExpandedChange = { advancedExpanded = it },
                    ) {
                        HUB_ADVANCED_ENTRIES.forEachIndexed { index, entry ->
                            NavigationRow(
                                title = entry.title,
                                subtitle = entry.subtitle,
                                icon = entry.icon,
                                onClick = { onOpenSection(entry.route) },
                            )
                            if (index < HUB_ADVANCED_ENTRIES.lastIndex) RowDivider()
                        }
                    }
                }
            }
        }
    }
}

// ----------------------------------------------------------------------
// Yuna Sanctuary Hero (PRISMA Crystal Editorial Anchor)
// ----------------------------------------------------------------------

@Composable
private fun YunaSanctuaryHero(
    state: HubUiState,
    headline: HubHeadline,
    onOpenChat: () -> Unit,
    onStartCall: () -> Unit,
    onOpenModels: () -> Unit,
    onOpenPersona: () -> Unit,
    onOpenVoice: () -> Unit,
    onOpenVision: () -> Unit,
    reduced: Boolean,
) {
    val hour = remember { Calendar.getInstance().get(Calendar.HOUR_OF_DAY) }
    val greeting = when (hour) {
        in 5..11 -> "Chào buổi sáng"
        in 12..17 -> "Chào buổi chiều"
        else -> "Chào buổi tối"
    }

    val statusTint = headline.tone.contentColour()
    val activeProvider = state.server.config.llm.provider
    val activeModeShort = when {
        state.device.isDirectGeminiWeb -> "Gemini Web"
        state.device.isDirectWeb -> "ChatGPT Web"
        state.device.isDirectOpenAi -> state.device.directOpenAiModel.ifBlank { "OpenAI API" }
        state.device.isOnDevice -> "Ngoại tuyến"
        state.connected && activeProvider.isNotBlank() -> activeProvider
        else -> "Server Core"
    }
    val statusDetail = when {
        state.device.isDirectGeminiWeb -> "Gemini Web · 1M Context"
        state.device.isDirectWeb -> "ChatGPT Web · Không cần Server"
        state.device.isDirectOpenAi -> "OpenAI · ${state.device.directOpenAiModel}"
        state.device.isOnDevice -> "On-Device · Chạy cục bộ"
        state.connected -> "Đã kết nối · $activeModeShort"
        else -> headline.title
    }

    val primaryColor = MaterialTheme.colorScheme.primary
    val secondaryColor = MaterialTheme.colorScheme.secondary
    val sakuraColor = prismaSakuraAccent()

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 0.dp,
    ) {
        Box(modifier = Modifier.background(auraHeroBrush())) {
            // Subtle PRISMA celestial orbital arcs + soft radial aurora mist in top-right
            Canvas(
                modifier = Modifier
                    .matchParentSize()
                    .alpha(0.42f),
            ) {
                val anchor = Offset(size.width * 0.90f, size.height * 0.16f)
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        colors = listOf(
                            sakuraColor.copy(alpha = 0.20f),
                            primaryColor.copy(alpha = 0.08f),
                            Color.Transparent,
                        ),
                        center = anchor,
                        radius = size.width * 0.38f,
                    ),
                    radius = size.width * 0.38f,
                    center = anchor,
                )
                drawCircle(
                    color = primaryColor.copy(alpha = 0.24f),
                    radius = size.width * 0.26f,
                    center = anchor,
                    style = Stroke(width = 1.1f),
                )
                drawCircle(
                    color = secondaryColor.copy(alpha = 0.20f),
                    radius = size.width * 0.40f,
                    center = anchor,
                    style = Stroke(width = 0.9f),
                )
            }

            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                // Header cluster: Crystal Crest + Greeting + Quiet Live Status
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    YunaCrystalCrest(
                        size = 56.dp,
                        modifier = Modifier.clickable(onClick = onOpenVoice),
                    )

                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text(
                            text = greeting,
                            style = MaterialTheme.typography.headlineSmall.copy(
                                fontWeight = FontWeight.Bold,
                                letterSpacing = (-0.3).sp,
                            ),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(7.dp)
                                    .background(statusTint, CircleShape),
                            )
                            Text(
                                text = statusDetail,
                                style = MaterialTheme.typography.bodySmall.copy(
                                    fontWeight = FontWeight.Medium,
                                ),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }

                // PRISMA-style 3-column hairline quick-glance bar
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.75f)),
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    HeroStatColumn(
                        label = "CHẾ ĐỘ AI",
                        value = activeModeShort,
                        onClick = onOpenModels,
                        modifier = Modifier.weight(1f),
                    )
                    Box(
                        modifier = Modifier
                            .width(1.dp)
                            .height(26.dp)
                            .background(MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.75f)),
                    )
                    HeroStatColumn(
                        label = "XƯNG HÔ",
                        value = state.device.persona.pronounPairLabel,
                        onClick = onOpenPersona,
                        modifier = Modifier.weight(1f),
                    )
                    Box(
                        modifier = Modifier
                            .width(1.dp)
                            .height(26.dp)
                            .background(MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.75f)),
                    )
                    HeroStatColumn(
                        label = "GIỌNG ĐỌC",
                        value = "${String.format("%.2g", state.device.voiceSpeechRate)}x",
                        onClick = onOpenVoice,
                        modifier = Modifier.weight(0.85f),
                    )
                }

                // Focused Action Bar (Crisp 10dp PRISMA geometry)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Surface(
                        modifier = Modifier
                            .weight(1.25f)
                            .height(42.dp),
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.primary,
                        onClick = onOpenChat,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            Icon(
                                imageVector = AuraIcons.ChatBubble,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.onPrimary,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(Modifier.width(7.dp))
                            Text(
                                text = "Nhắn cho Yuna",
                                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                                color = MaterialTheme.colorScheme.onPrimary,
                                maxLines = 1,
                            )
                        }
                    }

                    Surface(
                        modifier = Modifier
                            .weight(0.95f)
                            .height(42.dp),
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.surface.copy(alpha = 0.85f),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                        onClick = onStartCall,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            Icon(
                                imageVector = AuraIcons.Mic,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                text = "Gọi Yuna",
                                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1,
                            )
                        }
                    }

                    Surface(
                        modifier = Modifier.size(42.dp),
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.surface.copy(alpha = 0.85f),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                        onClick = onOpenVision,
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(
                                imageVector = AuraIcons.Camera,
                                contentDescription = "Thị giác",
                                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HeroStatColumn(
    label: String,
    value: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp, vertical = 2.dp),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(
                fontSize = 9.5.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 0.7.sp,
            ),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
        )
        Text(
            text = value,
            style = MaterialTheme.typography.bodyMedium.copy(
                fontWeight = FontWeight.SemiBold,
                fontSize = 13.sp,
            ),
            color = MaterialTheme.colorScheme.onSurface,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

// ----------------------------------------------------------------------
// Optional System Telemetry Card (Toggled via top-bar heart/telemetry icon)
// ----------------------------------------------------------------------

@Composable
private fun HeroCard(
    headline: HubHeadline,
    version: String,
    state: HubUiState,
    reduced: Boolean,
) {
    val shape = RoundedCornerShape(14.dp)

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 0.dp,
    ) {
        Column(
            modifier = Modifier
                .background(brush = auraHeroBrush())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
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
                    Spacer(Modifier.width(7.dp))
                    Text(
                        text = "THÔNG SỐ HỆ THỐNG",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 0.9.sp,
                        ),
                        color = MaterialTheme.colorScheme.primary,
                    )
                }

                val activeProvider = state.server.config.llm.provider
                if (activeProvider.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(6.dp),
                        color = MaterialTheme.colorScheme.secondaryContainer,
                    ) {
                        Text(
                            text = activeProvider.uppercase(),
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontFamily = FontFamily.Monospace,
                                fontSize = 9.5.sp,
                                fontWeight = FontWeight.Bold,
                            ),
                            color = MaterialTheme.colorScheme.onSecondaryContainer,
                            modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                        )
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                val isWindows = state.hostTelemetry?.os?.contains("Windows", ignoreCase = true) == true
                val hostIcon = if (isWindows) AuraIcons.Laptop else AuraIcons.Cloud
                val hostTitle = when {
                    state.hostTelemetry != null && state.hostTelemetry.model.isNotBlank() && state.hostTelemetry.model != "Standard PC" -> state.hostTelemetry.model
                    isWindows -> "Host PC"
                    else -> "Server"
                }
                val hostSub = when {
                    state.hostTelemetry != null -> "CPU ${state.hostTelemetry.cpuPercent.toInt()}% · RAM ${state.hostTelemetry.ramUsedPercent.toInt()}%"
                    isWindows -> "Windows"
                    else -> "Local / Cloud"
                }

                val nodeShape = RoundedCornerShape(10.dp)

                Surface(
                    shape = nodeShape,
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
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
                        Spacer(Modifier.width(7.dp))
                        Column {
                            Text(
                                text = hostTitle,
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold),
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

                Text(
                    text = if (state.pingMs > 0) "${state.pingMs}ms" else "LINK",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 9.5.sp,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                    ),
                    color = MaterialTheme.colorScheme.primary,
                    maxLines = 1,
                    softWrap = false,
                )

                Surface(
                    shape = nodeShape,
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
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
                        Spacer(Modifier.width(7.dp))
                        Column {
                            Text(
                                text = state.phoneTelemetry?.let { "${it.batteryPercent}%${if (it.isCharging) " ⚡" else ""}" } ?: "Thiết bị",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold),
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = state.phoneTelemetry?.let { "${it.networkType} · A${it.androidVersion.replace("Android ", "")}" } ?: "Android",
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = headline.title,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = headline.detail,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (version.isNotBlank()) {
                        Spacer(Modifier.height(4.dp))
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

@Composable
private fun StatusRing(tone: StatusTone, busy: Boolean, reduced: Boolean) {
    val colour = animateColorAsState(
        targetValue = tone.contentColour(),
        animationSpec = tween(AuraMotion.scaled(AuraMotion.Standard, reduced)),
        label = "statusTone",
    ).value

    Box(contentAlignment = Alignment.Center, modifier = Modifier.size(36.dp)) {
        if (AuraMotion.mayLoop(reduced = reduced, busy = busy)) {
            val pulse = rememberInfiniteTransition(label = "statusPulse")
            val scale = pulse.animateFloat(
                initialValue = 0.6f,
                targetValue = 1f,
                animationSpec = infiniteRepeatable(
                    animation = tween(AuraMotion.Slow * 2),
                    repeatMode = RepeatMode.Reverse,
                ),
                label = "statusPulseScale",
            ).value

            Box(
                modifier = Modifier
                    .size(36.dp)
                    .scale(scale)
                    .alpha(0.25f)
                    .background(colour, CircleShape),
            )
        } else {
            Box(
                modifier = Modifier
                    .size(26.dp)
                    .alpha(0.15f)
                    .background(colour, CircleShape),
            )
        }

        Box(
            modifier = Modifier
                .size(11.dp)
                .background(colour, CircleShape),
        )
    }
}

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

@Composable
private fun CompactStatusChip(
    tile: HubTile,
    reduced: Boolean,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(10.dp)
    val colour = animateColorAsState(
        targetValue = tile.tone.contentColour(),
        animationSpec = tween(AuraMotion.scaled(AuraMotion.Standard, reduced)),
        label = "chipTone",
    ).value

    Surface(
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = Modifier.clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(
                imageVector = tile.kind.icon(),
                contentDescription = null,
                tint = colour,
                modifier = Modifier.size(14.dp),
            )
            Text(
                text = tile.label,
                style = MaterialTheme.typography.labelSmall.copy(fontSize = 11.sp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = "·",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.outline,
            )
            Text(
                text = tile.value,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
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
// Decluttered Hub Navigation Structure (3 calm primary groups + 1 advanced drawer)
// ----------------------------------------------------------------------

private data class HubEntry(
    val title: String,
    val subtitle: String,
    val icon: ImageVector,
    val route: String,
)

private data class HubGroup(
    val title: String,
    val entries: List<HubEntry>,
)

private val HUB_PRIMARY_GROUPS = listOf(
    HubGroup(
        title = "Trải nghiệm Yuna",
        entries = listOf(
            HubEntry(
                "AI & Mô hình", "Chế độ AI, model và tài khoản đăng nhập",
                AuraIcons.Brain, HubRoutes.MODELS,
            ),
            HubEntry(
                "Cách Yuna trò chuyện", "Xưng hô, độ chi tiết, giọng điệu và emoji",
                AuraIcons.Face, HubRoutes.PERSONA,
            ),
            HubEntry(
                "Giọng nói & Gọi trực tiếp", "Tốc độ đọc, gọi Yuna và từ khóa đánh thức",
                AuraIcons.VolumeUp, HubRoutes.VOICE,
            ),
        ),
    ),
    HubGroup(
        title = "Ngữ cảnh & Thiết bị",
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
                "Chủ động & Nhắc việc", "Nhắc nhẹ theo lịch và giờ yên lặng",
                AuraIcons.Bolt, HubRoutes.PROACTIVE,
            ),
            HubEntry(
                "Thông báo", "Kênh thông báo và quyền hệ thống",
                AuraIcons.Notifications, HubRoutes.NOTIFICATIONS,
            ),
        ),
    ),
    HubGroup(
        title = "Giao diện & Riêng tư",
        entries = listOf(
            HubEntry(
                "Giao diện & Chung", "Sáng, tối, tự động và thiết lập chung",
                AuraIcons.Palette, HubRoutes.GENERAL,
            ),
            HubEntry(
                "Quyền riêng tư", "Dữ liệu lưu cục bộ và gửi đi theo chế độ AI",
                AuraIcons.Shield, HubRoutes.PRIVACY,
            ),
            HubEntry(
                "Quyền công cụ", "Phê duyệt thao tác thiết bị của Yuna",
                AuraIcons.Build, HubRoutes.TOOLS,
            ),
        ),
    ),
)

private val HUB_ADVANCED_ENTRIES = listOf(
    HubEntry(
        "Trạng thái Yuna", "Chế độ đang dùng, khả năng và phiên bản",
        AuraIcons.Info, HubRoutes.AURA,
    ),
    HubEntry(
        "Máy chủ tùy chọn (Server Core)", "Địa chỉ Server URL và mã xác thực",
        AuraIcons.WifiTethering, HubRoutes.CONNECTION,
    ),
    HubEntry(
        "Đồng bộ dữ liệu", "Trạng thái đồng bộ nhiều thiết bị",
        AuraIcons.Sync, HubRoutes.SYNC,
    ),
    HubEntry(
        "Chẩn đoán kết nối", "Kiểm tra thành phần và bước khắc phục",
        AuraIcons.MonitorHeart, HubRoutes.DIAGNOSTICS,
    ),
    HubEntry(
        "Trí nhớ & Tri thức", "Xem, sửa và quên điều Yuna đang nhớ",
        AuraIcons.Memory, HubRoutes.MEMORY,
    ),
    HubEntry(
        "Báo thức Yuna", "Giờ nhắc và lịch lặp trên máy",
        AuraIcons.Alarm, HubRoutes.ALARMS,
    ),
)

// ----------------------------------------------------------------------
// Shared Editorial Hub Surfaces & Sub-Screen Scaffold
// ----------------------------------------------------------------------

@Composable
fun SurfaceCard(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val shape = RoundedCornerShape(14.dp)

    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = shape,
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        tonalElevation = 0.dp,
    ) {
        content()
    }
}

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
            Column(modifier = Modifier.background(MaterialTheme.colorScheme.surface.copy(alpha = 0.94f))) {
                TopAppBar(
                    title = {
                        Column {
                            Text(
                                text = title,
                                style = MaterialTheme.typography.titleMedium.copy(
                                    fontWeight = FontWeight.Bold,
                                    letterSpacing = (-0.2).sp,
                                ),
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            if (subtitle != null) {
                                Text(
                                    text = subtitle,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                    },
                    navigationIcon = {
                        IconButton(onClick = onBack) {
                            Icon(
                                AuraIcons.ArrowBack,
                                contentDescription = "Quay lại",
                                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    },
                    actions = {
                        if (onRefresh != null) {
                            IconButton(onClick = onRefresh) {
                                Icon(
                                    AuraIcons.Refresh,
                                    contentDescription = "Làm mới",
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = Color.Transparent,
                    ),
                )
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(MaterialTheme.colorScheme.outlineVariant),
                )
            }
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
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                content()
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
