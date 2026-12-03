package com.aura.companion.ui.hub

import android.content.Intent
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.ChoiceDialog
import com.aura.companion.ui.components.ExpandableSection
import com.aura.companion.ui.components.NavigationRow
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SelectRow
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.SliderRow
import com.aura.companion.ui.components.StatusRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.TextEntryDialog
import com.aura.companion.ui.components.ToggleRow
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.voice.LiveDuplexCallActivity
import kotlin.math.roundToInt

/**
 * Settings → Giọng nói (UX-05 & §21.5).
 *
 * Truthfully separates phone-side voice capabilities (Live Call, TTS playback,
 * Android SpeechRecognizer STT, optional background wake word "Aura ơi") from
 * optional Server Core host voice settings.
 */
@Composable
fun VoiceSection(
    state: HubUiState,
    viewModel: HubViewModel,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    var editing by remember { mutableStateOf<VoiceField?>(null) }
    var serverVoiceExpanded by remember { mutableStateOf(!state.device.isStandalone) }

    val voice = state.server.config.voice

    HubSection(
        title = "Giọng nói",
        subtitle = "Trò chuyện trực tiếp, đọc phản hồi và đánh thức bằng giọng nói",
        onBack = onBack,
        onRefresh = viewModel::refresh,
    ) {
        AnimatedNotice(text = state.notice?.text, tone = state.notice.tone())

        SettingsSection(
            title = "Giọng nói trên điện thoại",
            subtitle = "Hoạt động ở cả chế độ độc lập và Server Core",
        ) {
            NavigationRow(
                title = "Mở cuộc gọi trực tiếp với Yuna",
                subtitle = "Nói chuyện 2 chiều bằng micro và loa của điện thoại",
                icon = AuraIcons.Voice,
                onClick = {
                    context.startActivity(Intent(context, LiveDuplexCallActivity::class.java))
                },
            )

            RowDivider()

            val currentRate = state.device.voiceSpeechRate
            val rateLabel = when {
                currentRate <= 0.88f -> "Chậm (0.85x)"
                currentRate <= 1.07f -> "Chuẩn (1.0x)"
                currentRate <= 1.22f -> "Nhanh (1.15x)"
                else -> "Rất nhanh (1.3x)"
            }
            SelectRow(
                title = "Tốc độ đọc của Yuna",
                value = rateLabel,
                subtitle = "Áp dụng cho giọng đọc trong khung chat và cuộc gọi trực tiếp",
                icon = AuraIcons.VolumeUp,
                onClick = {
                    val next = when {
                        currentRate <= 0.88f -> 1.0f
                        currentRate <= 1.07f -> 1.15f
                        currentRate <= 1.22f -> 1.3f
                        else -> 0.85f
                    }
                    viewModel.setVoiceSpeechRate(next)
                },
            )

            RowDivider()

            StatusRow(
                title = "Đọc phản hồi (TTS trên máy)",
                value = "Android TTS / Server TTS",
                subtitle = "Bật/tắt nhanh bằng nút loa ở thanh trên khung chat; tự ưu tiên TTS trên điện thoại khi chạy độc lập",
                icon = AuraIcons.VolumeUp,
                tone = StatusTone.Good,
            )

            RowDivider()

            StatusRow(
                title = "Nhận diện giọng nói (STT)",
                value = "Micro điện thoại (tiếng Việt)",
                subtitle = "Bấm biểu tượng micro trong khung nhập hoặc dùng trong màn gọi trực tiếp",
                icon = AuraIcons.Mic,
                tone = StatusTone.Good,
            )

            RowDivider()

            StatusRow(
                title = "Từ khóa đánh thức nền (Wake Word)",
                value = "“Aura ơi” (tương thích cũ)",
                subtitle = "Tùy chọn riêng trong mục Thông báo; không tự bật nền khi bạn gọi hoặc dùng micro",
                icon = AuraIcons.Headset,
                tone = StatusTone.Neutral,
            )
        }

        Spacer(Modifier.height(12.dp))

        ExpandableSection(
            title = "Giọng nói phía Server Core (tùy chọn)",
            subtitle = if (state.connected) {
                "Điều khiển loa và micro của máy chủ Yuna"
            } else {
                "Chỉ áp dụng khi kết nối tới máy chủ Yuna riêng"
            },
            expanded = serverVoiceExpanded,
            onExpandedChange = { serverVoiceExpanded = it },
        ) {
            if (!state.connected) {
                NoticeCard(
                    text = "Máy chủ tùy chọn chưa kết nối. Các thiết lập dưới đây chỉ áp dụng cho loa/micro phía máy chủ — giọng nói trên điện thoại vẫn hoạt động bình thường.",
                    tone = StatusTone.Neutral,
                    icon = AuraIcons.Info,
                )
                Spacer(Modifier.height(8.dp))
            }

            ToggleRow(
                title = "Đọc phản hồi trên máy chủ (TTS)",
                subtitle = "Cần khởi động lại máy chủ để áp dụng",
                icon = AuraIcons.VolumeUp,
                checked = voice.tts.enabled,
                pending = "voice.tts.enabled" in state.pending,
                lockedReason = state.lockedReason("voice.tts.enabled"),
                onCheckedChange = { viewModel.setFlag("voice.tts.enabled", it) },
            )

            RowDivider()

            SelectRow(
                title = "Engine TTS máy chủ",
                value = voice.tts.provider.ifBlank { "auto" },
                subtitle = "Cần khởi động lại máy chủ để đổi engine",
                icon = AuraIcons.VolumeUp,
                lockedReason = state.lockedReason("voice.tts.provider"),
                onClick = { editing = VoiceField.Engine },
            )

            RowDivider()

            SelectRow(
                title = "Giọng đọc máy chủ",
                value = voice.tts.voice.ifBlank { "Mặc định engine" },
                subtitle = "Áp dụng từ lượt trả lời tiếp theo",
                icon = AuraIcons.Voice,
                lockedReason = state.lockedReason("voice.tts.voice"),
                onClick = { editing = VoiceField.Name },
            )

            RowDivider()

            SliderRow(
                title = "Âm lượng máy chủ",
                subtitle = "Áp dụng từ lượt trả lời tiếp theo",
                value = voice.tts.volume.toFloat(),
                range = 0f..100f,
                steps = 19,
                lockedReason = state.lockedReason("voice.tts.volume"),
                format = { "${it.roundToInt()}%" },
                onCommit = { viewModel.setNumber("voice.tts.volume", it.roundToInt()) },
            )

            RowDivider()

            ToggleRow(
                title = "Phát âm thanh trên máy chủ",
                subtitle = "Tắt để chỉ tổng hợp im lặng",
                icon = AuraIcons.VolumeUp,
                checked = voice.tts.playback,
                pending = "voice.tts.playback" in state.pending,
                lockedReason = state.lockedReason("voice.tts.playback"),
                onCheckedChange = { viewModel.setFlag("voice.tts.playback", it) },
            )

            RowDivider()

            ToggleRow(
                title = "Nhận diện giọng nói máy chủ (STT)",
                subtitle = "Dùng micro của máy chủ chạy Yuna",
                icon = AuraIcons.Mic,
                checked = voice.stt.enabled,
                pending = "voice.stt.enabled" in state.pending,
                lockedReason = state.lockedReason("voice.stt.enabled"),
                onCheckedChange = { viewModel.setFlag("voice.stt.enabled", it) },
            )

            RowDivider()

            StatusRow(
                title = "Engine STT máy chủ",
                value = voice.stt.provider.ifBlank { "—" },
                subtitle = "Cấu hình tại nơi triển khai máy chủ",
                icon = AuraIcons.Voice,
                tone = if (voice.stt.enabled) StatusTone.Good else StatusTone.Neutral,
            )
        }

        Spacer(Modifier.height(32.dp))
    }

    when (editing) {
        VoiceField.Engine -> ChoiceDialog(
            title = "Engine TTS máy chủ",
            options = listOf("auto", "edge", "sapi", "pyttsx3", "mock"),
            selected = voice.tts.provider.ifBlank { "auto" },
            labels = { name ->
                when (name) {
                    "auto" -> "Tự động — chọn engine tốt nhất trên máy chủ"
                    "edge" -> "Edge — giọng đọc mạng Microsoft Edge"
                    "sapi" -> "Windows SAPI"
                    "pyttsx3" -> "pyttsx3"
                    else -> "Im lặng (mock)"
                }
            },
            onPick = { viewModel.setText("voice.tts.provider", it) },
            onDismiss = { editing = null },
        )

        VoiceField.Name -> TextEntryDialog(
            title = "Tên giọng đọc máy chủ",
            initial = voice.tts.voice,
            label = "Tên giọng (vd: vi-VN-HoaiMyNeural)",
            help = "Để trống để dùng giọng mặc định của engine.",
            onCommit = { viewModel.setText("voice.tts.voice", it) },
            onDismiss = { editing = null },
        )

        null -> Unit
    }
}

private enum class VoiceField { Engine, Name }
