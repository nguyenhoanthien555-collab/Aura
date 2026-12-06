package com.aura.companion.data.chat

import java.util.UUID

/**
 * Deterministic parser for explicit user memory intents and safety filters (Plan F1 / §5.3 & M01–M08).
 *
 * Rules enforced:
 *  - Only explicit user statements trigger automatic local memory writes.
 *  - Assistant responses and errors are NEVER fed into this parser.
 *  - Sensitive secrets (API keys, passwords, OTPs, PINs, card numbers) are strictly rejected (M04).
 *  - Hypothetical / example / joking statements are ignored (M05).
 *  - Ambiguous references across >= 2 active PROJECT memories are detected for clarification (M03).
 */
sealed interface MemoryCommandResult {
    data object None : MemoryCommandResult

    data object IgnoredHypothetical : MemoryCommandResult

    data class RejectedSensitive(val reason: String) : MemoryCommandResult

    data class Remember(
        val kind: LocalMemoryKind,
        val keySlug: String,
        val label: String,
        val value: String,
        val confidence: Double = 1.0,
    ) : MemoryCommandResult

    data class Update(
        val targetHint: String,
        val kind: LocalMemoryKind,
        val keySlug: String,
        val label: String,
        val newValue: String,
    ) : MemoryCommandResult

    data class Forget(
        val targetHint: String,
    ) : MemoryCommandResult
}

object MemoryCommandParser {

    private val SECRET_REGEXES = listOf(
        Regex("""\bsk-[A-Za-z0-9_-]{12,}\b"""),
        Regex("""\bAIzaSy[A-Za-z0-9_-]{16,}\b"""),
        Regex("""\bgh[pousr]_[A-Za-z0-9]{16,}\b"""),
        Regex("""\bBearer\s+[A-Za-z0-9._-]{16,}\b""", RegexOption.IGNORE_CASE),
        Regex("""\b(?:\d[ -]?){13,19}\b"""), // payment card-like sequence
    )

    private val SENSITIVE_KEYWORDS = listOf(
        "mat khau",
        "password",
        "passcode",
        "ma pin",
        "ma otp",
        "otp la",
        "secret key",
        "api key",
        "access token",
        "refresh token",
        "private key",
        "so the",
        "cvv",
        "cccd",
        "cmnd",
    )

    private val HYPOTHETICAL_MARKERS = listOf(
        "gia su",
        "vi du",
        "neu nhu",
        "tuong tuong",
        "nho dau",
        "dua thoi",
        "noi dua",
        "treu thoi",
        "suppose",
        "hypothetically",
        "for example",
        "just kidding",
    )

    private val FORGET_PREFIXES = listOf(
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:hay\s+)?quen\s+(?:giup\s+(?:anh|em|minh|to|toi)\s+)?(?:chuyen\s+|viec\s+|thong\s+tin\s+ve\s+|ky\s+uc\s+ve\s+)?(.+?)(?:\s+di|\s+nhe|\s+nha)?[.!?]*$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:yuna\s+oi[,\s]*)?dung\s+nho\s+(?:ve\s+|chuyen\s+|viec\s+)?(.+?)(?:\s+nua|\s+nhe|\s+nha)?[.!?]*$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:xoa|bo)\s+(?:ky\s+uc|tri\s+nho|ghi\s+nho)\s+(?:ve\s+)?(.+?)[.!?]*$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:please\s+)?forget\s+(?:that\s+|about\s+)?(.+?)[.!?]*$""", RegexOption.IGNORE_CASE),
    )

    private val UPDATE_PREFIXES = listOf(
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:sua\s+lai|doi\s+lai|cap\s+nhat\s+lai|chinh\s+lai)(?:\s+giup\s+(?:anh|em|minh|to|toi))?[:,]?\s*(.+)$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:khong\s+phai|ko\s+phai)\s+(.+?)\s+(?:nua\s*)?(?:ma\s+la|gio\s+la|bay\s+gio\s+la|la)\s+(.+)$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:yuna\s+oi[,\s]*)?thay\s+vi\s+(.+?)\s+(?:thi|gio|bay\s+gio)\s+(.+)$""", RegexOption.IGNORE_CASE),
    )

    private val REMEMBER_PREFIXES = listOf(
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:hay\s+)?(?:ghi\s+nho|nho)\s+(?:giup\s+(?:anh|em|minh|to|toi)\s+)?(?:la\s+|rang\s+)?[:,]?\s*(.+)$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:yuna\s+oi[,\s]*)?(?:luu\s+lai|note\s+lai)\s+(?:giup\s+(?:anh|em|minh|to|toi)\s+)?(?:la\s+)?[:,]?\s*(.+)$""", RegexOption.IGNORE_CASE),
        Regex("""^(?:please\s+)?remember\s+(?:that\s+)?[:,]?\s*(.+)$""", RegexOption.IGNORE_CASE),
    )

    private val AMBIGUOUS_PROJECT_CUES = listOf(
        "viec hom qua",
        "du an hom qua",
        "du an kia",
        "du an do",
        "du an nay",
        "cong viec hom truoc",
        "viec hom truoc",
        "du an dang lam",
        "viec dang lam",
        "project hom qua",
        "that project",
        "yesterday's task",
    )

    fun isSensitive(text: String): Boolean {
        if (text.isBlank()) return false
        if (SECRET_REGEXES.any { it.containsMatchIn(text) }) return true
        val folded = VietnameseTextNormalizer.normalize(text)
        return SENSITIVE_KEYWORDS.any { kw -> folded.contains(kw) }
    }

    fun isHypothetical(text: String): Boolean {
        val folded = VietnameseTextNormalizer.normalize(text)
        return HYPOTHETICAL_MARKERS.any { marker ->
            folded.startsWith(marker) || folded.contains(" $marker ") || folded.contains(", $marker")
        }
    }

    fun parse(rawInput: String): MemoryCommandResult {
        val trimmed = rawInput.trim()
        if (trimmed.length < 4) return MemoryCommandResult.None

        // Fold copy for prefix matching while extracting slice cleanly from original text
        val folded = VietnameseTextNormalizer.normalize(trimmed)

        if (isHypothetical(trimmed)) {
            val mentionsRemember = folded.contains("nho ") || folded.contains("remember") || folded.contains("ghi nho")
            return if (mentionsRemember) MemoryCommandResult.IgnoredHypothetical else MemoryCommandResult.None
        }

        // 1. Explicit Forget
        for (regex in FORGET_PREFIXES) {
            val match = regex.matchEntire(folded)
            if (match != null) {
                val hint = match.groupValues.getOrNull(1)?.trim().orEmpty()
                if (hint.length >= 2) {
                    return MemoryCommandResult.Forget(targetHint = hint)
                }
            }
        }

        // 2. Explicit Update / Correction
        for ((idx, regex) in UPDATE_PREFIXES.withIndex()) {
            val match = regex.matchEntire(folded)
            if (match != null) {
                if (isSensitive(trimmed)) {
                    return MemoryCommandResult.RejectedSensitive(
                        "Yuna không lưu mật khẩu, mã OTP, khóa API hoặc thông tin nhạy cảm vào trí nhớ."
                    )
                }
                val newValue = if (idx == 0) {
                    extractOriginalTail(trimmed, match.groupValues[1])
                } else {
                    extractOriginalTail(trimmed, match.groupValues.getOrNull(2).orEmpty())
                }.trim().trimEnd('.', '!', '?')
                val hint = match.groupValues.getOrNull(1)?.trim().orEmpty()
                if (newValue.length >= 2) {
                    val kind = classifyKind(newValue)
                    val (slug, label) = deriveKeyAndLabel(newValue, kind)
                    return MemoryCommandResult.Update(
                        targetHint = hint,
                        kind = kind,
                        keySlug = slug,
                        label = label,
                        newValue = newValue,
                    )
                }
            }
        }

        // 3. Explicit Remember
        for (regex in REMEMBER_PREFIXES) {
            val match = regex.matchEntire(folded)
            if (match != null) {
                if (isSensitive(trimmed)) {
                    return MemoryCommandResult.RejectedSensitive(
                        "Yuna không lưu mật khẩu, mã OTP, khóa API hoặc thông tin nhạy cảm vào trí nhớ."
                    )
                }
                val payload = extractOriginalTail(trimmed, match.groupValues[1])
                    .trim()
                    .trimEnd('.', '!', '?')
                if (payload.length >= 3) {
                    val kind = classifyKind(payload)
                    val (slug, label) = deriveKeyAndLabel(payload, kind)
                    return MemoryCommandResult.Remember(
                        kind = kind,
                        keySlug = slug,
                        label = label,
                        value = payload,
                    )
                }
            }
        }

        return MemoryCommandResult.None
    }

    /**
     * Converts any natural-language fact (from chat message `"Nhớ điều này"` or Memory UI)
     * into a normalized [LocalMemoryItem], returning null if sensitive or blank.
     */
    fun buildNaturalItem(
        text: String,
        kind: LocalMemoryKind? = null,
        customKeySlug: String? = null,
        sourceConversationId: String? = null,
        sourceMessageId: String? = null,
        syncState: LocalMemorySyncState = LocalMemorySyncState.LOCAL_ONLY,
    ): LocalMemoryItem? {
        val cleaned = text.trim()
        if (cleaned.length < 2 || isSensitive(cleaned)) return null
        val resolvedKind = kind ?: classifyKind(cleaned)
        val (autoSlug, label) = deriveKeyAndLabel(cleaned, resolvedKind)
        val slug = customKeySlug?.trim()?.takeIf { it.isNotBlank() }?.let { slugify(it) } ?: autoSlug
        return LocalMemoryItem(
            id = UUID.randomUUID().toString(),
            kind = resolvedKind,
            keySlug = slug,
            label = label,
            value = cleaned,
            sourceConversationId = sourceConversationId,
            sourceMessageId = sourceMessageId,
            syncState = syncState,
        )
    }

    /**
     * Finds an existing active memory that should be superseded by [update] or [newItem]
     * so corrections update in place with `revision + 1` instead of creating duplicates (M02).
     */
    fun findMatchingMemory(
        existing: List<LocalMemoryItem>,
        keySlug: String,
        targetHint: String,
        kind: LocalMemoryKind,
    ): LocalMemoryItem? {
        val active = existing.filterNot { it.deleted }
        active.firstOrNull { it.keySlug.equals(keySlug, ignoreCase = true) }?.let { return it }

        val hintTokens = tokenize(targetHint)
        if (hintTokens.isEmpty()) return null

        return active
            .map { item ->
                val itemTokens = tokenize("${item.label} ${item.value} ${item.keySlug}")
                val overlap = hintTokens.count { tok -> itemTokens.any { it.contains(tok) || tok.contains(it) } }
                val sameKindBonus = if (item.kind == kind) 1 else 0
                item to (overlap * 2 + sameKindBonus)
            }
            .filter { it.second >= 2 }
            .maxByOrNull { it.second }
            ?.first
    }

    /**
     * Finds all active memories matching a forget query (M06).
     */
    fun findMemoriesToForget(existing: List<LocalMemoryItem>, targetHint: String): List<LocalMemoryItem> {
        val active = existing.filterNot { it.deleted }
        val foldedHint = VietnameseTextNormalizer.normalize(targetHint)
        if (foldedHint.length < 2) return emptyList()
        val hintTokens = tokenize(targetHint)

        return active.filter { item ->
            val blob = VietnameseTextNormalizer.normalize("${item.keySlug} ${item.label} ${item.value}")
            if (blob.contains(foldedHint)) return@filter true
            if (hintTokens.isEmpty()) return@filter false
            val matched = hintTokens.count { tok -> blob.contains(tok) }
            matched >= hintTokens.size.coerceAtMost(2) && matched * 2 >= hintTokens.size
        }
    }

    /**
     * Detects ambiguous references like "việc hôm qua" or "dự án kia" when >= 2 active
     * PROJECT memories exist and none of them is explicitly named in [userText] (Plan M03 / F1-05).
     */
    fun detectAmbiguousProjectReference(
        userText: String,
        activeMemories: List<LocalMemoryItem>,
    ): List<LocalMemoryItem> {
        val activeProjects = activeMemories.filter { !it.deleted && it.kind == LocalMemoryKind.PROJECT }
        if (activeProjects.size < 2) return emptyList()

        val folded = VietnameseTextNormalizer.normalize(userText)
        val hasAmbiguousCue = AMBIGUOUS_PROJECT_CUES.any { cue -> folded.contains(cue) }
        if (!hasAmbiguousCue) return emptyList()

        // If user explicitly names one of the projects, it is NOT ambiguous
        val explicitlyNamed = activeProjects.any { project ->
            val nameTokens = tokenize(project.value).filter { it.length >= 4 }
            nameTokens.any { tok -> folded.contains(tok) }
        }
        return if (explicitlyNamed) emptyList() else activeProjects.take(4)
    }

    fun classifyKind(text: String): LocalMemoryKind {
        val folded = VietnameseTextNormalizer.normalize(text)
        return when {
            listOf("du an", "project", "deadline", "sprint", "milestone", "dang lam", "repo", "cong viec", "ke hoach", "app ")
                .any { folded.contains(it) } -> LocalMemoryKind.PROJECT
            listOf("thich", "ghet", "uu tien", "so thich", "ca phe", "tra ", "do uong", "mon an", "mau ", "xung ho", "phong cach", "khong thich", "hay uong", "hay dung")
                .any { folded.contains(it) } -> LocalMemoryKind.PREFERENCE
            listOf("ten ", "sinh nhat", "lam nghe", "song o", "o ha noi", "o sai gon", "o tp", "mui gio", "timezone", "cong ty", "truong ", "gia dinh", "tuoi")
                .any { folded.contains(it) } -> LocalMemoryKind.FACT
            listOf("hop ", "lich ", "hen ", "chuyen di", "ngay mai", "tuan sau", "thang sau", "su kien", "thi ")
                .any { folded.contains(it) } -> LocalMemoryKind.EPISODE
            else -> LocalMemoryKind.FACT
        }
    }

    fun deriveKeyAndLabel(text: String, kind: LocalMemoryKind): Pair<String, String> {
        val folded = VietnameseTextNormalizer.normalize(text)
        // Canonical slot keys so corrections cleanly supersede prior values (M02)
        return when {
            folded.contains("ten la") || folded.startsWith("ten ") ->
                "user_name" to "Tên gọi"
            listOf("ca phe", "tra ", "do uong", "uong ", "matcha", "latte", "espresso", "olong", "o long")
                .any { folded.contains(it) } ->
                "favorite_drink" to "Đồ uống yêu thích"
            listOf("mon an", "an sang", "an trua", "an toi", "do an", "khau vi", "cay")
                .any { folded.contains(it) } ->
                "food_preference" to "Khẩu vị ăn uống"
            folded.contains("mau ") || folded.contains("color") ->
                "favorite_color" to "Màu sắc yêu thích"
            folded.contains("mui gio") || folded.contains("timezone") ->
                "timezone" to "Múi giờ"
            folded.contains("sinh nhat") ->
                "birthday" to "Sinh nhật"
            folded.contains("xung ho") || folded.contains("goi anh") || folded.contains("goi em") ->
                "address_style" to "Cách xưng hô"
            else -> {
                val tokens = tokenize(text).take(4)
                val prefix = kind.stored
                val slug = if (tokens.isEmpty()) "${prefix}_item" else "${prefix}_${tokens.joinToString("_")}"
                slug to kind.label
            }
        }
    }

    private fun extractOriginalTail(original: String, foldedTail: String): String {
        if (foldedTail.isBlank()) return ""
        val foldedOriginal = VietnameseTextNormalizer.normalize(original)
        val idx = foldedOriginal.lastIndexOf(foldedTail)
        if (idx < 0) return original
        // Map normalized offset back conservatively; if lengths match (Vietnamese folding keeps char count except combining marks), slice directly
        val ratioStart = if (foldedOriginal.length == original.length) {
            idx
        } else {
            // Walk original string until normalized prefix length >= idx
            var pos = 0
            while (pos < original.length) {
                if (VietnameseTextNormalizer.normalize(original.substring(0, pos)).length >= idx) break
                pos++
            }
            pos
        }
        return original.substring(ratioStart.coerceIn(0, original.length)).trim()
    }

    private fun slugify(raw: String): String {
        val folded = VietnameseTextNormalizer.normalize(raw)
        val cleaned = folded.replace(Regex("[^a-z0-9]+"), "_").trim('_')
        return cleaned.ifBlank { "memory_item" }.take(48)
    }

    private val STOP_WORDS = setOf(
        "anh", "em", "minh", "toi", "to", "cau", "ban", "la", "va", "cua", "cho", "voi", "nha",
        "nhe", "nho", "giup", "hay", "mot", "cac", "nhung", "nay", "kia", "do", "tai", "trong",
        "nua", "hon", "rat", "dang", "se", "da", "thi", "ma", "ve", "chuyen", "viec", "thong", "tin",
    )

    private fun tokenize(text: String): List<String> =
        VietnameseTextNormalizer.normalize(text)
            .split(Regex("[^a-z0-9]+"))
            .filter { it.length >= 2 && it !in STOP_WORDS }
            .distinct()
}
