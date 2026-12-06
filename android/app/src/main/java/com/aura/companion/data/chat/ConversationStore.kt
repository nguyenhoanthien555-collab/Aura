package com.aura.companion.data.chat

import kotlinx.coroutines.flow.StateFlow

/**
 * Single authoritative store for multi-conversation history, provider session bindings,
 * working summaries, local standalone memory, and persistent attachment metadata.
 *
 * Extends both [Transcript] and [SessionStore] so existing main ChatScreen,
 * FloatingChatService, and AuraRepository continue observing and writing the SAME
 * active conversation without dual writers (Plan §2.1 & §4.1).
 */
interface ConversationStore : Transcript, SessionStore {

    val activeConversationId: StateFlow<String>

    val conversations: StateFlow<List<ConversationSummary>>

    fun currentConversation(): ConversationSummary

    /**
     * Creates a brand-new active conversation while preserving all previous conversations.
     */
    fun createConversation(
        title: String = ConversationSummary.DEFAULT_TITLE,
        excludeFromMemory: Boolean = false,
        lastMode: String? = null,
    ): ConversationSummary

    /**
     * Switches the active conversation and emits its persisted messages on [changes].
     * Returns false if [conversationId] does not exist.
     */
    fun switchConversation(conversationId: String): Boolean

    fun readMessages(conversationId: String): List<StoredMessage>

    /** Appends to the captured branch if it is still current and the optional parent exists. */
    fun appendMessage(
        conversationId: String,
        branchId: String,
        message: StoredMessage,
        requiredMessageId: String? = null,
    ): Boolean

    fun renameConversation(conversationId: String, newTitle: String)

    fun setPinned(conversationId: String, pinned: Boolean)

    fun setArchived(conversationId: String, archived: Boolean)

    fun setExcludeFromMemory(conversationId: String, excluded: Boolean)

    fun setPersonaOverride(conversationId: String, override: PersonaOverride?)

    fun updateLastMode(conversationId: String, modeId: String)

    /**
     * Deletes a conversation within [scope]. Does NOT erase long-term memories automatically.
     * If the deleted conversation was active, selects the next most recent non-archived
     * conversation or creates a fresh empty conversation.
     */
    fun deleteConversation(
        conversationId: String,
        scope: DeleteConversationScope = DeleteConversationScope.LOCAL_HISTORY_ONLY,
    )

    /**
     * Separate provider/server session ID binding per `(conversationId, modeId)` (Plan §4.1).
     */
    fun providerSessionFor(conversationId: String, modeId: String): String?

    fun bindProviderSession(conversationId: String, modeId: String, providerSessionId: String?)

    /**
     * Diacritic-tolerant search across conversation titles and messages (Plan §10.2 H02).
     */
    fun searchMessages(query: String, includeArchived: Boolean = false, limit: Int = 50): List<MessageSearchHit>

    /**
     * Edits/branches from an existing user message: truncates messages from [messageId] onward
     * in the active branch, appends [replacementMessage], and invalidates any stale working summary.
     */
    fun branchFromEditedMessage(
        conversationId: String,
        messageId: String,
        replacementMessage: StoredMessage,
    ): List<StoredMessage>

    // --- Working Summaries (F1 / §5.4) ---

    fun getWorkingSummary(conversationId: String): ConversationWorkingSummary?

    fun saveWorkingSummary(summary: ConversationWorkingSummary)

    fun invalidateWorkingSummary(conversationId: String)

    // --- Local Memory Store (F1 / §5.5) ---

    fun listMemories(includeDeleted: Boolean = false, scope: String? = null): List<LocalMemoryItem>

    fun upsertMemory(item: LocalMemoryItem): LocalMemoryItem

    /** Marks a memory deleted with revision increment + tombstone (never resurrects). */
    fun forgetMemory(idOrKeySlug: String): Boolean

    fun searchRelevantMemories(
        query: String,
        conversationId: String? = null,
        limit: Int = 8,
    ): List<LocalMemoryItem>

    // --- Attachment Metadata (F4 / §8.2) ---

    fun saveAttachment(record: LocalAttachmentRecord)

    fun getAttachment(attachmentId: String): LocalAttachmentRecord?

    fun listAttachments(conversationId: String): List<LocalAttachmentRecord>

    fun deleteAttachments(conversationId: String): List<LocalAttachmentRecord>
}
