package com.aura.companion.data.remote

import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.StoredMessage
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Formats standalone user prompts for Direct ChatGPT WebView mode so Yuna
 * keeps her Vietnamese companion personality and local time context without
 * requiring any Python/Rust backend server or API key.
 */
internal object DirectWebPromptBuilder {

    fun build(
        userMessage: String,
        recentMessages: List<StoredMessage> = emptyList(),
        nowMillis: Long = System.currentTimeMillis(),
        maxHistoryTurns: Int = 4,
        maxCharsPerTurn: Int = 240,
    ): String {
        val timeText = SimpleDateFormat("HH:mm 'ngày' dd/MM/yyyy", Locale("vi", "VN"))
            .format(Date(nowMillis))
        val trimmedHistory = recentMessages
            .filter { it.text.isNotBlank() && !it.failed }
            .takeLast(maxHistoryTurns)

        return buildString {
            append("[YUNA PERSONA · Bây giờ là ")
            append(timeText)
            append("]\n")
            append(
                "Hãy trả lời với tư cách Yuna — người bạn đồng hành AI thân thiện, tự nhiên, " +
                    "xưng hô linh hoạt và gần gũi bằng tiếng Việt, ngắn gọn và đi thẳng vào ý. " +
                    "Không tự nhận là mô hình ngôn ngữ chung chung."
            )
            if (trimmedHistory.isNotEmpty()) {
                append("\n\n[Ngữ cảnh gần đây]\n")
                trimmedHistory.forEach { msg ->
                    val speaker = if (msg.author == Author.USER) "Người dùng" else "Yuna"
                    append(speaker)
                    append(": ")
                    append(msg.text.trim().take(maxCharsPerTurn))
                    append('\n')
                }
            }
            append("\n[Tin nhắn mới]\n")
            append(userMessage.trim())
        }
    }
}
