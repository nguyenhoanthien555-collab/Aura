package com.aura.companion.data.chat

/**
 * Deterministic, bounded conversation working-summary builder with watermark & invalidation
 * semantics (Plan F1 / §5.4 & M09–M10).
 *
 * Guarantees:
 *  - Summarizes ONLY older settled non-failed messages before the live recent window.
 *  - Never hallucinates or invents details not present in the transcript.
 *  - Tracks exact [ConversationWorkingSummary.watermarkMessageId] so summaries are incremental.
 *  - Invalidates cleanly when an earlier message is edited/branched or a fact is forgotten.
 */
object WorkingSummaryBuilder {

    /** Number of newest messages kept verbatim in recent history rather than compressed into summary. */
    const val LIVE_RECENT_WINDOW = 6

    /** Minimum settled message count before a rolling summary is generated. */
    const val MIN_MESSAGES_TO_SUMMARIZE = 12

    /** Minimum new older messages beyond watermark before regenerating summary. */
    const val MIN_DELTA_BEFORE_REFRESH = 4

    const val MAX_SUMMARY_CHARS = 900

    /**
     * Returns an updated [ConversationWorkingSummary] if the conversation has enough older
     * settled turns beyond [existing]'s watermark, or null when no update is needed.
     */
    fun buildIfNeeded(
        conversationId: String,
        messages: List<StoredMessage>,
        existing: ConversationWorkingSummary? = null,
        branchId: String = "main",
        nowMillis: Long = System.currentTimeMillis(),
    ): ConversationWorkingSummary? {
        val settled = messages.filter { !it.failed && it.text.isNotBlank() }
        if (settled.size < MIN_MESSAGES_TO_SUMMARIZE) return null

        val olderWindow = settled.dropLast(LIVE_RECENT_WINDOW)
        if (olderWindow.isEmpty()) return null

        val targetWatermarkId = olderWindow.last().id
        if (existing != null && existing.branchId == branchId && existing.watermarkMessageId == targetWatermarkId) {
            return null
        }

        if (existing != null && existing.branchId == branchId && existing.watermarkMessageId != null) {
            val prevIndex = olderWindow.indexOfFirst { it.id == existing.watermarkMessageId }
            if (prevIndex >= 0 && (olderWindow.lastIndex - prevIndex) < MIN_DELTA_BEFORE_REFRESH) {
                return null
            }
        }

        val userPoints = olderWindow
            .filter { it.author == Author.USER }
            .map { SharedContextBuilder.safeTruncate(it.text.replace('\n', ' '), 110) }
            .filter { it.length >= 6 }
            .distinct()
            .takeLast(5)

        val assistantPoints = olderWindow
            .filter { it.author == Author.AURA }
            .map { firstSentenceOrSnippet(it.text, 100) }
            .filter { it.length >= 8 }
            .distinct()
            .takeLast(3)

        if (userPoints.isEmpty() && assistantPoints.isEmpty()) return null

        val text = buildString {
            append("Nội dung đã trao đổi trước đó (${olderWindow.size} tin nhắn):")
            if (userPoints.isNotEmpty()) {
                append("\n- Người dùng đã đề cập: ")
                append(userPoints.joinToString("; "))
            }
            if (assistantPoints.isNotEmpty()) {
                append("\n- Yuna đã hỗ trợ: ")
                append(assistantPoints.joinToString("; "))
            }
        }

        return ConversationWorkingSummary(
            conversationId = conversationId,
            branchId = branchId,
            summaryText = SharedContextBuilder.safeTruncate(text, MAX_SUMMARY_CHARS),
            watermarkMessageId = targetWatermarkId,
            sourceMessageCount = olderWindow.size,
            updatedAt = nowMillis,
        )
    }

    /**
     * Checks whether [summary] is still valid after an edit/delete/forget operation.
     * Returns true if the watermark message no longer exists in [remainingMessages] or
     * if [forgottenTerms] appear inside the summary text (M06, M10).
     */
    fun isStale(
        summary: ConversationWorkingSummary,
        remainingMessages: List<StoredMessage>,
        forgottenTerms: List<String> = emptyList(),
    ): Boolean {
        val watermark = summary.watermarkMessageId
        if (watermark != null && remainingMessages.none { it.id == watermark }) {
            return true
        }
        if (forgottenTerms.isNotEmpty()) {
            val foldedSummary = VietnameseTextNormalizer.normalize(summary.summaryText)
            for (term in forgottenTerms) {
                val foldedTerm = VietnameseTextNormalizer.normalize(term)
                if (foldedTerm.length >= 3 && foldedSummary.contains(foldedTerm)) {
                    return true
                }
            }
        }
        return false
    }

    private fun firstSentenceOrSnippet(text: String, maxChars: Int): String {
        val clean = text.trim().replace(Regex("\\s+"), " ")
        val stopIdx = clean.indexOfAny(charArrayOf('.', '!', '?'))
        val candidate = if (stopIdx in 12..maxChars) clean.substring(0, stopIdx + 1) else clean
        return SharedContextBuilder.safeTruncate(candidate, maxChars)
    }
}
