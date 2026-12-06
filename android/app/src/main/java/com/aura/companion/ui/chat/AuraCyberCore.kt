package com.aura.companion.ui.chat

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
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
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.data.local.PhoneTelemetry
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.local.TurnLatencyMetrics
import com.aura.companion.data.remote.HostTelemetryDto
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.ui.theme.auraGlassBlur

/**
 * Futuristic Cyber-Core HUD Capsule displayed at the top of ChatScreen.
 *
 * Provides real-time dual-device telemetry (Host PC & Phone Handset),
 * animated ambient pulsing core, and expands into a full hardware HUD sheet.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AuraCyberCoreCapsule(
    state: ChatUiState,
    onRefreshTelemetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var showSheet by remember { mutableStateOf(false) }

    val infiniteTransition = rememberInfiniteTransition(label = "cyber_core_pulse")
    val pulseScale by infiniteTransition.animateFloat(
        initialValue = 0.95f,
        targetValue = 1.05f,
        animationSpec = infiniteRepeatable(
            animation = tween(2200, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulse_scale",
    )
    val glowAlpha by infiniteTransition.animateFloat(
        initialValue = 0.4f,
        targetValue = 0.85f,
        animationSpec = infiniteRepeatable(
            animation = tween(2200, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "glow_alpha",
    )

    val isConnected = state.connection is ConnectionState.Connected
    val isConnecting = state.connection is ConnectionState.Connecting || state.connection is ConnectionState.WakingUp

    val statusColor = when {
        isConnected -> MaterialTheme.colorScheme.tertiary
        isConnecting -> Color(0xFFD97706)
        else -> MaterialTheme.colorScheme.error
    }

    val capsuleShape = RoundedCornerShape(20.dp)

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 4.dp),
        shape = capsuleShape,
        color = MaterialTheme.colorScheme.surface.copy(alpha = 0.94f),
        border = androidx.compose.foundation.BorderStroke(
            1.dp,
            MaterialTheme.colorScheme.outlineVariant,
        ),
        tonalElevation = 1.dp,
        onClick = { showSheet = true },
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 7.dp),
        ) {
            // Mini Pulsing Yuna Core
            Box(
                modifier = Modifier
                    .size(24.dp)
                    .scale(pulseScale),
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    modifier = Modifier
                        .size(22.dp)
                        .clip(CircleShape)
                        .background(
                            Brush.radialGradient(
                                colors = listOf(
                                    MaterialTheme.colorScheme.primary.copy(alpha = glowAlpha * 0.45f),
                                    Color.Transparent,
                                )
                            )
                        )
                )
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.primaryContainer,
                    border = androidx.compose.foundation.BorderStroke(
                        0.75.dp,
                        MaterialTheme.colorScheme.primary.copy(alpha = 0.45f),
                    ),
                    modifier = Modifier.size(18.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = AuraIcons.Spark,
                            contentDescription = "Yuna Core",
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(11.dp),
                        )
                    }
                }
            }

            Spacer(Modifier.width(8.dp))

            // Brand & Status Dot (adaptive high contrast in both Light and Dark)
            Text(
                text = "YUNA",
                style = MaterialTheme.typography.labelSmall.copy(
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.1.sp,
                    fontSize = 11.sp,
                ),
                color = MaterialTheme.colorScheme.onSurface,
            )

            Spacer(Modifier.width(6.dp))

            Box(
                modifier = Modifier
                    .size(6.dp)
                    .clip(CircleShape)
                    .background(statusColor)
            )

            Spacer(Modifier.width(6.dp))

            when (val c = state.connection) {
                is ConnectionState.Connected -> {
                    val provider = c.provider
                    val providerIcon = when {
                        provider.contains("chatgpt", ignoreCase = true) -> AuraIcons.ChatGPT
                        provider.contains("gemini", ignoreCase = true) -> AuraIcons.Gemini
                        provider.contains("openrouter", ignoreCase = true) -> AuraIcons.OpenRouter
                        provider.contains("claude", ignoreCase = true) -> AuraIcons.Claude
                        else -> AuraIcons.Brain
                    }
                    val providerTint = MaterialTheme.colorScheme.primary
                    if (state.isSending) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.weight(1f, fill = false),
                        ) {
                            Icon(
                                imageVector = providerIcon,
                                contentDescription = provider,
                                tint = providerTint,
                                modifier = Modifier.size(13.dp),
                            )
                            Spacer(Modifier.width(4.dp))
                            Text(
                                text = "Đang nghĩ...",
                                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    } else {
                        Icon(
                            imageVector = providerIcon,
                            contentDescription = provider,
                            tint = providerTint,
                            modifier = Modifier.size(13.dp),
                        )
                    }
                }
                is ConnectionState.Connecting -> {
                    Text(
                        text = "Đang kết nối...",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
                is ConnectionState.WakingUp -> {
                    Text(
                        text = "Đang đánh thức...",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
                is ConnectionState.OnDevice -> {
                    Text(
                        text = "On-Device",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
                is ConnectionState.Unavailable -> {
                    Text(
                        text = "Mất kết nối",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
                is ConnectionState.Unknown -> {
                    Text(
                        text = "Chưa khởi tạo",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
            }

            Spacer(Modifier.weight(1f))

            // Right-side Compact Telemetry Badges
            val host = state.hostTelemetry
            val isWindows = host?.os?.contains("Windows", ignoreCase = true) == true
            val hostIcon = if (isWindows) AuraIcons.Laptop else AuraIcons.Cloud
            val hostLabel = when {
                state.pingMs > 0 -> "${state.pingMs}ms"
                state.capabilities.isStandalone -> "Sẵn sàng"
                isWindows -> "PC"
                else -> "Server"
            }
            CyberMiniBadge(
                icon = hostIcon,
                text = hostLabel,
                tint = MaterialTheme.colorScheme.secondary,
            )

            Spacer(Modifier.width(5.dp))

            val phone = state.phoneTelemetry
            val phoneLabel = if (phone != null) "${phone.batteryPercent}%${if (phone.isCharging) "⚡" else ""}" else "Phone"
            CyberMiniBadge(
                icon = AuraIcons.DeviceMobile,
                text = phoneLabel,
                tint = MaterialTheme.colorScheme.tertiary,
            )

            Spacer(Modifier.width(4.dp))

            Icon(
                imageVector = AuraIcons.ChevronRight,
                contentDescription = "Chi tiết Telemetry",
                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f),
                modifier = Modifier.size(14.dp),
            )
        }
    }

    if (showSheet) {
        DualDeviceTelemetrySheet(
            state = state,
            onDismiss = { showSheet = false },
            onRefresh = onRefreshTelemetry,
        )
    }
}

/**
 * Micro cyber badge with icon and label.
 */
@Composable
private fun CyberMiniBadge(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    text: String,
    tint: Color,
) {
    Surface(
        shape = RoundedCornerShape(8.dp),
        color = tint.copy(alpha = 0.12f),
        border = androidx.compose.foundation.BorderStroke(0.5.dp, tint.copy(alpha = 0.35f)),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = tint,
                modifier = Modifier.size(11.dp),
            )
            Spacer(Modifier.width(4.dp))
            Text(
                text = text,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Medium,
                    fontFamily = FontFamily.Monospace,
                ),
                color = tint,
                maxLines = 1,
            )
        }
    }
}

/**
 * Bottom Sheet presenting comprehensive dual-device telemetry for Host PC & Phone Handset.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DualDeviceTelemetrySheet(
    state: ChatUiState,
    onDismiss: () -> Unit,
    onRefresh: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var latency by remember { mutableStateOf(TurnLatencyMetrics.local.snapshot()) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = MaterialTheme.colorScheme.surface,
        dragHandle = {
            Box(
                modifier = Modifier
                    .padding(vertical = 10.dp)
                    .width(40.dp)
                    .height(4.dp)
                    .clip(CircleShape)
                    .background(MaterialTheme.colorScheme.outline)
            )
        },
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 32.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            // Sheet Title & Refresh Button
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(
                        imageVector = AuraIcons.MonitorHeart,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = "TRẠNG THÁI HỆ THỐNG YUNA",
                        style = MaterialTheme.typography.titleSmall.copy(
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                            letterSpacing = 0.5.sp,
                        ),
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                    )
                }

                Button(
                    onClick = {
                        latency = TurnLatencyMetrics.local.snapshot()
                        onRefresh()
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer,
                        contentColor = MaterialTheme.colorScheme.onPrimaryContainer,
                    ),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                    shape = RoundedCornerShape(10.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Sync,
                        contentDescription = "Làm mới",
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(Modifier.width(4.dp))
                    Text("Làm mới", style = MaterialTheme.typography.labelSmall)
                }
            }

            // 1. Host Laptop PC Hardware Card
            HostHardwareCard(
                host = state.hostTelemetry,
                pingMs = state.pingMs,
            )

            // 2. Client Handset Device Card
            PhoneHardwareCard(
                phone = state.phoneTelemetry,
                pingMs = state.pingMs,
            )

            // 3. Aura Engine & Intelligence Card
            AuraEngineCard(
                connection = state.connection,
                pingMs = state.pingMs,
            )

            if (latency.isNotEmpty()) {
                Text("Độ trễ trong phiên này", style = MaterialTheme.typography.titleSmall)
                for ((mode, samples) in latency.groupBy { it.mode }) {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(ModeCapabilities.resolve(AuraSettings(intelligenceMode = mode)).displayName,
                            style = MaterialTheme.typography.labelLarge)
                        for (sample in samples) {
                            Text(
                                "${sample.stage.label} · p50 ${sample.p50Ms} ms · p95 ${sample.p95Ms} ms · ${sample.count} lượt",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }
            }
        }
    }
}

/**
 * Host Hardware Card (Render Cloud Server or Host PC/Laptop).
 */
@Composable
fun HostHardwareCard(
    host: HostTelemetryDto?,
    pingMs: Long,
) {
    val cardShape = RoundedCornerShape(16.dp)
    val isWindows = host?.os?.contains("Windows", ignoreCase = true) == true
    val isLinux = host?.os?.contains("Linux", ignoreCase = true) == true

    val hostTitle = when {
        host != null && host.model.isNotBlank() && host.model != "Standard PC" -> host.model
        isWindows -> "MÁY TÍNH HOST (PC)"
        isLinux -> "MÁY CHỦ CLOUD"
        else -> "MÁY CHỦ YUNA"
    }

    val hostBadge = when {
        host != null && host.os.isNotBlank() -> host.os
        isWindows -> "Windows PC"
        else -> "Cloud / Linux"
    }

    val hostIcon = if (isWindows) AuraIcons.Laptop else AuraIcons.Cloud

    Surface(
        shape = cardShape,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Header
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.weight(1f, fill = false),
                ) {
                    Icon(
                        imageVector = hostIcon,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.secondary,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = hostTitle,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                Spacer(Modifier.width(8.dp))

                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.secondaryContainer,
                    border = androidx.compose.foundation.BorderStroke(
                        0.5.dp,
                        MaterialTheme.colorScheme.secondary.copy(alpha = 0.4f),
                    ),
                ) {
                    Text(
                        text = hostBadge,
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            }

            if (host == null) {
                Text(
                    text = "Đang kết nối telemetry máy chủ Yuna...",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else {
                // CPU Gauge
                MetricGaugeBar(
                    label = "CPU (${if (host.cpuName.isNotBlank()) host.cpuName else "${host.cpuCores} cores"})",
                    value = "${host.cpuPercent.toInt()}%",
                    progress = (host.cpuPercent / 100.0).toFloat().coerceIn(0f, 1f),
                    barColor = MaterialTheme.colorScheme.secondary,
                )

                // RAM Gauge
                val ramUsed = String.format("%.1f", (host.ramTotalGb - host.ramAvailableGb).coerceAtLeast(0.0))
                val ramTotal = String.format("%.1f", host.ramTotalGb)
                MetricGaugeBar(
                    label = "Bộ nhớ RAM ($ramUsed GB / $ramTotal GB)",
                    value = "${host.ramUsedPercent.toInt()}%",
                    progress = (host.ramUsedPercent / 100.0).toFloat().coerceIn(0f, 1f),
                    barColor = MaterialTheme.colorScheme.primary,
                )

                // Storage Gauge
                val storageUsedGb = String.format("%.1f", (host.storageTotalGb - host.storageFreeGb).coerceAtLeast(0.0))
                val storageTotalGb = String.format("%.1f", host.storageTotalGb)
                MetricGaugeBar(
                    label = "Ổ đĩa lưu trữ ($storageUsedGb GB / $storageTotalGb GB)",
                    value = "${host.storageUsedPercent.toInt()}%",
                    progress = (host.storageUsedPercent / 100.0).toFloat().coerceIn(0f, 1f),
                    barColor = MaterialTheme.colorScheme.tertiary,
                )

                // GPUs or Cloud Compute
                if (host.gpus.isNotEmpty()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = AuraIcons.Cpu,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(14.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = host.gpus.joinToString(separator = ", "),
                            style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                } else {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = AuraIcons.Cpu,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.size(14.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "Điện toán: Host / Container vCPU",
                            style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }

                // Battery / Power
                if (host.battery != null) {
                    val bat = host.battery
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = AuraIcons.BatteryCharging,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.tertiary,
                            modifier = Modifier.size(14.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "Pin thiết bị: ${bat.percent.toInt()}% (${if (bat.powerPlugged) "Đang cắm nguồn" else "Đang dùng pin"})",
                            style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                } else {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = AuraIcons.Bolt,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.size(14.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "Nguồn điện: Kết nối trực tiếp (24/7)",
                            style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}

/**
 * Phone Client Hardware Card (Oppo CPH2251).
 */
@Composable
fun PhoneHardwareCard(
    phone: PhoneTelemetry?,
    pingMs: Long,
) {
    val cardShape = RoundedCornerShape(16.dp)

    Surface(
        shape = cardShape,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Header
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        imageVector = AuraIcons.DeviceMobile,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.tertiary,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = if (phone != null) "${phone.manufacturer} ${phone.model}" else "ĐIỆN THOẠI ANDROID",
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }

                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.tertiaryContainer,
                    border = androidx.compose.foundation.BorderStroke(
                        0.5.dp,
                        MaterialTheme.colorScheme.tertiary.copy(alpha = 0.4f),
                    ),
                ) {
                    Text(
                        text = phone?.androidVersion ?: "Android",
                        style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
                        color = MaterialTheme.colorScheme.onTertiaryContainer,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            }

            if (phone == null) {
                Text(
                    text = "Đang thu thập thông số điện thoại...",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            } else {
                // Battery Gauge
                MetricGaugeBar(
                    label = "Mức pin điện thoại (${if (phone.isCharging) "Đang sạc ⚡" else "Đang sử dụng"})",
                    value = "${phone.batteryPercent}%",
                    progress = (phone.batteryPercent / 100f).coerceIn(0f, 1f),
                    barColor = if (phone.batteryPercent > 20) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.error,
                )

                // Network & Ping Row
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = AuraIcons.WifiTethering,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.size(14.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "Kết nối: ${phone.networkType}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }

                    // Ping badge (honest: never display 0ms or fake 1ms in standalone)
                    val pingColor = when {
                        pingMs <= 0L -> MaterialTheme.colorScheme.onSurfaceVariant
                        pingMs < 150 -> MaterialTheme.colorScheme.tertiary
                        pingMs < 600 -> Color(0xFFD97706)
                        else -> MaterialTheme.colorScheme.error
                    }
                    Text(
                        text = if (pingMs > 0L) "Độ trễ: ${pingMs}ms" else "Độ trễ máy chủ: Không dùng",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                        ),
                        color = pingColor,
                    )
                }
            }
        }
    }
}

/**
 * Yuna AI Engine and Knowledge Card.
 */
@Composable
fun AuraEngineCard(
    connection: ConnectionState,
    pingMs: Long,
) {
    val cardShape = RoundedCornerShape(16.dp)

    Surface(
        shape = cardShape,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = AuraIcons.Spark,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(20.dp),
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    text = "YUNA BRAIN & TRI THỨC",
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                    color = MaterialTheme.colorScheme.onSurface,
                )
            }

            val provider = when (connection) {
                is ConnectionState.Connected -> connection.provider
                else -> "Offline / Local"
            }
            Text(
                text = "Mô hình xử lý: $provider",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = "Bộ nhớ thực thể: Rust Hybrid SQLx + FTS5",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/**
 * Metric Progress Gauge Bar.
 */
@Composable
fun MetricGaugeBar(
    label: String,
    value: String,
    progress: Float,
    barColor: Color,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = value,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                ),
                color = barColor,
            )
        }
        LinearProgressIndicator(
            progress = { progress },
            modifier = Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(RoundedCornerShape(3.dp)),
            color = barColor,
            trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
        )
    }
}
