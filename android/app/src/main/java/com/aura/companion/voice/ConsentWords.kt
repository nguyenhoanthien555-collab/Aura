package com.aura.companion.voice

/** Exact decisions only; a sentence mentioning sending is not approval. */
object ConsentWords {
    fun decision(text: String, sending: Boolean): Boolean? {
        val word = text.trim().lowercase(java.util.Locale.ROOT).trimEnd('.', '!', '?').trim()
        return when {
            word in setOf("hủy", "huỷ", "huy", "không", "khong", "không gửi", "khong gui") -> false
            sending && word in setOf("gửi", "gui") -> true
            !sending && word in setOf("đồng ý", "dong y") -> true
            else -> null
        }
    }
}
