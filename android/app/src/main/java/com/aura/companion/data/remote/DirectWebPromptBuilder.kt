package com.aura.companion.data.remote

import com.aura.companion.data.chat.ContextMemoryRef
import com.aura.companion.data.chat.PersonaOverride
import com.aura.companion.data.chat.PersonaPreferences
import com.aura.companion.data.chat.SharedContextBuilder
import com.aura.companion.data.chat.SharedContextSpec
import com.aura.companion.data.chat.StoredMessage

/**
 * Formats standalone user prompts for Direct ChatGPT/Gemini WebView modes
 * by delegating to [SharedContextBuilder] so persona preferences, local time,
 * memory items, working summary, and history budgets stay unified across modes.
 */
internal object DirectWebPromptBuilder {

    fun build(
        userMessage: String,
        recentMessages: List<StoredMessage> = emptyList(),
        nowMillis: Long = System.currentTimeMillis(),
        maxHistoryTurns: Int = 4,
        maxCharsPerTurn: Int = 240,
        persona: PersonaPreferences = PersonaPreferences(),
        perChatOverride: PersonaOverride? = null,
        summaryText: String? = null,
        memories: List<ContextMemoryRef> = emptyList(),
        totalCharBudget: Int = (maxHistoryTurns * maxCharsPerTurn) + 2_400,
    ): String = SharedContextBuilder.formatForWebAdapter(
        SharedContextSpec(
            userMessage = userMessage,
            recentMessages = recentMessages,
            summaryText = summaryText,
            memories = memories,
            persona = persona,
            perChatOverride = perChatOverride,
            maxHistoryMessages = maxHistoryTurns,
            maxCharsPerMessage = maxCharsPerTurn,
            totalCharBudget = totalCharBudget,
            nowMillis = nowMillis,
        )
    )
}
