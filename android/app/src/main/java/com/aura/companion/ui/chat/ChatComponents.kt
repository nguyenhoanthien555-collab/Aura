package com.aura.companion.ui.chat

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.core.content.ContextCompat
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.R
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.YunaCrystalCrest
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.ui.theme.auraGlassBlur
import com.aura.companion.ui.theme.prismaWarnAccent
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * One message.
 *
 * Aura's messages sit left on the surface colour, the user's sit right in
 * the primary container. A failed message keeps its text and gains a retry
 * action rather than disappearing - losing what someone typed because the
 * signal dropped is the fastest way to make an app untrustworthy.
 */
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Base64
import java.io.ByteArrayOutputStream
import androidx.activity.result.PickVisualMediaRequest
import androidx.compose.foundation.Image
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.graphics.graphicsLayer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import android.widget.Toast
import androidx.compose.ui.platform.LocalContext

@Composable
fun MessageBubble(
    message: ChatMessage,
    onRetry: () -> Unit,
    onReact: (String) -> Unit,
    onSpeak: ((String) -> Unit)? = null,
    onRemember: (() -> Unit)? = null,
    onContinue: (() -> Unit)? = null,
    onEdit: (() -> Unit)? = null,
    onRegenerate: (() -> Unit)? = null,
) {
    val fromUser = message.author == ChatMessage.Author.USER
    val clipboardManager = LocalClipboardManager.current
    val context = LocalContext.current
    var showMenu by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }

    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = if (fromUser) Alignment.End else Alignment.Start,
    ) {
        val bubbleShape = if (fromUser) {
            RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp, bottomStart = 16.dp, bottomEnd = 4.dp)
        } else {
            RoundedCornerShape(topStart = 4.dp, topEnd = 16.dp, bottomStart = 16.dp, bottomEnd = 16.dp)
        }

        val borderStroke = if (fromUser) {
            androidx.compose.foundation.BorderStroke(0.dp, Color.Transparent)
        } else {
            androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
        }

        val bubbleBg = if (fromUser) {
            MaterialTheme.colorScheme.primary
        } else {
            MaterialTheme.colorScheme.surface
        }

        Surface(
            modifier = Modifier
                .widthIn(max = 320.dp)
                .pointerInput(Unit) {
                    detectTapGestures(
                        onLongPress = { showMenu = true }
                    )
                },
            shape = bubbleShape,
            color = bubbleBg,
            border = if (fromUser) null else borderStroke,
            tonalElevation = 0.dp,
        ) {
            Column(modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
                if (!fromUser) {
                    // Warm Yuna Tag Header
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(bottom = 4.dp),
                    ) {
                        Icon(
                            imageVector = AuraIcons.Spark,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(12.dp),
                        )
                        Spacer(Modifier.width(4.dp))
                        Text(
                            text = "YUNA",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 1.sp,
                            ),
                            color = MaterialTheme.colorScheme.primary,
                        )
                        if (onSpeak != null && !message.streaming && message.text.isNotBlank()) {
                            Spacer(Modifier.weight(1f))
                            Icon(
                                imageVector = AuraIcons.VolumeUp,
                                contentDescription = "Phát âm câu trả lời",
                                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier
                                    .size(15.dp)
                                    .clickable { onSpeak(message.text) },
                            )
                        }
                    }
                }

                if (message.imageBitmap != null) {
                    Image(
                        bitmap = message.imageBitmap,
                        contentDescription = "Ảnh đính kèm",
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 220.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .padding(bottom = 6.dp),
                        contentScale = ContentScale.Crop,
                    )
                } else if (message.attachmentMissing) {
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = if (fromUser) {
                            MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.14f)
                        } else {
                            MaterialTheme.colorScheme.surfaceVariant
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 6.dp),
                    ) {
                        Text(
                            text = "Ảnh đính kèm không còn trên thiết bị",
                            style = MaterialTheme.typography.labelSmall,
                            color = if (fromUser) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                        )
                    }
                }

                val codeBg = if (fromUser) {
                    MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.16f)
                } else {
                    MaterialTheme.colorScheme.surfaceVariant
                }
                val linkColor = if (fromUser) {
                    MaterialTheme.colorScheme.onPrimary
                } else {
                    MaterialTheme.colorScheme.primary
                }
                val rendered = androidx.compose.runtime.remember(message.text, codeBg, linkColor) {
                    parseMarkdownToAnnotatedString(message.text, codeColor = codeBg, linkColor = linkColor)
                }

                Text(
                    text = rendered,
                    style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp),
                    color = if (fromUser) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface,
                )

                // Timestamp & Status Footer inside Bubble
                Row(
                    modifier = Modifier
                        .align(Alignment.End)
                        .padding(top = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    if (message.interrupted) {
                        Text(
                            text = "Phản hồi bị gián đoạn",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Medium,
                            ),
                            color = MaterialTheme.colorScheme.error,
                        )
                    }
                    if (message.verified == true) {
                        val verifiedTint = if (fromUser) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.tertiary
                        Icon(
                            imageVector = AuraIcons.Verified,
                            contentDescription = "Verified",
                            tint = verifiedTint,
                            modifier = Modifier.size(11.dp),
                        )
                        Text(
                            text = "Verified",
                            style = MaterialTheme.typography.labelSmall.copy(fontSize = 9.sp),
                            color = verifiedTint,
                        )
                    }
                    Text(
                        text = formatTime(message.timestamp),
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                        ),
                        color = if (fromUser) {
                            MaterialTheme.colorScheme.onPrimary.copy(alpha = 0.78f)
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }

            // Dropdown Menu for Copy & Reaction
            androidx.compose.material3.DropdownMenu(
                expanded = showMenu,
                onDismissRequest = { showMenu = false }
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    listOf("❤️", "👍", "😂", "😲", "😢", "🙏").forEach { emoji ->
                        Text(
                            text = emoji,
                            style = MaterialTheme.typography.titleLarge,
                            modifier = Modifier.clickable {
                                showMenu = false
                                onReact(emoji)
                            }
                        )
                    }
                }
                androidx.compose.material3.DropdownMenuItem(
                    text = { Text("Sao chép") },
                    onClick = {
                        showMenu = false
                        clipboardManager.setText(buildAnnotatedString { append(message.text) })
                        Toast.makeText(context, "Đã sao chép", Toast.LENGTH_SHORT).show()
                    }
                )
                if (fromUser && !message.failed && message.text.isNotBlank() && onRemember != null) {
                    androidx.compose.material3.DropdownMenuItem(
                        text = { Text("Nhớ điều này") },
                        onClick = {
                            showMenu = false
                            onRemember()
                        }
                    )
                }
                if (fromUser && !message.failed && onEdit != null) {
                    androidx.compose.material3.DropdownMenuItem(
                        text = { Text("Chỉnh sửa & gửi lại") },
                        onClick = {
                            showMenu = false
                            onEdit()
                        }
                    )
                }
                if (!fromUser && !message.streaming && onRegenerate != null) {
                    androidx.compose.material3.DropdownMenuItem(
                        text = { Text("Tạo lại câu trả lời") },
                        onClick = {
                            showMenu = false
                            onRegenerate()
                        }
                    )
                }
            }
        }

        // Reaction chips below bubble
        if (message.reactions.isNotEmpty()) {
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.surfaceVariant,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, MaterialTheme.colorScheme.outlineVariant),
                modifier = Modifier.padding(top = 2.dp, start = 6.dp, end = 6.dp),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    message.reactions.values.distinct().forEach { emoji ->
                        Text(
                            text = "$emoji ${message.reactions.values.count { it == emoji }}",
                            style = MaterialTheme.typography.labelSmall.copy(fontSize = 11.sp),
                        )
                    }
                }
            }
        }

        if (message.failed) {
            TextButton(
                onClick = onRetry,
                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
            ) {
                Icon(
                    imageVector = AuraIcons.Refresh,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.error,
                    modifier = Modifier.size(12.dp),
                )
                Spacer(Modifier.width(4.dp))
                Text(
                    text = stringResource(R.string.action_retry),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }
        } else if (!fromUser && message.interrupted && !message.streaming) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (onContinue != null) {
                    TextButton(
                        onClick = onContinue,
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                    ) {
                        Text(
                            text = "Tiếp tục",
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.primary,
                        )
                    }
                }
                TextButton(
                    onClick = onRetry,
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Refresh,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(12.dp),
                    )
                    Spacer(Modifier.width(4.dp))
                    Text(
                        text = "Thử lại",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

/**
 * The connection line under the title.
 *
 * Every state says what to do next, or explicitly says to wait. "Waking
 * up" is the one that earns its place: on a free tier the first request
 * after an idle period takes tens of seconds, and without an explanation
 * a user assumes the app is broken.
 */
@Composable
fun ConnectionLabel(connection: ConnectionState) {

    val (text, colour) = when (connection) {

        ConnectionState.Unknown ->
            stringResource(R.string.connection_unknown) to
                MaterialTheme.colorScheme.onSurfaceVariant

        ConnectionState.Connecting ->
            stringResource(R.string.connection_connecting) to
                MaterialTheme.colorScheme.onSurfaceVariant

        ConnectionState.WakingUp ->
            stringResource(R.string.connection_waking) to
                MaterialTheme.colorScheme.tertiary

        is ConnectionState.OnDevice ->
            "⚡ On-Device Brain (${connection.modelName})" to
                MaterialTheme.colorScheme.primary

        is ConnectionState.Connected ->
            stringResource(R.string.connection_connected, connection.provider) to
                MaterialTheme.colorScheme.tertiary

        is ConnectionState.Unavailable ->
            connection.reason to MaterialTheme.colorScheme.error
    }

    Text(
        text = text,
        style = MaterialTheme.typography.labelSmall,
        color = colour,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
    )
}

/**
 * A dismissible error strip.
 *
 * Carries an action only when there is one worth offering - an
 * unconfigured app can be sent to Settings, a timeout cannot be fixed by
 * tapping anything.
 */
@Composable
fun ErrorBanner(
    message: String,
    onDismiss: () -> Unit,
    onAction: (() -> Unit)? = null,
    actionLabel: String? = null,
) {
    Surface(
        color = MaterialTheme.colorScheme.errorContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.padding(start = 16.dp, end = 8.dp, top = 6.dp, bottom = 6.dp),
        ) {
            Text(
                text = message,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onErrorContainer,
                modifier = Modifier
                    .weight(1f)
                    .semantics { liveRegion = LiveRegionMode.Assertive },
            )

            if (onAction != null) {
                TextButton(onClick = onAction) {
                    Text(actionLabel ?: stringResource(R.string.action_open_settings))
                }
            }

            TextButton(onClick = onDismiss) {
                Text(stringResource(R.string.action_dismiss))
            }
        }
    }
}

/**
 * What the screen says before anyone has typed anything.
 */
@Composable
fun EmptyConversation(
    isConfigured: Boolean,
    onOpenSettings: () -> Unit,
    onSelectPrompt: (String) -> Unit = {},
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .padding(24.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.fillMaxWidth(),
        ) {
            YunaCrystalCrest(size = 78.dp)

            Spacer(Modifier.height(16.dp))

            Text(
                text = stringResource(
                    if (isConfigured) R.string.empty_title else R.string.empty_title_setup
                ),
                style = MaterialTheme.typography.headlineSmall.copy(
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (-0.3).sp,
                ),
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onSurface,
            )

            Spacer(Modifier.height(6.dp))

            Text(
                text = stringResource(
                    if (isConfigured) R.string.empty_body else R.string.empty_body_setup
                ),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )

            if (!isConfigured) {
                Spacer(Modifier.height(20.dp))
                Button(
                    onClick = onOpenSettings,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                    ),
                    shape = RoundedCornerShape(10.dp),
                ) {
                    Text(stringResource(R.string.action_open_settings))
                }
            } else {
                Spacer(Modifier.height(26.dp))
                Text(
                    text = "GỢI Ý BẮT ĐẦU",
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 10.5.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.9.sp,
                    ),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 4.dp, bottom = 8.dp),
                )
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.surface,
                    border = androidx.compose.foundation.BorderStroke(
                        1.dp,
                        MaterialTheme.colorScheme.outlineVariant,
                    ),
                    tonalElevation = 0.dp,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(modifier = Modifier.fillMaxWidth()) {
                        val quickPrompts = listOf(
                            "Hôm nay có gì đáng chú ý không em?" to "Chào Yuna, hôm nay có việc gì đáng chú ý không em?",
                            "Đặt giúp anh báo thức 7h sáng mai" to "Đặt báo thức 7h00 sáng mai",
                            "Em đang ghi nhớ những gì về anh?" to "Yuna đang lưu giữ những sự thật và thông tin gì về tôi?",
                        )
                        quickPrompts.forEachIndexed { idx, (label, prompt) ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { onSelectPrompt(prompt) }
                                    .padding(horizontal = 16.dp, vertical = 14.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = label,
                                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                                    color = MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(Modifier.width(8.dp))
                                Icon(
                                    imageVector = AuraIcons.ChevronRight,
                                    contentDescription = null,
                                    tint = MaterialTheme.colorScheme.primary.copy(alpha = 0.8f),
                                    modifier = Modifier.size(16.dp),
                                )
                            }
                            if (idx < quickPrompts.lastIndex) RowDivider()
                        }
                    }
                }
            }
        }
    }
}

/**
 * Three dots, while Aura is thinking.
 */
@Composable
fun TypingIndicator(modifier: Modifier = Modifier) {

    val transition = rememberInfiniteTransition(label = "typing")

    Surface(
        shape = RoundedCornerShape(24.dp),
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = modifier.semantics {
            liveRegion = LiveRegionMode.Polite
        },
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            repeat(3) { index ->

                val alpha by transition.animateFloat(
                    initialValue = 0.25f,
                    targetValue = 1f,
                    animationSpec = infiniteRepeatable(
                        animation = tween(600, delayMillis = index * 150),
                        repeatMode = RepeatMode.Reverse,
                    ),
                    label = "dot$index",
                )

                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .alpha(alpha)
                        .background(
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            shape = CircleShape,
                        )
                )
            }
        }
    }
}

/**
 * The input row.
 *
 * Floating glass capsule with smooth border glow and haptic styling.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Composer(
    draft: String,
    canSend: Boolean,
    isSending: Boolean,
    onDraftChanged: (String) -> Unit,
    onSend: () -> Unit,
    onStop: () -> Unit = {},
    isThinkingEnabled: Boolean = false,
    onToggleThinking: () -> Unit = {},
    isListening: Boolean = false,
    speechRmsDb: Float = 0f,
    attachedImageBitmap: androidx.compose.ui.graphics.ImageBitmap? = null,
    supportsImageInput: Boolean = true,
    activeModeName: String = "",
    destinationLabel: String? = null,
    fallbackDestinationLabel: String? = null,
    onStartVoice: (() -> Unit)? = null,
    onStopVoice: (() -> Unit)? = null,
    onAttachImage: ((androidx.compose.ui.graphics.ImageBitmap, String) -> Unit)? = null,
    onClearAttachment: (() -> Unit)? = null,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var isProcessingImage by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    var pendingEditBitmap by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf<android.graphics.Bitmap?>(null) }

    val micPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { isGranted ->
        if (isGranted) {
            onStartVoice?.invoke()
        } else {
            Toast.makeText(context, "Cần cấp quyền Micro để trò chuyện bằng giọng nói", Toast.LENGTH_SHORT).show()
        }
    }

    val photoPickerLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.PickVisualMedia()
    ) { uri ->
        if (uri != null) {
            isProcessingImage = true
            scope.launch {
                try {
                    val oriented = com.aura.companion.data.chat.AttachmentStore.decodeOrientedBitmap(context, uri)
                    if (oriented != null) {
                        pendingEditBitmap = oriented
                    } else {
                        Toast.makeText(context, "Không thể đọc hình ảnh", Toast.LENGTH_SHORT).show()
                    }
                } finally {
                    isProcessingImage = false
                }
            }
        }
    }

    pendingEditBitmap?.let { bmp ->
        ImagePreviewEditorDialog(
            sourceBitmap = bmp,
            supportsImageInput = supportsImageInput,
            activeModeName = activeModeName.ifBlank { "hiện tại" },
            onDismiss = { pendingEditBitmap = null },
            onConfirm = { preview, b64 ->
                pendingEditBitmap = null
                onAttachImage?.invoke(preview, b64)
            },
        )
    }

    var isDrawerOpen by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    val warnAccent = prismaWarnAccent()

    val composerShape = RoundedCornerShape(16.dp)
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .navigationBarsPadding()
            .padding(horizontal = 14.dp, vertical = 8.dp),
        shape = composerShape,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(
            1.dp,
            MaterialTheme.colorScheme.outlineVariant,
        ),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
    ) {
        Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp)) {
            if (destinationLabel != null && (draft.isNotBlank() || attachedImageBitmap != null || isSending)) {
                val fallback = fallbackDestinationLabel?.let { " · Có thể chuyển văn bản tới $it" }.orEmpty()
                Text(
                    text = "Gửi tới $destinationLabel$fallback",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (attachedImageBitmap != null) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 6.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        modifier = Modifier
                            .size(52.dp)
                            .clip(RoundedCornerShape(10.dp))
                            .border(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.5f), RoundedCornerShape(10.dp))
                    ) {
                        Image(
                            bitmap = attachedImageBitmap,
                            contentDescription = "Ảnh đính kèm",
                            modifier = Modifier.fillMaxSize(),
                            contentScale = ContentScale.Crop,
                        )
                        Box(
                            modifier = Modifier
                                .align(Alignment.TopEnd)
                                .padding(2.dp)
                                .size(16.dp)
                                .background(Color.Black.copy(alpha = 0.75f), CircleShape)
                                .clickable { onClearAttachment?.invoke() },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = AuraIcons.Close,
                                contentDescription = "Xoá ảnh",
                                tint = Color.White,
                                modifier = Modifier.size(10.dp),
                            )
                        }
                    }
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = "Ảnh đính kèm sẵn sàng gửi",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
            }

            AnimatedVisibility(
                visible = isDrawerOpen,
                enter = expandVertically() + fadeIn(),
                exit = shrinkVertically() + fadeOut(),
            ) {
                AuraActionDrawer(
                    isThinkingEnabled = isThinkingEnabled,
                    onToggleThinking = onToggleThinking,
                    isProcessingImage = isProcessingImage,
                    onOpenPhotoPicker = {
                        isDrawerOpen = false
                        if (!isProcessingImage) {
                            photoPickerLauncher.launch(
                                PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)
                            )
                        }
                    },
                    onQuickPrompt = { prompt ->
                        isDrawerOpen = false
                        onDraftChanged(prompt)
                    },
                    onClose = { isDrawerOpen = false },
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth(),
            ) {
                // Yuna Action Drawer trigger
                IconButton(
                    onClick = { isDrawerOpen = !isDrawerOpen },
                    modifier = Modifier
                        .size(36.dp)
                        .background(
                            color = when {
                                isDrawerOpen -> MaterialTheme.colorScheme.primary
                                isThinkingEnabled -> warnAccent.copy(alpha = 0.16f)
                                else -> MaterialTheme.colorScheme.surfaceVariant
                            },
                            shape = RoundedCornerShape(10.dp),
                        ),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = if (isDrawerOpen) AuraIcons.Close else AuraIcons.Add,
                            contentDescription = if (isDrawerOpen) "Đóng ngăn kéo" else "Mở ngăn kéo chức năng Yuna",
                            tint = when {
                                isDrawerOpen -> MaterialTheme.colorScheme.onPrimary
                                isThinkingEnabled -> warnAccent
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier.size(18.dp),
                        )
                        if (isThinkingEnabled && !isDrawerOpen) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .align(Alignment.TopEnd)
                                    .background(warnAccent, CircleShape)
                            )
                        }
                    }
                }

                Spacer(modifier = Modifier.width(6.dp))

                BasicTextField(
                    value = draft,
                    onValueChange = onDraftChanged,
                    modifier = Modifier
                        .weight(1f)
                        .padding(horizontal = 8.dp, vertical = 8.dp),
                    textStyle = MaterialTheme.typography.bodyLarge.copy(
                        color = MaterialTheme.colorScheme.onSurface,
                    ),
                    cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                    maxLines = 5,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { if (canSend) onSend() }),
                    decorationBox = { innerTextField ->
                        if (draft.isEmpty()) {
                            Text(
                                text = if (isListening) "Yuna đang lắng nghe bạn nói..." else stringResource(R.string.composer_hint),
                                style = MaterialTheme.typography.bodyLarge,
                                color = if (isListening) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        innerTextField()
                    }
                )

                if (onStartVoice != null) {
                    Box(
                        modifier = Modifier.size(42.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        ListeningMicGlow(isListening = isListening, speechRmsDb = speechRmsDb)
                        IconButton(
                            onClick = {
                                if (isListening) {
                                    onStopVoice?.invoke()
                                } else {
                                    val hasPermission = ContextCompat.checkSelfPermission(
                                        context,
                                        android.Manifest.permission.RECORD_AUDIO
                                    ) == android.content.pm.PackageManager.PERMISSION_GRANTED

                                    if (hasPermission) {
                                        onStartVoice.invoke()
                                    } else {
                                        micPermissionLauncher.launch(android.Manifest.permission.RECORD_AUDIO)
                                    }
                                }
                            },
                            modifier = Modifier
                                .size(36.dp)
                                .background(
                                    color = if (isListening) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.surfaceVariant,
                                    shape = RoundedCornerShape(10.dp),
                                ),
                        ) {
                            Icon(
                                imageVector = AuraIcons.Mic,
                                contentDescription = if (isListening) "Đang nghe" else "Nói chuyện",
                                tint = if (isListening) MaterialTheme.colorScheme.onError else MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    }
                    Spacer(modifier = Modifier.width(6.dp))
                }

                FilledIconButton(
                    onClick = if (isSending) onStop else onSend,
                    enabled = isSending || canSend,
                    shape = RoundedCornerShape(10.dp),
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                        disabledContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                        disabledContentColor = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.55f),
                    ),
                    modifier = Modifier.size(38.dp),
                ) {
                    if (isSending) {
                        Icon(
                            imageVector = AuraIcons.SquareStop,
                            contentDescription = "Dừng lại",
                            tint = MaterialTheme.colorScheme.onPrimary,
                            modifier = Modifier.size(14.dp),
                        )
                    } else {
                        Icon(
                            imageVector = AuraIcons.Send,
                            contentDescription = stringResource(R.string.action_send),
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }
        }
    }
}

/**
 * Yuna's adaptive action drawer above composer.
 */
@Composable
private fun AuraActionDrawer(
    isThinkingEnabled: Boolean,
    onToggleThinking: () -> Unit,
    isProcessingImage: Boolean,
    onOpenPhotoPicker: () -> Unit,
    onQuickPrompt: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val drawerShape = RoundedCornerShape(14.dp)
    val warnAccent = prismaWarnAccent()
    Surface(
        shape = drawerShape,
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = modifier
            .fillMaxWidth()
            .padding(bottom = 8.dp),
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .background(MaterialTheme.colorScheme.primary, CircleShape)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = "YUNA · TÙY CHỌN NHANH",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 0.8.sp,
                        ),
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
                IconButton(
                    onClick = onClose,
                    modifier = Modifier.size(24.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Close,
                        contentDescription = "Đóng",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }

            // Thinking Mode Toggle Card
            val thinkingCardShape = RoundedCornerShape(12.dp)
            Surface(
                shape = thinkingCardShape,
                color = if (isThinkingEnabled) warnAccent.copy(alpha = 0.14f) else MaterialTheme.colorScheme.surface,
                border = androidx.compose.foundation.BorderStroke(
                    1.dp,
                    if (isThinkingEnabled) warnAccent.copy(alpha = 0.6f) else MaterialTheme.colorScheme.outlineVariant,
                ),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(onClick = onToggleThinking),
            ) {
                Row(
                    modifier = Modifier.padding(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(
                        modifier = Modifier.weight(1f),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            modifier = Modifier
                                .size(34.dp)
                                .background(
                                    if (isThinkingEnabled) warnAccent.copy(alpha = 0.20f) else MaterialTheme.colorScheme.surfaceVariant,
                                    RoundedCornerShape(9.dp),
                                ),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = AuraIcons.Lightbulb,
                                contentDescription = null,
                                tint = if (isThinkingEnabled) warnAccent else MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text(
                                text = "Suy nghĩ sâu (Thinking Mode)",
                                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                            Text(
                                text = if (isThinkingEnabled)
                                    "Bật: Phân tích kỹ từng bước · Phù hợp việc phức tạp"
                                else
                                    "Tắt: Trả lời trực tiếp · Gọn nhẹ cho trò chuyện hằng ngày",
                                style = MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }

                    Spacer(Modifier.width(8.dp))

                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = if (isThinkingEnabled) warnAccent else MaterialTheme.colorScheme.surfaceVariant,
                    ) {
                        Text(
                            text = if (isThinkingEnabled) "BẬT" else "TẮT",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontWeight = FontWeight.Bold,
                                fontFamily = FontFamily.Monospace,
                            ),
                            color = if (isThinkingEnabled) Color.White else MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        )
                    }
                }
            }

            // QUICK ACTIONS ROW (chat-specific only; Memory/Alarms live in bottom dock — UX-13)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                QuickActionChip(
                    icon = AuraIcons.Camera,
                    label = "Gửi ảnh",
                    tint = MaterialTheme.colorScheme.primary,
                    isLoading = isProcessingImage,
                    onClick = onOpenPhotoPicker,
                    modifier = Modifier.weight(1f),
                )
                QuickActionChip(
                    icon = AuraIcons.Spark,
                    label = "Tóm tắt ngắn",
                    tint = MaterialTheme.colorScheme.secondary,
                    onClick = { onQuickPrompt("Tóm tắt ngắn gọn các ý chính cuộc trò chuyện này giúp anh") },
                    modifier = Modifier.weight(1f),
                )
                QuickActionChip(
                    icon = AuraIcons.MonitorHeart,
                    label = "Thông số máy",
                    tint = MaterialTheme.colorScheme.tertiary,
                    onClick = { onQuickPrompt("Kiểm tra thông số pin và trạng thái thiết bị hiện tại") },
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun QuickActionChip(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    tint: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    isLoading: Boolean = false,
) {
    val chipShape = RoundedCornerShape(12.dp)
    Surface(
        shape = chipShape,
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        modifier = modifier.clickable(onClick = onClick),
    ) {
        Column(
            modifier = Modifier.padding(vertical = 8.dp, horizontal = 4.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            if (isLoading) {
                CircularProgressIndicator(
                    modifier = Modifier.size(16.dp),
                    strokeWidth = 2.dp,
                    color = tint,
                )
            } else {
                Icon(
                    imageVector = icon,
                    contentDescription = label,
                    tint = tint,
                    modifier = Modifier.size(16.dp),
                )
            }
            Spacer(Modifier.height(4.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp, fontWeight = FontWeight.Medium),
                color = MaterialTheme.colorScheme.onSurface,
                maxLines = 1,
            )
        }
    }
}

private val timeFormat = SimpleDateFormat("HH:mm", Locale.getDefault())

private fun formatTime(millis: Long): String = timeFormat.format(Date(millis))

@Composable
private fun ListeningMicGlow(isListening: Boolean, speechRmsDb: Float) {
    if (!isListening) return

    val infiniteTransition = rememberInfiniteTransition(label = "micPulse")
    val pulseScale by infiniteTransition.animateFloat(
        initialValue = 1.0f,
        targetValue = 1.25f,
        animationSpec = infiniteRepeatable(
            animation = tween(650, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulseScale"
    )

    val dynamicScale = (1f + (speechRmsDb.coerceIn(0f, 10f) / 35f) * pulseScale).coerceIn(1f, 1.4f)

    Box(
        modifier = Modifier
            .size(38.dp)
            .graphicsLayer {
                scaleX = dynamicScale
                scaleY = dynamicScale
            }
            .background(
                Brush.radialGradient(
                    listOf(Color(0xFFE11D48).copy(alpha = 0.6f), Color.Transparent)
                ),
                shape = CircleShape
            )
    )
}

private suspend fun processImageUri(
    context: android.content.Context,
    uri: android.net.Uri
): Pair<androidx.compose.ui.graphics.ImageBitmap, String>? {
    return withContext(Dispatchers.IO) {
        try {
            val maxDim = 1024
            val boundsOptions = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            context.contentResolver.openInputStream(uri)?.use { stream ->
                BitmapFactory.decodeStream(stream, null, boundsOptions)
            }
            val rawW = boundsOptions.outWidth
            val rawH = boundsOptions.outHeight
            if (rawW <= 0 || rawH <= 0) return@withContext null

            var sampleSize = 1
            while ((rawW / (sampleSize * 2)) >= maxDim && (rawH / (sampleSize * 2)) >= maxDim) {
                sampleSize *= 2
            }

            val decodeOptions = BitmapFactory.Options().apply {
                inSampleSize = sampleSize
                inPreferredConfig = Bitmap.Config.ARGB_8888
            }
            val sampledBitmap = context.contentResolver.openInputStream(uri)?.use { stream ->
                BitmapFactory.decodeStream(stream, null, decodeOptions)
            } ?: return@withContext null

            val curW = sampledBitmap.width
            val curH = sampledBitmap.height
            val finalBitmap = if (curW > maxDim || curH > maxDim) {
                val ratio = curW.toFloat() / curH.toFloat()
                val (targetW, targetH) = if (ratio > 1f) {
                    maxDim to (maxDim / ratio).toInt()
                } else {
                    (maxDim * ratio).toInt() to maxDim
                }
                val scaled = Bitmap.createScaledBitmap(sampledBitmap, targetW, targetH, true)
                if (scaled != sampledBitmap) {
                    sampledBitmap.recycle()
                }
                scaled
            } else {
                sampledBitmap
            }

            val outputStream = ByteArrayOutputStream()
            finalBitmap.compress(Bitmap.CompressFormat.JPEG, 80, outputStream)
            val bytes = outputStream.toByteArray()
            val base64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
            Pair(finalBitmap.asImageBitmap(), base64)
        } catch (_: Exception) {
            null
        }
    }
}

@Composable
fun ToolConsentCard(
    consent: ToolConsentState,
    onApprove: () -> Unit,
    onDeny: () -> Unit,
    modifier: Modifier = Modifier,
) {
    androidx.compose.material3.Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.4f)),
        tonalElevation = 4.dp,
    ) {
        Column(
            modifier = Modifier.padding(14.dp)
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Box(
                        modifier = Modifier
                            .size(28.dp)
                            .background(MaterialTheme.colorScheme.primaryContainer, RoundedCornerShape(8.dp)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = AuraIcons.Shield,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                    Text(
                        text = "Yêu cầu cấp quyền công cụ",
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }

                // Countdown badge
                androidx.compose.material3.Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = Color(0x20D97706),
                    border = androidx.compose.foundation.BorderStroke(0.75.dp, Color(0xFFD97706).copy(alpha = 0.5f)),
                ) {
                    Text(
                        text = "⏱ ${consent.secondsRemaining}s",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                            fontSize = 11.sp,
                        ),
                        color = Color(0xFFD97706),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                    )
                }
            }

            Spacer(Modifier.height(10.dp))

            androidx.compose.material3.Surface(
                shape = RoundedCornerShape(10.dp),
                color = MaterialTheme.colorScheme.surfaceVariant,
                border = androidx.compose.foundation.BorderStroke(0.5.dp, MaterialTheme.colorScheme.outlineVariant),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)
                ) {
                    Icon(
                        imageVector = AuraIcons.Build,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = consent.toolName,
                        style = MaterialTheme.typography.bodySmall.copy(
                            fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        ),
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
            }

            if (consent.toolDescription.isNotBlank()) {
                Spacer(Modifier.height(6.dp))
                Text(
                    text = consent.toolDescription,
                    style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.heightIn(max = 180.dp).verticalScroll(rememberScrollState()),
                )
            }

            Spacer(Modifier.height(12.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                // Deny Button
                OutlinedButton(
                    onClick = onDeny,
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(10.dp),
                    border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.5f)),
                    colors = ButtonDefaults.outlinedButtonColors(
                        contentColor = MaterialTheme.colorScheme.error,
                    ),
                    contentPadding = PaddingValues(vertical = 8.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Close,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = "Từ chối",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                    )
                }

                // Approve Button
                Button(
                    onClick = onApprove,
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                    ),
                    contentPadding = PaddingValues(vertical = 8.dp),
                ) {
                    Icon(
                        imageVector = AuraIcons.Check,
                        contentDescription = null,
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = if (consent.requiresExplicitConfirmation) "Gửi" else "Cho phép",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    )
                }
            }
        }
    }
}
