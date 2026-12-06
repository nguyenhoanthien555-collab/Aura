package com.aura.companion.data.chat

import java.text.Normalizer
import java.util.Locale

/**
 * Data models for multi-conversation history, local memory, summaries, and attachments
 * (Plan §4.1, §5.2, §8.2, §10, §12).
 *
 * Kept strictly in the `data` layer (zero UI imports) and JVM-testable.
 */
data class ConversationSummary(
    val id: String,
    val title: String,
    val preview: String = "",
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = createdAt,
    val pinned: Boolean = false,
    val archived: Boolean = false,
    val excludeFromMemory: Boolean = false,
    val messageCount: Int = 0,
    val lastMode: String? = null,
    val activeBranchId: String = DEFAULT_BRANCH_ID,
    val personaOverride: PersonaOverride? = null,
) {
    companion object {
        const val DEFAULT_BRANCH_ID = "main"
        const val DEFAULT_TITLE = "Cuộc trò chuyện mới"

        fun autoTitleFrom(firstUserMessage: String): String {
            val cleaned = firstUserMessage
                .replace('\n', ' ')
                .replace(Regex("\\s+"), " ")
                .trim()
            if (cleaned.isBlank()) return DEFAULT_TITLE
            return SharedContextBuilder.safeTruncate(cleaned, 48).let {
                if (cleaned.length > 48) "$it…" else it
            }
        }
    }
}

data class MessageSearchHit(
    val conversationId: String,
    val conversationTitle: String,
    val messageId: String,
    val author: Author,
    val snippet: String,
    val timestamp: Long,
)

enum class DeleteConversationScope {
    LOCAL_HISTORY_ONLY,
    LOCAL_HISTORY_AND_ATTACHMENTS,
}

data class ConversationWorkingSummary(
    val conversationId: String,
    val branchId: String = ConversationSummary.DEFAULT_BRANCH_ID,
    val summaryText: String,
    val watermarkMessageId: String?,
    val sourceMessageCount: Int,
    val revision: Int = 1,
    val updatedAt: Long = System.currentTimeMillis(),
)

enum class LocalMemoryKind(val stored: String, val label: String) {
    FACT("fact", "Thông tin cá nhân"),
    PREFERENCE("preference", "Sở thích"),
    PROJECT("project", "Dự án & việc đang làm"),
    EPISODE("episode", "Sự kiện gần đây");

    companion object {
        fun from(raw: String?): LocalMemoryKind =
            entries.firstOrNull { it.stored.equals(raw, ignoreCase = true) } ?: FACT
    }
}

enum class LocalMemorySyncState(val stored: String, val label: String) {
    LOCAL_ONLY("local", "Lưu trên máy"),
    PENDING_SYNC("pending", "Chờ đồng bộ"),
    SYNCED("synced", "Đã đồng bộ"),
    CONFLICT("conflict", "Cần chọn bản đúng");

    companion object {
        fun from(raw: String?): LocalMemorySyncState =
            entries.firstOrNull { it.stored.equals(raw, ignoreCase = true) } ?: LOCAL_ONLY
    }
}

data class LocalMemoryItem(
    val id: String,
    val kind: LocalMemoryKind,
    val keySlug: String,
    val label: String,
    val value: String,
    val scope: String = SCOPE_GLOBAL,
    val sourceConversationId: String? = null,
    val sourceMessageId: String? = null,
    val confidence: Double = 1.0,
    val syncState: LocalMemorySyncState = LocalMemorySyncState.LOCAL_ONLY,
    val revision: Int = 1,
    val deleted: Boolean = false,
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = createdAt,
) {
    companion object {
        const val SCOPE_GLOBAL = "global"
    }
}

data class LocalAttachmentRecord(
    val id: String,
    val conversationId: String,
    val messageId: String? = null,
    val localPath: String,
    val thumbnailPath: String? = null,
    val mimeType: String = "image/jpeg",
    val width: Int = 0,
    val height: Int = 0,
    val sizeBytes: Long = 0L,
    val status: String = STATUS_LOCAL,
    val createdAt: Long = System.currentTimeMillis(),
    val destinationKey: String? = null,
) {
    companion object {
        const val STATUS_LOCAL = "local"
        const val STATUS_SENT = "sent"
        const val STATUS_FAILED = "failed"
        const val STATUS_DELETED = "deleted"
    }
}

data class MigrationResult(
    val migrated: Boolean,
    val alreadyMigrated: Boolean,
    val importedMessages: Int,
    val importedSessionId: String?,
    val conversationId: String?,
)

/**
 * Vietnamese diacritic-tolerant normalizer for FTS4 indexing and substring search (Plan §10.2 H02).
 */
object VietnameseTextNormalizer {
    private val combiningMarks = Regex("\\p{InCombiningDiacriticalMarks}+")
    private val nonWord = Regex("[^a-z0-9]+")

    fun normalize(input: String): String {
        if (input.isBlank()) return ""
        val folded = input
            .replace('đ', 'd')
            .replace('Đ', 'D')
        val decomposed = Normalizer.normalize(folded, Normalizer.Form.NFD)
        val stripped = combiningMarks.replace(decomposed, "")
        return stripped.lowercase(Locale.US).replace(Regex("\\s+"), " ").trim()
    }

    fun slugify(input: String, maxLen: Int = 40): String {
        val norm = normalize(input)
        val slug = nonWord.replace(norm, "_").trim('_')
        return slug.take(maxLen).ifBlank { "note_${System.currentTimeMillis() % 100_000}" }
    }
}
