package com.aura.companion.data.chat

import com.aura.companion.data.settings.AuraSettings
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put

internal class ChatDestination(
    val settings: AuraSettings,
    val conversation: ConversationSummary?,
    val sessionId: String?,
    val capabilities: ModeCapabilities,
) {
    val attachmentDestination: String
        get() = if (capabilities.requiresServer) "${capabilities.modeId}:${settings.serverUrl}" else capabilities.modeId
}

internal class ChatTurn(
    val destination: ChatDestination,
    val text: String,
    val context: JsonObject,
    private val requestId: String? = null,
    private val messageId: String? = null,
    private val attachmentId: String? = null,
) {
    val image: Pair<String, String>? get() {
        val payload = (context["image"] as? JsonPrimitive)?.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }
            ?: return null
        val mime = (context["image_mime"] as? JsonPrimitive)?.contentOrNull?.trim()?.ifBlank { "image/jpeg" }
            ?: "image/jpeg"
        return payload to mime
    }

    fun coreContext(): JsonObject = buildJsonObject {
        context.forEach { (key, value) -> put(key, value) }
        destination.conversation?.id?.let { put("conversation_id", it) }
        requestId?.let {
            put("request_id", it)
            put("client_mode", destination.capabilities.modeId)
        }
        messageId?.let { put("client_msg_id", it) }
        attachmentId?.let { put("attachment_id", it) }
    }
}
