package com.aura.companion.data

import com.aura.companion.data.remote.ApiFactory
import com.aura.companion.data.remote.ApiKeyRequestDto
import com.aura.companion.data.remote.ApiKeyResponseDto
import com.aura.companion.data.remote.AgentRunSnapshotDto
import com.aura.companion.data.remote.AgentStepRequestDto
import com.aura.companion.data.remote.AuraApi
import com.aura.companion.data.remote.ChatRequestDto
import com.aura.companion.data.remote.DevicePollRequestDto
import com.aura.companion.data.remote.DevicePollResponseDto
import com.aura.companion.data.remote.DeviceCapabilityStatusDto
import com.aura.companion.data.remote.DeviceCapabilityContextDto
import com.aura.companion.data.remote.DeviceResultAckDto
import com.aura.companion.data.remote.DeviceResultReportDto
import com.aura.companion.data.remote.DeviceResultSubmissionDto
import com.aura.companion.data.remote.DecisionDto
import com.aura.companion.data.remote.HealthDto
import com.aura.companion.data.remote.AutonomyLevelRequestDto
import com.aura.companion.data.remote.AutonomyLevelResponseDto
import com.aura.companion.data.remote.KillSwitchRequestDto
import com.aura.companion.data.remote.KillSwitchResponseDto
import com.aura.companion.data.remote.MindStateDto
import com.aura.companion.data.remote.TelemetryDto
import com.aura.companion.data.remote.NotificationDto
import com.aura.companion.data.remote.NotificationAcknowledgementDto
import com.aura.companion.data.remote.NotificationClaimDto
import com.aura.companion.data.remote.AuraStreamClient
import com.aura.companion.data.remote.ChatGPTWebViewBridge
import com.aura.companion.data.remote.DirectOpenAiClient
import com.aura.companion.data.remote.DirectWebPromptBuilder
import com.aura.companion.data.remote.GeminiWebViewBridge
import com.aura.companion.data.remote.ProviderTurnException
import com.aura.companion.data.remote.providerError
import com.aura.companion.data.remote.ProviderHealthDto
import com.aura.companion.data.remote.ProviderTestRequestDto
import com.aura.companion.data.remote.ProviderTestResponseDto
import com.aura.companion.data.remote.ProvidersResponseDto
import com.aura.companion.data.remote.ScreenRequestDto
import com.aura.companion.data.remote.SettingsPatchDto
import com.aura.companion.data.remote.SettingsPatchResponseDto
import com.aura.companion.data.remote.SettingsResetRequestDto
import com.aura.companion.data.remote.SettingsResetResponseDto
import com.aura.companion.data.remote.SettingsResponseDto
import com.aura.companion.data.remote.EntityCreateRequestDto
import com.aura.companion.data.remote.FactUpsertRequestDto
import com.aura.companion.data.remote.MemoryActionResponseDto
import com.aura.companion.data.remote.MemoryEpisodesResponseDto
import com.aura.companion.data.remote.MemoryFactsResponseDto
import com.aura.companion.data.remote.MemoryGraphDto
import com.aura.companion.data.remote.MemoryOverviewDto
import com.aura.companion.data.remote.PurgeMemoryRequestDto
import com.aura.companion.data.remote.RelationCreateRequestDto
import com.aura.companion.data.remote.StreamEvent
import com.aura.companion.BuildConfig
import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.ChatDestination
import com.aura.companion.data.chat.ChatTurn
import com.aura.companion.data.chat.ContextMemoryRef
import com.aura.companion.data.chat.ConversationStore
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.chat.PersonaOverride
import com.aura.companion.data.chat.PersonaPreferences
import com.aura.companion.data.chat.SessionStore
import com.aura.companion.data.chat.SharedContextBuilder
import com.aura.companion.data.chat.StoredMessage
import com.aura.companion.data.chat.Transcript
import com.aura.companion.data.chat.TranscriptStore
import com.aura.companion.data.chat.YunaReplyStylizer
import com.aura.companion.data.local.LocalLlmManager
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.data.settings.SettingsProvider
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import retrofit2.Response
import java.io.File
import java.io.IOException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference

/**
 * The app's single door to the Aura server.
 *
 * Everything above this line - ViewModels, Composables, the accessibility
 * service, the notification worker - talks to this. Nothing above this
 * line touches Retrofit, OkHttp, an HTTP status code or a `Response`.
 *
 * The repository also owns the session id, which is what makes a
 * conversation continuous: the server generates one on the first reply
 * and every later message carries it back.
 */
class AuraRepository(
    private val settings: SettingsProvider,
    private val session: SessionStore = SessionStore.None,
    private val localLlm: LocalLlmManager? = null,
    private val directWebChat: (suspend (
        prompt: String,
        sessionToken: String,
        image: Pair<String, String>?,
        onChunk: (String) -> Unit,
    ) -> Result<String>)? = null,
    private val directGeminiWebChat: (suspend (
        prompt: String,
        image: Pair<String, String>?,
        onChunk: (String) -> Unit,
    ) -> Result<String>)? = null,
    private val directOpenAiChat: (suspend (
        apiKey: String,
        model: String,
        userMessage: String,
        history: List<com.aura.companion.data.chat.StoredMessage>,
        onChunk: (String) -> Unit,
    ) -> Result<String>)? = null,
) {

    fun isLocalModelAvailable(): Boolean = localLlm?.isModelAvailable == true

    fun capabilities(): ModeCapabilities = capabilities(settings.current)

    private fun capabilities(current: AuraSettings): ModeCapabilities = ModeCapabilities.resolve(
        settings = current,
        localModelAvailable = isLocalModelAvailable(),
        accessibilityAutomationBuild = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION,
    )

    fun syncSessionFromStore() {
        _sessionId.set(
            runCatching { session.sessionId }.getOrNull()
        )
        ChatGPTWebViewBridge.reloadPage()
        GeminiWebViewBridge.resetThread()
    }

    fun cancelActiveDirectTurns() {
        ChatGPTWebViewBridge.cancelActiveTurn()
        GeminiWebViewBridge.cancelActiveTurn()
    }

    private val cached = AtomicReference<Pair<String, AuraApi>?>(null)

    private val streamClient = AuraStreamClient(settings)

    /**
     * The conversation the server knows about, restored if there is one.
     *
     * Defaults to [SessionStore.None], which remembers nothing - so a caller
     * that passes no store behaves exactly as this class did before §15, and
     * every existing test still describes real behaviour.
     *
     * Read defensively. A stored session id is a convenience for the next
     * launch, and a Keystore that has become unavailable must not stop the
     * app from starting a conversation now.
     */
    private val _sessionId = AtomicReference<String?>(
        try {
            session.sessionId
        } catch (error: Exception) {
            null
        }
    )

    val sessionId: String? get() = _sessionId.get()

    fun resetSession() {
        _sessionId.set(null)
        remember(null)
    }

    /**
     * The API for the currently configured URL.
     *
     * Rebuilt only when the URL changes. Retrofit fixes its base URL at
     * construction, and rebuilding per request would discard the
     * connection pool - which on a mobile link costs a full TLS handshake
     * every message.
     */
    internal fun api(): AuraApi? {

        val url = settings.current.serverUrl

        if (url.isBlank()) return null

        cached.get()?.let { (cachedUrl, api) ->
            if (cachedUrl == url) return api
        }

        return runCatching { ApiFactory.create(settings, url) }
            .onSuccess { cached.set(url to it) }
            .getOrNull()
    }

    // ------------------------------------------------------------------
    // Health
    // ------------------------------------------------------------------

    suspend fun health(): AuraResult<HealthDto> = call { it.health() }

    suspend fun morningBriefing(): AuraResult<com.aura.companion.data.remote.BriefingDto> =
        call { it.morningBriefing() }

    suspend fun telemetry(): AuraResult<TelemetryDto> = call { it.getTelemetry() }

    // ------------------------------------------------------------------
    // Mind & Autonomy (YUNA v2.2 yuna-transport)
    // ------------------------------------------------------------------

    suspend fun mindState(): AuraResult<MindStateDto> = call { it.mindState() }

    suspend fun setAutonomyLevel(level: String): AuraResult<AutonomyLevelResponseDto> =
        call { it.setAutonomyLevel(AutonomyLevelRequestDto(level = level)) }

    suspend fun setKillSwitch(
        active: Boolean,
        reason: String = if (active) "android_manual_stop" else "android_resume",
    ): AuraResult<KillSwitchResponseDto> = call {
        it.setKillSwitch(
            KillSwitchRequestDto(
                active = active,
                action = if (active) null else "reset",
                reason = reason,
            )
        )
    }

    // ------------------------------------------------------------------
    // Agent tool protocol
    // ------------------------------------------------------------------

    /** One round of the agent loop, driven by this device. */
    suspend fun agentStep(
        request: AgentStepRequestDto,
    ): AuraResult<AgentRunSnapshotDto> = call { it.agentStep(request) }

    /** The device gateway's queued invocations, if any. */
    suspend fun pollDeviceInvocations(
        deviceId: String,
        timeoutS: Double = 0.0,
        capabilities: Map<String, DeviceCapabilityStatusDto> = emptyMap(),
        deviceContext: DeviceCapabilityContextDto? = null,
    ): AuraResult<DevicePollResponseDto> =
        call { it.pollDeviceInvocations(DevicePollRequestDto(deviceId, timeoutS, capabilities, deviceContext)) }

    /** Structured reports for invocations this device executed. */
    suspend fun submitDeviceResults(
        deviceId: String,
        reports: List<DeviceResultReportDto>,
    ): AuraResult<DeviceResultAckDto> = call {
        it.submitDeviceResults(DeviceResultSubmissionDto(deviceId, reports))
    }

    // ------------------------------------------------------------------
    // Chat
    // ------------------------------------------------------------------

    private data class DirectTurnContext(
        val recentHistory: List<StoredMessage>,
        val summaryText: String?,
        val memories: List<ContextMemoryRef>,
        val persona: PersonaPreferences,
        val perChatOverride: PersonaOverride?,
    )

    internal fun captureChatDestination(): ChatDestination {
        val current = settings.current
        val store = session as? ConversationStore
        val conversation = store?.currentConversation()
        val id = if (conversation == null) _sessionId.get() else {
            store?.providerSessionFor(conversation.id, current.intelligenceMode)
        }
        return ChatDestination(current, conversation, id, capabilities(current))
    }

    private fun buildDirectTurnContext(turn: ChatTurn): DirectTurnContext {
        val convStore = session as? ConversationStore
        val activeConv = turn.destination.conversation
        val userMessage = turn.text
        val rawHistory = when {
            convStore != null && activeConv != null -> convStore.readMessages(activeConv.id)
            session is Transcript -> session.read().messages
            else -> emptyList()
        }
        val trimmedUser = userMessage.trim()
        val dedupedHistory = if (
            rawHistory.lastOrNull()?.author == Author.USER &&
            rawHistory.lastOrNull()?.text?.trim() == trimmedUser
        ) {
            rawHistory.dropLast(1)
        } else {
            rawHistory
        }
        val summaryText = if (convStore != null && activeConv != null && !activeConv.excludeFromMemory) {
            convStore.getWorkingSummary(activeConv.id)?.summaryText
        } else {
            null
        }
        val activeLocalMemories = if (convStore != null && activeConv != null && !activeConv.excludeFromMemory) {
            convStore.listMemories(includeDeleted = false)
        } else {
            emptyList()
        }
        val ambiguousProjects = if (activeLocalMemories.isNotEmpty()) {
            com.aura.companion.data.chat.MemoryCommandParser.detectAmbiguousProjectReference(
                userText = userMessage,
                activeMemories = activeLocalMemories,
            )
        } else {
            emptyList()
        }
        val memories = if (convStore != null && activeConv != null && !activeConv.excludeFromMemory) {
            val relevant = convStore.searchRelevantMemories(query = userMessage, conversationId = activeConv.id, limit = 8)
            val combined = (relevant + ambiguousProjects).distinctBy { it.id }.take(8)
            combined.map { item ->
                ContextMemoryRef(
                    id = item.id,
                    kind = item.kind.label,
                    label = item.label,
                    value = item.value,
                    revision = item.revision,
                    sourceConversationId = item.sourceConversationId,
                )
            }
        } else {
            emptyList()
        }
        val effectiveSummary = if (ambiguousProjects.size >= 2) {
            val projectList = ambiguousProjects.joinToString("; ") { it.value }
            val note = "Lưu ý: Người dùng có thể đang nhắc mơ hồ giữa nhiều dự án/công việc đang nhớ ($projectList). Hãy hỏi lại ngắn gọn để xác nhận trước khi suy đoán."
            listOfNotNull(summaryText?.takeIf { it.isNotBlank() }, note).joinToString("\n")
        } else {
            summaryText
        }
        return DirectTurnContext(
            recentHistory = dedupedHistory,
            summaryText = effectiveSummary,
            memories = memories,
            persona = turn.destination.settings.persona,
            perChatOverride = activeConv?.personaOverride,
        )
    }

    private suspend fun invokeDirectOpenAi(
        apiKey: String,
        model: String,
        message: String,
        turnContext: DirectTurnContext,
        image: Pair<String, String>?,
        onAttachmentReady: () -> Unit,
        onChunk: (String) -> Unit,
    ): Result<String> {
        val custom = directOpenAiChat
        if (custom != null) {
            return custom(apiKey, model, message, turnContext.recentHistory, onChunk)
        }
        return DirectOpenAiClient.streamChat(
            apiKey = apiKey,
            model = model,
            userMessage = message,
            history = turnContext.recentHistory,
            persona = turnContext.persona,
            perChatOverride = turnContext.perChatOverride,
            summaryText = turnContext.summaryText,
            memories = turnContext.memories,
            imageBase64 = image?.first,
            imageMimeType = image?.second ?: "image/jpeg",
            onRequestAccepted = { if (image != null) onAttachmentReady() },
            onChunk = onChunk,
        )
    }

suspend fun send(message: String, context: JsonObject = JsonObject(emptyMap())): AuraResult<ChatReply> =
        send(ChatTurn(captureChatDestination(), message, context))

    internal suspend fun send(turn: ChatTurn): AuraResult<ChatReply> {
        unsupportedImage(turn)?.let { return AuraResult.Failed(it) }
        val destination = turn.destination
        val current = destination.settings
        if (current.isOnDevice) {
            val manager = localLlm ?: return AuraResult.Failed(AuraError.Unavailable("Hãy nạp mô hình On-Device để gửi tin."))
            return manager.send(turn.text, destination.sessionId, turn.context).map { reply ->
                adopt(reply.sessionId, destination)
                reply
            }
        }
        if (current.isStandalone) {
            val sid = directSessionId(destination)
            return runDirectTurn(turn).map { reply ->
                adopt(sid, destination)
                ChatReply(sessionId = sid, reply = reply.text, messageId = UUID.randomUUID().toString())
            }
        }

        val metadata = buildMap<String, JsonElement> {
            put("client", JsonPrimitive("android"))
            destination.conversation?.id?.let { put("conversation_id", JsonPrimitive(it)) }
            putAll(SharedContextBuilder.personaMetadata(current.persona, destination.conversation?.personaOverride))
        }
        return call(chatSettings = current) {
            it.chat(
                ChatRequestDto(
                    sessionId = destination.sessionId,
                    message = turn.text,
                    context = turn.coreContext(),
                    metadata = JsonObject(metadata),
                )
            )
        }.map { dto ->
            adopt(dto.sessionId, destination)
            ChatReply(sessionId = dto.sessionId, reply = dto.reply, messageId = dto.messageId)
        }
    }

    private fun unsupportedImage(turn: ChatTurn): AuraError? {
        val caps = turn.destination.capabilities
        return if (turn.image != null && !caps.supportsImageInput) {
            AuraError.Unavailable(caps.unsupportedImageReason ?: "Chế độ ${caps.displayName} chưa hỗ trợ gửi ảnh.")
        } else {
            null
        }
    }

    private data class DirectAnswer(val text: String, val provider: String)

    private fun directSessionId(destination: ChatDestination): String =
        destination.sessionId?.takeIf { it.isNotBlank() } ?: "${destination.capabilities.modeId.replace('_', '-')}-session"

    private suspend fun runDirectTurn(
        turn: ChatTurn,
        onAttachmentReady: () -> Unit = {},
        onProviderChanged: (String) -> Unit = {},
        onChunk: (String) -> Unit = {},
    ): AuraResult<DirectAnswer> {
        val current = turn.destination.settings
        var mode = current.intelligenceMode
        return try {
            val context = buildDirectTurnContext(turn)
            val image = turn.image
            var sawContent = false
            val reply: String
            val provider: String
            if (current.isDirectOpenAi) {
                val model = current.directOpenAiModel.ifBlank { DirectOpenAiClient.DEFAULT_MODEL }
                val response = invokeDirectOpenAi(
                    apiKey = current.directOpenAiApiKey,
                    model = model,
                    message = turn.text,
                    turnContext = context,
                    image = image,
                    onAttachmentReady = onAttachmentReady,
                ) { delta ->
                    if (delta.isNotEmpty()) sawContent = true
                    onChunk(delta)
                }
                val failure = (response.exceptionOrNull() as? ProviderTurnException)?.error
                if (current.allowChatGptWebFallback && image == null && !sawContent && failure?.issue == ProviderIssue.QUOTA) {
                    mode = "direct_web"
                    onProviderChanged(mode)
                    reply = invokeWebTurn(turn, context, mode, onAttachmentReady, onChunk).getOrThrow()
                    provider = "chatgpt_web_fallback"
                } else {
                    reply = response.getOrThrow()
                    provider = "openai:$model"
                }
            } else {
                reply = invokeWebTurn(turn, context, mode, onAttachmentReady, onChunk).getOrThrow()
                provider = if (current.isDirectGeminiWeb) "gemini_web_direct" else "chatgpt_web_direct"
            }
            AuraResult.Ok(DirectAnswer(YunaReplyStylizer.clean(reply), provider))
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            AuraResult.Failed(directProviderError(mode, error))
        }
    }

    private suspend fun invokeWebTurn(
        turn: ChatTurn,
        context: DirectTurnContext,
        mode: String,
        onAttachmentReady: () -> Unit,
        onChunk: (String) -> Unit,
    ): Result<String> {
        val current = turn.destination.settings
        val caps = if (mode == current.intelligenceMode) turn.destination.capabilities else {
            capabilities(current.copy(intelligenceMode = mode))
        }
        val prompt = DirectWebPromptBuilder.build(
            userMessage = turn.text,
            recentMessages = context.recentHistory,
            maxHistoryTurns = caps.historyBudgetMessages,
            maxCharsPerTurn = caps.historyBudgetCharsPerMessage,
            persona = context.persona,
            perChatOverride = context.perChatOverride,
            summaryText = context.summaryText,
            memories = context.memories,
            totalCharBudget = caps.totalContextCharBudget,
        )
        val image = turn.image
        return if (mode == "direct_gemini_web") {
            directGeminiWebChat?.invoke(prompt, image, onChunk)
                ?: GeminiWebViewBridge.streamConversation(
                    prompt, image, onAttachmentReady, turn.destination.conversation?.id, onChunk,
                )
        } else {
            directWebChat?.invoke(prompt, current.chatgptSessionToken, image, onChunk)
                ?: ChatGPTWebViewBridge.streamConversation(
                    prompt = prompt,
                    sessionToken = current.chatgptSessionToken,
                    image = image,
                    onAttachmentReady = onAttachmentReady,
                    conversationId = turn.destination.conversation?.id,
                    onChunk = onChunk,
                )
        }
    }

    private fun directProviderError(mode: String, cause: Throwable): AuraError.Provider {
        val issue = when (cause.message?.substringBefore(':')) {
            "NEEDS_WEB_LOGIN", "NEEDS_GEMINI_LOGIN", "WEB_LOGIN" -> ProviderIssue.LOGIN
            "WEB_UPLOAD" -> ProviderIssue.UPLOAD
            "WEB_UPLOAD_TIMEOUT" -> ProviderIssue.UPLOAD_TIMEOUT
            "WEB_RATE_LIMIT" -> ProviderIssue.RATE_LIMIT
            "WEB_NETWORK" -> ProviderIssue.CONNECTION
            "WEB_TIMEOUT" -> ProviderIssue.TIMEOUT
            "WEB_INTERRUPTED" -> ProviderIssue.INTERRUPTED
            "WEB_PROTOCOL", "WEB_READ_AGAIN" -> ProviderIssue.PROTOCOL
            else -> null
        }
        return if (issue == null) providerError(mode, cause) else AuraError.Provider(mode, issue)
    }

    private fun streamDirectTurn(turn: ChatTurn): Flow<StreamEvent> = callbackFlow {
        val destination = turn.destination
        val sessionId = directSessionId(destination)
        val messageId = UUID.randomUUID().toString()
        val start = System.nanoTime()
        trySend(StreamEvent.Started(sessionId, messageId))

        val job = launch(Dispatchers.IO) {
            var firstChunk: Double? = null
            var chunks = 0
            try {
                when (val answer = runDirectTurn(
                    turn,
                    onAttachmentReady = { trySend(StreamEvent.AttachmentReady) },
                    onProviderChanged = { trySend(StreamEvent.ProviderChanged(it)) },
                    onChunk = { delta ->
                        if (firstChunk == null) firstChunk = (System.nanoTime() - start) / 1_000_000_000.0
                        trySend(StreamEvent.Chunk(delta, chunks++))
                    },
                )) {
                    is AuraResult.Ok -> {
                        adopt(sessionId, destination)
                        trySend(StreamEvent.Complete(
                            sessionId, messageId, chunks, (System.nanoTime() - start) / 1_000_000_000.0,
                            firstChunk, text = answer.value.text, provider = answer.value.provider,
                        ))
                    }
                    is AuraResult.Failed -> trySend(StreamEvent.Failed(answer.error))
                }
            } finally {
                close()
            }
        }
        awaitClose { job.cancel() }
    }

    fun stream(message: String, context: JsonObject = JsonObject(emptyMap())): Flow<StreamEvent> =
        stream(ChatTurn(captureChatDestination(), message, context))

    internal fun stream(turn: ChatTurn): Flow<StreamEvent> {
        unsupportedImage(turn)?.let { return flowOf(StreamEvent.Failed(it)) }
        val destination = turn.destination
        val current = destination.settings
        val response = when {
            current.isOnDevice -> {
                val manager = localLlm ?: return flowOf(
                    StreamEvent.Failed(AuraError.Unavailable("Hãy nạp mô hình On-Device để gửi tin."))
                )
                manager.stream(turn.text, destination.sessionId, turn.context)
            }
            current.isStandalone -> return streamDirectTurn(turn)
            else -> {
                val context = turn.coreContext()
                val enriched = if (context.containsKey("persona_version")) context else JsonObject(
                    context + SharedContextBuilder.personaMetadata(current.persona, destination.conversation?.personaOverride),
                )
                streamClient.stream(turn.text, destination.sessionId, enriched, current)
            }
        }
        return response.onEach { event ->
            if (event is StreamEvent.Complete) adopt(event.sessionId, destination)
        }
    }

    fun sendToolConsentResponse(requestId: String, approved: Boolean): Boolean =

        streamClient.sendToolConsentResponse(requestId, approved)



    /**

     * The one place a session id is written.
     *
     * REST used to set the field directly and only streaming came through
     * here, which was harmless while the id lived in memory alone. With a
     * store behind it a second writer is a second thing to forget, so both
     * paths now arrive here.
     */
    private fun adopt(sessionId: String, destination: ChatDestination) {
        if (sessionId.isBlank()) return
        val convStore = session as? ConversationStore
        val conversation = destination.conversation
        if (convStore != null && conversation != null) {
            val modeId = destination.capabilities.modeId
            if (convStore.conversations.value.none { it.id == conversation.id }) return
            convStore.bindProviderSession(conversation.id, modeId, sessionId)
            if (modeId == "cloud" && convStore.activeConversationId.value == conversation.id) {
                _sessionId.set(sessionId)
            }
            return
        }
        _sessionId.set(sessionId)
        remember(sessionId)
    }

    /**
     * Persist the session id, or fail quietly.
     *
     * Storing it is what makes a restored transcript the same conversation
     * the server remembers. Failing to store it costs continuity at the next
     * launch; letting the failure out would cost the message being sent now,
     * which the user is watching.
     */
    private fun remember(sessionId: String?) {
        try {
            session.remember(sessionId)
        } catch (error: Exception) {
            // Nothing loggable: the id is not secret, but a failure here is
            // not actionable by the person holding the phone either.
        }
    }

    // ------------------------------------------------------------------
    // Screen
    // ------------------------------------------------------------------

    suspend fun sendScreen(
        application: String,
        packageName: String,
        screenText: String,
        accessibility: Map<String, String> = emptyMap(),
    ): AuraResult<DecisionDto?> {

        val request = ScreenRequestDto(
            sessionId = _sessionId.get() ?: "",
            deviceId = settings.current.deviceId,
            application = application,
            packageName = packageName,
            screenText = screenText,
            accessibilityContext = accessibility
                .takeIf { it.isNotEmpty() }
                ?.let { context ->
                    JsonObject(context.mapValues { JsonPrimitive(it.value) })
                },
            timestamp = System.currentTimeMillis() / 1000.0,
        )

        return call { it.screen(request) }.map { it.decision }
    }

    suspend fun uploadScreenshot(
        file: File,
        application: String,
        packageName: String,
    ): AuraResult<Unit> {

        val mediaType = "image/jpeg".toMediaTypeOrNull()

        val part = MultipartBody.Part.createFormData(
            "screenshot",
            file.name,
            file.asRequestBody(mediaType),
        )

        fun field(value: String) = value.toRequestBody("text/plain".toMediaTypeOrNull())

        return call {
            it.uploadScreenshot(
                sessionId = field(_sessionId.get() ?: ""),
                deviceId = field(settings.current.deviceId),
                application = field(application),
                packageName = field(packageName),
                timestamp = field((System.currentTimeMillis() / 1000.0).toString()),
                screenshot = part,
            )
        }.map { }
    }

    // ------------------------------------------------------------------
    // Notifications
    // ------------------------------------------------------------------

    suspend fun collectNotifications(): AuraResult<List<NotificationDto>> =
        call { it.notifications(settings.current.deviceId) }
            .map { it.notifications }

    suspend fun claimNotifications(deviceId: String): AuraResult<List<NotificationDto>> {
        if (deviceId.isBlank()) {
            return call { it.notifications(deviceId) }.map { it.notifications }
        }
        return when (val result = call { it.claimNotifications(NotificationClaimDto(deviceId)) }) {
            is AuraResult.Ok -> {
                val notifications = result.value.notifications
                if (notifications.any { it.leaseToken.isNullOrBlank() }) {
                    AuraResult.Failed(AuraError.Incompatible("notification lease is missing"))
                } else {
                    AuraResult.Ok(notifications)
                }
            }
            is AuraResult.Failed -> if (result.error == AuraError.NotSupported) {
                call { it.notifications(deviceId) }.map { it.notifications }
            } else {
                result
            }
        }
    }

    suspend fun acknowledgeNotification(
        deviceId: String,
        notificationId: String,
        leaseToken: String,
    ): AuraResult<Unit> = when (
        val result = call {
            it.acknowledgeNotification(NotificationAcknowledgementDto(deviceId, notificationId, leaseToken))
        }
    ) {
        is AuraResult.Ok -> if (result.value.acknowledged) {
            AuraResult.Ok(Unit)
        } else {
            AuraResult.Failed(AuraError.Incompatible("notification acknowledgement was declined"))
        }
        is AuraResult.Failed -> result
    }

    // ------------------------------------------------------------------
    // Control Hub
    //
    // Every method here is a thin, typed wrapper. No caller above this
    // line builds a JSON body, and the one place that does - `patch` -
    // takes an already-validated map of dotted paths.
    // ------------------------------------------------------------------

    suspend fun loadSettings(): AuraResult<SettingsResponseDto> =
        call { it.settings() }

    /**
     * Change settings on the server.
     *
     * `changes` is keyed by the server's dotted paths ("proactive.enabled")
     * and nested here, because the server's allow-list is written in dotted
     * form and matching it exactly is what makes a rejection legible.
     *
     * All-or-nothing: a 422 means the server changed nothing, and the
     * message names which setting was wrong.
     */
    suspend fun patchSettings(
        changes: Map<String, JsonElement>,
    ): AuraResult<SettingsPatchResponseDto> {

        if (changes.isEmpty()) {
            return AuraResult.Failed(AuraError.Rejected("Nothing to change."))
        }

        return call { it.patchSettings(SettingsPatchDto(nest(changes))) }
    }

    suspend fun resetSettings(paths: List<String>? = null): AuraResult<SettingsResetResponseDto> =
        call { it.resetSettings(SettingsResetRequestDto(paths)) }

    suspend fun loadProviders(): AuraResult<ProvidersResponseDto> =
        call { it.providers() }

    suspend fun providerHealth(): AuraResult<ProviderHealthDto> =
        call { it.providerHealth() }

    suspend fun testProvider(
        provider: String,
        model: String? = null,
    ): AuraResult<ProviderTestResponseDto> =
        call { it.testProvider(ProviderTestRequestDto(provider, model)) }

    /**
     * Send an API key to the server.
     *
     * The key is a parameter and nothing else: it is not stored on the
     * device, not held in a field, and not logged. The server returns only
     * its mask.
     */
    suspend fun setProviderKey(provider: String, key: String): AuraResult<ApiKeyResponseDto> =
        call { it.setProviderKey(provider, ApiKeyRequestDto(key)) }

    suspend fun deleteProviderKey(provider: String): AuraResult<ApiKeyResponseDto> =
        call { it.deleteProviderKey(provider) }

    // ------------------------------------------------------------------
    // Memory & Entity Knowledge Graph
    // ------------------------------------------------------------------

    suspend fun getMemoryOverview(): AuraResult<MemoryOverviewDto> =
        call { it.memoryOverview() }

    suspend fun getMemoryFacts(
        category: String? = null,
        q: String? = null,
        limit: Int = 100,
    ): AuraResult<MemoryFactsResponseDto> =
        call { it.listFacts(category = category, q = q, limit = limit) }

    suspend fun upsertFact(
        key: String,
        value: String,
        category: String = "profile",
    ): AuraResult<MemoryActionResponseDto> =
        call { it.upsertFact(FactUpsertRequestDto(key = key, value = value, category = category)) }

    suspend fun deleteFact(key: String): AuraResult<MemoryActionResponseDto> =
        call { it.deleteFact(key) }

    suspend fun getMemoryGraph(
        q: String? = null,
        limit: Int = 100,
    ): AuraResult<MemoryGraphDto> =
        call { it.getGraph(q = q, limit = limit) }

    suspend fun createEntity(
        name: String,
        entityType: String = "CONCEPT",
        description: String = "",
    ): AuraResult<MemoryActionResponseDto> =
        call { it.createEntity(EntityCreateRequestDto(name = name, entityType = entityType, description = description)) }

    suspend fun deleteEntity(name: String): AuraResult<MemoryActionResponseDto> =
        call { it.deleteEntity(name) }

    suspend fun createRelation(
        source: String,
        relation: String,
        target: String,
        confidence: Double = 1.0,
    ): AuraResult<MemoryActionResponseDto> =
        call { it.createRelation(RelationCreateRequestDto(source = source, relation = relation, target = target, confidence = confidence)) }

    suspend fun deleteRelation(
        source: String,
        relation: String,
        target: String,
    ): AuraResult<MemoryActionResponseDto> =
        call { it.deleteRelation(source = source, relation = relation, target = target) }

    suspend fun getMemoryEpisodes(limit: Int = 50): AuraResult<MemoryEpisodesResponseDto> =
        call { it.listEpisodes(limit = limit) }

    suspend fun deleteEpisode(id: Int): AuraResult<MemoryActionResponseDto> =
        call { it.deleteEpisode(id) }

    suspend fun purgeMemory(target: String = "all", category: String? = null): AuraResult<MemoryActionResponseDto> =
        call { it.purgeMemories(PurgeMemoryRequestDto(target = target, category = category)) }

    // ------------------------------------------------------------------
    // The one place an HTTP failure becomes an AuraError
    // ------------------------------------------------------------------

    private suspend fun <T> call(
        chatSettings: AuraSettings? = null,
        block: suspend (AuraApi) -> Response<T>,
    ): AuraResult<T> = withContext(Dispatchers.IO) {

        val api = (if (chatSettings == null) api() else runCatching { ApiFactory.chatApi(chatSettings) }.getOrNull())
            ?: return@withContext AuraResult.Failed(AuraError.NotConfigured)

        try {
            val response = block(api)

            val body = response.body()

            if (response.isSuccessful && body != null) {
                return@withContext AuraResult.Ok(body)
            }

            // A 2xx with nothing in it. Retrofit hands back a null body for a
            // 204, and for a success whose content-length was zero - and the
            // old `else` branch turned that into "unexpected response (200)",
            // a sentence naming a success code as the failure. The route
            // answered; what it answered with is unusable.
            if (response.isSuccessful) {
                return@withContext AuraResult.Failed(
                    AuraError.Incompatible("empty body")
                )
            }

            AuraResult.Failed(
                when (response.code()) {
                    401 -> AuraError.Unauthorized
                    // Recognised, and still refused. A different instruction
                    // from "your token is wrong" - see AuraError.Forbidden.
                    403 -> AuraError.Forbidden
                    // The server validated the request and said no, in
                    // words written for this screen. See AuraError.Rejected.
                    422 -> rejection(response)
                    // The route is absent, not the server. A deployment
                    // older than this app answers chat and 404s the hub.
                    404, 405 -> AuraError.NotSupported
                    // Nothing is broken and nothing needs configuring.
                    429 -> AuraError.RateLimited
                    503 -> unavailableReason(response)
                    // A gateway that has no Aura behind it yet. On the
                    // free tiers this project targets, that is a container
                    // still starting rather than anything broken.
                    502, 504 -> AuraError.Waking
                    else -> AuraError.ServerFailure(response.code())
                }
            )

        } catch (cancelled: CancellationException) {
            throw cancelled

        } catch (e: SocketTimeoutException) {
            AuraResult.Failed(AuraError.Timeout)

        } catch (e: UnknownHostException) {
            AuraResult.Failed(AuraError.Offline)

        } catch (e: IOException) {
            // Covers a dropped socket mid-handover. Deliberately not
            // logged with its message: an IOException can name the host
            // and port it failed to reach.
            AuraResult.Failed(AuraError.Offline)

        } catch (e: SerializationException) {
            // The converter threw: the server answered, and this build cannot
            // read what it said. Caught *before* the generic clause because a
            // SerializationException is a RuntimeException, so it used to land
            // in `Unknown` - "something went wrong reaching Yuna" - about a
            // server that had been reached perfectly. Its message is dropped
            // rather than passed on: it quotes the JSON it choked on.
            AuraResult.Failed(AuraError.Incompatible("unreadable body"))

        } catch (e: Exception) {
            AuraResult.Failed(AuraError.Unknown())
        }
    }

    /**
     * Tell "Yuna says no" apart from "Yuna is not up yet".
     *
     * Both arrive as 503. Aura itself only ever sends one - the screen
     * endpoints, when observation is switched off server-side - and it
     * names itself in the body. A free-tier platform sends the other from
     * its own edge while the container starts, with no such marker.
     *
     * The distinction is worth a body read because the two lead the user
     * opposite ways: one means "turn it on in the server config", the
     * other means "wait ten seconds". The body is matched against and then
     * dropped; it is never shown, so nothing it contains reaches the UI.
     */
    private fun unavailableReason(response: Response<*>): AuraError {

        val body = runCatching { response.errorBody()?.string() }
            .getOrNull()
            .orEmpty()

        return if (SCREEN_DISABLED in body) {
            AuraError.Unavailable(
                "Screen observation is switched off on the Yuna server."
            )
        } else {
            AuraError.Waking
        }
    }

    /**
     * Pull the server's own explanation out of a 422.
     *
     * Two different shapes arrive with that code and only one of them is
     * worth showing. Aura's settings routes raise
     * `HTTPException(422, detail={"error": ..., "message": ...})`, and that
     * message is written for a person holding a phone. FastAPI's *own*
     * request validation also returns 422, but as a list of pydantic error
     * objects full of `loc`/`type`/`ctx` internals - useless on a phone and
     * the kind of thing that leaks implementation detail into the UI.
     *
     * So: an object with a `message` string is shown verbatim; anything
     * else becomes a generic refusal. Parsing is wrapped because an error
     * body is not guaranteed to be JSON at all.
     */
    private fun rejection(response: Response<*>): AuraError {

        val message = runCatching {

            val body = response.errorBody()?.string().orEmpty()

            val detail = ApiFactory.json
                .parseToJsonElement(body)
                .jsonObject["detail"]

            (detail as? JsonObject)
                ?.get("message")
                ?.jsonPrimitive
                ?.contentOrNull
                .orEmpty()

        }.getOrNull().orEmpty()

        return AuraError.Rejected(message)
    }

    /**
     * Turn dotted paths into the nested object the server merges.
     *
     * `{"llm.provider": "groq"}` becomes `{"llm": {"provider": "groq"}}`.
     * The server's `flatten()` would accept the dotted form directly, but
     * sending the nested shape keeps the request identical to what
     * `tests/test_settings_api.py` pins, so the contract the tests prove is
     * the contract the phone uses.
     */
    private fun nest(changes: Map<String, JsonElement>): JsonObject {

        val tree = mutableMapOf<String, Any>()

        for ((path, value) in changes) {

            val parts = path.split(".")

            var level = tree

            for (part in parts.dropLast(1)) {
                @Suppress("UNCHECKED_CAST")
                level = level.getOrPut(part) { mutableMapOf<String, Any>() }
                    as? MutableMap<String, Any>
                    // A caller asked for both "a.b" and "a.b.c". One has to
                    // lose; dropping the deeper write silently would be
                    // worse than the shallower one winning visibly.
                    ?: return JsonObject(emptyMap())
            }

            level[parts.last()] = value
        }

        return buildTree(tree)
    }

    @Suppress("UNCHECKED_CAST")
    private fun buildTree(level: Map<String, Any>): JsonObject =
        JsonObject(
            level.mapValues { (_, value) ->
                when (value) {
                    is JsonElement -> value
                    else -> buildTree(value as Map<String, Any>)
                }
            }
        )

    private companion object {
        const val SCREEN_DISABLED = "screen_disabled"
    }
}

data class ChatReply(
    val sessionId: String,
    val reply: String,
    val messageId: String,
)
