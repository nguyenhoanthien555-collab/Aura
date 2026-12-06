package com.aura.companion.ui.chat

import com.aura.companion.data.AuraError
import com.aura.companion.data.chat.ConversationSummary
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.chat.PersonaPreferences
import com.aura.companion.data.local.PhoneTelemetry
import com.aura.companion.data.remote.HostTelemetryDto
import com.aura.companion.data.settings.AuraSettings

/** Explicit turn lifecycle state surfaced honestly in the chat UI (Plan §4.4 & §6.1). */
enum class TurnPhase {
    IDLE,
    PREPARING,
    UPLOADING_IMAGE,
    WAITING_FIRST_CONTENT,
    STREAMING,
    COMPLETED,
    INTERRUPTED,
    CANCELLED,
    FAILED,
}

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
    val turnPhase: TurnPhase = TurnPhase.IDLE,
    val turnDestinationLabel: String? = null,
    val isAgentRunning: Boolean = false,
    val agentStatusText: String = "",
    val isInitialScanning: Boolean = false,
    val scanStatusText: String = "",
    val error: AuraError? = null,
    val isConfigured: Boolean = false,
    val hostTelemetry: HostTelemetryDto? = null,
    val phoneTelemetry: PhoneTelemetry? = null,
    /** Measured network ping in ms; 0 means not measured / local standalone (never fake 1ms). */
    val pingMs: Long = 0L,
    val lastTtftMs: Long? = null,
    val isSpeaking: Boolean = false,
    val isListening: Boolean = false,
    val speechRmsDb: Float = 0f,
    val partialVoiceText: String = "",
    val isTtsEnabled: Boolean = false,
    val isHandsFreeMode: Boolean = false,
    val attachedImageBase64: String? = null,
    val attachedImageBitmap: androidx.compose.ui.graphics.ImageBitmap? = null,
    val pendingToolConsent: ToolConsentState? = null,
    val activeLocalAction: com.aura.companion.data.actions.LocalActionProposal? = null,
    val isThinkingEnabled: Boolean = false,
    // Multi-conversation & capability state (Plan R1 / F6 / F7)
    val activeConversationId: String = "",
    val activeConversationTitle: String = ConversationSummary.DEFAULT_TITLE,
    val excludeFromMemory: Boolean = false,
    val conversations: List<ConversationSummary> = emptyList(),
    val capabilities: ModeCapabilities = ModeCapabilities.resolve(AuraSettings()),
    val persona: PersonaPreferences = PersonaPreferences(),
    val highlightedMessageId: String? = null,
    val infoNotice: String? = null,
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
     */
    val streaming: Boolean = false,
    /** True when the reply stopped mid-stream due to user cancel or network drop (F2-05). */
    val interrupted: Boolean = false,
    val reactions: Map<String, String> = emptyMap(),
    val verified: Boolean? = null,
    val imageBitmap: androidx.compose.ui.graphics.ImageBitmap? = null,
    val attachmentId: String? = null,
    val attachmentMissing: Boolean = false,
    val providerLabel: String? = null,
) {
    enum class Author { USER, AURA }
}

/**
 * What the connection banner says.
 */
sealed interface ConnectionState {
    data object Unknown : ConnectionState
    data object Connecting : ConnectionState
    data object WakingUp : ConnectionState
    data class OnDevice(val modelName: String = "Qwen2.5-1.5B Local") : ConnectionState
    data class Connected(val provider: String) : ConnectionState
    data class Unavailable(val reason: String) : ConnectionState
}
