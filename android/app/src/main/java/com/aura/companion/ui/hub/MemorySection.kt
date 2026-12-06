package com.aura.companion.ui.hub

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.aura.companion.data.chat.LocalMemoryItem
import com.aura.companion.data.chat.LocalMemoryKind
import com.aura.companion.data.chat.LocalMemorySyncState
import com.aura.companion.data.chat.MemoryCommandParser
import com.aura.companion.data.remote.MemoryEpisodeDto
import com.aura.companion.data.remote.MemoryFactDto
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.DangerActionCard
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SectionHeader
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.SliderRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.StepperRow
import com.aura.companion.ui.components.ToggleRow
import com.aura.companion.ui.theme.AuraIcons
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.roundToInt

/**
 * Tab Trí nhớ — "Yuna đang nhớ" (Plan UX-03, UX-09, §21.3).
 *
 * Human-first Vietnamese memory manager backed by local cross-conversation storage
 * in ALL 5 modes and optional Server Core synchronization in cloud mode.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MemorySection(
    state: HubUiState,
    viewModel: HubViewModel,
    memoryViewModel: MemoryHubViewModel,
    onBack: () -> Unit,
    bottomBar: @Composable () -> Unit = {},
) {
    val memState by memoryViewModel.state.collectAsStateWithLifecycle()
    val memory = state.server.config.memory

    var showAddMemoryDialog by remember { mutableStateOf(false) }
    var editingLocalItem by remember { mutableStateOf<LocalMemoryItem?>(null) }
    var localItemToForget by remember { mutableStateOf<LocalMemoryItem?>(null) }
    var showAddEntityDialog by remember { mutableStateOf(false) }
    var showAddRelationDialog by remember { mutableStateOf(false) }
    var factToDelete by remember { mutableStateOf<String?>(null) }
    var entityToDelete by remember { mutableStateOf<String?>(null) }
    var episodeToDelete by remember { mutableStateOf<Int?>(null) }
    var showPurgeConfirmDialog by remember { mutableStateOf(false) }

    val subtitle = if (memState.isStandaloneMode) {
        "Lưu trên máy để Yuna nhớ qua các cuộc trò chuyện (${memState.activeModeLabel})"
    } else {
        "Trí nhớ trên máy và đồng bộ với Server Core"
    }

    HubSection(
        title = "Yuna đang nhớ",
        subtitle = subtitle,
        onBack = onBack,
        onRefresh = {
            viewModel.refresh()
            memoryViewModel.refresh()
        },
        bottomBar = bottomBar,
    ) {
        AnimatedNotice(text = state.notice?.text, tone = state.notice.tone())

        memState.message?.let { msg ->
            Spacer(Modifier.height(8.dp))
            NoticeCard(
                text = msg,
                tone = StatusTone.Good,
                icon = AuraIcons.Brain,
            )
        }

        if (memState.error != null) {
            Spacer(Modifier.height(8.dp))
            NoticeCard(
                text = memState.error!!,
                tone = if (memState.loadState == MemoryLoadState.CACHED_WITH_ERROR) StatusTone.Warning else StatusTone.Bad,
                icon = AuraIcons.Shield,
            )
        }

        if (memState.isLoading) {
            Spacer(Modifier.height(8.dp))
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth(),
                color = MaterialTheme.colorScheme.primary,
                trackColor = MaterialTheme.colorScheme.surfaceVariant,
            )
        }

        Spacer(Modifier.height(12.dp))

        // Clean tabs without destructive "Tẩy sạch" in primary navigation
        val tabs = if (memState.isStandaloneMode) {
            listOf(
                "Đã nhớ (${memState.totalRememberedCount})" to AuraIcons.Brain,
                "Quản lý" to AuraIcons.Settings,
            )
        } else {
            listOf(
                "Đã nhớ (${memState.totalRememberedCount})" to AuraIcons.Brain,
                "Thực thể (${memState.graph.entities.size})" to AuraIcons.KnowledgeGraph,
                "Sự kiện (${memState.episodes.size})" to AuraIcons.Spark,
                "Quản lý" to AuraIcons.Settings,
            )
        }

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            tabs.forEachIndexed { index, (label, icon) ->
                val isSelected = memState.selectedTab == index
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surface,
                    border = BorderStroke(
                        1.dp,
                        if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant,
                    ),
                    modifier = Modifier.clickable { memoryViewModel.setTab(index) },
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 13.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = icon,
                            contentDescription = label,
                            tint = if (isSelected) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.size(15.dp),
                        )
                        Spacer(Modifier.width(7.dp))
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelMedium.copy(
                                fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Medium,
                            ),
                            color = if (isSelected) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                        )
                    }
                }
            }
        }

        Spacer(Modifier.height(16.dp))

        val isManageTab = (memState.isStandaloneMode && memState.selectedTab == 1) ||
            (!memState.isStandaloneMode && memState.selectedTab == 3)

        when {
            memState.selectedTab == 0 -> {
                RememberedItemsTab(
                    memState = memState,
                    onSearchChange = memoryViewModel::setSearchQuery,
                    onKindSelect = memoryViewModel::setKindFilter,
                    onAddClick = { showAddMemoryDialog = true },
                    onRetry = memoryViewModel::refresh,
                    onEditLocal = { editingLocalItem = it },
                    onForgetLocal = { localItemToForget = it },
                    onDeleteServerFact = { factToDelete = it },
                )
            }
            !memState.isStandaloneMode && memState.selectedTab == 1 -> {
                EntityGraphTabContent(
                    memState = memState,
                    onSearchChange = memoryViewModel::setSearchQuery,
                    onAddEntityClick = { showAddEntityDialog = true },
                    onAddRelationClick = { showAddRelationDialog = true },
                    onDeleteEntity = { entityToDelete = it },
                    onDeleteRelation = { s, r, t -> memoryViewModel.deleteRelation(s, r, t) },
                )
            }
            !memState.isStandaloneMode && memState.selectedTab == 2 -> {
                EpisodicTabContent(
                    memState = memState,
                    onDeleteEpisode = { episodeToDelete = it },
                )
            }
            isManageTab -> {
                ManageMemoryTabContent(
                    state = state,
                    memState = memState,
                    viewModel = viewModel,
                    memory = memory,
                    onClearLocalMemories = memoryViewModel::clearLocalMemories,
                    onPurgeServerClick = { showPurgeConfirmDialog = true },
                )
            }
        }

        Spacer(Modifier.height(32.dp))
    }

    // Dialog: Natural-language Add Memory
    if (showAddMemoryDialog) {
        NaturalMemoryDialog(
            title = "Thêm ghi nhớ mới",
            confirmLabel = "Lưu ghi nhớ",
            initialText = "",
            initialKind = memState.selectedKind ?: LocalMemoryKind.PREFERENCE,
            showAdvancedKeyField = true,
            onDismiss = { showAddMemoryDialog = false },
            onConfirm = { text, kind, customKey ->
                memoryViewModel.rememberNaturalMemory(text, kind, customKey)
                showAddMemoryDialog = false
            },
        )
    }

    // Dialog: Natural-language Edit Local Memory
    editingLocalItem?.let { item ->
        NaturalMemoryDialog(
            title = "Chỉnh sửa ghi nhớ",
            confirmLabel = "Cập nhật",
            initialText = item.value,
            initialKind = item.kind,
            showAdvancedKeyField = false,
            onDismiss = { editingLocalItem = null },
            onConfirm = { newText, newKind, _ ->
                memoryViewModel.updateLocalMemory(item, newText, newKind)
                editingLocalItem = null
            },
        )
    }

    // Dialog: Forget Local Memory Confirmation
    localItemToForget?.let { item ->
        AlertDialog(
            onDismissRequest = { localItemToForget = null },
            title = { Text("Quên ghi nhớ này?") },
            text = {
                Text(
                    "Yuna sẽ ngừng sử dụng ghi nhớ \"${item.value}\" trong các cuộc trò chuyện tiếp theo." +
                        if (item.syncState == LocalMemorySyncState.SYNCED) {
                            " Mục này cũng sẽ được xóa khỏi Server Core khi đang kết nối."
                        } else {
                            " Phạm vi: chỉ xóa trên thiết bị này."
                        }
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        memoryViewModel.forgetLocalMemory(item)
                        localItemToForget = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Quên")
                }
            },
            dismissButton = {
                TextButton(onClick = { localItemToForget = null }) { Text("Hủy") }
            },
        )
    }

    // Dialog: Add Entity (Server Core)
    if (showAddEntityDialog) {
        AddEntityDialog(
            onDismiss = { showAddEntityDialog = false },
            onConfirm = { name, type, desc ->
                memoryViewModel.createEntity(name, type, desc)
                showAddEntityDialog = false
            },
        )
    }

    // Dialog: Add Relation (Server Core)
    if (showAddRelationDialog) {
        AddRelationDialog(
            entities = memState.graph.entities.map { it.name },
            onDismiss = { showAddRelationDialog = false },
            onConfirm = { source, relation, target ->
                memoryViewModel.createRelation(source, relation, target)
                showAddRelationDialog = false
            },
        )
    }

    // Dialog: Delete Server Fact Confirmation
    factToDelete?.let { key ->
        AlertDialog(
            onDismissRequest = { factToDelete = null },
            title = { Text("Xóa ghi nhớ trên máy chủ?") },
            text = { Text("Yuna sẽ xóa mục '$key' khỏi bộ nhớ trên Server Core.") },
            confirmButton = {
                Button(
                    onClick = {
                        memoryViewModel.deleteFact(key)
                        factToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Xóa")
                }
            },
            dismissButton = {
                TextButton(onClick = { factToDelete = null }) { Text("Hủy") }
            },
        )
    }

    // Dialog: Delete Entity Confirmation
    entityToDelete?.let { name ->
        AlertDialog(
            onDismissRequest = { entityToDelete = null },
            title = { Text("Xóa thực thể?") },
            text = { Text("Xóa thực thể '$name' và toàn bộ liên kết của nó trên Server Core.") },
            confirmButton = {
                Button(
                    onClick = {
                        memoryViewModel.deleteEntity(name)
                        entityToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Xóa")
                }
            },
            dismissButton = {
                TextButton(onClick = { entityToDelete = null }) { Text("Hủy") }
            },
        )
    }

    // Dialog: Delete Episode Confirmation
    episodeToDelete?.let { id ->
        AlertDialog(
            onDismissRequest = { episodeToDelete = null },
            title = { Text("Xóa sự kiện?") },
            text = { Text("Xóa sự kiện #$id khỏi dòng thời gian trên Server Core.") },
            confirmButton = {
                Button(
                    onClick = {
                        memoryViewModel.deleteEpisode(id)
                        episodeToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Xóa")
                }
            },
            dismissButton = {
                TextButton(onClick = { episodeToDelete = null }) { Text("Hủy") }
            },
        )
    }

    // Dialog: Purge Server Confirmation
    if (showPurgeConfirmDialog) {
        AlertDialog(
            onDismissRequest = { showPurgeConfirmDialog = false },
            title = { Text("Xóa toàn bộ ký ức trên máy chủ?") },
            text = {
                Text(
                    "Thao tác này sẽ xóa toàn bộ hồ sơ, mạng thực thể và sự kiện trên Server Core. Không thể hoàn tác."
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        memoryViewModel.purge("all")
                        showPurgeConfirmDialog = false
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Xóa trên máy chủ")
                }
            },
            dismissButton = {
                TextButton(onClick = { showPurgeConfirmDialog = false }) { Text("Hủy") }
            },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RememberedItemsTab(
    memState: MemoryHubUiState,
    onSearchChange: (String) -> Unit,
    onKindSelect: (LocalMemoryKind?) -> Unit,
    onAddClick: () -> Unit,
    onRetry: () -> Unit,
    onEditLocal: (LocalMemoryItem) -> Unit,
    onForgetLocal: (LocalMemoryItem) -> Unit,
    onDeleteServerFact: (String) -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        OutlinedTextField(
            value = memState.searchQuery,
            onValueChange = onSearchChange,
            placeholder = {
                Text(
                    text = "Tìm ghi nhớ...",
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            },
            singleLine = true,
            leadingIcon = { Icon(AuraIcons.Search, contentDescription = null, modifier = Modifier.size(18.dp)) },
            trailingIcon = {
                if (memState.searchQuery.isNotEmpty()) {
                    IconButton(onClick = { onSearchChange("") }) {
                        Icon(AuraIcons.Close, contentDescription = "Xóa tìm kiếm", modifier = Modifier.size(16.dp))
                    }
                }
            },
            modifier = Modifier.weight(1f),
            shape = RoundedCornerShape(10.dp),
        )
        Button(
            onClick = onAddClick,
            modifier = Modifier.height(52.dp),
            shape = RoundedCornerShape(10.dp),
        ) {
            Icon(AuraIcons.Add, contentDescription = "Thêm ghi nhớ", modifier = Modifier.size(17.dp))
            Spacer(Modifier.width(4.dp))
            Text("Thêm")
        }
    }

    Spacer(Modifier.height(10.dp))

    // Category filter chips
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        FilterChip(
            selected = memState.selectedKind == null,
            onClick = { onKindSelect(null) },
            label = { Text("Tất cả") },
        )
        LocalMemoryKind.entries.forEach { kind ->
            FilterChip(
                selected = memState.selectedKind == kind,
                onClick = { onKindSelect(if (memState.selectedKind == kind) null else kind) },
                label = { Text(kind.label) },
            )
        }
    }

    Spacer(Modifier.height(12.dp))

    // Honest state rendering (UX-03): NEVER disguise FAILED as empty!
    if (memState.loadState == MemoryLoadState.FAILED) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.35f),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.45f)),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "Không tải được trí nhớ từ máy chủ",
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = MaterialTheme.colorScheme.error,
                )
                Text(
                    text = memState.error ?: "Kiểm tra kết nối máy chủ hoặc thêm ghi nhớ lưu trực tiếp trên máy.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = onRetry) {
                        Icon(AuraIcons.Refresh, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Thử lại")
                    }
                    Button(onClick = onAddClick) {
                        Text("Thêm trên máy")
                    }
                }
            }
        }
        return
    }

    val localFiltered = memState.filteredLocalMemories
    val localSlugs = localFiltered.map { it.keySlug.lowercase() }.toSet()
    val extraServerFacts = if (memState.isStandaloneMode) {
        emptyList()
    } else {
        memState.filteredFacts.filter { it.key.lowercase() !in localSlugs }
    }

    if (localFiltered.isEmpty() && extraServerFacts.isEmpty()) {
        val emptyTitle = if (memState.searchQuery.isNotBlank() || memState.selectedKind != null) {
            "Không có ghi nhớ phù hợp bộ lọc"
        } else {
            "Yuna chưa lưu ghi nhớ nào"
        }
        val emptySubtitle = if (memState.searchQuery.isNotBlank() || memState.selectedKind != null) {
            "Thử từ khóa khác hoặc chọn mục Tất cả."
        } else {
            "Bạn có thể bấm \"Thêm\" ở trên, nhấn giữ tin nhắn của bạn rồi chọn \"Nhớ điều này\", hoặc nhắn \"Nhớ giúp anh...\" ngay trong Trò chuyện."
        }
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.surface,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        ) {
            Column(
                modifier = Modifier.padding(18.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = emptyTitle,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    text = emptySubtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        return
    }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        localFiltered.forEach { item ->
            LocalMemoryCard(
                item = item,
                onEdit = { onEditLocal(item) },
                onForget = { onForgetLocal(item) },
            )
        }
        extraServerFacts.forEach { fact ->
            ServerFactCard(
                fact = fact,
                onDelete = { onDeleteServerFact(fact.key) },
            )
        }
    }
}

@Composable
private fun LocalMemoryCard(
    item: LocalMemoryItem,
    onEdit: () -> Unit,
    onForget: () -> Unit,
) {
    val dateLabel = remember(item.updatedAt) {
        SimpleDateFormat("dd/MM HH:mm", Locale.getDefault()).format(Date(item.updatedAt))
    }
    val storageLabel = when (item.syncState) {
        LocalMemorySyncState.SYNCED -> "Đã đồng bộ"
        LocalMemorySyncState.PENDING_SYNC -> "Chờ đồng bộ"
        LocalMemorySyncState.CONFLICT -> "Cần chọn bản đúng"
        LocalMemorySyncState.LOCAL_ONLY -> "Trên máy"
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.primaryContainer,
                ) {
                    Text(
                        text = item.kind.label,
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant,
                ) {
                    Text(
                        text = storageLabel,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
                Spacer(Modifier.weight(1f))
                Text(
                    text = dateLabel,
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            Text(
                text = item.value,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurface,
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(onClick = onEdit) {
                    Text("Sửa")
                }
                TextButton(onClick = onForget) {
                    Text("Quên", color = MaterialTheme.colorScheme.error)
                }
            }
        }
    }
}

@Composable
private fun ServerFactCard(
    fact: MemoryFactDto,
    onDelete: () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Row(
            modifier = Modifier.padding(14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = MaterialTheme.colorScheme.secondaryContainer,
                    ) {
                        Text(
                            text = MemoryHubUiState.mapCategoryToKind(fact.category).label,
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSecondaryContainer,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                        )
                    }
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                    ) {
                        Text(
                            text = "Máy chủ",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                        )
                    }
                }
                Text(
                    text = fact.value,
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    text = fact.key,
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            TextButton(onClick = onDelete) {
                Text("Quên", color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

@Composable
private fun EntityGraphTabContent(
    memState: MemoryHubUiState,
    onSearchChange: (String) -> Unit,
    onAddEntityClick: () -> Unit,
    onAddRelationClick: () -> Unit,
    onDeleteEntity: (String) -> Unit,
    onDeleteRelation: (String, String, String) -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        OutlinedTextField(
            value = memState.searchQuery,
            onValueChange = onSearchChange,
            placeholder = { Text("Tìm thực thể...") },
            singleLine = true,
            modifier = Modifier.weight(1f),
            shape = RoundedCornerShape(14.dp),
        )
        OutlinedButton(onClick = onAddEntityClick, shape = RoundedCornerShape(14.dp)) {
            Text("+ Thực thể")
        }
    }

    if (memState.graph.entities.size >= 2) {
        Spacer(Modifier.height(8.dp))
        OutlinedButton(
            onClick = onAddRelationClick,
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(12.dp),
        ) {
            Text("+ Tạo liên kết giữa thực thể")
        }
    }

    Spacer(Modifier.height(12.dp))

    val entities = memState.filteredEntities
    if (entities.isEmpty()) {
        NoticeCard(
            text = "Chưa có thực thể nào trên Server Core.",
            tone = StatusTone.Neutral,
            icon = AuraIcons.KnowledgeGraph,
        )
    } else {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            entities.forEach { entity ->
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.surface,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "${entity.name} · ${entity.entityType}",
                                style = MaterialTheme.typography.titleSmall,
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                            entity.description?.takeIf { it.isNotBlank() }?.let { desc ->
                                Text(
                                    text = desc,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                        IconButton(onClick = { onDeleteEntity(entity.name) }) {
                            Icon(AuraIcons.Close, contentDescription = "Xóa thực thể", tint = MaterialTheme.colorScheme.error)
                        }
                    }
                }
            }
        }
    }

    if (memState.graph.relations.isNotEmpty()) {
        Spacer(Modifier.height(14.dp))
        SectionHeader(title = "Quan hệ (${memState.graph.relations.size})", subtitle = "Liên kết giữa các thực thể trên Server Core")
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            memState.graph.relations.forEach { rel ->
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surface,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "${rel.source} —[${rel.relation}]→ ${rel.target}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.weight(1f),
                        )
                        IconButton(onClick = { onDeleteRelation(rel.source, rel.relation, rel.target) }) {
                            Icon(AuraIcons.Close, contentDescription = "Xóa quan hệ", modifier = Modifier.size(16.dp))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun EpisodicTabContent(
    memState: MemoryHubUiState,
    onDeleteEpisode: (Int) -> Unit,
) {
    if (memState.episodes.isEmpty()) {
        NoticeCard(
            text = "Chưa có sự kiện nào trên Server Core.",
            tone = StatusTone.Neutral,
            icon = AuraIcons.Spark,
        )
        return
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        memState.episodes.forEach { ep: MemoryEpisodeDto ->
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = MaterialTheme.colorScheme.surface,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = ep.category.ifBlank { "Sự kiện" },
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        Text(
                            text = ep.content,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                    }
                    IconButton(onClick = { onDeleteEpisode(ep.id) }) {
                        Icon(AuraIcons.Close, contentDescription = "Xóa sự kiện", tint = MaterialTheme.colorScheme.error)
                    }
                }
            }
        }
    }
}

@Composable
private fun ManageMemoryTabContent(
    state: HubUiState,
    memState: MemoryHubUiState,
    viewModel: HubViewModel,
    memory: com.aura.companion.data.remote.MemoryConfigDto,
    onClearLocalMemories: () -> Unit,
    onPurgeServerClick: () -> Unit,
) {
    SettingsSection(
        title = "Trí nhớ trên điện thoại",
        subtitle = "Hoạt động ở mọi chế độ AI (Gemini Web, ChatGPT Web, OpenAI API, On-Device, Server Core)",
    ) {
        Text(
            text = "Hiện có ${memState.localMemories.size} ghi nhớ đang hoạt động trên máy. Cuộc trò chuyện riêng tư không đọc hoặc ghi vào bộ nhớ này.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
        )
    }

    Spacer(Modifier.height(12.dp))

    DangerActionCard(
        title = "Xóa trí nhớ trên điện thoại",
        description = "Xóa toàn bộ ${memState.localMemories.size} ghi nhớ đã lưu trên máy này. Lịch sử hội thoại và dữ liệu trên máy chủ không bị xóa.",
        actionLabel = "Xóa trên máy",
        confirmBody = "Yuna sẽ quên toàn bộ ghi nhớ đã lưu trên điện thoại này. Bạn vẫn có thể thêm lại bất cứ lúc nào.",
        enabled = memState.localMemories.isNotEmpty(),
        busy = memState.isLoading,
        onConfirm = onClearLocalMemories,
    )

    if (!memState.isStandaloneMode) {
        Spacer(Modifier.height(16.dp))

        SettingsSection(
            title = "Cấu hình bộ nhớ Server Core",
            subtitle = "Chỉ áp dụng khi đang dùng chế độ Server Core",
        ) {
            ToggleRow(
                title = "Bật bộ nhớ Server Core",
                subtitle = "Nhớ chi tiết và bối cảnh từ máy chủ qua các phiên",
                icon = AuraIcons.Brain,
                checked = memory.pipeline,
                pending = "memory.pipeline" in state.pending,
                lockedReason = state.lockedReason("memory.pipeline"),
                onCheckedChange = { viewModel.setFlag("memory.pipeline", it) },
            )
            RowDivider()
            ToggleRow(
                title = "Hồ sơ thực tế (Profile Facts)",
                subtitle = "Lưu giữ thông tin người dùng trên Server Core",
                icon = AuraIcons.Face,
                checked = memory.profile,
                pending = "memory.profile" in state.pending,
                lockedReason = state.lockedReason("memory.profile"),
                onCheckedChange = { viewModel.setFlag("memory.profile", it) },
            )
            RowDivider()
            ToggleRow(
                title = "Ký ức ngữ nghĩa (Semantic)",
                subtitle = "Tìm kiếm theo ý nghĩa trên máy chủ",
                icon = AuraIcons.Spark,
                checked = memory.semantic.enabled,
                pending = "memory.semantic.enabled" in state.pending,
                lockedReason = state.lockedReason("memory.semantic.enabled"),
                onCheckedChange = { viewModel.setFlag("memory.semantic.enabled", it) },
            )
            RowDivider()
            StepperRow(
                title = "Lịch sử hội thoại máy chủ",
                value = memory.historyLimit,
                range = 1..200,
                subtitle = "Số lượt gần nhất nạp vào ngữ cảnh",
                lockedReason = state.lockedReason("memory.history_limit"),
                onCommit = { viewModel.setNumber("memory.history_limit", it) },
                format = { "$it" },
            )
            RowDivider()
            SliderRow(
                title = "Độ sâu tìm kiếm máy chủ",
                value = memory.retrievalScope.toFloat(),
                range = 10f..5000f,
                subtitle = "Số mục ký ức tối đa được xếp hạng",
                lockedReason = state.lockedReason("memory.retrieval_scope"),
                onCommit = { viewModel.setNumber("memory.retrieval_scope", it.roundToInt()) },
                format = { "${it.roundToInt()}" },
            )
        }

        Spacer(Modifier.height(14.dp))

        DangerActionCard(
            title = "Xóa toàn bộ ký ức trên máy chủ",
            description = "Xóa toàn bộ Profile Facts, Thực thể và Sự kiện trên Server Core. Không thể khôi phục.",
            actionLabel = "Xóa trên máy chủ",
            confirmBody = "Toàn bộ ký ức trên Server Core sẽ bị xóa vĩnh viễn.",
            enabled = true,
            busy = memState.isLoading,
            onConfirm = onPurgeServerClick,
        )

        Spacer(Modifier.height(12.dp))

        DangerActionCard(
            title = "Khôi phục cài đặt bộ nhớ máy chủ",
            description = "Đưa tùy chọn cấu hình bộ nhớ trên Server Core về mặc định. Ký ức đã lưu không bị xóa.",
            actionLabel = "Khôi phục",
            confirmBody = "Các cờ cấu hình bộ nhớ sẽ quay về mặc định.",
            enabled = state.settingsAvailable,
            busy = state.loading,
            onConfirm = { viewModel.resetSettings(MEMORY_PATHS) },
        )
    }
}

// ----------------------------------------------------------------------
// Natural-language Memory Dialog (Plan UX-09 / §21.3)
// ----------------------------------------------------------------------

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NaturalMemoryDialog(
    title: String,
    confirmLabel: String,
    initialText: String,
    initialKind: LocalMemoryKind,
    showAdvancedKeyField: Boolean,
    onDismiss: () -> Unit,
    onConfirm: (text: String, kind: LocalMemoryKind, customKey: String?) -> Unit,
) {
    var text by remember { mutableStateOf(initialText) }
    var kind by remember { mutableStateOf(initialKind) }
    var showAdvanced by remember { mutableStateOf(false) }
    var customKey by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }

    val isSensitive = MemoryCommandParser.isSensitive(text) || MemoryCommandParser.isSensitive(customKey)

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = text,
                    onValueChange = {
                        text = it
                        error = null
                    },
                    label = { Text("Bạn muốn Yuna nhớ điều gì?") },
                    placeholder = { Text("VD: Anh thích uống trà ô long ít đường") },
                    minLines = 2,
                    maxLines = 4,
                    modifier = Modifier.fillMaxWidth(),
                )

                Text(
                    text = "Nhóm thông tin",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    LocalMemoryKind.entries.forEach { option ->
                        FilterChip(
                            selected = kind == option,
                            onClick = { kind = option },
                            label = { Text(option.label) },
                        )
                    }
                }

                if (showAdvancedKeyField) {
                    TextButton(
                        onClick = { showAdvanced = !showAdvanced },
                        modifier = Modifier.align(Alignment.Start),
                    ) {
                        Text(if (showAdvanced) "Ẩn tùy chọn nâng cao" else "Tùy chọn nâng cao (mã khóa)")
                    }
                    if (showAdvanced) {
                        OutlinedTextField(
                            value = customKey,
                            onValueChange = { customKey = it },
                            label = { Text("Mã khóa (tùy chọn, tự tạo nếu để trống)") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                }

                if (isSensitive) {
                    Text(
                        text = "Yuna chặn lưu mật khẩu, mã OTP, khóa API hoặc thông tin nhạy cảm để bảo vệ bạn.",
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }

                error?.let {
                    Text(text = it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            Button(
                enabled = !isSensitive,
                onClick = {
                    if (text.trim().length < 2) {
                        error = "Vui lòng nhập nội dung rõ hơn để Yuna ghi nhớ."
                    } else {
                        onConfirm(text.trim(), kind, customKey.trim().takeIf { it.isNotBlank() })
                    }
                },
            ) {
                Text(confirmLabel)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Hủy") }
        },
    )
}

@Composable
private fun AddEntityDialog(onDismiss: () -> Unit, onConfirm: (name: String, type: String, desc: String) -> Unit) {
    var name by remember { mutableStateOf("") }
    var type by remember { mutableStateOf("CONCEPT") }
    var desc by remember { mutableStateOf("") }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Tạo thực thể mới") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Tên thực thể (vd: Yuna Project)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = type,
                    onValueChange = { type = it },
                    label = { Text("Loại thực thể (PERSON, PROJECT, TOOL, PLACE)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = desc,
                    onValueChange = { desc = it },
                    label = { Text("Mô tả ngắn (tùy chọn)") },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (name.isNotBlank()) onConfirm(name.trim(), type.trim().uppercase(), desc.trim())
                },
            ) {
                Text("Tạo thực thể")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Hủy") }
        },
    )
}

@Composable
private fun AddRelationDialog(
    entities: List<String>,
    onDismiss: () -> Unit,
    onConfirm: (source: String, relation: String, target: String) -> Unit,
) {
    var source by remember { mutableStateOf(entities.firstOrNull().orEmpty()) }
    var relation by remember { mutableStateOf("RELATED_TO") }
    var target by remember { mutableStateOf(entities.getOrNull(1).orEmpty()) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Tạo quan hệ mới") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = source,
                    onValueChange = { source = it },
                    label = { Text("Thực thể nguồn") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = relation,
                    onValueChange = { relation = it },
                    label = { Text("Loại quan hệ (vd: WORKS_ON, LIKES)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = target,
                    onValueChange = { target = it },
                    label = { Text("Thực thể đích") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (source.isNotBlank() && relation.isNotBlank() && target.isNotBlank()) {
                        onConfirm(source.trim(), relation.trim().uppercase(), target.trim())
                    }
                },
            ) {
                Text("Tạo quan hệ")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Hủy") }
        },
    )
}

private val MEMORY_PATHS = listOf(
    "memory.pipeline",
    "memory.profile",
    "memory.semantic.enabled",
    "memory.history_limit",
    "memory.retrieval_scope",
)
