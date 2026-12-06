package com.aura.companion.ui.hub

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.AuraResult
import com.aura.companion.data.chat.ConversationStore
import com.aura.companion.data.chat.LocalMemoryItem
import com.aura.companion.data.chat.LocalMemoryKind
import com.aura.companion.data.chat.LocalMemorySyncState
import com.aura.companion.data.chat.MemoryCommandParser
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.chat.VietnameseTextNormalizer
import com.aura.companion.data.chat.WorkingSummaryBuilder
import com.aura.companion.data.remote.MemoryEntityDto
import com.aura.companion.data.remote.MemoryEpisodeDto
import com.aura.companion.data.remote.MemoryFactDto
import com.aura.companion.data.remote.MemoryGraphDto
import com.aura.companion.data.remote.MemoryOverviewDto
import com.aura.companion.data.settings.SettingsProvider
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * Explicit loading/error state machine for the Memory screen (Plan UX-03).
 * Prevents server/network failures from silently masquerading as an empty memory list.
 */
enum class MemoryLoadState {
    LOADING,
    CONFIRMED_EMPTY,
    LOADED,
    CACHED_WITH_ERROR,
    FAILED,
}

data class MemoryHubUiState(
    val overview: MemoryOverviewDto = MemoryOverviewDto(),
    val facts: List<MemoryFactDto> = emptyList(),
    val graph: MemoryGraphDto = MemoryGraphDto(),
    val episodes: List<MemoryEpisodeDto> = emptyList(),
    val localMemories: List<LocalMemoryItem> = emptyList(),
    val selectedTab: Int = 0,
    val searchQuery: String = "",
    val selectedCategory: String? = null,
    val selectedKind: LocalMemoryKind? = null,
    val isLoading: Boolean = false,
    val loadState: MemoryLoadState = MemoryLoadState.LOADING,
    val isStandaloneMode: Boolean = false,
    val activeModeLabel: String = "Server Core",
    val message: String? = null,
    val error: String? = null,
) {
    val totalRememberedCount: Int
        get() {
            val localSlugs = localMemories.map { it.keySlug.lowercase() }.toSet()
            val extraServerFacts = facts.count { it.key.lowercase() !in localSlugs }
            return localMemories.size + extraServerFacts
        }

    val filteredLocalMemories: List<LocalMemoryItem>
        get() {
            val foldedQ = VietnameseTextNormalizer.normalize(searchQuery)
            return localMemories.filter { item ->
                val matchKind = selectedKind == null || item.kind == selectedKind
                val matchQuery = foldedQ.isBlank() ||
                    VietnameseTextNormalizer.normalize("${item.label} ${item.value} ${item.keySlug}").contains(foldedQ)
                matchKind && matchQuery
            }
        }

    val filteredFacts: List<MemoryFactDto>
        get() {
            val q = searchQuery.trim().lowercase()
            val foldedQ = VietnameseTextNormalizer.normalize(searchQuery)
            return facts.filter { fact ->
                val cat = fact.category.orEmpty()
                val matchCategory = when {
                    selectedCategory != null -> cat.equals(selectedCategory, ignoreCase = true)
                    selectedKind != null -> mapCategoryToKind(cat) == selectedKind
                    else -> true
                }
                val matchQuery = q.isEmpty() ||
                    fact.key.lowercase().contains(q) ||
                    fact.value.lowercase().contains(q) ||
                    VietnameseTextNormalizer.normalize("${fact.key} ${fact.value}").contains(foldedQ)
                matchCategory && matchQuery
            }
        }

    val filteredEntities: List<MemoryEntityDto>
        get() {
            val q = searchQuery.trim().lowercase()
            return if (q.isEmpty()) {
                graph.entities
            } else {
                graph.entities.filter {
                    it.name.lowercase().contains(q) ||
                        (it.description?.lowercase()?.contains(q) == true) ||
                        it.entityType.lowercase().contains(q)
                }
            }
        }

    companion object {
        fun mapCategoryToKind(category: String?): LocalMemoryKind = when (category.orEmpty().trim().lowercase()) {
            "profile", "identity", "personal", "fact" -> LocalMemoryKind.FACT
            "preference", "preferences", "like", "likes" -> LocalMemoryKind.PREFERENCE
            "project", "work", "task", "goal" -> LocalMemoryKind.PROJECT
            "event", "schedule", "calendar", "episode" -> LocalMemoryKind.EPISODE
            else -> LocalMemoryKind.FACT
        }
    }
}

class MemoryHubViewModel(
    private val repository: AuraRepository,
    private val conversationStore: ConversationStore? = null,
    private val settings: SettingsProvider? = null,
) : ViewModel() {

    private val _state = MutableStateFlow(MemoryHubUiState())
    val state: StateFlow<MemoryHubUiState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun setTab(index: Int) {
        _state.update { it.copy(selectedTab = index) }
    }

    fun setSearchQuery(q: String) {
        _state.update { it.copy(searchQuery = q) }
    }

    fun setCategory(category: String?) {
        _state.update { it.copy(selectedCategory = category) }
    }

    fun setKindFilter(kind: LocalMemoryKind?) {
        _state.update { it.copy(selectedKind = kind, selectedCategory = null) }
    }

    fun clearMessage() {
        _state.update { it.copy(message = null, error = null) }
    }

    fun refresh() {
        viewModelScope.launch {
            val currentSettings = settings?.current
            val standalone = currentSettings?.isStandalone == true
            val modeLabel = currentSettings?.let {
                ModeCapabilities.resolve(it).displayName
            } ?: "Server Core"

            val localItems = conversationStore?.listMemories(includeDeleted = false).orEmpty()

            _state.update {
                it.copy(
                    isLoading = true,
                    loadState = if (it.localMemories.isEmpty() && it.facts.isEmpty() && localItems.isEmpty()) {
                        MemoryLoadState.LOADING
                    } else {
                        it.loadState
                    },
                    localMemories = localItems,
                    isStandaloneMode = standalone,
                    activeModeLabel = modeLabel,
                    error = null,
                )
            }

            if (standalone) {
                val nextLoadState = if (localItems.isEmpty()) {
                    MemoryLoadState.CONFIRMED_EMPTY
                } else {
                    MemoryLoadState.LOADED
                }
                _state.update {
                    it.copy(
                        isLoading = false,
                        loadState = nextLoadState,
                        selectedTab = if (it.selectedTab > 1) 0 else it.selectedTab,
                        error = null,
                    )
                }
                return@launch
            }

            var failedCount = 0
            var firstError: String? = null

            // 1. Overview
            when (val res = repository.getMemoryOverview()) {
                is AuraResult.Ok -> _state.update { it.copy(overview = res.value) }
                is AuraResult.Failed -> {
                    failedCount++
                    if (firstError == null) firstError = res.error.userMessage
                }
            }

            // 2. Facts
            when (val res = repository.getMemoryFacts(limit = 200)) {
                is AuraResult.Ok -> _state.update { it.copy(facts = res.value.facts) }
                is AuraResult.Failed -> {
                    failedCount++
                    if (firstError == null) firstError = res.error.userMessage
                }
            }

            // 3. Graph
            when (val res = repository.getMemoryGraph(limit = 200)) {
                is AuraResult.Ok -> _state.update { it.copy(graph = res.value) }
                is AuraResult.Failed -> {
                    failedCount++
                    if (firstError == null) firstError = res.error.userMessage
                }
            }

            // 4. Episodes
            when (val res = repository.getMemoryEpisodes(limit = 50)) {
                is AuraResult.Ok -> _state.update { it.copy(episodes = res.value.episodes) }
                is AuraResult.Failed -> {
                    failedCount++
                    if (firstError == null) firstError = res.error.userMessage
                }
            }

            _state.update { st ->
                val hasData = st.localMemories.isNotEmpty() ||
                    st.facts.isNotEmpty() ||
                    st.graph.entities.isNotEmpty() ||
                    st.episodes.isNotEmpty()

                val nextLoadState = when {
                    failedCount == 4 && !hasData -> MemoryLoadState.FAILED
                    failedCount > 0 -> MemoryLoadState.CACHED_WITH_ERROR
                    hasData -> MemoryLoadState.LOADED
                    else -> MemoryLoadState.CONFIRMED_EMPTY
                }
                val errMsg = when (nextLoadState) {
                    MemoryLoadState.FAILED ->
                        "Không tải được trí nhớ từ máy chủ: ${firstError ?: "Lỗi kết nối"}"
                    MemoryLoadState.CACHED_WITH_ERROR ->
                        "Một phần dữ liệu máy chủ chưa đồng bộ được: ${firstError ?: "Lỗi kết nối"}"
                    else -> null
                }
                st.copy(
                    isLoading = false,
                    loadState = nextLoadState,
                    error = errMsg,
                )
            }
        }
    }

    /**
     * Natural-language memory creation for humans (Plan UX-09 / §21.3).
     * Persists locally first and optionally syncs to Server Core when in cloud mode.
     */
    fun rememberNaturalMemory(
        text: String,
        kind: LocalMemoryKind,
        customKey: String? = null,
    ) {
        val cleaned = text.trim()
        if (cleaned.length < 2) {
            _state.update { it.copy(error = "Vui lòng nhập nội dung bạn muốn Yuna ghi nhớ.") }
            return
        }
        if (MemoryCommandParser.isSensitive(cleaned)) {
            _state.update {
                it.copy(
                    error = "Yuna không lưu mật khẩu, mã OTP, khóa API hoặc thông tin nhạy cảm vào trí nhớ."
                )
            }
            return
        }

        val store = conversationStore
        if (store == null) {
            val built = MemoryCommandParser.buildNaturalItem(cleaned, kind = kind, customKeySlug = customKey)
                ?: return
            upsertFact(built.keySlug, built.value, kind.stored)
            return
        }

        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            val built = MemoryCommandParser.buildNaturalItem(
                text = cleaned,
                kind = kind,
                customKeySlug = customKey,
                syncState = LocalMemorySyncState.LOCAL_ONLY,
            ) ?: run {
                _state.update { it.copy(isLoading = false, error = "Nội dung không hợp lệ để ghi nhớ.") }
                return@launch
            }

            val savedLocal = store.upsertMemory(built)
            var synced = false
            val canSyncRemote = settings?.current?.isStandalone == false && settings.current.isConfigured
            if (canSyncRemote) {
                val res = repository.upsertFact(savedLocal.keySlug, savedLocal.value, savedLocal.kind.stored)
                if (res is AuraResult.Ok) {
                    store.upsertMemory(savedLocal.copy(syncState = LocalMemorySyncState.SYNCED))
                    synced = true
                }
            }

            val scopeMsg = if (synced) "Đã lưu trên máy & đồng bộ máy chủ" else "Đã lưu vào trí nhớ trên máy"
            _state.update { it.copy(message = "$scopeMsg: ${savedLocal.value.take(70)}") }
            refresh()
        }
    }

    fun updateLocalMemory(
        existing: LocalMemoryItem,
        newText: String,
        newKind: LocalMemoryKind,
    ) {
        val cleaned = newText.trim()
        if (cleaned.length < 2) {
            _state.update { it.copy(error = "Nội dung ghi nhớ không được để trống.") }
            return
        }
        if (MemoryCommandParser.isSensitive(cleaned)) {
            _state.update {
                it.copy(error = "Yuna không lưu mật khẩu, mã OTP hoặc khóa API vào trí nhớ.")
            }
            return
        }
        val store = conversationStore ?: return

        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            val updated = store.upsertMemory(
                existing.copy(
                    kind = newKind,
                    label = newKind.label,
                    value = cleaned,
                    revision = existing.revision + 1,
                    updatedAt = System.currentTimeMillis(),
                    syncState = LocalMemorySyncState.LOCAL_ONLY,
                )
            )
            var synced = false
            val canSyncRemote = settings?.current?.isStandalone == false && settings.current.isConfigured
            if (canSyncRemote) {
                val res = repository.upsertFact(updated.keySlug, updated.value, updated.kind.stored)
                if (res is AuraResult.Ok) {
                    store.upsertMemory(updated.copy(syncState = LocalMemorySyncState.SYNCED))
                    synced = true
                }
            }
            invalidateMatchingSummaries(store, listOf(existing.value))
            val scopeMsg = if (synced) "Đã cập nhật & đồng bộ máy chủ" else "Đã cập nhật trí nhớ trên máy"
            _state.update { it.copy(message = "$scopeMsg: ${updated.value.take(70)}") }
            refresh()
        }
    }

    fun forgetLocalMemory(item: LocalMemoryItem) {
        val store = conversationStore ?: return
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            store.forgetMemory(item.id)
            invalidateMatchingSummaries(store, listOf(item.value, item.label))
            var remoteDeleted = false
            val canSyncRemote = settings?.current?.isStandalone == false && settings.current.isConfigured
            if (canSyncRemote && item.syncState == LocalMemorySyncState.SYNCED) {
                val res = repository.deleteFact(item.keySlug)
                if (res is AuraResult.Ok) remoteDeleted = true
            }
            val scopeMsg = if (remoteDeleted) {
                "Đã quên khỏi máy và máy chủ."
            } else {
                "Đã quên khỏi trí nhớ trên máy."
            }
            _state.update { it.copy(message = scopeMsg) }
            refresh()
        }
    }

    fun clearLocalMemories() {
        val store = conversationStore ?: return
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            val active = store.listMemories(includeDeleted = false)
            active.forEach { store.forgetMemory(it.id) }
            invalidateMatchingSummaries(store, active.map { it.value })
            _state.update { it.copy(message = "Đã xóa ${active.size} ghi nhớ trên thiết bị này.") }
            refresh()
        }
    }

    private fun invalidateMatchingSummaries(store: ConversationStore, terms: List<String>) {
        if (terms.isEmpty()) return
        for (conv in store.conversations.value) {
            val summary = store.getWorkingSummary(conv.id) ?: continue
            val messages = store.readMessages(conv.id)
            if (WorkingSummaryBuilder.isStale(summary, messages, forgottenTerms = terms)) {
                store.invalidateWorkingSummary(conv.id)
            }
        }
    }

    // ------------------------------------------------------------------
    // Server Core legacy/advanced memory operations (backward-compatible)
    // ------------------------------------------------------------------

    fun upsertFact(key: String, value: String, category: String = "profile") {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.upsertFact(key, value, category)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã lưu thông tin: $key") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Không thể lưu: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun deleteFact(key: String) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.deleteFact(key)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã xóa thông tin: $key") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi khi xóa: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun createEntity(name: String, entityType: String = "CONCEPT", description: String = "") {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.createEntity(name, entityType, description)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã tạo thực thể: $name") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi tạo thực thể: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun deleteEntity(name: String) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.deleteEntity(name)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã xóa thực thể: $name") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi xóa thực thể: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun createRelation(source: String, relation: String, target: String, confidence: Double = 1.0) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.createRelation(source, relation, target, confidence)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã nối: $source -$relation-> $target") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi tạo quan hệ: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun deleteRelation(source: String, relation: String, target: String) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.deleteRelation(source, relation, target)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã xóa quan hệ giữa $source và $target") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi xóa quan hệ: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun deleteEpisode(id: Int) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.deleteEpisode(id)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Đã xóa sự kiện #$id") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi xóa sự kiện: ${res.error.userMessage}") }
                }
            }
        }
    }

    fun purge(target: String = "all", category: String? = null) {
        viewModelScope.launch {
            _state.update { it.copy(isLoading = true, error = null) }
            when (val res = repository.purgeMemory(target = target, category = category)) {
                is AuraResult.Ok -> {
                    _state.update { it.copy(message = "Toàn bộ dữ liệu ký ức ($target) đã được xóa hoàn toàn.") }
                    refresh()
                }
                is AuraResult.Failed -> {
                    _state.update { it.copy(isLoading = false, error = "Lỗi dọn dẹp ký ức: ${res.error.userMessage}") }
                }
            }
        }
    }

    companion object {
        fun factory(
            repository: AuraRepository,
            conversationStore: ConversationStore? = null,
            settings: SettingsProvider? = null,
        ): ViewModelProvider.Factory =
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(modelClass: Class<T>): T =
                    MemoryHubViewModel(repository, conversationStore, settings) as T
            }
    }
}
