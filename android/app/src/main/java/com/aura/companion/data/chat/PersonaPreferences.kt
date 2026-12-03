package com.aura.companion.data.chat

/**
 * Shared persona & communication style preferences (Plan §11 F7 & §13.3 P1.4).
 *
 * Stored locally in SettingsStore, optionally overridden per conversation, and
 * consumed identically across Direct Web, Direct OpenAI, On-Device, and Server Core.
 */
enum class DetailLevel(val stored: String, val label: String, val instruction: String) {
    CONCISE(
        stored = "concise",
        label = "Ngắn gọn",
        instruction = "Ưu tiên câu trả lời ngắn gọn, đi thẳng vào ý chính trong vài câu trừ khi người dùng yêu cầu phân tích sâu.",
    ),
    BALANCED(
        stored = "balanced",
        label = "Cân bằng",
        instruction = "Trả lời rõ ràng, đủ ý, bố cục mạch lạc và vừa đủ chi tiết theo ngữ cảnh.",
    ),
    DETAILED(
        stored = "detailed",
        label = "Chi tiết",
        instruction = "Giải thích cặn kẽ từng bước, nêu rõ lý do và ví dụ cụ thể khi hữu ích.",
    );

    companion object {
        fun from(stored: String?): DetailLevel =
            entries.firstOrNull { it.stored.equals(stored, ignoreCase = true) } ?: BALANCED
    }
}

enum class PersonaTone(val stored: String, val label: String, val instruction: String) {
    WARM(
        stored = "warm",
        label = "Gần gũi",
        instruction = "Giọng điệu ấm áp, thân thiện, tự nhiên như người bạn đồng hành tin cậy.",
    ),
    CASUAL(
        stored = "casual",
        label = "Thoải mái",
        instruction = "Giọng điệu trẻ trung, thoải mái, dí dỏm nhẹ nhàng nhưng vẫn giữ đúng trọng tâm.",
    ),
    FOCUSED(
        stored = "focused",
        label = "Tập trung",
        instruction = "Giọng điệu bình tĩnh, rõ ràng, chuyên nghiệp và ít lời xã giao thừa.",
    );

    companion object {
        fun from(stored: String?): PersonaTone =
            entries.firstOrNull { it.stored.equals(stored, ignoreCase = true) } ?: WARM
    }
}

enum class EmojiLevel(val stored: String, val label: String, val instruction: String) {
    NONE(
        stored = "none",
        label = "Không dùng",
        instruction = "Không sử dụng emoji trong câu trả lời trừ khi trích dẫn trực tiếp.",
    ),
    LOW(
        stored = "low",
        label = "Ít",
        instruction = "Chỉ dùng tối đa 1 emoji tự nhiên khi phù hợp, tránh lạm dụng.",
    ),
    MODERATE(
        stored = "moderate",
        label = "Vừa phải",
        instruction = "Có thể điểm xuyết vài emoji tự nhiên để tăng cảm xúc nhưng vẫn dễ đọc.",
    );

    companion object {
        fun from(stored: String?): EmojiLevel =
            entries.firstOrNull { it.stored.equals(stored, ignoreCase = true) } ?: LOW
    }
}

data class PersonaPreferences(
    val version: Int = CURRENT_VERSION,
    val userAddress: String = DEFAULT_USER_ADDRESS,
    val selfAddress: String = DEFAULT_SELF_ADDRESS,
    val detailLevel: DetailLevel = DetailLevel.BALANCED,
    val tone: PersonaTone = PersonaTone.WARM,
    val emojiLevel: EmojiLevel = EmojiLevel.LOW,
) {
    val pronounPairLabel: String
        get() = "${selfAddress.replaceFirstChar { it.uppercaseChar() }} / ${userAddress.replaceFirstChar { it.uppercaseChar() }}"

    fun withOverride(override: PersonaOverride?): PersonaPreferences {
        if (override == null) return this
        return copy(
            userAddress = override.userAddress?.takeIf { it.isNotBlank() } ?: userAddress,
            selfAddress = override.selfAddress?.takeIf { it.isNotBlank() } ?: selfAddress,
            detailLevel = override.detailLevel ?: detailLevel,
            tone = override.tone ?: tone,
            emojiLevel = override.emojiLevel ?: emojiLevel,
        )
    }

    /** Sample line for settings preview (explicitly labeled as illustrative in UI). */
    fun illustrativePreview(): String {
        val capUser = userAddress.replaceFirstChar { it.uppercaseChar() }
        val capSelf = selfAddress.replaceFirstChar { it.uppercaseChar() }
        val greeting = when (tone) {
            PersonaTone.WARM -> "Chào $userAddress, $selfAddress đã nắm được việc $userAddress đang làm."
            PersonaTone.CASUAL -> "Ok $userAddress ơi, $selfAddress nhớ vụ này rồi nè."
            PersonaTone.FOCUSED -> "Chào $userAddress. $capSelf sẵn sàng xử lý yêu cầu tiếp theo."
        }
        val body = when (detailLevel) {
            DetailLevel.CONCISE -> " $capUser muốn bắt đầu từ bước nào trước?"
            DetailLevel.BALANCED -> " $capSelf có thể tóm tắt nhanh tình trạng hiện tại rồi cùng $userAddress chốt bước tiếp theo."
            DetailLevel.DETAILED -> " $capSelf sẽ liệt kê rõ các mốc đã hoàn thành, điểm còn vướng và đề xuất hai phương án kèm ưu nhược điểm để $userAddress chọn."
        }
        val emoji = when (emojiLevel) {
            EmojiLevel.NONE -> ""
            EmojiLevel.LOW -> " ✨"
            EmojiLevel.MODERATE -> " ✨🙂"
        }
        return greeting + body + emoji
    }

    companion object {
        const val CURRENT_VERSION = 1
        const val DEFAULT_USER_ADDRESS = "anh"
        const val DEFAULT_SELF_ADDRESS = "em"

        val PRONOUN_PRESETS: List<Pair<String, String>> = listOf(
            "em" to "anh",
            "em" to "chị",
            "tớ" to "cậu",
            "Yuna" to "bạn",
        )
    }
}

/** Optional per-conversation persona override without mutating global preferences. */
data class PersonaOverride(
    val userAddress: String? = null,
    val selfAddress: String? = null,
    val detailLevel: DetailLevel? = null,
    val tone: PersonaTone? = null,
    val emojiLevel: EmojiLevel? = null,
)
