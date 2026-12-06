package com.aura.companion.ui.chat

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.util.Log
import android.widget.Toast
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.compose.foundation.layout.height
import androidx.compose.ui.graphics.Color
import com.aura.companion.R
import com.aura.companion.data.AuraError
import com.aura.companion.data.ProviderIssue
import com.aura.companion.ui.components.YunaCrystalCrest
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.ui.theme.auraBackgroundBrush

/**
 * The conversation screen (Plan §6 F2, §10 F6, §21.1 UX-06/UX-13).
 *
 * Clean, calm header with:
 * - History drawer button on left (multi-conversation switcher + search)
 * - "Yuna" + clickable grounded AI mode status chip (opens AiModePickerSheet)
 * - "Gọi Yuna", TTS toggle, and clean conversation overflow menu on right
 *
 * Removes the redundant always-on telemetry bar from daily chat; full dual-device
 * telemetry remains one tap away inside the overflow menu.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatScreen(
    viewModel: ChatViewModel,
    onOpenSettings: () -> Unit,
    onOpenAlarms: () -> Unit = {},
    onOpenPersona: () -> Unit = onOpenSettings,
    onOpenModels: () -> Unit = onOpenSettings,
    bottomBar: @Composable () -> Unit = {},
) {

    val state by viewModel.state.collectAsStateWithLifecycle()

    val listState = rememberLazyListState()
    var showHistorySheet by remember { mutableStateOf(false) }
    var showModePickerSheet by remember { mutableStateOf(false) }
    var showTelemetrySheet by remember { mutableStateOf(false) }
    var showDirectWebDialog by remember { mutableStateOf(false) }
    var showDirectGeminiWebDialog by remember { mutableStateOf(false) }
    var showDirectOpenAiDialog by remember { mutableStateOf(false) }
    var editingUserMessage by remember { mutableStateOf<ChatMessage?>(null) }

    // Scroll to jumped search hit when requested
    LaunchedEffect(state.highlightedMessageId, state.messages.size) {
        val targetId = state.highlightedMessageId ?: return@LaunchedEffect
        val idx = state.messages.indexOfFirst { it.id == targetId }
        if (idx >= 0) {
            listState.scrollToItem(idx)
            viewModel.clearHighlightedMessage()
        }
    }

    // Follow active stream only when user is already near the bottom (sticky scroll guard)
    val lastLen = state.messages.lastOrNull()?.text?.length ?: 0
    LaunchedEffect(state.messages.size, lastLen) {
        if (state.messages.isEmpty() || state.highlightedMessageId != null) return@LaunchedEffect
        val lastVisible = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: -1
        if (lastVisible >= state.messages.lastIndex - 1) {
            listState.scrollToItem(state.messages.lastIndex)
        }
    }

    val statusText = remember(state.connection, state.capabilities, state.turnPhase, state.excludeFromMemory) {
        val modeName = state.capabilities.displayName
        val phaseSuffix = when (state.turnPhase) {
            TurnPhase.PREPARING -> "Đang chuẩn bị..."
            TurnPhase.UPLOADING_IMAGE -> "Đang tải ảnh..."
            TurnPhase.WAITING_FIRST_CONTENT -> "Đang chờ phản hồi..."
            TurnPhase.STREAMING -> "Đang trả lời..."
            else -> when (val c = state.connection) {
                is ConnectionState.Connected -> "Sẵn sàng"
                is ConnectionState.OnDevice -> "Ngoại tuyến"
                ConnectionState.Connecting -> "Đang kết nối..."
                ConnectionState.WakingUp -> "Đang đánh thức..."
                is ConnectionState.Unavailable -> c.reason
                ConnectionState.Unknown -> "Đang kiểm tra..."
            }
        }
        val privateTag = if (state.excludeFromMemory) " · Riêng tư" else ""
        "$modeName · $phaseSuffix$privateTag"
    }

    val statusColor = when {
        state.connection is ConnectionState.Unavailable -> MaterialTheme.colorScheme.error
        state.turnPhase in setOf(TurnPhase.UPLOADING_IMAGE, TurnPhase.STREAMING, TurnPhase.WAITING_FIRST_CONTENT) ->
            MaterialTheme.colorScheme.primary
        state.connection is ConnectionState.Connected || state.connection is ConnectionState.OnDevice ->
            MaterialTheme.colorScheme.tertiary
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            Column(modifier = Modifier.background(MaterialTheme.colorScheme.surface.copy(alpha = 0.94f))) {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = Color.Transparent,
                    ),
                    navigationIcon = {
                        IconButton(onClick = { showHistorySheet = true }) {
                            Icon(
                                imageVector = AuraIcons.ChatBubbleOutline,
                                contentDescription = "Lịch sử hội thoại",
                                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    },
                    title = {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(9.dp),
                            modifier = Modifier
                                .clickable { showModePickerSheet = true }
                                .padding(vertical = 2.dp),
                        ) {
                            YunaCrystalCrest(size = 24.dp)
                            Column {
                                Text(
                                    text = stringResource(R.string.app_name),
                                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                                    color = MaterialTheme.colorScheme.onSurface,
                                    maxLines = 1,
                                )
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                                ) {
                                    Text(
                                        text = statusText,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = statusColor,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f, fill = false),
                                    )
                                    Icon(
                                        imageVector = AuraIcons.ChevronDown,
                                        contentDescription = "Chọn chế độ AI",
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.size(13.dp),
                                    )
                                }
                            }
                        }
                    },
                    actions = {
                        val context = androidx.compose.ui.platform.LocalContext.current
                        var menuExpanded by remember { mutableStateOf(false) }

                        Surface(
                            shape = RoundedCornerShape(10.dp),
                            color = MaterialTheme.colorScheme.primary.copy(alpha = 0.12f),
                            border = BorderStroke(
                                1.dp,
                                MaterialTheme.colorScheme.primary.copy(alpha = 0.28f),
                            ),
                            modifier = Modifier.padding(end = 2.dp),
                            onClick = {
                                context.startActivity(
                                    Intent(
                                        context,
                                        com.aura.companion.voice.LiveDuplexCallActivity::class.java,
                                    )
                                )
                            },
                        ) {
                            Text(
                                text = "Gọi Yuna",
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontWeight = FontWeight.SemiBold,
                                ),
                                color = MaterialTheme.colorScheme.primary,
                                modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
                            )
                        }

                        IconButton(onClick = viewModel::toggleTts) {
                            Icon(
                                imageVector = if (state.isTtsEnabled) AuraIcons.VolumeUp else AuraIcons.VolumeOff,
                                contentDescription = if (state.isTtsEnabled) "Tắt đọc giọng nói" else "Bật đọc giọng nói",
                                tint = if (state.isTtsEnabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }

                        Box {
                            IconButton(onClick = { menuExpanded = true }) {
                                Icon(
                                    imageVector = AuraIcons.MoreVert,
                                    contentDescription = "Tùy chọn hội thoại",
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }

                            DropdownMenu(
                                expanded = menuExpanded,
                                onDismissRequest = { menuExpanded = false },
                            ) {
                            DropdownMenuItem(
                                text = { Text("Cuộc trò chuyện mới") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Add,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.primary,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    viewModel.newConversation()
                                },
                            )

                            DropdownMenuItem(
                                text = {
                                    Text(
                                        if (state.excludeFromMemory) "Tắt chat riêng tư"
                                        else "Bật chat riêng tư (không lưu trí nhớ)"
                                    )
                                },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Lock,
                                        contentDescription = null,
                                        tint = if (state.excludeFromMemory) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    viewModel.togglePrivateMemoryMode()
                                },
                            )

                            DropdownMenuItem(
                                text = { Text("Chọn chế độ AI (${state.capabilities.displayName})") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Brain,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.primary,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    showModePickerSheet = true
                                },
                            )

                            DropdownMenuItem(
                                text = { Text("Cách Yuna trò chuyện") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Face,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    onOpenPersona()
                                },
                            )

                            DropdownMenuItem(
                                text = {
                                    Text(
                                        if (state.isHandsFreeMode) "Tắt chế độ rảnh tay"
                                        else "Chế độ rảnh tay"
                                    )
                                },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Headset,
                                        contentDescription = null,
                                        tint = if (state.isHandsFreeMode) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    viewModel.toggleHandsFreeMode()
                                },
                            )

                            DropdownMenuItem(
                                text = { Text("Trạng thái & thông số thiết bị") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.MonitorHeart,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    viewModel.refreshTelemetry()
                                    showTelemetrySheet = true
                                },
                            )

                            DropdownMenuItem(
                                text = { Text("Bong bóng chat nổi") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.ChatBubble,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(context)) {
                                        val intent = Intent(
                                            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                            Uri.parse("package:${context.packageName}")
                                        ).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                                        context.startActivity(intent)
                                        Toast.makeText(context, "Vui lòng cấp quyền 'Hiển thị trên ứng dụng khác' cho Yuna", Toast.LENGTH_LONG).show()
                                    } else {
                                        try {
                                            val intent = Intent(context, com.aura.companion.floating.FloatingChatService::class.java)
                                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                                context.startForegroundService(intent)
                                            } else {
                                                context.startService(intent)
                                            }
                                        } catch (e: Exception) {
                                            Log.e("ChatScreen", "Failed to start FloatingChatService", e)
                                        }
                                    }
                                },
                            )

                            DropdownMenuItem(
                                text = { Text("Trung tâm cài đặt") },
                                leadingIcon = {
                                    Icon(
                                        imageVector = AuraIcons.Settings,
                                        contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    onOpenSettings()
                                },
                            )
                        }
                    }
                },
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
    ) { padding ->

        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(auraBackgroundBrush())
                .padding(padding)
                .imePadding(),
        ) {

            AnimatedVisibility(visible = state.error != null) {
                state.error?.let { error ->
                    val needsModeSwitch = error.userMessage.contains("chưa hỗ trợ gửi ảnh", ignoreCase = true) ||
                        error.userMessage.contains("chưa hỗ trợ đính kèm ảnh", ignoreCase = true) ||
                        error.userMessage.contains("chỉ hỗ trợ văn bản", ignoreCase = true)
                    val provider = error as? AuraError.Provider
                    val needsOpenAiKey = provider?.issue == ProviderIssue.CREDENTIAL
                    val needsGeminiLogin = provider?.issue == ProviderIssue.LOGIN && provider.modeId == "direct_gemini_web"
                    val needsWebLogin = provider?.issue == ProviderIssue.LOGIN && provider.modeId == "direct_web"
                    ErrorBanner(
                        message = error.userMessage,
                        onDismiss = viewModel::dismissError,
                        onAction = when {
                            needsModeSwitch -> ({ showModePickerSheet = true })
                            needsOpenAiKey -> ({ showDirectOpenAiDialog = true })
                            needsGeminiLogin -> ({ showDirectGeminiWebDialog = true })
                            needsWebLogin -> ({ showDirectWebDialog = true })
                            !state.isConfigured -> onOpenSettings
                            else -> null
                        },
                        actionLabel = when {
                            needsModeSwitch -> "Đổi chế độ AI"
                            needsOpenAiKey -> "Đổi API Key"
                            needsGeminiLogin -> "Mở Gemini Web"
                            needsWebLogin -> "Mở ChatGPT Web"
                            else -> null
                        },
                    )
                }
            }

            AnimatedVisibility(visible = state.infoNotice != null) {
                state.infoNotice?.let { notice ->
                    Surface(
                        color = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.85f),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(start = 16.dp, end = 8.dp, top = 6.dp, bottom = 6.dp),
                        ) {
                            Text(
                                text = notice,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                modifier = Modifier.weight(1f),
                            )
                            TextButton(onClick = viewModel::dismissInfoNotice) {
                                Text("Đóng")
                            }
                        }
                    }
                }
            }

            AnimatedVisibility(visible = state.isInitialScanning) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 6.dp),
                ) {
                    LinearProgressIndicator(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 4.dp),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MaterialTheme.colorScheme.surfaceVariant,
                    )
                    Text(
                        text = state.scanStatusText.ifBlank { "Yuna đang kết nối & nhận diện hệ thống..." },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            AnimatedVisibility(visible = state.isHandsFreeMode) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                        .background(
                            color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.7f),
                            shape = RoundedCornerShape(12.dp)
                        )
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Headset,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(16.dp),
                    )
                    Text(
                        text = if (state.isListening) "Đang lắng nghe bạn nói..." else if (state.isSpeaking) "Yuna đang trả lời..." else "Chế độ rảnh tay sẵn sàng",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        text = "Nói 'tạm biệt' để tắt",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            Box(modifier = Modifier.weight(1f)) {

                if (state.messages.isEmpty()) {
                    EmptyConversation(
                        isConfigured = state.isConfigured,
                        onOpenSettings = onOpenSettings,
                        onSelectPrompt = { prompt ->
                            viewModel.onDraftChanged(prompt)
                            viewModel.send()
                        },
                    )
                } else {
                    LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(items = state.messages, key = { it.id }) { message ->
                            Box(modifier = Modifier.fillMaxWidth().animateItem()) {
                                MessageBubble(
                                    message = message,
                                    onRetry = {
                                        if (message.author == ChatMessage.Author.AURA && message.interrupted) {
                                            viewModel.retryInterruptedMessage(message.id)
                                        } else {
                                            viewModel.retry(message.id)
                                        }
                                    },
                                    onReact = { emoji -> viewModel.react(message.id, emoji) },
                                    onSpeak = { text -> viewModel.speak(text) },
                                    onRemember = if (message.author == ChatMessage.Author.USER && !message.failed) {
                                        { viewModel.rememberMessage(message) }
                                    } else {
                                        null
                                    },
                                    onContinue = if (message.author == ChatMessage.Author.AURA && message.interrupted) {
                                        { viewModel.continueInterruptedMessage(message.id) }
                                    } else {
                                        null
                                    },
                                    onEdit = if (message.author == ChatMessage.Author.USER && !message.failed) {
                                        { editingUserMessage = message }
                                    } else {
                                        null
                                    },
                                    onRegenerate = if (message.author == ChatMessage.Author.AURA && !message.streaming) {
                                        { viewModel.regenerateAssistantMessage(message.id) }
                                    } else {
                                        null
                                    },
                                )
                            }
                        }
                    }
                }

                if (state.isSending && state.messages.none { it.streaming }) {
                    TypingIndicator(
                        modifier = Modifier
                            .align(Alignment.BottomStart)
                            .padding(start = 20.dp, bottom = 8.dp),
                    )
                }
            }

            AnimatedVisibility(visible = state.pendingToolConsent != null) {
                state.pendingToolConsent?.let { consent ->
                    ToolConsentCard(
                        consent = consent,
                        onApprove = { viewModel.approveToolConsent(consent.requestId) },
                        onDeny = { viewModel.denyToolConsent(consent.requestId) },
                    )
                }
            }

            AnimatedVisibility(visible = state.activeLocalAction != null) {
                state.activeLocalAction?.let { proposal ->
                    LocalActionTaskCard(
                        proposal = proposal,
                        onApprove = viewModel::approveLocalAction,
                        onSelectAppChoice = viewModel::selectLocalActionAppChoice,
                        onCancel = viewModel::cancelLocalAction,
                        onDismiss = viewModel::dismissLocalAction,
                    )
                }
            }

            AnimatedVisibility(visible = state.isListening && state.partialVoiceText.isNotBlank()) {
                Surface(
                    color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.8f),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = AuraIcons.Mic,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(16.dp),
                        )
                        Text(
                            text = state.partialVoiceText,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }

            Composer(
                draft = state.draft,
                canSend = state.canSend,
                isSending = state.isSending,
                onStop = viewModel::cancelCurrentTurn,
                isThinkingEnabled = state.isThinkingEnabled,
                onToggleThinking = viewModel::toggleThinkingMode,
                isListening = state.isListening,
                speechRmsDb = state.speechRmsDb,
                attachedImageBitmap = state.attachedImageBitmap,
                supportsImageInput = state.capabilities.supportsImageInput,
                activeModeName = state.capabilities.displayName,
                destinationLabel = if (state.isSending) state.turnDestinationLabel else state.capabilities.dataDestinationLabel,
                fallbackDestinationLabel = state.capabilities.fallbackDestinationLabel.takeIf {
                    !state.isSending && state.attachedImageBase64 == null
                },
                onDraftChanged = viewModel::onDraftChanged,
                onSend = viewModel::send,
                onStartVoice = viewModel::startVoiceInput,
                onStopVoice = viewModel::stopVoiceInput,
                onAttachImage = viewModel::attachImage,
                onClearAttachment = viewModel::clearAttachment,
            )
        }
    }

    editingUserMessage?.let { targetMsg ->
        var editedDraft by remember(targetMsg.id) { mutableStateOf(targetMsg.text) }
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { editingUserMessage = null },
            title = { Text("Chỉnh sửa & gửi lại") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "Yuna sẽ tạo nhánh mới từ tin nhắn này (các phản hồi phía sau sẽ được thay thế mà không chạy lại tác vụ cũ).",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    androidx.compose.material3.OutlinedTextField(
                        value = editedDraft,
                        onValueChange = { editedDraft = it },
                        minLines = 2,
                        maxLines = 6,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                androidx.compose.material3.Button(
                    enabled = editedDraft.isNotBlank(),
                    onClick = {
                        viewModel.editAndBranchMessage(targetMsg.id, editedDraft)
                        editingUserMessage = null
                    },
                ) {
                    Text("Gửi lại từ đây")
                }
            },
            dismissButton = {
                TextButton(onClick = { editingUserMessage = null }) { Text("Hủy") }
            },
        )
    }

    if (showHistorySheet) {
        ConversationHistorySheet(
            conversations = state.conversations,
            activeConversationId = state.activeConversationId,
            onDismiss = { showHistorySheet = false },
            onNewConversation = { privateMode -> viewModel.newConversation(excludeFromMemory = privateMode) },
            onSelectConversation = { convId, msgId -> viewModel.switchConversation(convId, msgId) },
            onRenameConversation = viewModel::renameConversation,
            onSetPinned = viewModel::setConversationPinned,
            onSetArchived = viewModel::setConversationArchived,
            onDeleteConversation = viewModel::deleteConversation,
            onSearchMessages = viewModel::searchConversationHistory,
        )
    }

    if (showModePickerSheet) {
        val hostActivity = androidx.compose.ui.platform.LocalContext.current as? android.app.Activity
        AiModePickerSheet(
            activeMode = state.capabilities.modeId,
            activeCapabilities = state.capabilities,
            openAiModel = viewModel.currentDirectOpenAiModel(),
            onDismiss = { showModePickerSheet = false },
            onSelectMode = { chosen ->
                if (chosen == "direct_gemini_web") {
                    hostActivity?.let { com.aura.companion.data.remote.GeminiWebViewBridge.attachToActivity(it) }
                } else if (chosen == "direct_web") {
                    hostActivity?.let { com.aura.companion.data.remote.ChatGPTWebViewBridge.attachToActivity(it) }
                }
                viewModel.selectIntelligenceMode(chosen)
            },
            onOpenGeminiWebLogin = { showDirectGeminiWebDialog = true },
            onOpenChatGptWebLogin = { showDirectWebDialog = true },
            onOpenOpenAiKeyDialog = { showDirectOpenAiDialog = true },
            onOpenModelsSettings = onOpenModels,
        )
    }

    if (showTelemetrySheet) {
        DualDeviceTelemetrySheet(
            state = state,
            onDismiss = { showTelemetrySheet = false },
            onRefresh = viewModel::refreshTelemetry,
        )
    }

    if (showDirectWebDialog) {
        val hostActivity = androidx.compose.ui.platform.LocalContext.current as? android.app.Activity
        com.aura.companion.ui.components.ChatGptWebLoginDialog(
            onDismiss = { showDirectWebDialog = false },
            onCompleted = { extractedCookie ->
                hostActivity?.let { com.aura.companion.data.remote.ChatGPTWebViewBridge.attachToActivity(it) }
                viewModel.activateDirectWeb(extractedCookie)
                showDirectWebDialog = false
            },
        )
    }

    if (showDirectGeminiWebDialog) {
        val hostActivity = androidx.compose.ui.platform.LocalContext.current as? android.app.Activity
        com.aura.companion.ui.components.GeminiWebLoginDialog(
            onDismiss = { showDirectGeminiWebDialog = false },
            onCompleted = {
                hostActivity?.let { com.aura.companion.data.remote.GeminiWebViewBridge.attachToActivity(it) }
                viewModel.activateDirectGeminiWeb()
                showDirectGeminiWebDialog = false
            },
        )
    }

    if (showDirectOpenAiDialog) {
        com.aura.companion.ui.components.DirectOpenAiKeyDialog(
            initialKey = viewModel.currentDirectOpenAiKey(),
            initialModel = viewModel.currentDirectOpenAiModel(),
            onDismiss = { showDirectOpenAiDialog = false },
            onSave = { apiKey, model ->
                viewModel.activateDirectOpenAi(apiKey, model)
                showDirectOpenAiDialog = false
            },
        )
    }
}
