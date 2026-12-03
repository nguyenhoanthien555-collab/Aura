package com.aura.companion.ui.hub

import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.aura.companion.BuildConfig
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.theme.AuraIcons

/**
 * Settings → Trạng thái Yuna (UX-01: truthful active mode vs optional Server Core status).
 */
@Composable
fun AuraSection(
    state: HubUiState,
    onRefresh: () -> Unit,
    onBack: () -> Unit,
) {
    val caps = ModeCapabilities.resolve(
        settings = state.device,
        accessibilityAutomationBuild = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION,
    )
    val server = state.server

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
                value = if (caps.supportsImageInput) "Hỗ trợ" else "Chưa hỗ trợ",
                subtitle = caps.unsupportedImageReason
                    ?: "Chế độ hiện tại hỗ trợ gửi ảnh để phân tích",
                tone = if (caps.supportsImageInput) StatusTone.Good else StatusTone.Neutral,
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

/** Map a [Notice] to the tone its card should use. */
fun Notice?.tone(): StatusTone = when (this?.kind) {
    Notice.Kind.Warning -> StatusTone.Warning
    Notice.Kind.Error -> StatusTone.Bad
    else -> StatusTone.Neutral
}
