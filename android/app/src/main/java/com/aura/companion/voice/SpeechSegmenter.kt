package com.aura.companion.voice

/**
 * Incremental Vietnamese + English sentence segmenter for low-latency streaming TTS
 * (Plan F2-04, F3-05, R06 / §6.4).
 *
 * Guarantees:
 *  - Never splits inside common Vietnamese/English abbreviations (TP., TS., PGS., ThS., v.v., Mr., Dr., St.),
 *    decimal numbers (3.14), version numbers (v2.1.0), ellipses (...), or URLs (https://...).
 *  - Strips markdown formatting & skips raw fenced code / JSON blocks so TTS sounds natural.
 *  - Supports both incremental delta streaming ([pushDelta]) and DOM revision snapshots
 *    ([pushRevisionSnapshot]) with a stability lag so WebView rewrites never cause duplicate speech.
 */
class SpeechSegmenter(
    private val minSentenceChars: Int = 18,
    private val maxSoftSegmentChars: Int = 180,
) {
    private val buffer = StringBuilder()
    private var inCodeFence = false
    private var lastSnapshotLength = 0
    private var committedRawLength = 0

    fun reset() {
        buffer.setLength(0)
        inCodeFence = false
        lastSnapshotLength = 0
        committedRawLength = 0
    }

    /**
     * Feeds a new incremental text chunk from SSE/WebSocket streaming and returns
     * zero or more complete, clean sentences ready to speak immediately.
     */
    fun pushDelta(delta: String): List<String> {
        if (delta.isEmpty()) return emptyList()
        buffer.append(delta)
        return drainCompleteSentences(forceFlush = false)
    }

    /**
     * Feeds a full cumulative snapshot (e.g. from ChatGPT/Gemini Web DOM polling where
     * trailing characters may still mutate). Only emits sentences that sit at least
     * [stabilityLagChars] before the end of [fullText], preventing duplicate/mangled speech
     * when the DOM rewrites the latest word (Plan R06).
     */
    fun pushRevisionSnapshot(fullText: String, stabilityLagChars: Int = 24): List<String> {
        if (fullText.length <= committedRawLength) return emptyList()
        val safeEnd = (fullText.length - stabilityLagChars).coerceAtLeast(committedRawLength)
        if (safeEnd <= committedRawLength) {
            lastSnapshotLength = fullText.length
            return emptyList()
        }
        val stableSlice = fullText.substring(committedRawLength, safeEnd)
        committedRawLength = safeEnd
        lastSnapshotLength = fullText.length
        return pushDelta(stableSlice)
    }

    /**
     * Flushes any remaining unspoken text (including final tail after [pushRevisionSnapshot]).
     */
    fun flush(finalFullText: String? = null): List<String> {
        if (finalFullText != null && finalFullText.length > committedRawLength) {
            buffer.append(finalFullText.substring(committedRawLength))
            committedRawLength = finalFullText.length
        }
        return drainCompleteSentences(forceFlush = true)
    }

    private fun drainCompleteSentences(forceFlush: Boolean): List<String> {
        val emitted = mutableListOf<String>()
        while (buffer.isNotEmpty()) {
            // Handle fenced code blocks ```...``` cleanly without speaking raw syntax
            val fenceIdx = buffer.indexOf("```")
            if (inCodeFence) {
                if (fenceIdx >= 0) {
                    buffer.delete(0, fenceIdx + 3)
                    inCodeFence = false
                    continue
                } else {
                    if (forceFlush) {
                        buffer.setLength(0)
                        inCodeFence = false
                    }
                    break
                }
            }
            if (fenceIdx == 0) {
                buffer.delete(0, 3)
                inCodeFence = true
                continue
            }
            if (fenceIdx > 0) {
                val beforeFence = buffer.substring(0, fenceIdx)
                buffer.delete(0, fenceIdx)
                val cleaned = cleanSpeakable(beforeFence)
                if (cleaned.isNotBlank()) emitted += cleaned
                continue
            }

            val splitIndex = findSentenceBoundary(buffer)
            if (splitIndex > 0) {
                val rawSegment = buffer.substring(0, splitIndex)
                buffer.delete(0, splitIndex)
                val cleaned = cleanSpeakable(rawSegment)
                if (cleaned.isNotBlank()) {
                    emitted += cleaned
                }
                continue
            }

            // Soft split very long run-on clause so voice starts without waiting 10 seconds
            if (buffer.length >= maxSoftSegmentChars) {
                val softIdx = findSoftBoundary(buffer, maxSoftSegmentChars)
                if (softIdx > 0) {
                    val rawSegment = buffer.substring(0, softIdx)
                    buffer.delete(0, softIdx)
                    val cleaned = cleanSpeakable(rawSegment)
                    if (cleaned.isNotBlank()) emitted += cleaned
                    continue
                }
            }

            if (forceFlush) {
                val remaining = buffer.toString()
                buffer.setLength(0)
                val cleaned = cleanSpeakable(remaining)
                if (cleaned.isNotBlank()) emitted += cleaned
            }
            break
        }
        return emitted
    }

    private fun findSentenceBoundary(sb: CharSequence): Int {
        val len = sb.length
        var i = 0
        while (i < len) {
            val ch = sb[i]
            // Paragraph break always finishes a segment if enough text accumulated
            if (ch == '\n' && i + 1 < len && sb[i + 1] == '\n') {
                val candidate = sb.subSequence(0, i).toString().trim()
                if (candidate.length >= 4) return i + 2
            }

            if (ch == '.' || ch == '!' || ch == '?' || ch == '…') {
                // Wait for at least 1 lookahead character so we don't split inside "..." or "3.14"
                if (i + 1 >= len) return -1

                val next = sb[i + 1]
                // Ellipsis "..." -> consume trailing dots together
                if (ch == '.' && next == '.') {
                    var endDots = i + 1
                    while (endDots < len && sb[endDots] == '.') endDots++
                    if (endDots >= len) return -1 // wait to see what follows ellipsis
                    val afterDots = sb[endDots]
                    if ((afterDots.isWhitespace() || afterDots == '\n') && i >= minSentenceChars) {
                        return endDots + 1
                    }
                    i = endDots
                    continue
                }

                // Decimal number or version like 3.14 or 2.0
                if (ch == '.' && i > 0 && sb[i - 1].isDigit() && next.isDigit()) {
                    i++
                    continue
                }

                // URL or domain like gemini.google.com or https://...
                if (ch == '.' && !next.isWhitespace() && next != '"' && next != '\'' && next != ')' && next != ']') {
                    i++
                    continue
                }

                // Abbreviation guard (TP., TS., PGS., ThS., v.v., Mr., Dr., St., ...)
                if (ch == '.' && isAbbreviationBefore(sb, i)) {
                    i++
                    continue
                }

                // Check closing quote/paren right after punctuation
                var end = i + 1
                while (end < len && (sb[end] == '"' || sb[end] == '\'' || sb[end] == ')' || sb[end] == ']' || sb[end] == '”')) {
                    end++
                }
                if (end < len && !sb[end].isWhitespace()) {
                    i++
                    continue
                }

                // Skip single-token numbered list prefix like "1." or "2."
                val prefixTrimmed = sb.subSequence(0, i + 1).toString().trim()
                if (NUMBERED_LIST_PREFIX.matches(prefixTrimmed)) {
                    i++
                    continue
                }

                if (prefixTrimmed.length >= minSentenceChars || ch == '!' || ch == '?') {
                    return if (end < len) end + 1 else end
                }
            }
            i++
        }
        return -1
    }

    private fun findSoftBoundary(sb: CharSequence, limit: Int): Int {
        val searchEnd = limit.coerceAtMost(sb.length - 1)
        for (i in searchEnd downTo (limit / 2)) {
            val ch = sb[i]
            if (ch == ';' || ch == ':' || ch == ',' || ch == '\n') {
                return i + 1
            }
        }
        for (i in searchEnd downTo (limit / 2)) {
            if (sb[i].isWhitespace()) return i + 1
        }
        return -1
    }

    private fun isAbbreviationBefore(sb: CharSequence, dotIndex: Int): Boolean {
        var start = dotIndex - 1
        while (start >= 0 && (sb[start].isLetter() || sb[start] == '.')) {
            start--
        }
        val token = sb.subSequence(start + 1, dotIndex).toString().lowercase()
        if (token.isEmpty()) return false
        if (token in ABBREVIATIONS) return true
        // Dotted abbreviation like "v.v" or "tp.hcm"
        if (token.contains('.') && token.length <= 6) return true
        return false
    }

    companion object {
        private val NUMBERED_LIST_PREFIX = Regex("""^\d{1,2}\.$""")
        private val URL_REGEX = Regex("""https?://\S+|www\.\S+""", RegexOption.IGNORE_CASE)
        private val JSON_BLOCK_REGEX = Regex("""^\s*[\[{][\s\S]*[\]}]\s*$""")

        private val ABBREVIATIONS = setOf(
            "tp", "ts", "pgs", "ths", "gs", "bs", "ks", "cn", "gv", "hs", "sv",
            "vd", "vv", "v.v", "st", "mr", "mrs", "ms", "dr", "prof", "sr", "jr",
            "no", "fig", "eq", "vs", "etc", "e.g", "i.e", "approx", "min", "max",
        )

        fun cleanSpeakable(raw: String): String {
            val trimmed = raw.trim()
            if (trimmed.isBlank()) return ""
            if (JSON_BLOCK_REGEX.matches(trimmed) && trimmed.contains(':')) return ""
            val noUrls = URL_REGEX.replace(trimmed, " ")
            return AuraVoiceManager.cleanForSpeech(noUrls)
        }
    }
}
