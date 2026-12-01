package com.aura.companion.ui.chat

import com.aura.companion.data.AuraError
import com.aura.companion.data.local.PhoneTelemetry
import com.aura.companion.data.remote.HostTelemetryDto

/**
 * Everything the chat screen renders, in one immutable object.
 *
 * The screen is a pure function of this. There is no state hidden in a
 * Composable, which is what makes "the send button spun forever" a bug
 * you can reproduce from a data class rather than from a sequence of
 * taps.
 */
data class ChatUiState(
    val messages: List<ChatMessage> = emptyList(),
    val draft: String = "",
    val connection: ConnectionState = ConnectionState.Unknown,
    val isSending: Boolean = false,
    val isAgentRunning: Boolean = false,
    val agentStatusText: String = "",
    val isInitialScanning: Boolean = false,
    val scanStatusText: String = "",
    val error: AuraError? = null,
    val isConfigured: Boolean = false,
    val hostTelemetry: HostTelemetryDto? = null,
    val phoneTelemetry: PhoneTelemetry? = null,
    val pingMs: Long = 0L,
    val isSpeaking: Boolean = false,
    val isListening: Boolean = false,
    val speechRmsDb: Float = 0f,
    val isTtsEnabled: Boolean = false,
    val isHandsFreeMode: Boolean = false,
    val attachedImageBase64: String? = null,
    val attachedImageBitmap: androidx.compose.ui.graphics.ImageBitmap? = null,
    val pendingToolConsent: ToolConsentState? = null,
    val isThinkingEnabled: Boolean = false,
) {
    val canSend: Boolean
        get() = (draft.isNotBlank() || attachedImageBase64 != null) && !isSending && isConfigured
}

data class ToolConsentState(
    val requestId: String,
    val toolName: String,
    val toolDescription: String,
    val secondsRemaining: Int = 30,
    val requiresExplicitConfirmation: Boolean = false,
)

data class ChatMessage(
    val id: String,
    val text: String,
    val author: Author,
    val timestamp: Long = System.currentTimeMillis(),
    val failed: Boolean = false,
    /**
     * True while this reply is still arriving.
     *
     * Kept on the message rather than in [ChatUiState] because the screen
     * needs to know *which* bubble is growing - and once streaming exists,
     * "Yuna is typing" and "this specific reply is incomplete" are no
     * longer the same fact.
     */
    val streaming: Boolean = false,
    val reactions: Map<String, String> = emptyMap(),
    val verified: Boolean? = null,
    val imageBitmap: androidx.compose.ui.graphics.ImageBitmap? = null,
) {
    enum class Author { USER, AURA }
}

/**
 * What the connection banner says.
 *
 * `WakingUp` is its own state rather than a flavour of Connecting: on a
 * free tier the first request after an idle period takes tens of seconds,
 * and a user watching a spinner with no explanation assumes it is broken
 * and force-quits at about fifteen.
 */
sealed interface ConnectionState {
    data object Unknown : ConnectionState
    data object Connecting : ConnectionState
    data object WakingUp : ConnectionState
    data class OnDevice(val modelName: String = "Qwen2.5-1.5B Local") : ConnectionState
    data class Connected(val provider: String) : ConnectionState
    data class Unavailable(val reason: String) : ConnectionState
}
