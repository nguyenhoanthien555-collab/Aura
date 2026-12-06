package com.aura.companion.data.chat

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.UUID

/**
 * Pure-JVM thread-safe [ConversationStore] implementation for unit testing and
 * safe fallback when SQLite cannot be opened.
 *
 * Mirrors the exact transaction, binding, tombstone, search, and migration semantics
 * of [SqliteConversationStore].
 */
class InMemoryConversationStore(
    initialLegacy: StoredConversation? = null,
) : ConversationStore {

    private val lock = Any()
    private val convs = LinkedHashMap<String, ConversationSummary>()
    private val msgMap = LinkedHashMap<String, MutableList<StoredMessage>>()
    private val bindings = LinkedHashMap<Pair<String, String>, String>()
    private val summaries = LinkedHashMap<String, ConversationWorkingSummary>()
    private val memories = LinkedHashMap<String, LocalMemoryItem>()
    private val attachments = LinkedHashMap<String, LocalAttachmentRecord>()
    private var legacyMigrated = false

    private val _activeConversationId: MutableStateFlow<String>
    override val activeConversationId: StateFlow<String>

    private val _conversations: MutableStateFlow<List<ConversationSummary>>
    override val conversations: StateFlow<List<ConversationSummary>>

    private val _changes: MutableStateFlow<StoredConversation>
    override val changes: StateFlow<StoredConversation>

    init {
        val seed = if (initialLegacy != null && (initialLegacy.messages.isNotEmpty() || !initialLegacy.sessionId.isNullOrBlank())) {
            val firstUser = initialLegacy.messages.firstOrNull { it.author == Author.USER }?.text.orEmpty()
            val id = LEGACY_CONVERSATION_ID
            val now = initialLegacy.messages.lastOrNull()?.timestamp ?: System.currentTimeMillis()
            val summary = ConversationSummary(
                id = id,
                title = ConversationSummary.autoTitleFrom(firstUser),
                preview = initialLegacy.messages.lastOrNull()?.text.orEmpty().take(120),
                createdAt = initialLegacy.messages.firstOrNull()?.timestamp ?: now,
                updatedAt = now,
                messageCount = initialLegacy.messages.size,
            )
            convs[id] = summary
            msgMap[id] = initialLegacy.messages.toMutableList()
            initialLegacy.sessionId?.takeIf { it.isNotBlank() }?.let {
                bindings[id to DEFAULT_SERVER_MODE] = it
            }
            legacyMigrated = true
            id
        } else {
            val id = newId()
            val now = System.currentTimeMillis()
            convs[id] = ConversationSummary(id = id, title = ConversationSummary.DEFAULT_TITLE, createdAt = now, updatedAt = now)
            msgMap[id] = mutableListOf()
            id
        }
        _activeConversationId = MutableStateFlow(seed)
        activeConversationId = _activeConversationId.asStateFlow()
        _conversations = MutableStateFlow(sortedConversationsLocked())
        conversations = _conversations.asStateFlow()
        _changes = MutableStateFlow(storedConversationLocked(seed))
        changes = _changes.asStateFlow()
    }

    /** Idempotent migration helper used in migration/recovery tests (H03). */
    fun migrateLegacyOnce(legacy: StoredConversation): MigrationResult = synchronized(lock) {
        if (legacyMigrated) {
            return MigrationResult(
                migrated = false,
                alreadyMigrated = true,
                importedMessages = 0,
                importedSessionId = null,
                conversationId = convs[LEGACY_CONVERSATION_ID]?.id,
            )
        }
        if (legacy.messages.isEmpty() && legacy.sessionId.isNullOrBlank()) {
            legacyMigrated = true
            return MigrationResult(false, false, 0, null, null)
        }
        val id = LEGACY_CONVERSATION_ID
        val firstUser = legacy.messages.firstOrNull { it.author == Author.USER }?.text.orEmpty()
        val now = legacy.messages.lastOrNull()?.timestamp ?: System.currentTimeMillis()
        convs[id] = ConversationSummary(
            id = id,
            title = ConversationSummary.autoTitleFrom(firstUser),
            preview = legacy.messages.lastOrNull()?.text.orEmpty().take(120),
            createdAt = legacy.messages.firstOrNull()?.timestamp ?: now,
            updatedAt = now,
            messageCount = legacy.messages.size,
        )
        val existingIds = msgMap[id]?.mapTo(mutableSetOf()) { it.id } ?: mutableSetOf()
        val list = msgMap.getOrPut(id) { mutableListOf() }
        var imported = 0
        for (m in legacy.messages) {
            if (existingIds.add(m.id)) {
                list += m
                imported++
            }
        }
        legacy.sessionId?.takeIf { it.isNotBlank() }?.let {
            bindings[id to DEFAULT_SERVER_MODE] = it
        }
        legacyMigrated = true
        _activeConversationId.value = id
        emitLocked()
        MigrationResult(true, false, imported, legacy.sessionId, id)
    }

    override val sessionId: String?
        get() = synchronized(lock) {
            bindings[_activeConversationId.value to DEFAULT_SERVER_MODE]
        }

    override fun remember(sessionId: String?) {
        synchronized(lock) {
            bindProviderSessionLocked(_activeConversationId.value, DEFAULT_SERVER_MODE, sessionId)
            emitLocked()
        }
    }

    override fun read(): StoredConversation = synchronized(lock) {
        storedConversationLocked(_activeConversationId.value)
    }

    override fun write(messages: List<StoredMessage>) {
        synchronized(lock) {
            val id = _activeConversationId.value
            val conversation = convs[id] ?: ConversationSummary(id = id, title = ConversationSummary.DEFAULT_TITLE)
            writeMessagesLocked(conversation, messages.toMutableList())
        }
    }

    private fun writeMessagesLocked(conversation: ConversationSummary, messages: MutableList<StoredMessage>) {
        msgMap[conversation.id] = messages
        val firstUser = messages.firstOrNull { it.author == Author.USER }?.text.orEmpty()
        val title = if (conversation.title == ConversationSummary.DEFAULT_TITLE && firstUser.isNotBlank()) {
            ConversationSummary.autoTitleFrom(firstUser)
        } else {
            conversation.title
        }
        val now = messages.lastOrNull()?.timestamp ?: System.currentTimeMillis()
        convs[conversation.id] = conversation.copy(
            title = title,
            preview = messages.lastOrNull()?.text.orEmpty().take(120),
            updatedAt = maxOf(conversation.updatedAt, now),
            messageCount = messages.size,
        )
        emitLocked()
    }

    override fun clear() {
        synchronized(lock) {
            val activeId = _activeConversationId.value
            msgMap[activeId] = mutableListOf()
            convs[activeId]?.let { prev ->
                convs[activeId] = prev.copy(preview = "", messageCount = 0, updatedAt = System.currentTimeMillis())
            }
            summaries.remove(activeId)
            emitLocked()
        }
    }

    override fun currentConversation(): ConversationSummary = synchronized(lock) {
        convs[_activeConversationId.value] ?: ConversationSummary(
            id = _activeConversationId.value,
            title = ConversationSummary.DEFAULT_TITLE,
        )
    }

    override fun createConversation(
        title: String,
        excludeFromMemory: Boolean,
        lastMode: String?,
    ): ConversationSummary = synchronized(lock) {
        val id = newId()
        val now = System.currentTimeMillis()
        val created = ConversationSummary(
            id = id,
            title = title.ifBlank { ConversationSummary.DEFAULT_TITLE },
            createdAt = now,
            updatedAt = now,
            excludeFromMemory = excludeFromMemory,
            lastMode = lastMode,
        )
        convs[id] = created
        msgMap[id] = mutableListOf()
        _activeConversationId.value = id
        emitLocked()
        created
    }

    override fun switchConversation(conversationId: String): Boolean = synchronized(lock) {
        if (!convs.containsKey(conversationId)) return false
        _activeConversationId.value = conversationId
        emitLocked()
        true
    }

    override fun readMessages(conversationId: String): List<StoredMessage> = synchronized(lock) {
        msgMap[conversationId]?.toList().orEmpty()
    }

    override fun appendMessage(
        conversationId: String,
        branchId: String,
        message: StoredMessage,
        requiredMessageId: String?,
    ): Boolean = synchronized(lock) {
        val conversation = convs[conversationId] ?: return false
        val messages = msgMap[conversationId] ?: return false
        if (conversation.activeBranchId != branchId ||
            (requiredMessageId != null && messages.none { it.id == requiredMessageId }) ||
            msgMap.values.any { entries -> entries.any { it.id == message.id } }
        ) return false
        messages.add(message)
        writeMessagesLocked(conversation, messages)
        true
    }

    override fun renameConversation(conversationId: String, newTitle: String) {
        synchronized(lock) {
            val cleaned = newTitle.trim().take(80)
            if (cleaned.isBlank()) return
            convs[conversationId]?.let {
                convs[conversationId] = it.copy(title = cleaned, updatedAt = System.currentTimeMillis())
                emitLocked()
            }
        }
    }

    override fun setPinned(conversationId: String, pinned: Boolean) {
        synchronized(lock) {
            convs[conversationId]?.let {
                convs[conversationId] = it.copy(pinned = pinned)
                emitLocked()
            }
        }
    }

    override fun setArchived(conversationId: String, archived: Boolean) {
        synchronized(lock) {
            convs[conversationId]?.let {
                convs[conversationId] = it.copy(archived = archived)
                emitLocked()
            }
        }
    }

    override fun setExcludeFromMemory(conversationId: String, excluded: Boolean) {
        synchronized(lock) {
            convs[conversationId]?.let {
                convs[conversationId] = it.copy(excludeFromMemory = excluded)
                emitLocked()
            }
        }
    }

    override fun setPersonaOverride(conversationId: String, override: PersonaOverride?) {
        synchronized(lock) {
            convs[conversationId]?.let {
                convs[conversationId] = it.copy(personaOverride = override)
                emitLocked()
            }
        }
    }

    override fun updateLastMode(conversationId: String, modeId: String) {
        synchronized(lock) {
            convs[conversationId]?.let {
                if (it.lastMode != modeId) {
                    convs[conversationId] = it.copy(lastMode = modeId)
                    emitLocked()
                }
            }
        }
    }

    override fun deleteConversation(conversationId: String, scope: DeleteConversationScope) {
        synchronized(lock) {
            convs.remove(conversationId)
            msgMap.remove(conversationId)
            summaries.remove(conversationId)
            bindings.keys.removeAll { it.first == conversationId }
            if (scope == DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS) {
                attachments.values.removeAll { it.conversationId == conversationId }
            }
            if (_activeConversationId.value == conversationId) {
                val fallback = sortedConversationsLocked().firstOrNull { !it.archived }
                if (fallback != null) {
                    _activeConversationId.value = fallback.id
                } else {
                    val freshId = newId()
                    val now = System.currentTimeMillis()
                    convs[freshId] = ConversationSummary(
                        id = freshId,
                        title = ConversationSummary.DEFAULT_TITLE,
                        createdAt = now,
                        updatedAt = now,
                    )
                    msgMap[freshId] = mutableListOf()
                    _activeConversationId.value = freshId
                }
            }
            emitLocked()
        }
    }

    override fun providerSessionFor(conversationId: String, modeId: String): String? = synchronized(lock) {
        bindings[conversationId to modeId]
    }

    override fun bindProviderSession(conversationId: String, modeId: String, providerSessionId: String?) {
        synchronized(lock) {
            bindProviderSessionLocked(conversationId, modeId, providerSessionId)
            if (conversationId == _activeConversationId.value && modeId == DEFAULT_SERVER_MODE) {
                emitLocked()
            }
        }
    }

    private fun bindProviderSessionLocked(conversationId: String, modeId: String, providerSessionId: String?) {
        val cleaned = providerSessionId?.trim()?.takeIf { it.isNotBlank() }
        if (cleaned == null) {
            bindings.remove(conversationId to modeId)
        } else {
            bindings[conversationId to modeId] = cleaned
        }
    }

    override fun searchMessages(query: String, includeArchived: Boolean, limit: Int): List<MessageSearchHit> =
        synchronized(lock) {
            val normQ = VietnameseTextNormalizer.normalize(query)
            if (normQ.isBlank()) return emptyList()
            val hits = mutableListOf<MessageSearchHit>()
            for (conv in sortedConversationsLocked()) {
                if (!includeArchived && conv.archived) continue
                val msgs = msgMap[conv.id].orEmpty()
                for (m in msgs.asReversed()) {
                    if (VietnameseTextNormalizer.normalize(m.text).contains(normQ)) {
                        hits += MessageSearchHit(
                            conversationId = conv.id,
                            conversationTitle = conv.title,
                            messageId = m.id,
                            author = m.author,
                            snippet = SharedContextBuilder.safeTruncate(m.text, 140),
                            timestamp = m.timestamp,
                        )
                        if (hits.size >= limit) return hits
                    }
                }
            }
            hits
        }

    override fun branchFromEditedMessage(
        conversationId: String,
        messageId: String,
        replacementMessage: StoredMessage,
    ): List<StoredMessage> = synchronized(lock) {
        val current = msgMap[conversationId].orEmpty()
        val idx = current.indexOfFirst { it.id == messageId }
        val updated = if (idx >= 0) {
            current.subList(0, idx).toMutableList().apply { add(replacementMessage) }
        } else {
            current.toMutableList().apply { add(replacementMessage) }
        }
        msgMap[conversationId] = updated
        // Editing an earlier message invalidates any working summary built on the old branch (M10 / H04)
        summaries.remove(conversationId)
        convs[conversationId]?.let { prev ->
            convs[conversationId] = prev.copy(
                preview = replacementMessage.text.take(120),
                updatedAt = System.currentTimeMillis(),
                messageCount = updated.size,
                activeBranchId = "branch-${System.currentTimeMillis()}",
            )
        }
        if (conversationId == _activeConversationId.value) {
            emitLocked()
        }
        updated.toList()
    }

    override fun getWorkingSummary(conversationId: String): ConversationWorkingSummary? = synchronized(lock) {
        val summary = summaries[conversationId] ?: return null
        val branch = convs[conversationId]?.activeBranchId ?: ConversationSummary.DEFAULT_BRANCH_ID
        if (summary.branchId != branch) return null
        summary
    }

    override fun saveWorkingSummary(summary: ConversationWorkingSummary) {
        synchronized(lock) {
            summaries[summary.conversationId] = summary
        }
    }

    override fun invalidateWorkingSummary(conversationId: String) {
        synchronized(lock) {
            summaries.remove(conversationId)
        }
    }

    override fun listMemories(includeDeleted: Boolean, scope: String?): List<LocalMemoryItem> = synchronized(lock) {
        memories.values
            .filter { item ->
                (includeDeleted || !item.deleted) &&
                    (scope == null || item.scope == scope || item.scope == LocalMemoryItem.SCOPE_GLOBAL)
            }
            .sortedByDescending { it.updatedAt }
    }

    override fun upsertMemory(item: LocalMemoryItem): LocalMemoryItem = synchronized(lock) {
        val existingBySlug = memories.values.firstOrNull {
            it.keySlug == item.keySlug && it.scope == item.scope
        }
        val stored = if (existingBySlug != null) {
            item.copy(
                id = existingBySlug.id,
                revision = existingBySlug.revision + 1,
                deleted = false,
                createdAt = existingBySlug.createdAt,
                updatedAt = System.currentTimeMillis(),
            )
        } else {
            val finalId = item.id.ifBlank { "mem_${UUID.randomUUID()}" }
            item.copy(id = finalId, updatedAt = System.currentTimeMillis())
        }
        memories[stored.id] = stored
        stored
    }

    override fun forgetMemory(idOrKeySlug: String): Boolean = synchronized(lock) {
        val target = memories[idOrKeySlug]
            ?: memories.values.firstOrNull { !it.deleted && it.keySlug.equals(idOrKeySlug, ignoreCase = true) }
            ?: return false
        memories[target.id] = target.copy(
            deleted = true,
            revision = target.revision + 1,
            updatedAt = System.currentTimeMillis(),
        )
        // Invalidate summaries that could resurrect forgotten facts (M06 / §5.3 #7)
        target.sourceConversationId?.let { summaries.remove(it) }
        true
    }

    override fun searchRelevantMemories(
        query: String,
        conversationId: String?,
        limit: Int,
    ): List<LocalMemoryItem> = synchronized(lock) {
        val active = memories.values.filter { !it.deleted }
        if (active.isEmpty()) return emptyList()
        val scoped = active.filter {
            it.scope == LocalMemoryItem.SCOPE_GLOBAL ||
                (conversationId != null && it.scope == conversationId)
        }
        val queryTokens = VietnameseTextNormalizer.normalize(query)
            .split(' ')
            .filter { it.length >= 2 }
            .toSet()

        scoped.sortedWith(
            compareByDescending<LocalMemoryItem> { item ->
                val haystack = VietnameseTextNormalizer.normalize("${item.label} ${item.value} ${item.kind.label}")
                val tokenHits = queryTokens.count { haystack.contains(it) }
                val baseBoost = when (item.kind) {
                    LocalMemoryKind.PREFERENCE -> 2
                    LocalMemoryKind.FACT -> 2
                    LocalMemoryKind.PROJECT -> 1
                    LocalMemoryKind.EPISODE -> 0
                }
                tokenHits * 10 + baseBoost
            }.thenByDescending { it.updatedAt }
        ).take(limit)
    }

    override fun saveAttachment(record: LocalAttachmentRecord) {
        synchronized(lock) {
            attachments[record.id] = record
        }
    }

    override fun getAttachment(attachmentId: String): LocalAttachmentRecord? = synchronized(lock) {
        attachments[attachmentId]
    }

    override fun listAttachments(conversationId: String): List<LocalAttachmentRecord> = synchronized(lock) {
        attachments.values.filter { it.conversationId == conversationId }.sortedBy { it.createdAt }
    }

    override fun deleteAttachments(conversationId: String): List<LocalAttachmentRecord> = synchronized(lock) {
        val removed = attachments.values.filter { it.conversationId == conversationId }
        removed.forEach { attachments.remove(it.id) }
        removed
    }

    private fun storedConversationLocked(conversationId: String): StoredConversation =
        StoredConversation(
            messages = msgMap[conversationId]?.toList().orEmpty(),
            sessionId = bindings[conversationId to DEFAULT_SERVER_MODE],
        )

    private fun sortedConversationsLocked(): List<ConversationSummary> =
        convs.values.sortedWith(
            compareByDescending<ConversationSummary> { it.pinned }
                .thenByDescending { it.updatedAt }
        )

    private fun emitLocked() {
        _conversations.value = sortedConversationsLocked()
        _changes.value = storedConversationLocked(_activeConversationId.value)
    }

    companion object {
        const val LEGACY_CONVERSATION_ID = "legacy-migrated-1"
        const val DEFAULT_SERVER_MODE = "cloud"

        private fun newId(): String = "conv_${UUID.randomUUID()}"
    }
}
