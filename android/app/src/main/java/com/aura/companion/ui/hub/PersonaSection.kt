package com.aura.companion.ui.hub

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aura.companion.data.chat.DetailLevel
import com.aura.companion.data.chat.EmojiLevel
import com.aura.companion.data.chat.PersonaPreferences
import com.aura.companion.data.chat.PersonaTone
import com.aura.companion.ui.components.ChoiceDialog
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SelectRow
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.theme.AuraIcons

/**
 * Settings → Phong cách trò chuyện (Plan §11 F7 & §21.11).
 *
 * Configures user/self addressing, detail level, tone, and emoji preference once,
 * applied consistently across Gemini Web, ChatGPT Web, OpenAI API, On-Device, and Server Core.
 */
@Composable
fun PersonaSection(
    state: HubUiState,
    viewModel: HubViewModel,
    onBack: () -> Unit,
) {
    val persona = state.device.persona
    var picking by remember { mutableStateOf<PersonaPicker?>(null) }
    var editingCustomPronouns by remember { mutableStateOf(false) }

    HubSection(
        title = "Cách Yuna trò chuyện",
        subtitle = "Giữ nhất quán khi bạn đổi chế độ AI hoặc mở lại ứng dụng",
        onBack = onBack,
        onRefresh = viewModel::refresh,
    ) {
        SettingsSection(
            title = "Xưng hô & phong cách",
            subtitle = "Áp dụng cho các lượt trò chuyện mới, không sửa tin nhắn cũ",
        ) {
            SelectRow(
                title = "Cách xưng hô",
                value = persona.pronounPairLabel,
                subtitle = "Yuna tự xưng \"${persona.selfAddress}\" và gọi bạn là \"${persona.userAddress}\"",
                icon = AuraIcons.Face,
                onClick = { picking = PersonaPicker.Pronouns },
            )

            RowDivider()

            SelectRow(
                title = "Độ chi tiết câu trả lời",
                value = persona.detailLevel.label,
                subtitle = persona.detailLevel.instruction,
                icon = AuraIcons.Tune,
                onClick = { picking = PersonaPicker.Detail },
            )

            RowDivider()

            SelectRow(
                title = "Giọng điệu",
                value = persona.tone.label,
                subtitle = persona.tone.instruction,
                icon = AuraIcons.Spark,
                onClick = { picking = PersonaPicker.Tone },
            )

            RowDivider()

            SelectRow(
                title = "Mức độ dùng emoji",
                value = persona.emojiLevel.label,
                subtitle = persona.emojiLevel.instruction,
                icon = AuraIcons.ChatBubble,
                onClick = { picking = PersonaPicker.Emoji },
            )
        }

        Spacer(Modifier.height(12.dp))

        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.surface,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "Ví dụ minh họa",
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = MaterialTheme.colorScheme.primary,
                )
                Text(
                    text = persona.illustrativePreview(),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    text = "Đoạn trên chỉ là mẫu minh họa theo thiết lập — câu trả lời thực tế còn phụ thuộc ngữ cảnh và chế độ AI đang dùng.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }

        Spacer(Modifier.height(12.dp))

        NoticeCard(
            text = "Khi bạn yêu cầu cụ thể trong một tin nhắn (ví dụ \"giải thích thật kỹ\" hoặc \"trả lời 2 dòng thôi\"), Yuna sẽ ưu tiên yêu cầu ngay lúc đó mà không đổi mặc định này.",
            tone = StatusTone.Neutral,
            icon = AuraIcons.Info,
        )

        Spacer(Modifier.height(32.dp))
    }

    when (picking) {
        PersonaPicker.Pronouns -> {
            val presetLabels = PersonaPreferences.PRONOUN_PRESETS.map { (self, user) ->
                "${self.replaceFirstChar { it.uppercaseChar() }} / ${user.replaceFirstChar { it.uppercaseChar() }}"
            } + "Tùy chỉnh..."
            val currentLabel = persona.pronounPairLabel
            ChoiceDialog(
                title = "Chọn cách xưng hô",
                options = presetLabels,
                selected = if (currentLabel in presetLabels) currentLabel else "Tùy chỉnh...",
                onPick = { chosen ->
                    picking = null
                    if (chosen == "Tùy chỉnh...") {
                        editingCustomPronouns = true
                    } else {
                        val idx = presetLabels.indexOf(chosen)
                        PersonaPreferences.PRONOUN_PRESETS.getOrNull(idx)?.let { (self, user) ->
                            viewModel.setPersonaPreferences(
                                persona.copy(selfAddress = self, userAddress = user)
                            )
                        }
                    }
                },
                onDismiss = { picking = null },
            )
        }

        PersonaPicker.Detail -> ChoiceDialog(
            title = "Độ chi tiết câu trả lời",
            options = DetailLevel.entries.map { it.stored },
            selected = persona.detailLevel.stored,
            labels = { DetailLevel.from(it).label },
            onPick = { chosen ->
                viewModel.setPersonaPreferences(persona.copy(detailLevel = DetailLevel.from(chosen)))
                picking = null
            },
            onDismiss = { picking = null },
        )

        PersonaPicker.Tone -> ChoiceDialog(
            title = "Giọng điệu của Yuna",
            options = PersonaTone.entries.map { it.stored },
            selected = persona.tone.stored,
            labels = { PersonaTone.from(it).label },
            onPick = { chosen ->
                viewModel.setPersonaPreferences(persona.copy(tone = PersonaTone.from(chosen)))
                picking = null
            },
            onDismiss = { picking = null },
        )

        PersonaPicker.Emoji -> ChoiceDialog(
            title = "Mức độ dùng emoji",
            options = EmojiLevel.entries.map { it.stored },
            selected = persona.emojiLevel.stored,
            labels = { EmojiLevel.from(it).label },
            onPick = { chosen ->
                viewModel.setPersonaPreferences(persona.copy(emojiLevel = EmojiLevel.from(chosen)))
                picking = null
            },
            onDismiss = { picking = null },
        )

        null -> Unit
    }

    if (editingCustomPronouns) {
        var selfDraft by remember { mutableStateOf(persona.selfAddress) }
        var userDraft by remember { mutableStateOf(persona.userAddress) }
        AlertDialog(
            onDismissRequest = { editingCustomPronouns = false },
            title = { Text("Tùy chỉnh cách xưng hô") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(
                        value = selfDraft,
                        onValueChange = { selfDraft = it },
                        singleLine = true,
                        label = { Text("Yuna tự xưng là (vd: em, tớ, Yuna)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = userDraft,
                        onValueChange = { userDraft = it },
                        singleLine = true,
                        label = { Text("Yuna gọi bạn là (vd: anh, chị, cậu, tên riêng)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        viewModel.setPersonaPreferences(
                            persona.copy(
                                selfAddress = selfDraft.trim().ifBlank { persona.selfAddress },
                                userAddress = userDraft.trim().ifBlank { persona.userAddress },
                            )
                        )
                        editingCustomPronouns = false
                    },
                ) {
                    Text("Lưu")
                }
            },
            dismissButton = {
                TextButton(onClick = { editingCustomPronouns = false }) {
                    Text("Hủy")
                }
            },
        )
    }
}

private enum class PersonaPicker { Pronouns, Detail, Tone, Emoji }
