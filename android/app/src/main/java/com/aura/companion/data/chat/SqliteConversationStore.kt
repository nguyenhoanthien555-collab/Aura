package com.aura.companion.data.chat

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.util.UUID

/**
 * Durable SQLite + FTS4 multi-conversation store (Plan §12 & §13.4 P2).
 *
 * Uses Android's built-in SQLiteOpenHelper (zero new heavyweight dependencies) with
 * WAL journal mode, strict transactions, diacritic-tolerant Vietnamese FTS4 search,
 * separated `(conversation_id, mode_id) -> provider_session_id` bindings, and
 * idempotent one-time migration from legacy [TranscriptStore] (`EncryptedSharedPreferences`),
 * leaving the legacy file intact as a recovery backup.
 *
 * Implements [ConversationStore], [Transcript], and [SessionStore] in ONE singleton so
 * `ChatScreen`, `FloatingChatService`, `LiveDuplexCallActivity`, and `AuraRepository`
 * always observe and update the same active conversation.
 */
class SqliteConversationStore(
    context: Context,
    legacyStore: TranscriptStore? = null,
    dbName: String = DB_NAME,
) : ConversationStore {

    private val lock = Any()
    private val helper: DbHelper = DbHelper(context.applicationContext, dbName)

    private val _activeConversationId = MutableStateFlow("")
    override val activeConversationId: StateFlow<String> = _activeConversationId.asStateFlow()

    private val _conversations = MutableStateFlow<List<ConversationSummary>>(emptyList())
    override val conversations: StateFlow<List<ConversationSummary>> = _conversations.asStateFlow()

    private val _changes = MutableStateFlow(StoredConversation())
    override val changes: StateFlow<StoredConversation> = _changes.asStateFlow()

    init {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                migrateLegacyIfNeededLocked(db, legacyStore)
                ensureActiveConversationLocked(db)
                refreshFlowsLocked(db)
            }.onFailure { err ->
                Log.e(TAG, "Failed to initialize SQLite conversation store; degrading safely", err)
                val fallbackId = "conv_${UUID.randomUUID()}"
                _activeConversationId.value = fallbackId
                _conversations.value = listOf(
                    ConversationSummary(id = fallbackId, title = ConversationSummary.DEFAULT_TITLE)
                )
                legacyStore?.read()?.let { _changes.value = it }
            }
        }
    }

    private fun migrateLegacyIfNeededLocked(db: SQLiteDatabase, legacyStore: TranscriptStore?) {
        if (legacyStore == null) return
        if (getMetaLocked(db, META_LEGACY_MIGRATED) == "done") return

        val legacy = runCatching { legacyStore.read() }.getOrNull() ?: return
        if (legacy.messages.isEmpty() && legacy.sessionId.isNullOrBlank()) {
            setMetaLocked(db, META_LEGACY_MIGRATED, "done")
            return
        }

        val convId = InMemoryConversationStore.LEGACY_CONVERSATION_ID
        val firstUser = legacy.messages.firstOrNull { it.author == Author.USER }?.text.orEmpty()
        val title = ConversationSummary.autoTitleFrom(firstUser)
        val now = legacy.messages.lastOrNull()?.timestamp ?: System.currentTimeMillis()
        val createdAt = legacy.messages.firstOrNull()?.timestamp ?: now

        db.beginTransaction()
        try {
            val convValues = ContentValues().apply {
                put("id", convId)
                put("title", title)
                put("created_at", createdAt)
                put("updated_at", now)
                put("pinned", 0)
                put("archived", 0)
                put("exclude_from_memory", 0)
                put("active_branch_id", ConversationSummary.DEFAULT_BRANCH_ID)
            }
            db.insertWithOnConflict("conversations", null, convValues, SQLiteDatabase.CONFLICT_IGNORE)

            legacy.messages.forEachIndexed { idx, msg ->
                insertMessageLocked(db, convId, ConversationSummary.DEFAULT_BRANCH_ID, msg, idx)
            }

            legacy.sessionId?.takeIf { it.isNotBlank() }?.let { sid ->
                val bindValues = ContentValues().apply {
                    put("conversation_id", convId)
                    put("mode_id", InMemoryConversationStore.DEFAULT_SERVER_MODE)
                    put("provider_session_id", sid)
                    put("updated_at", now)
                }
                db.insertWithOnConflict("provider_bindings", null, bindValues, SQLiteDatabase.CONFLICT_REPLACE)
            }

            // Read-back integrity verification before committing migration (Plan §12.3 / P2.3)
            val persistedCount = countMessagesLocked(db, convId)
            if (persistedCount < legacy.messages.size) {
                throw IllegalStateException("Migration read-back mismatch: expected ${legacy.messages.size}, got $persistedCount")
            }

            setMetaLocked(db, META_ACTIVE_CONVERSATION, convId)
            setMetaLocked(db, META_LEGACY_MIGRATED, "done")
            db.setTransactionSuccessful()
            Log.i(TAG, "Migrated legacy transcript idempotently ($persistedCount messages, session=${!legacy.sessionId.isNullOrBlank()})")
        } finally {
            db.endTransaction()
        }
    }

    private fun ensureActiveConversationLocked(db: SQLiteDatabase) {
        val storedActive = getMetaLocked(db, META_ACTIVE_CONVERSATION)
        if (!storedActive.isNullOrBlank() && conversationExistsLocked(db, storedActive)) {
            _activeConversationId.value = storedActive
            return
        }
        val existing = queryAllConversationsLocked(db).firstOrNull { !it.archived }
        if (existing != null) {
            setMetaLocked(db, META_ACTIVE_CONVERSATION, existing.id)
            _activeConversationId.value = existing.id
            return
        }
        val freshId = "conv_${UUID.randomUUID()}"
        val now = System.currentTimeMillis()
        val cv = ContentValues().apply {
            put("id", freshId)
            put("title", ConversationSummary.DEFAULT_TITLE)
            put("created_at", now)
            put("updated_at", now)
            put("pinned", 0)
            put("archived", 0)
            put("exclude_from_memory", 0)
            put("active_branch_id", ConversationSummary.DEFAULT_BRANCH_ID)
        }
        db.insert("conversations", null, cv)
        setMetaLocked(db, META_ACTIVE_CONVERSATION, freshId)
        _activeConversationId.value = freshId
    }

    // ------------------------------------------------------------------
    // Transcript & SessionStore contracts
    // ------------------------------------------------------------------

    override val sessionId: String?
        get() = synchronized(lock) {
            runCatching {
                providerSessionForLocked(
                    helper.readableDatabase,
                    _activeConversationId.value,
                    InMemoryConversationStore.DEFAULT_SERVER_MODE,
                )
            }.getOrNull()
        }

    override fun remember(sessionId: String?) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                bindProviderSessionLocked(
                    db,
                    _activeConversationId.value,
                    InMemoryConversationStore.DEFAULT_SERVER_MODE,
                    sessionId,
                )
                refreshFlowsLocked(db)
            }.onFailure { err ->
                Log.w(TAG, "remember(sessionId) failed: ${err.message}")
            }
        }
    }

    override fun read(): StoredConversation = _changes.value

    override fun write(messages: List<StoredMessage>) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val convId = _activeConversationId.value
                val conv = queryConversationLocked(db, convId) ?: return
                val now = messages.lastOrNull()?.timestamp ?: System.currentTimeMillis()
                val firstUser = messages.firstOrNull { it.author == Author.USER }?.text.orEmpty()
                val nextTitle = if (conv.title == ConversationSummary.DEFAULT_TITLE && firstUser.isNotBlank()) {
                    ConversationSummary.autoTitleFrom(firstUser)
                } else {
                    conv.title
                }

                db.beginTransaction()
                try {
                    db.delete("messages", "conversation_id = ? AND branch_id = ?", arrayOf(convId, conv.activeBranchId))
                    db.delete("messages_fts", "conversation_id = ?", arrayOf(convId))
                    messages.forEachIndexed { idx, msg ->
                        insertMessageLocked(db, convId, conv.activeBranchId, msg, idx)
                    }
                    val update = ContentValues().apply {
                        put("title", nextTitle)
                        put("updated_at", maxOf(conv.updatedAt, now))
                    }
                    db.update("conversations", update, "id = ?", arrayOf(convId))
                    db.setTransactionSuccessful()
                } finally {
                    db.endTransaction()
                }
                refreshFlowsLocked(db)
            }.onFailure { err ->
                Log.w(TAG, "write(messages) failed: ${err.message}")
            }
        }
    }

    override fun clear() {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val convId = _activeConversationId.value
                db.beginTransaction()
                try {
                    db.delete("messages", "conversation_id = ?", arrayOf(convId))
                    db.delete("messages_fts", "conversation_id = ?", arrayOf(convId))
                    db.delete("summaries", "conversation_id = ?", arrayOf(convId))
                    val update = ContentValues().apply { put("updated_at", System.currentTimeMillis()) }
                    db.update("conversations", update, "id = ?", arrayOf(convId))
                    db.setTransactionSuccessful()
                } finally {
                    db.endTransaction()
                }
                refreshFlowsLocked(db)
            }.onFailure { err ->
                Log.w(TAG, "clear() failed: ${err.message}")
            }
        }
    }

    // ------------------------------------------------------------------
    // Multi-conversation operations
    // ------------------------------------------------------------------

    override fun currentConversation(): ConversationSummary =
        _conversations.value.firstOrNull { it.id == _activeConversationId.value }
            ?: ConversationSummary(id = _activeConversationId.value, title = ConversationSummary.DEFAULT_TITLE)

    override fun createConversation(
        title: String,
        excludeFromMemory: Boolean,
        lastMode: String?,
    ): ConversationSummary = synchronized(lock) {
        val id = "conv_${UUID.randomUUID()}"
        val now = System.currentTimeMillis()
        val cleanTitle = title.trim().ifBlank { ConversationSummary.DEFAULT_TITLE }
        runCatching {
            val db = helper.writableDatabase
            db.beginTransaction()
            try {
                val cv = ContentValues().apply {
                    put("id", id)
                    put("title", cleanTitle)
                    put("created_at", now)
                    put("updated_at", now)
                    put("pinned", 0)
                    put("archived", 0)
                    put("exclude_from_memory", if (excludeFromMemory) 1 else 0)
                    put("active_branch_id", ConversationSummary.DEFAULT_BRANCH_ID)
                    if (!lastMode.isNullOrBlank()) put("last_mode", lastMode)
                }
                db.insert("conversations", null, cv)
                setMetaLocked(db, META_ACTIVE_CONVERSATION, id)
                db.setTransactionSuccessful()
            } finally {
                db.endTransaction()
            }
            _activeConversationId.value = id
            refreshFlowsLocked(db)
        }.onFailure { err ->
            Log.w(TAG, "createConversation failed: ${err.message}")
        }
        currentConversation()
    }

    override fun switchConversation(conversationId: String): Boolean = synchronized(lock) {
        runCatching {
            val db = helper.writableDatabase
            if (!conversationExistsLocked(db, conversationId)) return false
            setMetaLocked(db, META_ACTIVE_CONVERSATION, conversationId)
            _activeConversationId.value = conversationId
            refreshFlowsLocked(db)
            true
        }.getOrDefault(false)
    }

    override fun readMessages(conversationId: String): List<StoredMessage> = synchronized(lock) {
        runCatching {
            val db = helper.readableDatabase
            val branch = queryConversationLocked(db, conversationId)?.activeBranchId
                ?: ConversationSummary.DEFAULT_BRANCH_ID
            queryMessagesLocked(db, conversationId, branch)
        }.getOrDefault(emptyList())
    }

    override fun appendMessage(
        conversationId: String,
        branchId: String,
        message: StoredMessage,
        requiredMessageId: String?,
    ): Boolean = synchronized(lock) {
        runCatching {
            val db = helper.writableDatabase
            db.beginTransaction()
            try {
                val conversation = queryConversationLocked(db, conversationId) ?: return false
                if (conversation.activeBranchId != branchId) return false
                if (db.rawQuery("SELECT 1 FROM messages WHERE id = ?", arrayOf(message.id)).use { it.moveToFirst() }) {
                    return false
                }
                if (requiredMessageId != null && !db.rawQuery(
                        "SELECT 1 FROM messages WHERE id = ? AND conversation_id = ? AND branch_id = ?",
                        arrayOf(requiredMessageId, conversationId, branchId),
                    ).use { it.moveToFirst() }
                ) return false
                val position = db.rawQuery(
                    "SELECT COALESCE(MAX(order_index), -1) + 1 FROM messages WHERE conversation_id = ? AND branch_id = ?",
                    arrayOf(conversationId, branchId),
                ).use { it.moveToFirst(); it.getInt(0) }
                insertMessageLocked(db, conversationId, branchId, message, position)
                val update = ContentValues().apply {
                    put("updated_at", maxOf(conversation.updatedAt, message.timestamp))
                    if (conversation.title == ConversationSummary.DEFAULT_TITLE && message.author == Author.USER) {
                        put("title", ConversationSummary.autoTitleFrom(message.text))
                    }
                }
                db.update("conversations", update, "id = ?", arrayOf(conversationId))
                db.setTransactionSuccessful()
            } finally {
                db.endTransaction()
            }
            refreshFlowsLocked(db)
            true
        }.getOrDefault(false)
    }

    override fun renameConversation(conversationId: String, newTitle: String) {
        val cleaned = newTitle.trim().take(80)
        if (cleaned.isBlank()) return
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply {
                    put("title", cleaned)
                    put("updated_at", System.currentTimeMillis())
                }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun setPinned(conversationId: String, pinned: Boolean) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply { put("pinned", if (pinned) 1 else 0) }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun setArchived(conversationId: String, archived: Boolean) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply { put("archived", if (archived) 1 else 0) }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun setExcludeFromMemory(conversationId: String, excluded: Boolean) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply { put("exclude_from_memory", if (excluded) 1 else 0) }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun setPersonaOverride(conversationId: String, override: PersonaOverride?) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply {
                    if (override == null) {
                        putNull("persona_override_json")
                    } else {
                        put("persona_override_json", encodePersonaOverride(override))
                    }
                }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun updateLastMode(conversationId: String, modeId: String) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply { put("last_mode", modeId) }
                db.update("conversations", cv, "id = ?", arrayOf(conversationId))
                refreshFlowsLocked(db)
            }
        }
    }

    override fun deleteConversation(conversationId: String, scope: DeleteConversationScope) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                db.beginTransaction()
                try {
                    db.delete("messages", "conversation_id = ?", arrayOf(conversationId))
                    db.delete("messages_fts", "conversation_id = ?", arrayOf(conversationId))
                    db.delete("provider_bindings", "conversation_id = ?", arrayOf(conversationId))
                    db.delete("summaries", "conversation_id = ?", arrayOf(conversationId))
                    if (scope == DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS) {
                        db.delete("attachments", "conversation_id = ?", arrayOf(conversationId))
                    }
                    db.delete("conversations", "id = ?", arrayOf(conversationId))
                    db.setTransactionSuccessful()
                } finally {
                    db.endTransaction()
                }
                if (_activeConversationId.value == conversationId) {
                    setMetaLocked(db, META_ACTIVE_CONVERSATION, "")
                    ensureActiveConversationLocked(db)
                }
                refreshFlowsLocked(db)
            }.onFailure { err ->
                Log.w(TAG, "deleteConversation failed: ${err.message}")
            }
        }
    }

    override fun providerSessionFor(conversationId: String, modeId: String): String? = synchronized(lock) {
        runCatching {
            providerSessionForLocked(helper.readableDatabase, conversationId, modeId)
        }.getOrNull()
    }

    override fun bindProviderSession(conversationId: String, modeId: String, providerSessionId: String?) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                bindProviderSessionLocked(db, conversationId, modeId, providerSessionId)
                if (conversationId == _activeConversationId.value && modeId == InMemoryConversationStore.DEFAULT_SERVER_MODE) {
                    refreshFlowsLocked(db)
                }
            }
        }
    }

    override fun searchMessages(query: String, includeArchived: Boolean, limit: Int): List<MessageSearchHit> =
        synchronized(lock) {
            val normQ = VietnameseTextNormalizer.normalize(query)
            if (normQ.isBlank()) return emptyList()
            runCatching {
                val db = helper.readableDatabase
                val ftsTerms = normQ.split(' ').filter { it.isNotBlank() }.joinToString(" ") { "$it*" }
                val hits = mutableListOf<MessageSearchHit>()
                val sql = """
                    SELECT m.conversation_id, c.title, m.id, m.author, m.text, m.timestamp
                    FROM messages_fts f
                    JOIN messages m ON m.id = f.message_id
                    JOIN conversations c ON c.id = m.conversation_id
                    WHERE f.normalized_text MATCH ?
                    ${if (includeArchived) "" else "AND c.archived = 0"}
                    ORDER BY m.timestamp DESC
                    LIMIT ?
                """.trimIndent()
                db.rawQuery(sql, arrayOf(ftsTerms, limit.toString())).use { cur ->
                    while (cur.moveToNext()) {
                        val author = Author.entries.firstOrNull { it.name == cur.getString(3) } ?: Author.USER
                        hits += MessageSearchHit(
                            conversationId = cur.getString(0),
                            conversationTitle = cur.getString(1),
                            messageId = cur.getString(2),
                            author = author,
                            snippet = SharedContextBuilder.safeTruncate(cur.getString(4), 140),
                            timestamp = cur.getLong(5),
                        )
                    }
                }
                if (hits.isNotEmpty()) return hits

                // Fallback substring match for short/punctuated queries FTS4 tokenizers skip
                val fallbackSql = """
                    SELECT m.conversation_id, c.title, m.id, m.author, m.text, m.timestamp
                    FROM messages m
                    JOIN conversations c ON c.id = m.conversation_id
                    ${if (includeArchived) "" else "WHERE c.archived = 0"}
                    ORDER BY m.timestamp DESC
                    LIMIT 400
                """.trimIndent()
                db.rawQuery(fallbackSql, null).use { cur ->
                    while (cur.moveToNext()) {
                        val text = cur.getString(4)
                        if (VietnameseTextNormalizer.normalize(text).contains(normQ)) {
                            val author = Author.entries.firstOrNull { it.name == cur.getString(3) } ?: Author.USER
                            hits += MessageSearchHit(
                                conversationId = cur.getString(0),
                                conversationTitle = cur.getString(1),
                                messageId = cur.getString(2),
                                author = author,
                                snippet = SharedContextBuilder.safeTruncate(text, 140),
                                timestamp = cur.getLong(5),
                            )
                            if (hits.size >= limit) break
                        }
                    }
                }
                hits
            }.getOrDefault(emptyList())
        }

    override fun branchFromEditedMessage(
        conversationId: String,
        messageId: String,
        replacementMessage: StoredMessage,
    ): List<StoredMessage> = synchronized(lock) {
        val db = helper.writableDatabase
        val conv = queryConversationLocked(db, conversationId) ?: return emptyList()
        val current = queryMessagesLocked(db, conversationId, conv.activeBranchId)
        val idx = current.indexOfFirst { it.id == messageId }
        val nextMessages = if (idx >= 0) {
            current.subList(0, idx) + replacementMessage
        } else {
            current + replacementMessage
        }
        val newBranchId = "branch_${System.currentTimeMillis()}"
        db.beginTransaction()
        try {
            db.delete("messages_fts", "conversation_id = ?", arrayOf(conversationId))
            db.delete("summaries", "conversation_id = ?", arrayOf(conversationId))
            nextMessages.forEachIndexed { order, msg ->
                insertMessageLocked(db, conversationId, newBranchId, msg, order)
            }
            val cv = ContentValues().apply {
                put("active_branch_id", newBranchId)
                put("updated_at", System.currentTimeMillis())
            }
            db.update("conversations", cv, "id = ?", arrayOf(conversationId))
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        refreshFlowsLocked(db)
        nextMessages
    }

    // ------------------------------------------------------------------
    // Working Summaries
    // ------------------------------------------------------------------

    override fun getWorkingSummary(conversationId: String): ConversationWorkingSummary? = synchronized(lock) {
        runCatching {
            val db = helper.readableDatabase
            val branch = queryConversationLocked(db, conversationId)?.activeBranchId
                ?: ConversationSummary.DEFAULT_BRANCH_ID
            db.rawQuery(
                "SELECT summary_text, watermark_message_id, source_message_count, revision, updated_at FROM summaries WHERE conversation_id = ? AND branch_id = ?",
                arrayOf(conversationId, branch),
            ).use { cur ->
                if (!cur.moveToFirst()) return null
                ConversationWorkingSummary(
                    conversationId = conversationId,
                    branchId = branch,
                    summaryText = cur.getString(0),
                    watermarkMessageId = cur.getString(1),
                    sourceMessageCount = cur.getInt(2),
                    revision = cur.getInt(3),
                    updatedAt = cur.getLong(4),
                )
            }
        }.getOrNull()
    }

    override fun saveWorkingSummary(summary: ConversationWorkingSummary) {
        synchronized(lock) {
            runCatching {
                val db = helper.writableDatabase
                val cv = ContentValues().apply {
                    put("conversation_id", summary.conversationId)
                    put("branch_id", summary.branchId)
                    put("summary_text", summary.summaryText)
                    put("watermark_message_id", summary.watermarkMessageId)
                    put("source_message_count", summary.sourceMessageCount)
                    put("revision", summary.revision)
                    put("updated_at", summary.updatedAt)
                }
                db.insertWithOnConflict("summaries", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
            }
        }
    }

    override fun invalidateWorkingSummary(conversationId: String) {
        synchronized(lock) {
            runCatching {
                helper.writableDatabase.delete("summaries", "conversation_id = ?", arrayOf(conversationId))
            }
        }
    }

    // ------------------------------------------------------------------
    // Local Memory Store
    // ------------------------------------------------------------------

    override fun listMemories(includeDeleted: Boolean, scope: String?): List<LocalMemoryItem> = synchronized(lock) {
        runCatching {
            val db = helper.readableDatabase
            val where = buildList {
                if (!includeDeleted) add("deleted = 0")
                if (scope != null) add("(scope = ? OR scope = '${LocalMemoryItem.SCOPE_GLOBAL}')")
            }.joinToString(" AND ")
            val args = if (scope != null) arrayOf(scope) else null
            val sql = "SELECT id, kind, key_slug, label, value, scope, source_conversation_id, source_message_id, confidence, sync_state, revision, deleted, created_at, updated_at FROM memory_items" +
                (if (where.isNotBlank()) " WHERE $where" else "") +
                " ORDER BY updated_at DESC"
            val result = mutableListOf<LocalMemoryItem>()
            db.rawQuery(sql, args).use { cur ->
                while (cur.moveToNext()) {
                    result += LocalMemoryItem(
                        id = cur.getString(0),
                        kind = LocalMemoryKind.from(cur.getString(1)),
                        keySlug = cur.getString(2),
                        label = cur.getString(3),
                        value = cur.getString(4),
                        scope = cur.getString(5),
                        sourceConversationId = cur.getString(6),
                        sourceMessageId = cur.getString(7),
                        confidence = cur.getDouble(8),
                        syncState = LocalMemorySyncState.from(cur.getString(9)),
                        revision = cur.getInt(10),
                        deleted = cur.getInt(11) == 1,
                        createdAt = cur.getLong(12),
                        updatedAt = cur.getLong(13),
                    )
                }
            }
            result
        }.getOrDefault(emptyList())
    }

    override fun upsertMemory(item: LocalMemoryItem): LocalMemoryItem = synchronized(lock) {
        val db = helper.writableDatabase
        val now = System.currentTimeMillis()
        var existingId: String? = null
        var existingRev = 0
        var existingCreated = now
        db.rawQuery(
            "SELECT id, revision, created_at FROM memory_items WHERE key_slug = ? AND scope = ? LIMIT 1",
            arrayOf(item.keySlug, item.scope),
        ).use { cur ->
            if (cur.moveToFirst()) {
                existingId = cur.getString(0)
                existingRev = cur.getInt(1)
                existingCreated = cur.getLong(2)
            }
        }
        val finalItem = item.copy(
            id = existingId ?: item.id.ifBlank { "mem_${UUID.randomUUID()}" },
            revision = if (existingId != null) existingRev + 1 else item.revision,
            deleted = false,
            createdAt = existingCreated,
            updatedAt = now,
        )
        val cv = ContentValues().apply {
            put("id", finalItem.id)
            put("kind", finalItem.kind.stored)
            put("key_slug", finalItem.keySlug)
            put("label", finalItem.label)
            put("value", finalItem.value)
            put("scope", finalItem.scope)
            put("source_conversation_id", finalItem.sourceConversationId)
            put("source_message_id", finalItem.sourceMessageId)
            put("confidence", finalItem.confidence)
            put("sync_state", finalItem.syncState.stored)
            put("revision", finalItem.revision)
            put("deleted", 0)
            put("created_at", finalItem.createdAt)
            put("updated_at", finalItem.updatedAt)
        }
        db.insertWithOnConflict("memory_items", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        finalItem
    }

    override fun forgetMemory(idOrKeySlug: String): Boolean = synchronized(lock) {
        runCatching {
            val db = helper.writableDatabase
            var targetId: String? = null
            var targetRev = 1
            var sourceConv: String? = null
            db.rawQuery(
                "SELECT id, revision, source_conversation_id FROM memory_items WHERE (id = ? OR LOWER(key_slug) = LOWER(?)) AND deleted = 0 LIMIT 1",
                arrayOf(idOrKeySlug, idOrKeySlug),
            ).use { cur ->
                if (cur.moveToFirst()) {
                    targetId = cur.getString(0)
                    targetRev = cur.getInt(1)
                    sourceConv = cur.getString(2)
                }
            }
            val resolvedId = targetId ?: return false
            val cv = ContentValues().apply {
                put("deleted", 1)
                put("revision", targetRev + 1)
                put("updated_at", System.currentTimeMillis())
            }
            db.update("memory_items", cv, "id = ?", arrayOf(resolvedId))
            sourceConv?.let { db.delete("summaries", "conversation_id = ?", arrayOf(it)) }
            true
        }.getOrDefault(false)
    }

    override fun searchRelevantMemories(
        query: String,
        conversationId: String?,
        limit: Int,
    ): List<LocalMemoryItem> {
        val active = listMemories(includeDeleted = false, scope = conversationId)
        if (active.isEmpty()) return emptyList()
        val queryTokens = VietnameseTextNormalizer.normalize(query)
            .split(' ')
            .filter { it.length >= 2 }
            .toSet()
        return active.sortedWith(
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

    // ------------------------------------------------------------------
    // Attachment metadata
    // ------------------------------------------------------------------

    override fun saveAttachment(record: LocalAttachmentRecord) {
        synchronized(lock) {
            runCatching {
                val cv = ContentValues().apply {
                    put("id", record.id)
                    put("conversation_id", record.conversationId)
                    put("message_id", record.messageId)
                    put("local_path", record.localPath)
                    put("thumbnail_path", record.thumbnailPath)
                    put("mime_type", record.mimeType)
                    put("width", record.width)
                    put("height", record.height)
                    put("size_bytes", record.sizeBytes)
                    put("status", record.status)
                    put("created_at", record.createdAt)
                    put("destination_key", record.destinationKey)
                }
                helper.writableDatabase.insertWithOnConflict("attachments", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
            }
        }
    }

    override fun getAttachment(attachmentId: String): LocalAttachmentRecord? = synchronized(lock) {
        runCatching {
            helper.readableDatabase.rawQuery(
                "SELECT id, conversation_id, message_id, local_path, thumbnail_path, mime_type, width, height, size_bytes, status, created_at, destination_key FROM attachments WHERE id = ?",
                arrayOf(attachmentId),
            ).use { cur ->
                if (!cur.moveToFirst()) return null
                LocalAttachmentRecord(
                    id = cur.getString(0),
                    conversationId = cur.getString(1),
                    messageId = cur.getString(2),
                    localPath = cur.getString(3),
                    thumbnailPath = cur.getString(4),
                    mimeType = cur.getString(5),
                    width = cur.getInt(6),
                    height = cur.getInt(7),
                    sizeBytes = cur.getLong(8),
                    status = cur.getString(9),
                    createdAt = cur.getLong(10),
                    destinationKey = cur.getString(11),
                )
            }
        }.getOrNull()
    }

    override fun listAttachments(conversationId: String): List<LocalAttachmentRecord> = synchronized(lock) {
        runCatching {
            val out = mutableListOf<LocalAttachmentRecord>()
            helper.readableDatabase.rawQuery(
                "SELECT id, conversation_id, message_id, local_path, thumbnail_path, mime_type, width, height, size_bytes, status, created_at, destination_key FROM attachments WHERE conversation_id = ? ORDER BY created_at ASC",
                arrayOf(conversationId),
            ).use { cur ->
                while (cur.moveToNext()) {
                    out += LocalAttachmentRecord(
                        id = cur.getString(0),
                        conversationId = cur.getString(1),
                        messageId = cur.getString(2),
                        localPath = cur.getString(3),
                        thumbnailPath = cur.getString(4),
                        mimeType = cur.getString(5),
                        width = cur.getInt(6),
                        height = cur.getInt(7),
                        sizeBytes = cur.getLong(8),
                        status = cur.getString(9),
                        createdAt = cur.getLong(10),
                        destinationKey = cur.getString(11),
                    )
                }
            }
            out
        }.getOrDefault(emptyList())
    }

    override fun deleteAttachments(conversationId: String): List<LocalAttachmentRecord> = synchronized(lock) {
        val existing = listAttachments(conversationId)
        runCatching {
            helper.writableDatabase.delete("attachments", "conversation_id = ?", arrayOf(conversationId))
        }
        existing
    }

    // ------------------------------------------------------------------
    // Internal SQL helpers
    // ------------------------------------------------------------------

    private fun refreshFlowsLocked(db: SQLiteDatabase) {
        val activeId = _activeConversationId.value
        val all = queryAllConversationsLocked(db)
        val activeConv = all.firstOrNull { it.id == activeId }
        val branch = activeConv?.activeBranchId ?: ConversationSummary.DEFAULT_BRANCH_ID
        val msgs = queryMessagesLocked(db, activeId, branch)
        val sid = providerSessionForLocked(db, activeId, InMemoryConversationStore.DEFAULT_SERVER_MODE)
        _conversations.value = all
        _changes.value = StoredConversation(messages = msgs, sessionId = sid)
    }

    private fun insertMessageLocked(
        db: SQLiteDatabase,
        conversationId: String,
        branchId: String,
        msg: StoredMessage,
        orderIndex: Int,
    ) {
        val cv = ContentValues().apply {
            put("id", msg.id)
            put("conversation_id", conversationId)
            put("branch_id", branchId)
            put("author", msg.author.name)
            put("text", msg.text)
            put("timestamp", msg.timestamp)
            put("order_index", orderIndex)
            put("failed", if (msg.failed) 1 else 0)
        }
        db.insertWithOnConflict("messages", null, cv, SQLiteDatabase.CONFLICT_REPLACE)

        val fts = ContentValues().apply {
            put("message_id", msg.id)
            put("conversation_id", conversationId)
            put("normalized_text", VietnameseTextNormalizer.normalize(msg.text))
            put("raw_text", msg.text)
        }
        db.insert("messages_fts", null, fts)
    }

    private fun queryMessagesLocked(
        db: SQLiteDatabase,
        conversationId: String,
        branchId: String,
    ): List<StoredMessage> {
        val out = mutableListOf<StoredMessage>()
        db.rawQuery(
            "SELECT id, author, text, timestamp, failed FROM messages WHERE conversation_id = ? AND branch_id = ? ORDER BY order_index ASC, timestamp ASC",
            arrayOf(conversationId, branchId),
        ).use { cur ->
            while (cur.moveToNext()) {
                val author = Author.entries.firstOrNull { it.name == cur.getString(1) } ?: continue
                out += StoredMessage(
                    id = cur.getString(0),
                    author = author,
                    text = cur.getString(2),
                    timestamp = cur.getLong(3),
                    failed = cur.getInt(4) == 1,
                )
            }
        }
        return out
    }

    private fun queryAllConversationsLocked(db: SQLiteDatabase): List<ConversationSummary> {
        val out = mutableListOf<ConversationSummary>()
        val sql = """
            SELECT c.id, c.title, c.created_at, c.updated_at, c.pinned, c.archived,
                   c.exclude_from_memory, c.active_branch_id, c.persona_override_json, c.last_mode,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id AND m.branch_id = c.active_branch_id),
                   (SELECT m.text FROM messages m WHERE m.conversation_id = c.id AND m.branch_id = c.active_branch_id ORDER BY m.order_index DESC, m.timestamp DESC LIMIT 1)
            FROM conversations c
            ORDER BY c.pinned DESC, c.updated_at DESC
        """.trimIndent()
        db.rawQuery(sql, null).use { cur ->
            while (cur.moveToNext()) {
                out += ConversationSummary(
                    id = cur.getString(0),
                    title = cur.getString(1),
                    createdAt = cur.getLong(2),
                    updatedAt = cur.getLong(3),
                    pinned = cur.getInt(4) == 1,
                    archived = cur.getInt(5) == 1,
                    excludeFromMemory = cur.getInt(6) == 1,
                    activeBranchId = cur.getString(7) ?: ConversationSummary.DEFAULT_BRANCH_ID,
                    personaOverride = decodePersonaOverride(cur.getString(8)),
                    lastMode = cur.getString(9),
                    messageCount = cur.getInt(10),
                    preview = cur.getString(11).orEmpty().take(120),
                )
            }
        }
        return out
    }

    private fun queryConversationLocked(db: SQLiteDatabase, conversationId: String): ConversationSummary? =
        queryAllConversationsLocked(db).firstOrNull { it.id == conversationId }

    private fun conversationExistsLocked(db: SQLiteDatabase, conversationId: String): Boolean =
        db.rawQuery("SELECT 1 FROM conversations WHERE id = ? LIMIT 1", arrayOf(conversationId)).use {
            it.moveToFirst()
        }

    private fun countMessagesLocked(db: SQLiteDatabase, conversationId: String): Int =
        db.rawQuery("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", arrayOf(conversationId)).use {
            if (it.moveToFirst()) it.getInt(0) else 0
        }

    private fun providerSessionForLocked(db: SQLiteDatabase, conversationId: String, modeId: String): String? =
        db.rawQuery(
            "SELECT provider_session_id FROM provider_bindings WHERE conversation_id = ? AND mode_id = ? LIMIT 1",
            arrayOf(conversationId, modeId),
        ).use { cur ->
            if (cur.moveToFirst()) cur.getString(0)?.takeIf { it.isNotBlank() } else null
        }

    private fun bindProviderSessionLocked(
        db: SQLiteDatabase,
        conversationId: String,
        modeId: String,
        providerSessionId: String?,
    ) {
        val cleaned = providerSessionId?.trim()?.takeIf { it.isNotBlank() }
        if (cleaned == null) {
            db.delete("provider_bindings", "conversation_id = ? AND mode_id = ?", arrayOf(conversationId, modeId))
        } else {
            val cv = ContentValues().apply {
                put("conversation_id", conversationId)
                put("mode_id", modeId)
                put("provider_session_id", cleaned)
                put("updated_at", System.currentTimeMillis())
            }
            db.insertWithOnConflict("provider_bindings", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    private fun getMetaLocked(db: SQLiteDatabase, key: String): String? =
        db.rawQuery("SELECT v FROM meta WHERE k = ? LIMIT 1", arrayOf(key)).use {
            if (it.moveToFirst()) it.getString(0) else null
        }

    private fun setMetaLocked(db: SQLiteDatabase, key: String, value: String) {
        val cv = ContentValues().apply {
            put("k", key)
            put("v", value)
        }
        db.insertWithOnConflict("meta", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    private fun encodePersonaOverride(override: PersonaOverride): String = buildJsonObject {
        override.userAddress?.let { put("user_address", JsonPrimitive(it)) }
        override.selfAddress?.let { put("self_address", JsonPrimitive(it)) }
        override.detailLevel?.let { put("detail_level", JsonPrimitive(it.stored)) }
        override.tone?.let { put("tone", JsonPrimitive(it.stored)) }
        override.emojiLevel?.let { put("emoji_level", JsonPrimitive(it.stored)) }
    }.toString()

    private fun decodePersonaOverride(raw: String?): PersonaOverride? {
        if (raw.isNullOrBlank()) return null
        return runCatching {
            val obj: JsonObject = Json.parseToJsonElement(raw).jsonObject
            PersonaOverride(
                userAddress = obj["user_address"]?.jsonPrimitive?.contentOrNull,
                selfAddress = obj["self_address"]?.jsonPrimitive?.contentOrNull,
                detailLevel = obj["detail_level"]?.jsonPrimitive?.contentOrNull?.let(DetailLevel::from),
                tone = obj["tone"]?.jsonPrimitive?.contentOrNull?.let(PersonaTone::from),
                emojiLevel = obj["emoji_level"]?.jsonPrimitive?.contentOrNull?.let(EmojiLevel::from),
            )
        }.getOrNull()
    }

    private class DbHelper(context: Context, dbName: String) :
        SQLiteOpenHelper(context, dbName, null, SCHEMA_VERSION) {

        override fun onConfigure(db: SQLiteDatabase) {
            super.onConfigure(db)
            db.enableWriteAheadLogging()
            db.setForeignKeyConstraintsEnabled(true)
        }

        override fun onCreate(db: SQLiteDatabase) {
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    archived INTEGER NOT NULL DEFAULT 0,
                    exclude_from_memory INTEGER NOT NULL DEFAULT 0,
                    active_branch_id TEXT NOT NULL DEFAULT 'main',
                    persona_override_json TEXT,
                    last_mode TEXT
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL DEFAULT 'main',
                    author TEXT NOT NULL,
                    text TEXT NOT NULL,
                    timestamp INTEGER NOT NULL,
                    order_index INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                )
                """.trimIndent()
            )
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_messages_conv_branch ON messages(conversation_id, branch_id, order_index)")
            db.execSQL(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts4(
                    message_id,
                    conversation_id,
                    normalized_text,
                    raw_text
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS provider_bindings (
                    conversation_id TEXT NOT NULL,
                    mode_id TEXT NOT NULL,
                    provider_session_id TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(conversation_id, mode_id),
                    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS summaries (
                    conversation_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL DEFAULT 'main',
                    summary_text TEXT NOT NULL,
                    watermark_message_id TEXT,
                    source_message_count INTEGER NOT NULL DEFAULT 0,
                    revision INTEGER NOT NULL DEFAULT 1,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(conversation_id, branch_id),
                    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS memory_items (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    key_slug TEXT NOT NULL,
                    label TEXT NOT NULL,
                    value TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'global',
                    source_conversation_id TEXT,
                    source_message_id TEXT,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    sync_state TEXT NOT NULL DEFAULT 'local',
                    revision INTEGER NOT NULL DEFAULT 1,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
                """.trimIndent()
            )
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_memory_scope_deleted ON memory_items(scope, deleted, updated_at)")
            db.execSQL(
                """
                CREATE TABLE IF NOT EXISTS attachments (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    message_id TEXT,
                    local_path TEXT NOT NULL,
                    thumbnail_path TEXT,
                    mime_type TEXT NOT NULL DEFAULT 'image/jpeg',
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'local',
                    created_at INTEGER NOT NULL,
                    destination_key TEXT,
                    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                )
                """.trimIndent()
            )
        }

        override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
            if (oldVersion < 2) db.execSQL("ALTER TABLE attachments ADD COLUMN destination_key TEXT")
        }
    }

    companion object {
        private const val TAG = "SqliteConversationStore"
        private const val DB_NAME = "yuna_conversations.db"
        private const val SCHEMA_VERSION = 2
        private const val META_ACTIVE_CONVERSATION = "active_conversation_id"
        private const val META_LEGACY_MIGRATED = "legacy_migrated_v1"
    }
}
