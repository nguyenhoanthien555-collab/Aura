package com.aura.companion.ui.hub

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.BuildConfig
import com.aura.companion.data.chat.ImageInputSupport
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.Badge
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.contentColour
import com.aura.companion.ui.theme.AuraIcons
import java.util.Locale

/**
 * Settings → Trạng thái Yuna (UX-01: truthful active mode vs optional Server Core status,
 * plus YUNA v2.2 Rust Mind Telemetry, Autonomy Dial `L0–L4`, and Kill-Switch).
 */
@Composable
fun AuraSection(
    state: HubUiState,
    onRefresh: () -> Unit,
    onBack: () -> Unit,
    onSelectAutonomyLevel: (String) -> Unit = {},
    onToggleKillSwitch: (Boolean) -> Unit = {},
) {
    val caps = ModeCapabilities.resolve(
        settings = state.device,
        accessibilityAutomationBuild = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION,
    )
    val server = state.server
    val mind = state.mind

    HubSection(
        title = "Trạng thái Yuna",
        subtitle = "Chế độ đang dùng, khả năng và kết nối",
        onBack = onBack,
        onRefresh = onRefresh,
    ) {
        AnimatedNotice(text = state.notice?.text, tone = state.notice.tone())

        SettingsSection(
            title = "Chế độ đang hoạt động",
            subtitle = "Phản ánh đúng cấu hình đang dùng trong khung chat",
        ) {
            StatusRow(
                title = "Chế độ AI",
                value = caps.displayName,
                subtitle = caps.shortSummary,
                tone = StatusTone.Good,
                icon = AuraIcons.Brain,
            )

            RowDivider()

            StatusRow(
                title = "Gửi ảnh & thị giác",
                value = when (caps.imageInput) {
                    ImageInputSupport.SUPPORTED -> "Hỗ trợ"
                    ImageInputSupport.WEB_SESSION -> "Theo phiên đăng nhập"
                    ImageInputSupport.UNSUPPORTED_MODEL -> "Model chưa hỗ trợ"
                    ImageInputSupport.UNSUPPORTED_ADAPTER -> "Chế độ chỉ có văn bản"
                },
                subtitle = if (caps.imageInput == ImageInputSupport.WEB_SESSION) {
                    "YUNA kiểm tra khả năng tải ảnh khi gửi qua phiên Web đang mở"
                } else caps.unsupportedImageReason,
                tone = if (caps.imageInput == ImageInputSupport.SUPPORTED) StatusTone.Good else StatusTone.Neutral,
                icon = AuraIcons.Vision,
            )

            RowDivider()

            StatusRow(
                title = "Bản cài đặt",
                value = if (BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION) "Automation" else "Standard",
                subtitle = if (BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION) {
                    "Hỗ trợ công cụ tự động hóa khi bạn cấp quyền Android"
                } else {
                    "Tối ưu gọn nhẹ, chỉ dùng API/Intent chuẩn của Android"
                },
                tone = StatusTone.Neutral,
                icon = AuraIcons.Info,
            )
        }

        if (state.connected) {
            MindAndAutonomySection(
                mind = mind,
                onSelectAutonomyLevel = onSelectAutonomyLevel,
                onToggleKillSwitch = onToggleKillSwitch,
            )
        }

        SettingsSection(
            title = if (caps.isStandalone) "Máy chủ tùy chọn (Server Core)" else "Kết nối Server Core",
            subtitle = if (caps.isStandalone) {
                "Không bắt buộc khi đang dùng ${caps.displayName}"
            } else {
                "Trạng thái kết nối tới máy chủ Yuna"
            },
        ) {
            StatusRow(
                title = "Trạng thái máy chủ",
                value = when {
                    state.connected -> "Đã kết nối"
                    state.loading -> "Đang kết nối..."
                    server.reach == ServerReach.Connected -> "Chưa xác thực token"
                    caps.isStandalone -> "Không sử dụng (đang chạy độc lập)"
                    state.device.serverUrl.isNotBlank() -> "Không thể kết nối"
                    else -> "Chưa cấu hình"
                },
                tone = when {
                    state.connected -> StatusTone.Good
                    state.loading -> StatusTone.Neutral
                    caps.isStandalone -> StatusTone.Neutral
                    else -> StatusTone.Bad
                },
                icon = AuraIcons.WifiTethering,
            )

            if (state.connected && server.settingsError != null) {
                RowDivider()
                val access = state.settingsAccess
                StatusRow(
                    title = "Settings API",
                    value = access.label,
                    subtitle = access.reason,
                    tone = access.tone,
                    icon = AuraIcons.Info,
                )
            }

            if (state.connected || !caps.isStandalone) {
                RowDivider()
                StatusRow(
                    title = "Giao thức",
                    value = if (state.device.isSecure) "HTTPS" else if (state.device.serverUrl.isNotBlank()) "HTTP" else "—",
                    tone = when {
                        state.device.serverUrl.isBlank() -> StatusTone.Neutral
                        state.device.isSecure -> StatusTone.Good
                        else -> StatusTone.Warning
                    },
                    icon = AuraIcons.Lock,
                )

                RowDivider()
                StatusRow(
                    title = "Phiên bản máy chủ",
                    value = server.config.app.version
                        .ifBlank { server.version }
                        .ifBlank { "—" },
                    icon = AuraIcons.Info,
                )
            }
        }

        if (state.connected) {
            SettingsSection(
                title = "Provider phía máy chủ",
                subtitle = "Mô hình máy chủ đang sử dụng để trả lời",
            ) {
                StatusRow(
                    title = "Được yêu cầu",
                    value = server.health.requested.ifBlank { server.config.llm.provider }
                        .ifBlank { "—" },
                    icon = AuraIcons.Brain,
                )

                RowDivider()

                StatusRow(
                    title = "Đang trả lời",
                    value = server.health.active.ifBlank { "—" },
                    tone = when {
                        server.health.active.isBlank() -> StatusTone.Neutral
                        server.health.inFallback -> StatusTone.Warning
                        server.health.ready -> StatusTone.Good
                        else -> StatusTone.Bad
                    },
                    icon = AuraIcons.Bolt,
                )

                RowDivider()

                StatusRow(
                    title = "Model",
                    value = state.activeModel.ifBlank { "—" },
                    icon = AuraIcons.Cloud,
                )

                if (server.health.chain.size > 1) {
                    RowDivider()
                    StatusRow(
                        title = "Chuỗi dự phòng",
                        value = server.health.chain.joinToString(" → "),
                    )
                }
            }
        }

        if (state.connected && server.health.inFallback) {
            Spacer(Modifier.height(12.dp))
            NoticeCard(
                text = "Yuna đang trả lời qua ${server.health.active} vì " +
                    "${server.health.chain.firstOrNull() ?: "provider chính"} hiện không sẵn sàng.",
                tone = StatusTone.Warning,
            )
        }

        if (state.connected) {
            server.health.problems.forEach { problem ->
                Spacer(Modifier.height(12.dp))
                NoticeCard(text = problem, tone = StatusTone.Bad)
            }
        }

        if (server.restartRequired) {
            Spacer(Modifier.height(12.dp))
            NoticeCard(
                text = "Một số cấu hình máy chủ cần khởi động lại máy chủ Yuna để có hiệu lực.",
                tone = StatusTone.Warning,
            )
        }

        Spacer(Modifier.height(32.dp))
    }
}

@Composable
private fun MindAndAutonomySection(
    mind: MindStateUi,
    onSelectAutonomyLevel: (String) -> Unit,
    onToggleKillSwitch: (Boolean) -> Unit,
) {
    SettingsSection(
        title = "Tâm trí & Tự chủ (v2.2)",
        subtitle = if (mind.supported) {
            "Trạng thái cảm xúc PAD, mức tự chủ L0–L4 và ngắt khẩn cấp"
        } else {
            "Máy chủ hiện tại đang chạy phiên bản cũ"
        },
    ) {
        if (!mind.supported) {
            StatusRow(
                title = "API Tâm trí v2.2",
                value = "Chưa hỗ trợ",
                subtitle = "Nâng cấp lên yuna-transport v2.2 để xem PAD, Autonomy Dial và Kill-Switch",
                tone = StatusTone.Neutral,
                icon = AuraIcons.Brain,
            )
            return@SettingsSection
        }

        // Live PAD & Mood Telemetry Pill + Latest Inner Thought
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                val moodTone = when {
                    mind.killSwitchActive -> StatusTone.Bad
                    mind.mood == "happy" || mind.mood == "curious" -> StatusTone.Good
                    mind.mood == "teasing" -> StatusTone.Warning
                    else -> StatusTone.Neutral
                }
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(7.dp)
                                .background(moodTone.contentColour(), CircleShape),
                        )
                        Text(
                            text = moodLabelVi(mind.mood),
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Text(
                            text = "·",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Text(
                            text = formatPadSummary(mind),
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontFamily = FontFamily.Monospace,
                                fontSize = 10.5.sp,
                            ),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                        )
                    }
                }

                Badge(
                    text = if (mind.loaded) "TICK ${mind.tickCount}" else "ĐANG TẢI",
                    tone = if (mind.killSwitchActive) StatusTone.Bad else StatusTone.Neutral,
                )
            }

            if (!mind.latestThought.isNullOrBlank()) {
                Text(
                    text = "“${mind.latestThought}”",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        RowDivider()

        // Autonomy Dial L0-L4 Chips
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "Mức tự chủ (Autonomy Dial)",
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    text = mind.autonomyLevel,
                    style = MaterialTheme.typography.labelMedium.copy(
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                    ),
                    color = MaterialTheme.colorScheme.primary,
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                HubViewModel.AUTONOMY_LEVELS.forEach { level ->
                    val selected = mind.autonomyLevel.equals(level, ignoreCase = true)
                    Surface(
                        modifier = Modifier
                            .weight(1f)
                            .height(36.dp),
                        shape = RoundedCornerShape(10.dp),
                        color = if (selected) {
                            MaterialTheme.colorScheme.primaryContainer
                        } else {
                            MaterialTheme.colorScheme.surfaceContainerLow
                        },
                        border = BorderStroke(
                            width = 1.dp,
                            color = if (selected) {
                                MaterialTheme.colorScheme.primary
                            } else {
                                MaterialTheme.colorScheme.outlineVariant
                            },
                        ),
                        enabled = !mind.pendingAction,
                        onClick = { onSelectAutonomyLevel(level) },
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text(
                                text = level,
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                                ),
                                color = if (selected) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                },
                            )
                        }
                    }
                }
            }

            Text(
                text = autonomyLevelDescription(mind.autonomyLevel, mind.autonomyLabel),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }

        RowDivider()

        // Prominent Panic Kill-Switch / Resume Toggle
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (mind.killSwitchActive) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = if (mind.killSwitchReason.isNotBlank()) {
                            "Đang ngắt khẩn cấp (${mind.killSwitchReason})"
                        } else {
                            "Đang ngắt khẩn cấp — mọi tác vụ tự chủ đã dừng"
                        },
                        style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.weight(1f),
                    )
                    Spacer(Modifier.width(8.dp))
                    Badge(text = "KILLED", tone = StatusTone.Bad)
                }
            }

            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(42.dp),
                shape = RoundedCornerShape(10.dp),
                color = if (mind.killSwitchActive) {
                    MaterialTheme.colorScheme.primary
                } else {
                    MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.72f)
                },
                border = BorderStroke(
                    width = 1.dp,
                    color = if (mind.killSwitchActive) {
                        MaterialTheme.colorScheme.primary
                    } else {
                        MaterialTheme.colorScheme.error.copy(alpha = 0.45f)
                    },
                ),
                enabled = !mind.pendingAction,
                onClick = { onToggleKillSwitch(!mind.killSwitchActive) },
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.Center,
                ) {
                    Icon(
                        imageVector = if (mind.killSwitchActive) AuraIcons.Refresh else AuraIcons.Stop,
                        contentDescription = null,
                        tint = if (mind.killSwitchActive) {
                            MaterialTheme.colorScheme.onPrimary
                        } else {
                            MaterialTheme.colorScheme.error
                        },
                        modifier = Modifier.size(16.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = if (mind.killSwitchActive) {
                            "Mở lại tự chủ (Resume)"
                        } else {
                            "Ngắt khẩn cấp (Kill-Switch)"
                        },
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                        color = if (mind.killSwitchActive) {
                            MaterialTheme.colorScheme.onPrimary
                        } else {
                            MaterialTheme.colorScheme.error
                        },
                    )
                }
            }
        }
    }
}

private fun moodLabelVi(mood: String): String = when (mood.trim().lowercase(Locale.ROOT)) {
    "happy" -> "Vui vẻ"
    "curious" -> "Tò mò"
    "focused" -> "Tập trung"
    "teasing" -> "Tinh nghịch"
    "sleepy" -> "Buồn ngủ"
    else -> "Bình tĩnh"
}

private fun formatPadSummary(mind: MindStateUi): String =
    String.format(
        Locale.US,
        "P %+.2f · A %+.2f · D %+.2f",
        mind.padPleasure,
        mind.padArousal,
        mind.padDominance,
    )

private fun autonomyLevelDescription(level: String, serverLabel: String): String {
    if (serverLabel.isNotBlank()) return serverLabel
    return when (level.trim().uppercase(Locale.ROOT)) {
        "L0" -> "L0 · Chỉ quan sát (không tự nói hoặc tự chạy công cụ)"
        "L1" -> "L1 · Chủ động trò chuyện và dùng công cụ đọc an toàn"
        "L2" -> "L2 · Đồng hành (đề xuất công cụ nhạy cảm và chờ xác nhận)"
        "L3" -> "L3 · Tin cậy (tự chạy công cụ an toàn/nhạy cảm đã cấp phép)"
        "L4" -> "L4 · Tự chủ toàn phần trong khung chính sách & Kill-Switch"
        else -> "L1 · Mức tự chủ mặc định"
    }
}

/** Map a [Notice] to the tone its card should use. */
fun Notice?.tone(): StatusTone = when (this?.kind) {
    Notice.Kind.Warning -> StatusTone.Warning
    Notice.Kind.Error -> StatusTone.Bad
    else -> StatusTone.Neutral
}
