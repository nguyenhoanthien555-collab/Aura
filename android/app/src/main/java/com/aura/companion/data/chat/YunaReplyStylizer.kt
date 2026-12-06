package com.aura.companion.data.chat

/**
 * Lightweight, code-block-preserving post-processor for Web adapter replies
 * (ChatGPT Web & Gemini Web), mirroring `rust/yuna-brain/src/style.rs`.
 *
 * Removes corporate chatbot filler openers/closers and Gemini Web inline search
 * citation artifacts (`+1`) without ever modifying fenced code blocks or technical content.
 */
object YunaReplyStylizer {

    private val CORPORATE_OPENERS = listOf(
        Regex("""^(?:chắc chắn rồi|dĩ nhiên rồi|tất nhiên rồi|tuyệt vời|rất vui được (?:giúp|hỗ trợ)(?:\s+\S+){0,3})[!.,:\s—–-]+""", RegexOption.IGNORE_CASE),
        Regex("""^(?:tôi|mình)\s+hiểu\s+(?:yêu cầu|ý)\s+của\s+(?:bạn|cậu)[!.,:\s—–-]+""", RegexOption.IGNORE_CASE),
        Regex("""^(?:certainly|of course|sure thing|i'd be happy to help|absolutely)[!.,:\s—–-]+""", RegexOption.IGNORE_CASE),
    )

    private val CORPORATE_CLOSERS = listOf(
        Regex("""(?:^|[\n\s]+)(?:nếu\s+(?:bạn|cậu|anh|em)\s+(?:cần|muốn)\s+(?:mình|tôi|tớ|em)?\s*(?:hỗ trợ|giúp)\s+thêm\s+(?:điều\s+)?gì(?:\s+khác)?[,\s]*(?:hãy|cứ)?\s*(?:cho\s+(?:mình|tôi|tớ|em)\s+biết|nói|nhắn)\s*(?:nhé|nha|ạ)?[.!?]*)$""", RegexOption.IGNORE_CASE),
        Regex("""(?:^|[\n\s]+)(?:bạn|cậu)\s+có\s+cần\s+(?:mình|tôi)\s+hỗ trợ\s+gì\s+thêm\s+không[?]*$""", RegexOption.IGNORE_CASE),
        Regex("""(?:^|[\n\s]+)(?:is there anything else i can help(?: you)? with|let me know if you need anything else)[.!?]*$""", RegexOption.IGNORE_CASE),
    )

    // Standalone Gemini Web search grounding badge lines like "+1", "+2"
    private val GEMINI_CITATION_BADGE_LINE = Regex("""(?m)^\s*\+\d{1,2}\s*$""")

    fun clean(raw: String): String {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return trimmed

        // Split by fenced code blocks so code is NEVER touched
        val parts = trimmed.split("```")
        if (parts.size > 1) {
            val rebuilt = parts.mapIndexed { idx, segment ->
                if (idx % 2 == 1) {
                    segment // inside ```...```
                } else {
                    cleanProseSegment(segment, isFirst = idx == 0, isLast = idx == parts.lastIndex)
                }
            }.joinToString("```")
            return rebuilt.trim().ifBlank { trimmed }
        }

        return cleanProseSegment(trimmed, isFirst = true, isLast = true).ifBlank { trimmed }
    }

    private fun cleanProseSegment(text: String, isFirst: Boolean, isLast: Boolean): String {
        var out = GEMINI_CITATION_BADGE_LINE.replace(text, "")
        out = out.replace(Regex("""\n{3,}"""), "\n\n")

        if (isFirst) {
            val trimmedStart = out.trimStart()
            for (opener in CORPORATE_OPENERS) {
                val stripped = opener.replaceFirst(trimmedStart, "")
                if (stripped != trimmedStart && (!isLast || stripped.trim().length >= 6)) {
                    out = stripped.replaceFirstChar { it.uppercaseChar() }
                    break
                }
            }
        }

        if (isLast) {
            val trimmedEnd = out.trimEnd()
            for (closer in CORPORATE_CLOSERS) {
                val stripped = closer.replaceFirst(trimmedEnd, "")
                if (stripped != trimmedEnd && (!isFirst || stripped.trim().length >= 6)) {
                    out = stripped
                    break
                }
            }
        }

        return if (isFirst && isLast) out.trim() else out.trimEnd()
    }
}
