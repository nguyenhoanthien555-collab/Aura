package com.aura.companion.ui.chat

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.aura.companion.data.chat.ConversationSummary
import com.aura.companion.data.chat.DeleteConversationScope
import com.aura.companion.data.chat.MessageSearchHit
import com.aura.companion.data.chat.VietnameseTextNormalizer
import com.aura.companion.ui.theme.AuraIcons
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Multi-conversation history sheet with Vietnamese diacritic-tolerant search,
 * jump-to-message, pin, rename, archive, private-chat creation, and scoped delete
 * (Plan §10 F6 & §21.11).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConversationHistorySheet(
    conversations: List<ConversationSummary>,
    activeConversationId: String,
    onDismiss: () -> Unit,
    onNewConversation: (excludeFromMemory: Boolean) -> Unit,
    onSelectConversation: (conversationId: String, highlightMessageId: String?) -> Unit,
    onRenameConversation: (conversationId: String, newTitle: String) -> Unit,
    onSetPinned: (conversationId: String, pinned: Boolean) -> Unit,
    onSetArchived: (conversationId: String, archived: Boolean) -> Unit,
    onDeleteConversation: (conversationId: String, scope: DeleteConversationScope) -> Unit,
    onSearchMessages: (query: String, includeArchived: Boolean) -> List<MessageSearchHit>,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var searchQuery by remember { mutableStateOf("") }
    var showArchived by remember { mutableStateOf(false) }
    var renaming by remember { mutableStateOf<ConversationSummary?>(null) }
    var deleting by remember { mutableStateOf<ConversationSummary?>(null) }

    val trimmedQuery = searchQuery.trim()
    val searchHits = remember(trimmedQuery, showArchived, conversations) {
        if (trimmedQuery.length >= 2) onSearchMessages(trimmedQuery, showArchived) else emptyList()
    }
    val filteredConversations = remember(conversations, trimmedQuery, showArchived) {
        val normQ = VietnameseTextNormalizer.normalize(trimmedQuery)
        conversations.filter { conv ->
            val archiveMatch = showArchived || !conv.archived
            val textMatch = normQ.isBlank() ||
                VietnameseTextNormalizer.normalize(conv.title).contains(normQ) ||
                VietnameseTextNormalizer.normalize(conv.preview).contains(normQ)
            archiveMatch && textMatch
        }
    }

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
                .padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "Lịch sử hội thoại",
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = "${conversations.count { !it.archived }} cuộc trò chuyện đang lưu trên máy",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                IconButton(onClick = onDismiss) {
                    Icon(
                        imageVector = AuraIcons.Close,
                        contentDescription = "Đóng lịch sử",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Button(
                    onClick = {
                        onNewConversation(false)
                        onDismiss()
                    },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                    ),
                ) {
                    Icon(AuraIcons.Add, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Cuộc trò chuyện mới")
                }

                OutlinedButton(
                    onClick = {
                        onNewConversation(true)
                        onDismiss()
                    },
                    shape = RoundedCornerShape(10.dp),
                ) {
                    Icon(AuraIcons.Lock, contentDescription = null, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Riêng tư")
                }
            }

            OutlinedTextField(
                value = searchQuery,
                onValueChange = { searchQuery = it },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                placeholder = { Text("Tìm tiêu đề hoặc nội dung tin nhắn...") },
                leadingIcon = {
                    Icon(
                        imageVector = AuraIcons.Search,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                },
                trailingIcon = {
                    if (searchQuery.isNotEmpty()) {
                        IconButton(onClick = { searchQuery = "" }) {
                            Icon(AuraIcons.Close, contentDescription = "Xóa tìm kiếm", modifier = Modifier.size(16.dp))
                        }
                    }
                },
                shape = RoundedCornerShape(14.dp),
            )

            val archivedCount = conversations.count { it.archived }
            if (archivedCount > 0) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                ) {
                    TextButton(onClick = { showArchived = !showArchived }) {
                        Text(
                            if (showArchived) "Ẩn mục đã lưu trữ ($archivedCount)"
                            else "Hiện mục đã lưu trữ ($archivedCount)"
                        )
                    }
                }
            }

            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 120.dp, max = 420.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
                contentPadding = PaddingValues(bottom = 12.dp),
            ) {
                if (trimmedQuery.length >= 2 && searchHits.isNotEmpty()) {
                    item(key = "hits_header") {
                        Text(
                            text = "Tin nhắn khớp (${searchHits.size})",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.padding(top = 4.dp),
                        )
                    }
                    items(items = searchHits.take(15), key = { "hit_${it.messageId}" }) { hit ->
                        Surface(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    onSelectConversation(hit.conversationId, hit.messageId)
                                    onDismiss()
                                },
                            shape = RoundedCornerShape(14.dp),
                            color = MaterialTheme.colorScheme.surfaceContainerLow,
                            border = BorderStroke(0.75.dp, MaterialTheme.colorScheme.outlineVariant),
                        ) {
                            Column(
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                                verticalArrangement = Arrangement.spacedBy(3.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    Text(
                                        text = hit.conversationTitle,
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                        color = MaterialTheme.colorScheme.primary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f),
                                    )
                                    Spacer(Modifier.width(8.dp))
                                    Text(
                                        text = formatHistoryTime(hit.timestamp),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                                Text(
                                    text = hit.snippet,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                    }
                }

                item(key = "convs_header") {
                    Text(
                        text = if (trimmedQuery.isBlank()) "Gần đây" else "Cuộc trò chuyện",
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }

                if (filteredConversations.isEmpty()) {
                    item(key = "empty_conv") {
                        Text(
                            text = if (trimmedQuery.isBlank()) {
                                "Chưa có cuộc trò chuyện nào."
                            } else {
                                "Không tìm thấy cuộc trò chuyện khớp với \"$trimmedQuery\"."
                            },
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(vertical = 16.dp),
                        )
                    }
                } else {
                    items(items = filteredConversations, key = { it.id }) { conv ->
                        ConversationRowItem(
                            summary = conv,
                            isActive = conv.id == activeConversationId,
                            onOpen = {
                                onSelectConversation(conv.id, null)
                                onDismiss()
                            },
                            onRename = { renaming = conv },
                            onTogglePin = { onSetPinned(conv.id, !conv.pinned) },
                            onToggleArchive = { onSetArchived(conv.id, !conv.archived) },
                            onDelete = { deleting = conv },
                        )
                    }
                }
            }
        }
    }

    renaming?.let { target ->
        var titleDraft by remember(target.id) { mutableStateOf(target.title) }
        AlertDialog(
            onDismissRequest = { renaming = null },
            title = { Text("Đổi tên cuộc trò chuyện") },
            text = {
                OutlinedTextField(
                    value = titleDraft,
                    onValueChange = { titleDraft = it },
                    singleLine = true,
                    label = { Text("Tiêu đề") },
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        onRenameConversation(target.id, titleDraft)
                        renaming = null
                    },
                    enabled = titleDraft.isNotBlank(),
                ) {
                    Text("Lưu")
                }
            },
            dismissButton = {
                TextButton(onClick = { renaming = null }) {
                    Text("Hủy")
                }
            },
        )
    }

    deleting?.let { target ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Xóa cuộc trò chuyện này?") },
            text = {
                Text(
                    "Thao tác này chỉ xóa lịch sử tin nhắn và ảnh đính kèm cục bộ của \"${target.title}\" trên thiết bị này. " +
                        "Các mục trí nhớ dài hạn đã lưu vẫn được quản lý riêng trong tab Trí nhớ."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        onDeleteConversation(target.id, DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS)
                        deleting = null
                    },
                ) {
                    Text("Xóa lịch sử", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleting = null }) {
                    Text("Hủy")
                }
            },
        )
    }
}

@Composable
private fun ConversationRowItem(
    summary: ConversationSummary,
    isActive: Boolean,
    onOpen: () -> Unit,
    onRename: () -> Unit,
    onTogglePin: () -> Unit,
    onToggleArchive: () -> Unit,
    onDelete: () -> Unit,
) {
    var menuOpen by remember { mutableStateOf(false) }

    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onOpen),
        shape = RoundedCornerShape(14.dp),
        color = if (isActive) {
            MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f)
        } else {
            MaterialTheme.colorScheme.surfaceContainerLow
        },
        border = BorderStroke(
            width = if (isActive) 1.dp else 0.75.dp,
            color = if (isActive) {
                MaterialTheme.colorScheme.primary.copy(alpha = 0.55f)
            } else {
                MaterialTheme.colorScheme.outlineVariant
            },
        ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 12.dp, top = 10.dp, bottom = 10.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(3.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (summary.pinned) {
                        Text(
                            text = "GHIM",
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 9.sp,
                                fontWeight = FontWeight.Bold,
                            ),
                            color = MaterialTheme.colorScheme.primary,
                        )
                    }
                    if (summary.excludeFromMemory) {
                        Icon(
                            imageVector = AuraIcons.Lock,
                            contentDescription = "Chat riêng tư",
                            tint = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.size(12.dp),
                        )
                    }
                    Text(
                        text = summary.title,
                        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }

                val subtitle = summary.preview.ifBlank {
                    if (summary.messageCount == 0) "Chưa có tin nhắn" else "${summary.messageCount} tin nhắn"
                }
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )

                Text(
                    text = buildString {
                        append(formatHistoryTime(summary.updatedAt))
                        append(" · ")
                        append("${summary.messageCount} tin")
                        if (summary.archived) append(" · Đã lưu trữ")
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.8f),
                )
            }

            Box {
                IconButton(onClick = { menuOpen = true }) {
                    Icon(
                        imageVector = AuraIcons.MoreVert,
                        contentDescription = "Tùy chọn cuộc trò chuyện",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(18.dp),
                    )
                }
                DropdownMenu(
                    expanded = menuOpen,
                    onDismissRequest = { menuOpen = false },
                ) {
                    DropdownMenuItem(
                        text = { Text("Đổi tên") },
                        onClick = {
                            menuOpen = false
                            onRename()
                        },
                    )
                    DropdownMenuItem(
                        text = { Text(if (summary.pinned) "Bỏ ghim" else "Ghim lên đầu") },
                        onClick = {
                            menuOpen = false
                            onTogglePin()
                        },
                    )
                    DropdownMenuItem(
                        text = { Text(if (summary.archived) "Bỏ lưu trữ" else "Lưu trữ") },
                        onClick = {
                            menuOpen = false
                            onToggleArchive()
                        },
                    )
                    DropdownMenuItem(
                        text = { Text("Xóa lịch sử", color = MaterialTheme.colorScheme.error) },
                        onClick = {
                            menuOpen = false
                            onDelete()
                        },
                    )
                }
            }
        }
    }
}

private fun formatHistoryTime(timestamp: Long): String {
    if (timestamp <= 0L) return ""
    val fmt = SimpleDateFormat("dd/MM HH:mm", Locale("vi", "VN"))
    return fmt.format(Date(timestamp))
}
