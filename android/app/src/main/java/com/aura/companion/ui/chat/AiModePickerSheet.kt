package com.aura.companion.ui.chat

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.ui.theme.AuraIcons

/**
 * Mode-aware AI Picker Bottom Sheet accessible directly from the Chat top bar
 * (Plan §21.2 & UX-08/UX-13).
 *
 * Shows all five modes with honest one-line descriptions and verified capability pills,
 * then offers ONLY the relevant configuration action for the active mode.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AiModePickerSheet(
    activeMode: String,
    activeCapabilities: ModeCapabilities,
    openAiModel: String,
    onDismiss: () -> Unit,
    onSelectMode: (String) -> Unit,
    onOpenGeminiWebLogin: () -> Unit,
    onOpenChatGptWebLogin: () -> Unit,
    onOpenOpenAiKeyDialog: () -> Unit,
    onOpenModelsSettings: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val modeIds = listOf("direct_gemini_web", "direct_web", "direct_openai", "on_device", "cloud")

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
                .padding(horizontal = 16.dp)
                .padding(bottom = 28.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                text = "Chọn chế độ AI",
                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text(
                text = "Lịch sử hội thoại và phong cách trò chuyện của Yuna vẫn được giữ khi bạn đổi chế độ.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            modeIds.forEach { modeId ->
                val caps = ModeCapabilities.resolve(
                    AuraSettings(intelligenceMode = modeId, directOpenAiModel = openAiModel)
                )
                val selected = modeId == activeMode
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable {
                            onSelectMode(modeId)
                        },
                    shape = RoundedCornerShape(14.dp),
                    color = if (selected) {
                        MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.5f)
                    } else {
                        MaterialTheme.colorScheme.surfaceContainerLow
                    },
                    border = BorderStroke(
                        width = if (selected) 1.dp else 0.75.dp,
                        color = if (selected) {
                            MaterialTheme.colorScheme.primary.copy(alpha = 0.6f)
                        } else {
                            MaterialTheme.colorScheme.outlineVariant
                        },
                    ),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        RadioButton(
                            selected = selected,
                            onClick = { onSelectMode(modeId) },
                        )
                        Spacer(Modifier.width(4.dp))
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(3.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(
                                    text = caps.displayName,
                                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = MaterialTheme.colorScheme.onSurface,
                                )
                                if (caps.supportsImageInput) {
                                    CapabilityTag("Hỗ trợ ảnh")
                                }
                                if (!caps.requiresNetwork) {
                                    CapabilityTag("Ngoại tuyến")
                                }
                            }
                            Text(
                                text = caps.shortSummary,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }
            }

            Spacer(Modifier.height(2.dp))

            // Mode-specific primary configuration shortcut (UX-08)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                when (activeMode) {
                    "direct_gemini_web" -> OutlinedButton(
                        onClick = {
                            onDismiss()
                            onOpenGeminiWebLogin()
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                    ) {
                        Icon(AuraIcons.Gemini, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Mở đăng nhập Gemini Web")
                    }

                    "direct_web" -> OutlinedButton(
                        onClick = {
                            onDismiss()
                            onOpenChatGptWebLogin()
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                    ) {
                        Icon(AuraIcons.ChatGPT, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Mở đăng nhập ChatGPT Web")
                    }

                    "direct_openai" -> OutlinedButton(
                        onClick = {
                            onDismiss()
                            onOpenOpenAiKeyDialog()
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                    ) {
                        Icon(AuraIcons.Key, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Cấu hình OpenAI Key & Model")
                    }

                    else -> OutlinedButton(
                        onClick = {
                            onDismiss()
                            onOpenModelsSettings()
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                    ) {
                        Icon(AuraIcons.Tune, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Mở cài đặt ${activeCapabilities.displayName}")
                    }
                }
            }
        }
    }
}

@Composable
private fun CapabilityTag(label: String) {
    Surface(
        shape = RoundedCornerShape(6.dp),
        color = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.7f),
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp),
            color = MaterialTheme.colorScheme.onSecondaryContainer,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
}
