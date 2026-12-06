package com.aura.companion.ui.hub

import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.aura.companion.BuildConfig
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.NavigationRow
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.ToggleRow
import com.aura.companion.ui.theme.AuraIcons

/**
 * Settings → Quyền riêng tư (UX-04: honest data flow & local/remote storage per active AI mode).
 */
@Composable
fun PrivacySection(
    state: HubUiState,
    viewModel: HubViewModel,
    onOpenSection: (String) -> Unit,
    onBack: () -> Unit,
) {
    val device = state.device
    val server = state.server
    val caps = ModeCapabilities.resolve(
        settings = device,
        accessibilityAutomationBuild = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION,
    )

    HubSection(
        title = "Quyền riêng tư",
        subtitle = "Dữ liệu lưu trên máy và nơi tin nhắn được gửi tới",
        onBack = onBack,
        onRefresh = viewModel::refresh,
    ) {

        AnimatedNotice(text = state.notice?.text, tone = state.notice.tone())

        val accessibilitySupported = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION
        val standardLockedReason = if (accessibilitySupported) null else "Đã tắt trong bản Standard (Play Protect)"

        SettingsSection(
            title = "Luồng dữ liệu của chế độ đang dùng",
            subtitle = "Phụ thuộc chế độ AI hiện tại (${caps.displayName})",
        ) {
            StatusRow(
                title = "Đích nhận tin nhắn",
                value = caps.dataDestinationLabel,
                subtitle = caps.dataDestinationDetail,
                icon = AuraIcons.Cloud,
                tone = if (!caps.requiresNetwork) StatusTone.Good else StatusTone.Neutral,
            )

            RowDivider()

            val encryptedInTransit = when {
                !caps.requiresNetwork -> true
                caps.isStandalone -> true
                else -> device.isSecure
            }
            StatusRow(
                title = "Bảo mật đường truyền",
                value = when {
                    !caps.requiresNetwork -> "Ngoại tuyến"
                    encryptedInTransit -> "HTTPS"
                    device.serverUrl.isBlank() -> "Chưa cấu hình"
                    else -> "HTTP (không mã hóa)"
                },
                subtitle = when {
                    !caps.requiresNetwork -> "Xử lý ngay trên điện thoại, không gửi qua mạng"
                    encryptedInTransit -> "Mã hóa đầu cuối trong quá trình truyền tải"
                    device.serverUrl.isBlank() -> "Chưa có địa chỉ máy chủ"
                    else -> "Kết nối nội bộ không mã hóa; chỉ nên dùng trong mạng riêng"
                },
                icon = AuraIcons.Lock,
                tone = when {
                    !caps.requiresNetwork || encryptedInTransit -> StatusTone.Good
                    device.serverUrl.isBlank() -> StatusTone.Neutral
                    else -> StatusTone.Warning
                },
            )
        }

        SettingsSection(
            title = "Chuyển sang ChatGPT Web",
        ) {
            ToggleRow(
                title = "Cho phép gửi văn bản đến ChatGPT Web",
                subtitle = "Tin nhắn và ngữ cảnh có thể đến phiên ChatGPT Web khi OpenAI API hết hạn mức hoặc Server Core yêu cầu chuyển.",
                icon = AuraIcons.Cloud,
                checked = device.allowChatGptWebFallback,
                onCheckedChange = viewModel::setAllowChatGptWebFallback,
            )
        }

        SettingsSection(
            title = "Lưu trữ trên điện thoại này",
            subtitle = "Lịch sử hội thoại, trí nhớ cục bộ và khóa cấu hình",
        ) {
            StatusRow(
                title = "Lịch sử hội thoại & trí nhớ cục bộ",
                value = "Lưu trên máy",
                subtitle = "Lưu trong cơ sở dữ liệu cục bộ của ứng dụng; bạn có thể xóa từng cuộc trò chuyện hoặc từng mục trí nhớ",
                icon = AuraIcons.ChatBubble,
                tone = StatusTone.Good,
            )

            RowDivider()

            StatusRow(
                title = "API key & mã xác thực",
                value = "Mã hóa Keystore",
                subtitle = "Lưu trong EncryptedSharedPreferences trên điện thoại, không đưa vào log",
                icon = AuraIcons.Key,
                tone = StatusTone.Good,
            )
        }

        SettingsSection(
            title = "Quan sát màn hình & ảnh chụp",
            subtitle = "Chỉ hoạt động khi bạn bật và cấp quyền Android",
        ) {
            ToggleRow(
                title = "Đọc ngữ cảnh màn hình",
                subtitle = "Đọc văn bản trên ứng dụng đang mở để hỗ trợ ngữ cảnh",
                icon = AuraIcons.Vision,
                checked = accessibilitySupported && device.screenObservationEnabled,
                enabled = accessibilitySupported,
                lockedReason = standardLockedReason,
                onCheckedChange = viewModel::setScreenObservation,
            )

            RowDivider()

            ToggleRow(
                title = "Gửi ảnh chụp màn hình",
                subtitle = "Cho phép gửi ảnh màn hình khi có yêu cầu hoặc khi bật quan sát",
                icon = AuraIcons.Camera,
                checked = accessibilitySupported && device.uploadScreenshots,
                enabled = accessibilitySupported && device.screenObservationEnabled,
                lockedReason = standardLockedReason ?: if (device.screenObservationEnabled) {
                    null
                } else {
                    "Cần bật đọc ngữ cảnh màn hình trước"
                },
                onCheckedChange = viewModel::setUploadScreenshots,
            )
        }

        if (!caps.isStandalone || state.connected) {
            SettingsSection(
                title = "Dữ liệu trên Server Core",
                subtitle = "Chỉ áp dụng khi kết nối máy chủ Yuna riêng",
            ) {
                StatusRow(
                    title = "Khóa API trên máy chủ",
                    value = when {
                        !state.settingsAvailable -> "Chưa xác định"
                        server.keysPersistent -> "Lưu có mã hóa"
                        else -> "Chỉ trong bộ nhớ tạm"
                    },
                    subtitle = when {
                        !state.settingsAvailable -> "Chưa đọc được thông tin từ máy chủ"
                        server.keysPersistent -> "Mã hóa tại máy chủ, không gửi ngược về điện thoại"
                        else -> server.keyStorageNote.ifBlank { "Khóa sẽ mất khi máy chủ khởi động lại" }
                    },
                    icon = AuraIcons.Key,
                    tone = when {
                        !state.settingsAvailable -> StatusTone.Neutral
                        server.keysPersistent -> StatusTone.Good
                        else -> StatusTone.Warning
                    },
                )

                RowDivider()

                StatusRow(
                    title = "Trí nhớ trên máy chủ",
                    value = if (!state.settingsAvailable) "Chưa xác định" else if (server.config.memory.pipeline) "Đang bật" else "Đang tắt",
                    subtitle = "Quản lý và xóa trực tiếp tại tab Trí nhớ hoặc trên máy chủ",
                    icon = AuraIcons.Memory,
                    tone = if (state.settingsAvailable && server.config.memory.pipeline) StatusTone.Good else StatusTone.Neutral,
                )
            }
        }

        SettingsSection(
            title = "Quản lý nhanh",
            subtitle = "Mở đúng nơi quản lý từng loại dữ liệu",
        ) {
            NavigationRow(
                title = "Chế độ AI & API Key",
                subtitle = "Đổi đích gửi dữ liệu hoặc cập nhật khóa",
                icon = AuraIcons.Key,
                onClick = { onOpenSection(HubRoutes.MODELS) },
            )

            RowDivider()

            NavigationRow(
                title = "Trí nhớ của Yuna",
                subtitle = "Xem, sửa hoặc quên những điều đã lưu",
                icon = AuraIcons.Memory,
                onClick = { onOpenSection(HubRoutes.MEMORY) },
            )

            RowDivider()

            NavigationRow(
                title = "Kết nối máy chủ tùy chọn",
                subtitle = "Sửa hoặc ngắt địa chỉ và token Server Core",
                icon = AuraIcons.DeviceMobile,
                onClick = { onOpenSection(HubRoutes.CONNECTION) },
            )
        }

        if (!caps.isStandalone && device.serverUrl.isNotBlank() && !device.isSecure) {
            Spacer(Modifier.height(12.dp))
            NoticeCard(
                text = "Kết nối tới Server Core đang dùng HTTP thường. Hãy chuyển sang HTTPS nếu kết nối qua Internet công cộng.",
                tone = StatusTone.Warning,
            )
        }

        Spacer(Modifier.height(32.dp))
    }
}
