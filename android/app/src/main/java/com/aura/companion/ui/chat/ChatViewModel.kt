package com.aura.companion.ui.chat

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.aura.companion.BuildConfig
import com.aura.companion.accessibility.AuraAccessibilityService
import com.aura.companion.accessibility.IntentRouter
import com.aura.companion.data.AuraError
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.AuraResult
import com.aura.companion.data.ProviderIssue
import com.aura.companion.data.chat.ConversationStore
import com.aura.companion.data.chat.ChatDestination
import com.aura.companion.data.chat.ChatTurn
import com.aura.companion.data.chat.ConversationSummary
import com.aura.companion.data.chat.DeleteConversationScope
import com.aura.companion.data.chat.ImageInputSupport
import com.aura.companion.data.chat.LocalMemoryItem
import com.aura.companion.data.chat.LocalMemorySyncState
import com.aura.companion.data.chat.MemoryCommandParser
import com.aura.companion.data.chat.MemoryCommandResult
import com.aura.companion.data.chat.MessageSearchHit
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.chat.Transcript
import com.aura.companion.data.chat.WorkingSummaryBuilder
import com.aura.companion.data.local.DeviceTelemetryProbe
import com.aura.companion.data.local.TurnLatencyMetrics
import com.aura.companion.data.local.TurnLatencyStage
import com.aura.companion.data.remote.ChatGPTWebClient
import com.aura.companion.data.remote.ChatGPTWebViewBridge
import com.aura.companion.data.remote.GeminiWebViewBridge
import com.aura.companion.data.remote.StreamEvent
import com.aura.companion.data.settings.SettingsProvider
import com.aura.companion.voice.AuraVoiceManager
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.util.UUID

/**
 * The chat screen's brain.
 *
 * Holds the conversation, drives the connection banner, and turns an
 * [AuraError] into something a person can act on. It never touches HTTP -
 * that is the repository's job - and it never formats a Composable.
 *
 * The one subtlety worth stating: a message the user typed is added to the
 * list *before* the request goes out, and marked `failed` if the request
 * fails. Dropping it on failure loses what they wrote, which on a mobile
 * link with intermittent signal is the difference between an app you trust
 * with a long message and one you don't.
 */
// Compiled once, not per streamed token (see streamReply's Chunk handler).
private val REACT_REGEX = "\\[REACT:\\s*([^\\]]+)\\]".toRegex()

class ChatViewModel(
    private val repository: AuraRepository,
    private val settings: SettingsProvider,
    private val transcript: Transcript = Transcript.None,
    private val isOnline: () -> Boolean = { true },
    private val context: Context? = null,
    private val voiceManager: AuraVoiceManager? = null,
    private val attachmentStore: com.aura.companion.data.chat.AttachmentStore? = null,
    private val localActionExecutor: com.aura.companion.data.actions.LocalActionExecutor? = null,
) : ViewModel() {

    private val actionExecutor: com.aura.companion.data.actions.LocalActionExecutor by lazy {
        localActionExecutor ?: com.aura.companion.data.actions.LocalActionExecutor(context = context)
    }

    private val conversationStore: ConversationStore? get() = transcript as? ConversationStore

    private val _state = MutableStateFlow(
        run {
            val activeConv = (transcript as? ConversationStore)?.currentConversation()
            ChatUiState(
                messages = restored(),
                isConfigured = settings.current.isConfigured,
                connection = ConnectionState.Unknown,
                isInitialScanning = settings.current.isConfigured,
                scanStatusText = if (settings.current.isConfigured) "Yuna đang kết nối & nhận diện hệ thống..." else "",
                activeConversationId = activeConv?.id.orEmpty(),
                activeConversationTitle = activeConv?.title ?: ConversationSummary.DEFAULT_TITLE,
                excludeFromMemory = activeConv?.excludeFromMemory == true,
                conversations = (transcript as? ConversationStore)?.conversations?.value.orEmpty(),
                capabilities = repository.capabilities(),
                persona = settings.current.persona,
            )
        }
    )
    val state: StateFlow<ChatUiState> = _state.asStateFlow()

    private var probe: Job? = null
    private var currentSendJob: Job? = null
    private var errorDismissJob: Job? = null
    private var infoDismissJob: Job? = null
    @Volatile private var activeTurnToken: String? = null

    private fun scheduleErrorAutoDismiss(delayMs: Long = 8000L) {
        errorDismissJob?.cancel()
        errorDismissJob = viewModelScope.launch {
            delay(delayMs)
            _state.update { it.copy(error = null) }
        }
    }

    private fun showInfoNotice(text: String, delayMs: Long = 4000L) {
        infoDismissJob?.cancel()
        _state.update { it.copy(infoNotice = text) }
        infoDismissJob = viewModelScope.launch {
            delay(delayMs)
            _state.update { it.copy(infoNotice = null) }
        }
    }

    fun dismissInfoNotice() {
        infoDismissJob?.cancel()
        _state.update { it.copy(infoNotice = null) }
    }

    fun toggleThinkingMode() {
        _state.update { it.copy(isThinkingEnabled = !it.isThinkingEnabled) }
    }

    fun cancelCurrentTurn() {
        activeTurnToken = null
        currentSendJob?.cancel()
        currentSendJob = null
        repository.cancelActiveDirectTurns()
        AuraAccessibilityService.stopAgentTask()
        voiceManager?.stopSpeaking()
        voiceManager?.stopListening()
        ChatGPTWebClient.cancelCurrentCall()
        _state.update { current ->
            val hadStreaming = current.messages.any { it.streaming }
            val unansweredImage = current.messages.lastOrNull()?.takeIf {
                current.isSending && !hadStreaming && it.author == ChatMessage.Author.USER &&
                    (it.attachmentId != null || it.imageBitmap != null)
            }
            current.copy(
                messages = current.messages.map {
                    when {
                        it.streaming -> it.copy(streaming = false, interrupted = true)
                        it.id == unansweredImage?.id -> it.copy(failed = true)
                        else -> it
                    }
                },
                isSending = false,
                turnPhase = if (hadStreaming || unansweredImage != null) TurnPhase.CANCELLED else TurnPhase.IDLE,
                turnDestinationLabel = null,
                isAgentRunning = false,
                isHandsFreeMode = false,
                agentStatusText = "",
            )
        }
    }

    /**
     * What the store already holds, so a launch does not rewrite it.
     *
     * Seeded with the restored conversation. Without this the collector's
     * first emission is whatever was just read, and every launch would
     * serialise and re-encrypt two hundred messages to store exactly what was
     * already there. `distinctUntilChanged` cannot see that, because the
     * first value it sees is by definition not a repeat.
     */
    private var kept: List<ChatMessage> = _state.value.messages

    init {
        viewModelScope.launch {
            settings.settings.collect { current ->
                _state.update {
                    it.copy(
                        isConfigured = current.isConfigured,
                        capabilities = repository.capabilities(),
                        persona = current.persona,
                    )
                }
            }
        }
        conversationStore?.let { store ->
            viewModelScope.launch {
                store.conversations.collect { list ->
                    val active = store.currentConversation()
                    _state.update {
                        it.copy(
                            conversations = list,
                            activeConversationId = active.id,
                            activeConversationTitle = active.title,
                            excludeFromMemory = active.excludeFromMemory,
                        )
                    }
                }
            }
        }
        keep()
        observeTranscript()
        checkConnection()

        if (voiceManager != null) {
            voiceManager.onSpeechDoneListener = {
                if (_state.value.isHandsFreeMode && !_state.value.isSending && !_state.value.isSpeaking) {
                    startHandsFreeListening()
                }
            }
            viewModelScope.launch {
                voiceManager.isSpeaking.collect { speaking ->
                    _state.update { it.copy(isSpeaking = speaking) }
                }
            }
            viewModelScope.launch {
                voiceManager.isListening.collect { listening ->
                    _state.update { it.copy(isListening = listening) }
                }
            }
            viewModelScope.launch {
                voiceManager.rmsDb
                    .map { ((it * 2f).toInt()) / 2f }
                    .distinctUntilChanged()
                    .collect { rms ->
                        _state.update { it.copy(speechRmsDb = rms) }
                    }
            }
        }

        viewModelScope.launch {
            while (isActive) {
                delay(20_000L)
                if (!settings.current.isStandalone &&
                    settings.current.isConfigured &&
                    isOnline() &&
                    _state.value.connection is ConnectionState.Connected
                ) {
                    refreshTelemetry()
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // History (§15)
    // ------------------------------------------------------------------

    /**
     * The conversation the last run left behind.
     *
     * In the initial state rather than loaded from `init`, so the first frame
     * the screen ever draws already has it. Loading a moment later would show
     * an empty conversation that filled in - which reads as a lost transcript
     * for exactly as long as anyone notices.
     *
     * A read that fails is an empty conversation and nothing more. An
     * exception here would be an app that will not open, and what the person
     * holding the phone can do about a Keystore that has become unavailable
     * is nothing.
     */
    private fun restored(): List<ChatMessage> = try {
        val raw = transcript.read().messages.map { it.rendered() }
        annotateAttachments(conversationStore?.currentConversation()?.id, raw)
    } catch (error: Exception) {
        emptyList()
    }

    private fun annotateAttachments(conversationId: String?, messages: List<ChatMessage>): List<ChatMessage> {
        val store = conversationStore ?: return messages
        val attStore = attachmentStore ?: return messages
        val convId = conversationId?.takeIf { it.isNotBlank() } ?: return messages
        val byMessageId = store.listAttachments(convId)
            .filter { !it.messageId.isNullOrBlank() }
            .associateBy { it.messageId!! }
        if (byMessageId.isEmpty()) return messages
        return messages.map { msg ->
            val rec = byMessageId[msg.id] ?: return@map msg
            val exists = attStore.existsOnDisk(rec)
            msg.copy(
                attachmentId = rec.id,
                attachmentMissing = !exists,
            )
        }
    }

    /**
     * Keep the store in step with the screen.
     *
     * One collector rather than a save at each of the five places a message
     * is added, because the five would become six and the sixth would be the
     * one that forgot.
     *
     * TWO THINGS IT WILL NOT WRITE
     * ----------------------------
     * *A reply that is still arriving.* Excluding it from the projection is
     * not only about the flag - it is what stops a save per token. A real
     * store rewrites its whole file on commit, so mirroring the screen
     * literally would mean a file write for every few characters Aura says.
     * With the growing bubble excluded the projection is constant for the
     * whole of a streamed reply, and the write happens once, when it settles.
     *
     * *Emptiness.* Every route to an empty screen other than
     * [newConversation] is a failure of some kind - most sharply a read that
     * threw, which leaves the screen empty while the file it could not read
     * is still there. Writing that back would destroy the transcript rather
     * than fail to load it, and §41 is explicit that existing data is not
     * ours to destroy. So emptiness is only ever stored on purpose, by
     * [newConversation] calling `clear`.
     */
    private fun keep() {
        viewModelScope.launch {
            state
                .map { current -> current.messages.filterNot { it.streaming } }
                .distinctUntilChanged()
                .collect { messages ->

                    if (messages.isEmpty() || messages == kept) return@collect

                    try {
                        transcript.write(messages.map { it.stored() })
                        kept = messages
                    } catch (error: Exception) {
                        // The conversation on screen is unaffected, and `kept`
                        // is left alone so the next change tries again. Losing
                        // the transcript at the next launch is bad; losing this
                        // turn to a failed write would be worse.
                    }
                }
        }
    }

    /**
     * Adopt changes another owner of this transcript made.
     *
     * The floating overlay runs its own [ChatViewModel] over the same
     * [com.aura.companion.data.chat.TranscriptStore] singleton. Each used to
     * read once at construction and never again, so a message sent in one
     * surface stayed invisible in the other until the app was relaunched.
     * Collecting the store's stream keeps them in step live.
     *
     * `drop(1)` skips the stream's initial value: it is the conversation this
     * ViewModel already restored into its first frame, and reacting to it
     * would either be a no-op or, when the last read failed, wrongly resurrect
     * a transcript we deliberately treated as empty. Only later emissions are
     * real external changes.
     *
     * Compared and adopted in the *persisted* shape ([stored]) because that is
     * the only shape both surfaces agree on: reactions and the `streaming`
     * flag are not stored, so a difference in only those is not an external
     * change and must not trigger adoption. A reply still arriving here is
     * kept on top of whatever the store now holds, and this surface's own
     * reactions are preserved by id. Setting [kept] to the adopted list stops
     * [keep] from writing it straight back.
     */
    private fun observeTranscript() {
        viewModelScope.launch {
            transcript.changes.drop(1).collect { stored ->

                val settled = _state.value.messages.filterNot { it.streaming }
                if (stored.messages == settled.map { it.stored() }) return@collect

                val existingById = _state.value.messages.associateBy { it.id }
                val adopted = stored.messages.map { sm ->
                    sm.rendered().copy(
                        reactions = existingById[sm.id]?.reactions ?: emptyMap()
                    )
                }
                val streaming = _state.value.messages.filter { it.streaming }

                kept = adopted
                _state.update { it.copy(messages = adopted + streaming) }
            }
        }
    }

    // ------------------------------------------------------------------
    // Input
    // ------------------------------------------------------------------

    fun onDraftChanged(text: String) {
        _state.update { it.copy(draft = text) }
    }

    fun dismissError() {
        errorDismissJob?.cancel()
        _state.update { it.copy(error = null) }
    }

    fun activateDirectWeb(extractedCookie: String?) {
        val writable = settings as? com.aura.companion.data.settings.DeviceSettings
        if (!extractedCookie.isNullOrBlank()) {
            writable?.setChatgptSessionToken(extractedCookie)
        }
        writable?.setIntelligenceMode("direct_web")
        dismissError()
        checkConnection()
    }

    fun activateDirectGeminiWeb() {
        val writable = settings as? com.aura.companion.data.settings.DeviceSettings
        writable?.setIntelligenceMode("direct_gemini_web")
        dismissError()
        checkConnection()
    }

    fun currentDirectOpenAiKey(): String = settings.current.directOpenAiApiKey

    fun currentDirectOpenAiModel(): String = settings.current.directOpenAiModel

    fun activateDirectOpenAi(apiKey: String, model: String) {
        val writable = settings as? com.aura.companion.data.settings.DeviceSettings
        writable?.setDirectOpenAiApiKey(apiKey)
        writable?.setDirectOpenAiModel(model)
        writable?.setIntelligenceMode("direct_openai")
        dismissError()
        checkConnection()
    }

    fun selectIntelligenceMode(mode: String) {
        val writable = settings as? com.aura.companion.data.settings.DeviceSettings
        writable?.setIntelligenceMode(mode)
        if (mode == "direct_gemini_web") {
            context?.let { GeminiWebViewBridge.initialize(it) }
        } else if (mode == "direct_web") {
            context?.let { ChatGPTWebViewBridge.initialize(it, settings.current.chatgptSessionToken) }
        }
        conversationStore?.updateLastMode(_state.value.activeConversationId, mode)
        dismissError()
        checkConnection()
    }

    /**
     * Start a fresh conversation.
     *
     * When backed by multi-conversation [ConversationStore], creates a new conversation
     * while preserving all previous conversations in history (Plan F6-01).
     * When backed by a legacy single-conversation [Transcript] (e.g. unit test doubles),
     * clears the active store to preserve backward compatibility.
     */
    fun newConversation(excludeFromMemory: Boolean = false) {
        if (_state.value.isSending) {
            cancelCurrentTurn()
        }
        val store = conversationStore
        if (store != null) {
            val created = store.createConversation(
                excludeFromMemory = excludeFromMemory,
                lastMode = settings.current.intelligenceMode,
            )
            repository.syncSessionFromStore()
            kept = emptyList()
            _state.update {
                it.copy(
                    messages = emptyList(),
                    error = null,
                    turnPhase = TurnPhase.IDLE,
                    activeConversationId = created.id,
                    activeConversationTitle = created.title,
                    excludeFromMemory = created.excludeFromMemory,
                    highlightedMessageId = null,
                )
            }
            return
        }

        repository.resetSession()

        try {
            transcript.clear()
            kept = emptyList()
        } catch (error: Exception) {
            // Nothing to do but carry on with a fresh screen.
        }

        _state.update { it.copy(messages = emptyList(), error = null, turnPhase = TurnPhase.IDLE) }
    }

    /**
     * Switches to an existing conversation, safely stopping any active stream while
     * preserving partial text in the previous conversation first (Plan §16.1).
     */
    fun switchConversation(conversationId: String, highlightMessageId: String? = null) {
        val store = conversationStore ?: return
        if (conversationId == _state.value.activeConversationId) {
            if (highlightMessageId != null) {
                _state.update { it.copy(highlightedMessageId = highlightMessageId) }
            }
            return
        }
        if (_state.value.isSending) {
            cancelCurrentTurn()
            // Flush settled/partial messages of previous conversation synchronously before switching
            val currentSettled = _state.value.messages.filterNot { it.streaming }
            if (currentSettled.isNotEmpty() && currentSettled != kept) {
                runCatching { store.write(currentSettled.map { it.stored() }) }
                kept = currentSettled
            }
        }
        if (!store.switchConversation(conversationId)) return
        repository.syncSessionFromStore()
        val restoredMessages = store.read().messages.map { it.rendered() }
        val active = store.currentConversation()
        kept = restoredMessages
        _state.update {
            it.copy(
                messages = restoredMessages,
                error = null,
                turnPhase = TurnPhase.IDLE,
                activeConversationId = active.id,
                activeConversationTitle = active.title,
                excludeFromMemory = active.excludeFromMemory,
                highlightedMessageId = highlightMessageId,
            )
        }
    }

    fun renameConversation(conversationId: String, newTitle: String) {
        conversationStore?.renameConversation(conversationId, newTitle)
    }

    fun setConversationPinned(conversationId: String, pinned: Boolean) {
        conversationStore?.setPinned(conversationId, pinned)
    }

    fun setConversationArchived(conversationId: String, archived: Boolean) {
        conversationStore?.setArchived(conversationId, archived)
    }

    fun togglePrivateMemoryMode() {
        val store = conversationStore ?: return
        val next = !_state.value.excludeFromMemory
        store.setExcludeFromMemory(_state.value.activeConversationId, next)
        _state.update { it.copy(excludeFromMemory = next) }
        showInfoNotice(
            if (next) "Đã bật chat riêng tư: nội dung cuộc trò chuyện này sẽ không tự động lưu vào trí nhớ dài hạn."
            else "Đã tắt chat riêng tư: cuộc trò chuyện này có thể sử dụng trí nhớ dài hạn."
        )
    }

    fun deleteConversation(
        conversationId: String,
        scope: DeleteConversationScope = DeleteConversationScope.LOCAL_HISTORY_ONLY,
    ) {
        val store = conversationStore ?: return
        if (conversationId == _state.value.activeConversationId && _state.value.isSending) {
            cancelCurrentTurn()
        }
        val removedAttachments = if (scope == DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS) {
            store.deleteAttachments(conversationId)
        } else {
            emptyList()
        }
        if (removedAttachments.isNotEmpty() || scope == DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS) {
            attachmentStore?.deleteConversationFiles(conversationId, removedAttachments)
        }
        store.deleteConversation(conversationId, scope)
        repository.syncSessionFromStore()
        val restoredMessages = store.read().messages.map { it.rendered() }
        val active = store.currentConversation()
        kept = restoredMessages
        _state.update {
            it.copy(
                messages = restoredMessages,
                activeConversationId = active.id,
                activeConversationTitle = active.title,
                excludeFromMemory = active.excludeFromMemory,
                highlightedMessageId = null,
            )
        }
    }

    fun searchConversationHistory(query: String, includeArchived: Boolean = false): List<MessageSearchHit> =
        conversationStore?.searchMessages(query, includeArchived = includeArchived, limit = 50).orEmpty()

    fun clearHighlightedMessage() {
        _state.update { it.copy(highlightedMessageId = null) }
    }

    // ------------------------------------------------------------------
    // Cross-conversation memory & working summary (Plan F1)
    // ------------------------------------------------------------------

    /**
     * Explicit message-level "Nhớ điều này" action (Plan F1-03 / F1-04).
     * Strictly accepts only non-failed USER messages and blocks secrets or private chats.
     */
    fun rememberMessage(message: ChatMessage) {
        val store = conversationStore ?: return
        if (message.author != ChatMessage.Author.USER || message.failed || message.text.isBlank()) {
            return
        }
        val activeConv = store.currentConversation()
        if (activeConv.excludeFromMemory || _state.value.excludeFromMemory) {
            showInfoNotice("Cuộc trò chuyện riêng tư đang bật nên Yuna không lưu vào trí nhớ dài hạn.")
            return
        }
        if (MemoryCommandParser.isSensitive(message.text)) {
            showInfoNotice("Yuna không lưu mật khẩu, mã OTP, khóa API hoặc thông tin nhạy cảm vào trí nhớ.")
            return
        }
        val built = MemoryCommandParser.buildNaturalItem(
            text = message.text,
            sourceConversationId = activeConv.id,
            sourceMessageId = message.id,
        ) ?: return

        viewModelScope.launch {
            val saved = persistAndOptionallySyncMemory(store, built)
            val scopeLabel = if (saved.syncState == LocalMemorySyncState.SYNCED) {
                "Đã lưu & đồng bộ máy chủ"
            } else {
                "Đã lưu trên máy"
            }
            showInfoNotice("$scopeLabel: ${saved.value.take(70)}")
        }
    }

    private suspend fun handleExplicitMemoryCommand(messageText: String, messageId: String) {
        val store = conversationStore ?: return
        val parsed = MemoryCommandParser.parse(messageText)
        if (parsed is MemoryCommandResult.None || parsed is MemoryCommandResult.IgnoredHypothetical) {
            return
        }

        if (parsed is MemoryCommandResult.RejectedSensitive) {
            showInfoNotice(parsed.reason)
            return
        }

        val activeConv = store.currentConversation()
        if (activeConv.excludeFromMemory || _state.value.excludeFromMemory) {
            showInfoNotice("Cuộc trò chuyện riêng tư đang bật nên Yuna không lưu hay sửa trí nhớ dài hạn.")
            return
        }

        when (parsed) {
            is MemoryCommandResult.Remember -> {
                val existing = store.listMemories(includeDeleted = false)
                val matched = MemoryCommandParser.findMatchingMemory(
                    existing = existing,
                    keySlug = parsed.keySlug,
                    targetHint = parsed.value,
                    kind = parsed.kind,
                )
                val item = LocalMemoryItem(
                    id = matched?.id ?: UUID.randomUUID().toString(),
                    kind = parsed.kind,
                    keySlug = matched?.keySlug ?: parsed.keySlug,
                    label = matched?.label ?: parsed.label,
                    value = parsed.value,
                    confidence = parsed.confidence,
                    sourceConversationId = activeConv.id,
                    sourceMessageId = messageId,
                    revision = (matched?.revision ?: 0) + 1,
                    syncState = LocalMemorySyncState.LOCAL_ONLY,
                )
                val saved = persistAndOptionallySyncMemory(store, item)
                val scope = if (saved.syncState == LocalMemorySyncState.SYNCED) "Đã nhớ & đồng bộ máy chủ" else "Đã nhớ trên máy"
                showInfoNotice("$scope: ${saved.value.take(70)}")
            }

            is MemoryCommandResult.Update -> {
                val existing = store.listMemories(includeDeleted = false)
                val matched = MemoryCommandParser.findMatchingMemory(
                    existing = existing,
                    keySlug = parsed.keySlug,
                    targetHint = "${parsed.targetHint} ${parsed.newValue}",
                    kind = parsed.kind,
                )
                val item = LocalMemoryItem(
                    id = matched?.id ?: UUID.randomUUID().toString(),
                    kind = matched?.kind ?: parsed.kind,
                    keySlug = matched?.keySlug ?: parsed.keySlug,
                    label = matched?.label ?: parsed.label,
                    value = parsed.newValue,
                    sourceConversationId = activeConv.id,
                    sourceMessageId = messageId,
                    revision = (matched?.revision ?: 0) + 1,
                    syncState = LocalMemorySyncState.LOCAL_ONLY,
                )
                val saved = persistAndOptionallySyncMemory(store, item)
                // Invalidate working summary if it referenced the superseded value
                matched?.value?.let { oldVal -> invalidateSummaryIfContains(store, activeConv.id, listOf(oldVal)) }
                val scope = if (saved.syncState == LocalMemorySyncState.SYNCED) "Đã cập nhật & đồng bộ máy chủ" else "Đã cập nhật trí nhớ trên máy"
                showInfoNotice("$scope: ${saved.value.take(70)}")
            }

            is MemoryCommandResult.Forget -> {
                val existing = store.listMemories(includeDeleted = false)
                val targets = MemoryCommandParser.findMemoriesToForget(existing, parsed.targetHint)
                if (targets.isEmpty()) {
                    showInfoNotice("Không tìm thấy ghi nhớ khớp với \"${parsed.targetHint}\" trên máy.")
                    return
                }
                var remoteSynced = false
                for (target in targets) {
                    store.forgetMemory(target.id)
                    if (!settings.current.isStandalone && settings.current.isConfigured) {
                        val remoteRes = repository.deleteFact(target.keySlug)
                        if (remoteRes is AuraResult.Ok) remoteSynced = true
                    }
                }
                invalidateSummaryIfContains(
                    store = store,
                    conversationId = activeConv.id,
                    terms = targets.flatMap { listOf(it.value, it.label) } + parsed.targetHint,
                )
                val scope = if (remoteSynced) "Đã quên trên máy và đồng bộ máy chủ" else "Đã quên khỏi trí nhớ trên máy"
                showInfoNotice("$scope (${targets.size} mục).")
            }

            else -> Unit
        }
    }

    private suspend fun persistAndOptionallySyncMemory(
        store: ConversationStore,
        candidate: LocalMemoryItem,
    ): LocalMemoryItem {
        val localSaved = store.upsertMemory(candidate.copy(syncState = LocalMemorySyncState.LOCAL_ONLY))
        if (!settings.current.isStandalone && settings.current.isConfigured) {
            val remote = repository.upsertFact(
                key = localSaved.keySlug,
                value = localSaved.value,
                category = localSaved.kind.stored,
            )
            if (remote is AuraResult.Ok) {
                return store.upsertMemory(localSaved.copy(syncState = LocalMemorySyncState.SYNCED))
            }
        }
        return localSaved
    }

    private fun invalidateSummaryIfContains(
        store: ConversationStore,
        conversationId: String,
        terms: List<String>,
    ) {
        val summary = store.getWorkingSummary(conversationId) ?: return
        val messages = store.readMessages(conversationId)
        if (WorkingSummaryBuilder.isStale(summary, messages, forgottenTerms = terms)) {
            store.invalidateWorkingSummary(conversationId)
        }
    }

    private fun refreshWorkingSummaryIfNeeded() {
        val store = conversationStore ?: return
        val active = store.currentConversation()
        if (active.excludeFromMemory || _state.value.excludeFromMemory) return
        val settledStored = _state.value.messages
            .filter { !it.streaming && !it.failed && it.text.isNotBlank() }
            .map { it.stored() }
        val existing = store.getWorkingSummary(active.id)
        val updated = WorkingSummaryBuilder.buildIfNeeded(
            conversationId = active.id,
            messages = settledStored,
            existing = existing,
        )
        if (updated != null) {
            runCatching { store.saveWorkingSummary(updated) }
        }
    }

    // ------------------------------------------------------------------
    // Connection
    // ------------------------------------------------------------------

    /**
     * Probe the server and update the banner.
     *
     * The "waking up" state is time-based rather than error-based: a
     * suspended free-tier service accepts the TCP connection immediately
     * and then holds the request open while the container starts, so
     * nothing fails - it just takes a long time. After four seconds
     * without an answer we say so, because a silent spinner reads as a
     * broken app.
     */
    fun checkConnection() {

        val current = settings.current

        if (current.isOnDevice) {
            probe?.cancel()
            val phone = context?.let { DeviceTelemetryProbe.sample(it, 0L) }
            val ready = repository.isLocalModelAvailable()
            _state.update {
                it.copy(
                    connection = if (ready) {
                        ConnectionState.Connected("on-device · Aura-VL-2B")
                    } else {
                        ConnectionState.Unavailable("Chưa nạp file .gguf")
                    },
                    phoneTelemetry = phone,
                    pingMs = 0L,
                    capabilities = repository.capabilities(),
                    isInitialScanning = false,
                    scanStatusText = "",
                    error = if (it.messages.any { message -> message.failed }) it.error else null,
                )
            }
            return
        }

        if (current.isDirectOpenAi) {
            probe?.cancel()
            val phone = context?.let { DeviceTelemetryProbe.sample(it, 0L) }
            if (current.directOpenAiApiKey.isBlank()) {
                _state.update {
                    it.copy(
                        connection = ConnectionState.Unavailable("Chưa nhập OpenAI API Key"),
                        phoneTelemetry = phone,
                        pingMs = 0L,
                        capabilities = repository.capabilities(),
                        isInitialScanning = false,
                        scanStatusText = "",
                    )
                }
                return
            }
            if (!isOnline()) {
                _state.update {
                    it.copy(
                        connection = ConnectionState.Unavailable("Offline"),
                        phoneTelemetry = phone,
                        pingMs = 0L,
                        capabilities = repository.capabilities(),
                        isInitialScanning = false,
                        scanStatusText = "",
                    )
                }
                return
            }
            _state.update {
                it.copy(
                    connection = ConnectionState.Connected("OpenAI · ${current.directOpenAiModel}"),
                    phoneTelemetry = phone,
                    pingMs = 0L,
                    capabilities = repository.capabilities(),
                    isInitialScanning = false,
                    scanStatusText = "",
                    error = if (it.messages.any { message -> message.failed }) it.error else null,
                )
            }
            return
        }

        if (current.isDirectGeminiWeb) {
            probe?.cancel()
            context?.let { com.aura.companion.data.remote.GeminiWebViewBridge.initialize(it) }
            val phone = context?.let { DeviceTelemetryProbe.sample(it, 0L) }
            if (!isOnline()) {
                _state.update {
                    it.copy(
                        connection = ConnectionState.Unavailable("Offline"),
                        phoneTelemetry = phone,
                        pingMs = 0L,
                        capabilities = repository.capabilities(),
                        isInitialScanning = false,
                        scanStatusText = "",
                    )
                }
                return
            }
            _state.update {
                it.copy(
                    connection = ConnectionState.Connected("Gemini Web · 1M"),
                    phoneTelemetry = phone,
                    pingMs = 0L,
                    capabilities = repository.capabilities(),
                    isInitialScanning = false,
                    scanStatusText = "",
                    error = if (it.messages.any { message -> message.failed }) it.error else null,
                )
            }
            return
        }

        if (current.isDirectWeb) {
            probe?.cancel()
            context?.let { ChatGPTWebViewBridge.initialize(it, current.chatgptSessionToken) }
            val phone = context?.let { DeviceTelemetryProbe.sample(it, 0L) }
            if (!isOnline()) {
                _state.update {
                    it.copy(
                        connection = ConnectionState.Unavailable("Offline"),
                        phoneTelemetry = phone,
                        pingMs = 0L,
                        capabilities = repository.capabilities(),
                        isInitialScanning = false,
                        scanStatusText = "",
                    )
                }
                return
            }
            _state.update {
                it.copy(
                    connection = ConnectionState.Connected("chatgpt-web · 0 server"),
                    phoneTelemetry = phone,
                    pingMs = 0L,
                    capabilities = repository.capabilities(),
                    isInitialScanning = false,
                    scanStatusText = "",
                    error = if (it.messages.any { message -> message.failed }) it.error else null,
                )
            }
            return
        }

        if (!current.isConfigured) {
            _state.update {
                it.copy(
                    connection = ConnectionState.Unavailable("Not configured"),
                    isInitialScanning = false,
                    scanStatusText = "",
                )
            }
            return
        }

        if (!isOnline()) {
            _state.update {
                it.copy(
                    connection = ConnectionState.Unavailable("Offline"),
                    isInitialScanning = false,
                    scanStatusText = "",
                )
            }
            return
        }

        probe?.cancel()

        probe = viewModelScope.launch {

            val isFirstScan = _state.value.isInitialScanning || _state.value.connection == ConnectionState.Unknown
            _state.update {
                it.copy(
                    connection = ConnectionState.Connecting,
                    isInitialScanning = isFirstScan,
                    scanStatusText = if (isFirstScan) "Yuna đang kết nối & nhận diện hệ thống..." else it.scanStatusText,
                )
            }

            val slowNotice = launch {
                delay(WAKE_NOTICE_MS)
                if (isActive) {
                    _state.update { it.copy(connection = ConnectionState.WakingUp) }
                }
            }

            val start = System.currentTimeMillis()
            when (val telemResult = repository.telemetry()) {
                is AuraResult.Ok -> {
                    slowNotice.cancel()
                    val ping = (System.currentTimeMillis() - start).coerceAtLeast(1L)
                    val phone = context?.let { DeviceTelemetryProbe.sample(it, ping) }
                    val auraDto = telemResult.value.aura
                    val hostDto = telemResult.value.host
                    val providerName = auraDto.llmProvider.ifBlank { "aura" }
                    _state.update {
                        it.copy(
                            connection = ConnectionState.Connected(providerName),
                            hostTelemetry = hostDto,
                            phoneTelemetry = phone,
                            pingMs = ping,
                            isInitialScanning = false,
                            scanStatusText = "",
                            error = if (it.messages.any { message -> message.failed }) it.error else null,
                        )
                    }
                }
                is AuraResult.Failed -> {
                    when (val result = repository.health()) {
                        is AuraResult.Ok -> {
                            slowNotice.cancel()
                            val ping = (System.currentTimeMillis() - start).coerceAtLeast(1L)
                            val phone = context?.let { DeviceTelemetryProbe.sample(it, ping) }
                            _state.update {
                                it.copy(
                                    connection = ConnectionState.Connected(
                                        result.value.runtime["llm_provider"] ?: "aura"
                                    ),
                                    phoneTelemetry = phone,
                                    pingMs = ping,
                                    isInitialScanning = false,
                                    scanStatusText = "",
                                    error = if (it.messages.any { message -> message.failed }) it.error else null,
                                )
                            }
                        }
                        is AuraResult.Failed -> {
                            slowNotice.cancel()
                            _state.update {
                                it.copy(
                                    connection = ConnectionState.Unavailable(
                                        result.error.userMessage
                                    ),
                                    isInitialScanning = false,
                                    scanStatusText = "",
                                    error = if (
                                        result.error is AuraError.Unauthorized ||
                                        result.error is AuraError.Forbidden
                                    ) {
                                        result.error
                                    } else {
                                        it.error
                                    },
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    /**
     * Poll telemetry in real-time to update Host PC and Phone hardware metrics.
     */
    fun refreshTelemetry() {
        if (settings.current.isStandalone) {
            context?.let { ctx ->
                val phone = DeviceTelemetryProbe.sample(ctx, _state.value.pingMs)
                _state.update { it.copy(phoneTelemetry = phone) }
            }
            return
        }
        viewModelScope.launch {
            val start = System.currentTimeMillis()
            when (val telem = repository.telemetry()) {
                is AuraResult.Ok -> {
                    val ping = (System.currentTimeMillis() - start).coerceAtLeast(1L)
                    val phone = context?.let { DeviceTelemetryProbe.sample(it, ping) }
                    _state.update {
                        it.copy(
                            hostTelemetry = telem.value.host,
                            phoneTelemetry = phone,
                            pingMs = ping,
                        )
                    }
                }
                is AuraResult.Failed -> {
                    context?.let { ctx ->
                        val phone = DeviceTelemetryProbe.sample(ctx, _state.value.pingMs)
                        _state.update { it.copy(phoneTelemetry = phone) }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Sending
    // ------------------------------------------------------------------

    fun react(messageId: String, emoji: String) {
        // Optimistically update the UI
        _state.update { current ->
            val updatedMessages = current.messages.map { msg ->
                if (msg.id == messageId) {
                    val newReactions = msg.reactions.toMutableMap()
                    newReactions["user"] = emoji // For now, simple user reaction override
                    msg.copy(reactions = newReactions)
                } else {
                    msg
                }
            }
            current.copy(messages = updatedMessages)
        }
        
        // TODO: Call backend to persist reaction
    }

    fun attachImage(bitmap: androidx.compose.ui.graphics.ImageBitmap, base64: String) {
        _state.update {
            it.copy(
                attachedImageBitmap = bitmap,
                attachedImageBase64 = base64,
            )
        }
    }

    fun clearAttachment() {
        _state.update {
            it.copy(
                attachedImageBitmap = null,
                attachedImageBase64 = null,
            )
        }
    }

    fun send() = send(retrying = null)

    private fun send(retrying: ChatMessage?, branchPrefix: List<ChatMessage>? = null) {
        val sendStartedNanos = System.nanoTime()
        val text = _state.value.draft.trim()
        val attachedImageB64 = _state.value.attachedImageBase64
        val attachedImageBmp = _state.value.attachedImageBitmap

        if ((text.isEmpty() && attachedImageB64 == null) || _state.value.isSending) return

        val destination = repository.captureChatDestination()
        if (!destination.settings.isConfigured) {
            _state.update { it.copy(error = AuraError.NotConfigured) }
            return
        }

        if (!destination.settings.isOnDevice && !isOnline()) {
            _state.update {
                it.copy(
                    error = AuraError.Offline,
                    connection = ConnectionState.Unavailable("Offline"),
                )
            }
            return
        }

        // Capability gate for image attachments BEFORE sending (Plan F4-03 / I04):
        // Never silently strip an image; preserve BOTH draft and attachment so the user can switch mode.
        val caps = destination.capabilities
        if (attachedImageB64 != null && !caps.supportsImageInput) {
            _state.update {
                it.copy(
                    capabilities = caps,
                    error = AuraError.Unavailable(
                        caps.unsupportedImageReason
                            ?: "Chế độ ${caps.displayName} chưa hỗ trợ gửi ảnh. Bạn có thể chuyển sang OpenAI API hoặc Server Core — tin nhắn và ảnh vẫn được giữ nguyên."
                    ),
                )
            }
            return
        }

        val messageText = if (text.isNotBlank()) text else "Phân tích và cho tôi biết về hình ảnh này."

        val outgoingId = retrying?.id ?: UUID.randomUUID().toString()
        val activeConvId = _state.value.activeConversationId
        if (destination.conversation != null && destination.conversation.id != activeConvId) {
            _state.update { it.copy(error = AuraError.Unavailable("Cuộc trò chuyện vừa thay đổi. Hãy kiểm tra tin nhắn trước khi gửi.")) }
            return
        }
        val savedAttachmentId = retrying?.attachmentId ?: if (attachedImageB64 != null && activeConvId.isNotBlank()) {
            attachmentStore?.saveBase64Image(
                conversationId = activeConvId,
                messageId = outgoingId,
                base64Jpeg = attachedImageB64,
                store = conversationStore,
                destinationKey = destination.attachmentDestination,
            )?.id
        } else {
            null
        }
        if (attachedImageB64 != null && attachmentStore != null && activeConvId.isNotBlank() && savedAttachmentId == null) {
            _state.update { it.copy(error = AuraError.Unavailable("Không thể lưu ảnh đính kèm. Vui lòng kiểm tra bộ nhớ trên máy và thử lại.")) }
            return
        }

        val outgoing = ChatMessage(
            id = outgoingId,
            text = messageText,
            author = ChatMessage.Author.USER,
            imageBitmap = attachedImageBmp,
            attachmentId = savedAttachmentId,
        )

        val turnToken = UUID.randomUUID().toString()
        activeTurnToken = turnToken
        if (branchPrefix != null) {
            conversationStore?.invalidateWorkingSummary(activeConvId)
            conversationStore?.write(branchPrefix.map { it.stored() })
            kept = branchPrefix
        }
        conversationStore?.updateLastMode(activeConvId, caps.modeId)

        _state.update {
            val previous = branchPrefix ?: if (retrying == null) it.messages else it.messages.filterNot { item -> item.id == retrying.id }
            it.copy(
                messages = previous + outgoing,
                draft = "",
                attachedImageBase64 = null,
                attachedImageBitmap = null,
                isSending = true,
                turnPhase = if (attachedImageB64 != null) TurnPhase.UPLOADING_IMAGE else TurnPhase.PREPARING,
                turnDestinationLabel = caps.dataDestinationLabel,
                activeLocalAction = if (branchPrefix != null) null else it.activeLocalAction,
                error = null,
                highlightedMessageId = null,
            )
        }

        currentSendJob?.cancel()
        currentSendJob = viewModelScope.launch {

            // Apply explicit local memory commands ("Nhớ giúp anh...", "Sửa lại...", "Quên...")
            // before sending so the turn & future conversations share consistent memory state (Plan F1).
            handleExplicitMemoryCommand(messageText, outgoing.id)

            // Structured on-device action planner (Plan F5 / A01–A06):
            // Never auto-executes free-form Web DOM text; prepares a fingerprint-bound card
            // for explicit user confirmation or disambiguation.
            if (attachedImageB64 == null) {
                val installedApps = if (localActionExecutor != null || context != null) {
                    actionExecutor.queryLaunchableApps()
                } else {
                    emptyList()
                }
                val planned = com.aura.companion.data.actions.LocalActionPlanner.plan(
                    rawInput = messageText,
                    installedApps = installedApps,
                    accessibilityAutomationAvailable = BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION,
                )
                if (planned != null) {
                    val replyText = when (planned.status) {
                        com.aura.companion.data.actions.ActionTaskStatus.AWAITING_CONFIRMATION ->
                            "Em đã chuẩn bị sẵn thao tác **${planned.title}** (${planned.summary}). Bạn bấm **Xác nhận thực hiện** bên dưới để em chạy nhé."
                        com.aura.companion.data.actions.ActionTaskStatus.NEEDS_INPUT ->
                            planned.summary
                        else ->
                            planned.resultDetail ?: planned.summary
                    }
                    _state.update { current ->
                        current.copy(
                            messages = current.messages + ChatMessage(
                                id = UUID.randomUUID().toString(),
                                text = replyText,
                                author = ChatMessage.Author.AURA,
                            ),
                            activeLocalAction = planned,
                            isSending = false,
                            turnPhase = TurnPhase.COMPLETED,
                        )
                    }
                    return@launch
                }
            }

            // Only a message that actually asks for something to happen
            // on the phone goes into the agent loop. Deciding this needs
            // a server round-trip, so it happens here rather than in
            // `send` itself, which is not suspending.
            if (attachedImageB64 == null) {
                val deviceAction = wantsDeviceAction(messageText, outgoing.id, destination)
                    ?: return@launch
                if (deviceAction && startAgentTask(messageText)) return@launch
            }

            val slowNotice = launch {
                delay(WAKE_NOTICE_MS)
                if (isActive) {
                    _state.update { it.copy(connection = ConnectionState.WakingUp) }
                }
            }

            // Follow-up image reference within active conversation/branch (Plan F4-05 / I06):
            // Web composers use their own thread context. Their uploads require an explicit attachment or retry.
            val store = conversationStore
            val attStore = attachmentStore
            val allowsLocalImageRecall = caps.imageInput == ImageInputSupport.SUPPORTED
            val reference = if (attachedImageB64 == null && allowsLocalImageRecall && store != null && attStore != null) {
                attStore.resolveFollowUpAttachment(messageText, activeConvId, store, destination.attachmentDestination)
            } else {
                null
            }
            val referredImage = reference?.let { attStore?.readAttachmentBase64(it) }
            if (referredImage != null) showInfoNotice("Đã tham chiếu lại ảnh gần nhất trong cuộc trò chuyện này.")

            // The phone knows which app is in front of the owner; the
            // server does not unless this message says so. Built once per
            // turn and used by whichever transport answers.
            val turn = ChatTurn(
                destination, messageText, conversationContext(attachedImageB64 ?: referredImage),
                requestId = turnToken, messageId = outgoing.id,
                attachmentId = savedAttachmentId ?: reference?.id?.takeIf { referredImage != null },
            )
            val streamed = streamReply(turn, slowNotice, outgoing.id, sendStartedNanos)

            // Falling back rather than reporting a failure: a proxy that
            // will not carry a WebSocket is a deployment property, not
            // something the person typing can fix. REST answers the same
            // question with the same session, so the conversation
            // continues and the only visible difference is that the reply
            // arrives whole instead of growing.
            if (!streamed) {
                sendOverRest(outgoing.id, turn, slowNotice, sendStartedNanos)
            }
        }
    }

    /**
     * What this phone can tell the server about the screen, per message.
     *
     * Two halves, both honest:
     *
     *  - `app`: the foreground package/label/activity from the
     *    accessibility layer. This is metadata, not observation - it rides
     *    with a message the owner deliberately sent, and answers "app gì
     *    vậy?" without any pixels. Screen *text* still travels only
     *    through [com.aura.companion.screen.ScreenObservationService]
     *    behind its own switch; nothing here becomes a second, ungated
     *    copy of that stream.
     *
     *  - `screen_note`: one sentence, written on the phone, about what
     *    this phone's screen pipeline cannot do right now - quoted by the
     *    server verbatim rather than re-derived. When pixels flow, there
     *    is no note: absence of bad news means there is no bad news.
     *
     * Empty when the accessibility service is not connected, so an older
     * or un-permissioned install sends exactly what it always sent.
     */
    private fun conversationContext(attachedImageB64: String? = null): JsonObject {

        val entries = mutableMapOf<String, JsonElement>()

        val app = AuraAccessibilityService.currentForegroundApp()
        if (app != null) {
            entries["app"] = JsonObject(
                buildMap {
                    put("package", JsonPrimitive(app.packageName))
                    if (app.label.isNotBlank()) put("label", JsonPrimitive(app.label))
                    app.activity?.takeIf { it.isNotBlank() }?.let {
                        put("activity", JsonPrimitive(it))
                    }
                }
            )
        }

        screenNote()?.let { entries["screen_note"] = JsonPrimitive(it) }

        if (attachedImageB64 != null) {
            entries["image"] = JsonPrimitive(attachedImageB64)
            entries["image_mime"] = JsonPrimitive("image/jpeg")
        }

        entries["is_thinking_enabled"] = JsonPrimitive(_state.value.isThinkingEnabled)

        return JsonObject(entries)
    }

    /**
     * Why "look at my screen" cannot mean pixels right now, or nothing.
     *
     * Mirrors the gates [com.aura.companion.screen.ScreenshotUploader]
     * applies, in the same order, so the sentence the server quotes is
     * the reason the uploader would have given.
     */
    private fun screenNote(): String? = when {
        !settings.current.screenObservationEnabled ->
            "Screen observation is switched off on this phone, so Yuna " +
                "cannot read what is on screen beyond the foreground app."
        !settings.current.uploadScreenshots ->
            "Screenshot upload is switched off on this phone, so Yuna " +
                "cannot see the screen's pixels."
        else -> null
    }

    /**
     * Should this message drive the phone rather than be answered?
     *
     * False whenever there is no accessibility service to drive it, and
     * false whenever the routing question itself could not be answered.
     * A probe that fails means the server is unreachable, and the normal
     * path reports that honestly - starting a device loop against a
     * server the loop is about to need would fail later and less
     * clearly.
     */
    private suspend fun wantsDeviceAction(text: String, outgoingId: String, destination: ChatDestination): Boolean? {

        if (destination.settings.isStandalone) return false
        if (!BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION || !AuraAccessibilityService.isEnabled()) return false

        // When using ChatGPT Web Phone Egress Tunnel, tool actions are executed inline during conversation streaming
        if (destination.settings.allowChatGptWebFallback && destination.settings.chatgptSessionToken.isNotBlank()) return false

        return when (val result = repository.send(ChatTurn(destination, text, IntentRouter.PROBE_CONTEXT))) {
            is AuraResult.Ok -> IntentRouter.isAction(result.value.reply)
            is AuraResult.Failed -> {
                if (result.error is AuraError.RateLimited || result.error is AuraError.Unauthorized) {
                    _state.update { current ->
                        current.copy(
                            messages = current.messages.map {
                                if (it.id == outgoingId) it.copy(failed = true) else it
                            },
                            isSending = false,
                            error = result.error,
                        )
                    }
                    null
                } else {
                    false
                }
            }
        }
    }

    /**
     * Hand the request to the accessibility agent.
     *
     * False if the service went away between the check and here - it can
     * be switched off in Settings mid-turn - in which case the caller
     * falls through to the conversational path and the user gets an
     * answer instead of silence.
     */
    private fun startAgentTask(text: String): Boolean {
        if (!BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION) return false
        return AuraAccessibilityService.startAgentTask(text) { finalReply ->
            _state.update { current ->
                current.copy(
                    messages = current.messages + ChatMessage(
                        id = UUID.randomUUID().toString(),
                        text = finalReply,
                        author = ChatMessage.Author.AURA,
                    ),
                    isSending = false,
                )
            }
        }
    }

    /**
     * Stream the reply, returning false if the socket never delivered one.
     *
     * False means "nothing usable arrived" - the socket failed before any
     * text did. Once a chunk has been rendered the turn belongs to
     * streaming, so a failure after that is reported rather than retried:
     * re-sending would ask the model the same question twice and show the
     * user two answers.
     */
    private suspend fun streamReply(
        turn: ChatTurn,
        slowNotice: Job,
        outgoingId: String,
        sendStartedNanos: Long,
    ): Boolean {

        val messageId = UUID.randomUUID().toString()
        val turnToken = activeTurnToken
        var reply = ""
        var reacted = false
        var completedCleanly = false
        var failure: StreamEvent.Failed? = null
        val speechSegmenter = com.aura.companion.voice.SpeechSegmenter()
        var streamedSentenceCount = 0
        val speechTurnKey = turnToken ?: messageId

        val sentVia = turn.destination.capabilities
        var timingMode = sentVia.modeId
        var uploadMeasured = false
        var firstContentMeasured = false
        val hasImage = turn.image != null
        fun measure(stage: TurnLatencyStage): Long {
            val elapsed = System.nanoTime() - sendStartedNanos
            TurnLatencyMetrics.local.record(timingMode, stage, elapsed)
            return elapsed / 1_000_000L
        }
        fun uploadReady() {
            if (!uploadMeasured) {
                measure(TurnLatencyStage.IMAGE_READY)
                uploadMeasured = true
            }
            _state.update { it.copy(turnPhase = TurnPhase.WAITING_FIRST_CONTENT) }
        }
        if (hasImage) {
            _state.update { it.copy(turnPhase = TurnPhase.UPLOADING_IMAGE) }
        }
        repository.stream(turn).collect { event ->
            if (turnToken != null && activeTurnToken != turnToken) return@collect

            when (event) {

                is StreamEvent.Started -> {
                    slowNotice.cancel()
                    if (hasImage && sentVia.requiresServer) {
                        uploadReady()
                    } else if (!hasImage) {
                        _state.update { it.copy(turnPhase = TurnPhase.WAITING_FIRST_CONTENT) }
                    }
                }

                StreamEvent.AttachmentReady -> uploadReady()

                is StreamEvent.ProviderChanged -> {
                    timingMode = event.modeId
                    val target = ModeCapabilities.resolve(turn.destination.settings.copy(intelligenceMode = event.modeId))
                    _state.update { it.copy(turnDestinationLabel = target.dataDestinationLabel) }
                }

                is StreamEvent.Reaction -> {
                    _state.update { current ->
                        current.copy(
                            messages = current.messages.map {
                                if (it.id == outgoingId) {
                                    val newReactions = it.reactions.toMutableMap()
                                    newReactions["aura"] = event.emoji
                                    it.copy(reactions = newReactions)
                                } else it
                            }
                        )
                    }
                }

                is StreamEvent.Chunk -> {

                    val first = reply.isEmpty()

                    reply += event.text

                    // Parse fallback REACT tag for models that don't tool-call well.
                    // Cheap substring guard first so we don't run the (hoisted) regex
                    // over the whole accumulated reply on every single streamed token.
                    val match = if (!reacted && reply.contains("[REACT")) REACT_REGEX.find(reply) else null
                    if (match != null) {
                        val emoji = match.groupValues[1].trim()
                        reply = reply.replace(match.value, "").trim()
                        reacted = true
                        
                        _state.update { current ->
                            current.copy(
                                messages = current.messages.map {
                                    if (it.id == outgoingId) {
                                        val newReactions = it.reactions.toMutableMap()
                                        newReactions["aura"] = emoji
                                        it.copy(reactions = newReactions)
                                    } else it
                                }
                            )
                        }
                    }

                    if (reply.isNotEmpty()) {
                        if (_state.value.isTtsEnabled && voiceManager != null) {
                            val readySentences = speechSegmenter.pushDelta(event.text)
                            for (sentence in readySentences) {
                                runCatching { voiceManager?.enqueueSentence(sentence, speechTurnKey) }
                                streamedSentenceCount++
                            }
                        }
                        val ttftMs = if (firstContentMeasured) null else {
                            firstContentMeasured = true
                            measure(TurnLatencyStage.FIRST_CONTENT)
                        }
                        _state.update { current ->
                            current.copy(
                                turnPhase = TurnPhase.STREAMING,
                                lastTtftMs = ttftMs ?: current.lastTtftMs,
                                messages = if (first && !current.messages.any { it.id == messageId }) {
                                    current.messages + ChatMessage(
                                        id = messageId,
                                        author = ChatMessage.Author.AURA,
                                        text = reply,
                                        streaming = true,
                                    )
                                } else {
                                    current.messages.map {
                                        if (it.id == messageId) it.copy(text = reply) else it
                                    }
                                },
                                connection = ConnectionState.Connected(
                                    (current.connection as? ConnectionState.Connected)?.provider ?: "aura"
                                )
                            )
                        }
                    } else if (reacted) {
                        // If all we got was a reaction, clear out the empty bubble if it was created
                        _state.update { current ->
                            current.copy(messages = current.messages.filter { it.id != messageId })
                        }
                    }
                }

                is StreamEvent.ToolConsentRequest -> {
                    startToolConsentCountdown(event.requestId, event.toolName, event.toolDescription, event.requiresExplicitConfirmation)
                }

                is StreamEvent.Complete -> {
                    completedCleanly = true
                    if (!firstContentMeasured && !event.text.isNullOrBlank()) measure(TurnLatencyStage.FIRST_CONTENT)
                    measure(TurnLatencyStage.COMPLETED)
                    val isVerified = event.verifier?.let { v ->
                        val dec = (v["decision"] as? JsonPrimitive)?.content
                        dec == "pass" || dec == "repair"
                    } ?: false

                    val finalText = event.text?.takeIf { t -> t.isNotBlank() } ?: reply
                    if (_state.value.isTtsEnabled && finalText.isNotBlank() && voiceManager != null) {
                        if (streamedSentenceCount > 0) {
                            val tail = speechSegmenter.flush()
                            for (sentence in tail) {
                                runCatching { voiceManager?.enqueueSentence(sentence, speechTurnKey) }
                            }
                        } else {
                            runCatching { voiceManager?.speak(finalText) }
                        }
                    }

                    val reportedProvider = event.provider?.takeIf { it.isNotBlank() }
                    _state.update { current ->
                        val updatedMessages = if (current.messages.any { it.id == messageId }) {
                            current.messages.map {
                                if (it.id == messageId) {
                                    it.copy(
                                        text = finalText,
                                        streaming = false,
                                        interrupted = false,
                                        verified = if (isVerified) true else null,
                                        providerLabel = reportedProvider ?: it.providerLabel,
                                    )
                                } else it
                            }
                        } else if (finalText.isNotBlank()) {
                            current.messages + ChatMessage(
                                id = messageId,
                                author = ChatMessage.Author.AURA,
                                text = finalText,
                                streaming = false,
                                verified = if (isVerified) true else null,
                                providerLabel = reportedProvider,
                            )
                        } else {
                            current.messages
                        }
                        current.copy(
                            messages = updatedMessages,
                            connection = if (reportedProvider != null) {
                                ConnectionState.Connected(reportedProvider)
                            } else current.connection,
                            isSending = false,
                            turnPhase = TurnPhase.COMPLETED,
                            pendingToolConsent = null,
                        )
                    }
                    refreshWorkingSummaryIfNeeded()
                }

                is StreamEvent.Failed -> {
                    failure = event
                }
            }
        }

        slowNotice.cancel()
        if (turnToken != activeTurnToken) return true

        // Nothing arrived and no reaction was processed: let the caller try the REST path only for server-backed cloud mode.
        if (!completedCleanly && reply.isEmpty() && !reacted) {
            if (sentVia.requiresServer && failure?.canRetryAsRest == true) return false
            val error = failure?.error ?: AuraError.Provider(sentVia.modeId, ProviderIssue.INTERRUPTED)
            _state.update { current ->
                current.copy(
                    messages = current.messages.map { if (it.id == outgoingId) it.copy(failed = true) else it },
                    isSending = false,
                    turnPhase = TurnPhase.FAILED,
                    error = error,
                )
            }
            if (error is AuraError.RateLimited || (error as? AuraError.Provider)?.issue == ProviderIssue.RATE_LIMIT) {
                scheduleErrorAutoDismiss()
            }
            return true
        }

        // Text arrived, so this turn is streaming's to finish. Settle the
        // bubble here rather than only in the Complete branch: a socket can
        // close without a terminal frame - a proxy timing out mid-reply
        // does exactly that - and a `streaming` flag left set is the send
        // button spinning forever with no way back.
        //
        // Any failure after the first chunk is reported, not retried.
        // Re-asking would put the same question to the model twice and show
        // the user two answers to it.
        val error = failure?.error
        val interrupted = !completedCleanly && (error != null || reply.isNotEmpty())

        _state.update { current ->
            current.copy(
                messages = current.messages.map {
                    if (it.id == messageId) {
                        it.copy(
                            streaming = false,
                            interrupted = interrupted || it.interrupted,
                        )
                    } else it
                },
                isSending = false,
                turnPhase = when {
                    completedCleanly -> TurnPhase.COMPLETED
                    interrupted -> TurnPhase.INTERRUPTED
                    error != null -> TurnPhase.FAILED
                    else -> current.turnPhase
                },
                error = error ?: current.error,
            )
        }

        return true
    }

    private suspend fun sendOverRest(
        outgoingId: String,
        turn: ChatTurn,
        slowNotice: Job,
        sendStartedNanos: Long,
    ) {
        val token = activeTurnToken
        val result = repository.send(turn)
        if (token != activeTurnToken) return
        when (result) {

            is AuraResult.Ok -> {
                slowNotice.cancel()
                val elapsed = System.nanoTime() - sendStartedNanos
                val mode = turn.destination.capabilities.modeId
                if (result.value.reply.isNotBlank()) TurnLatencyMetrics.local.record(mode, TurnLatencyStage.FIRST_CONTENT, elapsed)
                TurnLatencyMetrics.local.record(mode, TurnLatencyStage.COMPLETED, elapsed)
                if (_state.value.isTtsEnabled && result.value.reply.isNotBlank()) {
                    voiceManager?.speak(result.value.reply)
                }
                _state.update { current ->
                    current.copy(
                        messages = current.messages + ChatMessage(
                            id = result.value.messageId,
                            text = result.value.reply,
                            author = ChatMessage.Author.AURA,
                        ),
                        isSending = false,
                        turnPhase = TurnPhase.COMPLETED,
                        connection = ConnectionState.Connected(
                            (current.connection as? ConnectionState.Connected)
                                ?.provider ?: "aura"
                        ),
                    )
                }
                refreshWorkingSummaryIfNeeded()
            }

            is AuraResult.Failed -> {
                slowNotice.cancel()
                _state.update { current ->
                    current.copy(
                        messages = current.messages.map { message ->
                            if (message.id == outgoingId) {
                                message.copy(failed = true)
                            } else {
                                message
                            }
                        },
                        isSending = false,
                        turnPhase = TurnPhase.FAILED,
                        error = result.error,
                        connection = ConnectionState.Unavailable(
                            result.error.userMessage
                        ),
                    )
                }
                if (result.error is AuraError.RateLimited) {
                    scheduleErrorAutoDismiss()
                }
            }
        }
    }

    /**
     * Retry a message that failed, without making the user retype it.
     */
    fun retry(messageId: String) {
        if (_state.value.isSending) return
        val failed = _state.value.messages.firstOrNull {
            it.id == messageId && it.failed && it.author == ChatMessage.Author.USER
        } ?: return
        if (restoreDraftForRetry(failed)) send(retrying = failed)
    }

    private fun restoreDraftForRetry(message: ChatMessage): Boolean {
        val id = message.attachmentId
        val record = id?.let { conversationStore?.getAttachment(it) }?.takeIf {
            it.conversationId == _state.value.activeConversationId && it.messageId == message.id &&
                it.status != com.aura.companion.data.chat.LocalAttachmentRecord.STATUS_DELETED
        }
        val base64 = record?.let { attachmentStore?.readAttachmentBase64(it) }
        if (base64 == null && (id != null || message.imageBitmap != null)) {
            _state.update { it.copy(error = AuraError.Unavailable("Ảnh đính kèm không còn trên máy. Vui lòng chọn lại ảnh trước khi gửi.")) }
            return false
        }
        _state.update { current ->
            current.copy(
                draft = message.text,
                attachedImageBase64 = base64,
                attachedImageBitmap = message.imageBitmap,
                error = null,
            )
        }
        return true
    }

    /**
     * Continues an interrupted assistant reply without re-asking the full question from scratch
     * (Plan F2-05 / R03).
     */
    fun continueInterruptedMessage(messageId: String) {
        if (_state.value.isSending) return
        val target = _state.value.messages.firstOrNull {
            it.id == messageId && it.author == ChatMessage.Author.AURA && it.interrupted
        } ?: return
        val tailSnippet = target.text.trim().takeLast(120)
        _state.update {
            it.copy(
                draft = "Hãy viết tiếp ngay sau đoạn: \"$tailSnippet\"",
                error = null,
            )
        }
        send()
    }

    /**
     * Retries the user prompt immediately preceding an interrupted assistant reply (Plan F2-05).
     */
    fun retryInterruptedMessage(messageId: String) {
        if (_state.value.isSending) return
        val list = _state.value.messages
        val idx = list.indexOfFirst { it.id == messageId && it.author == ChatMessage.Author.AURA }
        if (idx <= 0) return
        val precedingUser = list.subList(0, idx).lastOrNull { it.author == ChatMessage.Author.USER } ?: return
        if (!restoreDraftForRetry(precedingUser)) return
        _state.update {
            it.copy(
                messages = list.filterNot { m -> m.id == messageId },
            )
        }
        send(retrying = precedingUser.takeIf { it.attachmentId != null })
    }

    /**
     * Edits an earlier user message to create a clean branch from that point onward,
     * invalidating any stale working summary without replaying prior side effects
     * (Plan F6-05, H04, M10).
     */
    fun editAndBranchMessage(messageId: String, newText: String) {
        val cleaned = newText.trim()
        if (cleaned.isBlank()) return
        if (_state.value.isSending) cancelCurrentTurn()

        val list = _state.value.messages
        val idx = list.indexOfFirst { it.id == messageId && it.author == ChatMessage.Author.USER }
        if (idx < 0) return
        val edited = list[idx].copy(text = cleaned)
        if (restoreDraftForRetry(edited)) {
            send(retrying = edited.takeIf { it.attachmentId != null }, branchPrefix = list.subList(0, idx))
        }
    }

    /**
     * Regenerates an assistant reply from its preceding user prompt while discarding
     * messages after that reply and invalidating stale summaries (Plan F6-05).
     */
    fun regenerateAssistantMessage(messageId: String) {
        if (_state.value.isSending) cancelCurrentTurn()
        val list = _state.value.messages
        val idx = list.indexOfFirst { it.id == messageId && it.author == ChatMessage.Author.AURA }
        if (idx <= 0) return
        val userIdx = list.subList(0, idx).indexOfLast { it.author == ChatMessage.Author.USER }
        if (userIdx < 0) return
        val original = list[userIdx]
        if (restoreDraftForRetry(original)) {
            send(retrying = original.takeIf { it.attachmentId != null }, branchPrefix = list.subList(0, userIdx))
        }
    }

    /**
     * Show a companion message that arrived out of band.
     *
     * Called when the user opens the app from a notification, so the thing
     * they tapped is visible in the conversation rather than being a
     * notification that led to an empty screen.
     */
    fun showCompanionMessage(text: String) {

        if (text.isBlank()) return

        if (_state.value.messages.any {
                it.author == ChatMessage.Author.AURA && it.text == text
            }
        ) {
            return
        }

        _state.update { current ->
            current.copy(
                messages = current.messages + ChatMessage(
                    id = UUID.randomUUID().toString(),
                    text = text,
                    author = ChatMessage.Author.AURA,
                )
            )
        }
    }

    fun interruptAgent() {
        cancelCurrentTurn()
    }

    // ------------------------------------------------------------------
    // Voice Engine Controls (TTS & STT & Hands-Free Loop)
    // ------------------------------------------------------------------

    fun toggleTts() {
        val next = !_state.value.isTtsEnabled
        _state.update { it.copy(isTtsEnabled = next) }
        if (!next && voiceManager?.isSpeaking?.value == true) {
            voiceManager.stopSpeaking()
        }
    }

    fun toggleHandsFreeMode() {
        val next = !_state.value.isHandsFreeMode
        _state.update {
            it.copy(
                isHandsFreeMode = next,
                isTtsEnabled = if (next) true else it.isTtsEnabled,
            )
        }
        if (next) {
            startHandsFreeListening()
        } else {
            voiceManager?.stopListening()
            voiceManager?.stopSpeaking()
        }
    }

    fun startHandsFreeListening() {
        if (!_state.value.isHandsFreeMode) return
        voiceManager?.startListening(
            onResult = { recognized ->
                if (!_state.value.isHandsFreeMode) return@startListening
                if (AuraVoiceManager.isExitPhrase(recognized)) {
                    _state.update { it.copy(isHandsFreeMode = false) }
                    speak("Tạm biệt cậu! Khi nào cần tớ cứ gọi nhé.")
                } else {
                    _state.update { it.copy(draft = recognized) }
                    send()
                }
            },
            onError = { _ -> },
            onSilenceTimeout = {
                // Resume the hands-free loop after a genuine silence callback.
                if (_state.value.isHandsFreeMode && !_state.value.isSpeaking && !_state.value.isSending) {
                    viewModelScope.launch {
                        delay(600L)
                        if (_state.value.isHandsFreeMode && !_state.value.isSpeaking && !_state.value.isSending) {
                            startHandsFreeListening()
                        }
                    }
                }
            },
        )
    }

    fun speak(text: String) {
        voiceManager?.speak(text)
    }

    fun stopSpeaking() {
        voiceManager?.stopSpeaking()
    }

    fun startVoiceInput() {
        // Immediate barge-in: silence any ongoing Yuna speech when user taps mic (Plan F3-05 / V03)
        voiceManager?.stopSpeaking()
        _state.update { it.copy(partialVoiceText = "") }
        voiceManager?.startListening(
            onResult = { recognized ->
                _state.update { current ->
                    val combined = if (current.draft.isBlank()) recognized else "${current.draft} $recognized"
                    current.copy(draft = combined, partialVoiceText = "")
                }
            },
            onError = { errorMsg ->
                _state.update { it.copy(partialVoiceText = "", error = AuraError.Unavailable(errorMsg)) }
            },
            onPartialResult = { partial ->
                _state.update { it.copy(partialVoiceText = partial) }
            },
        )
    }

    fun stopVoiceInput() {
        _state.update { it.copy(partialVoiceText = "") }
        voiceManager?.stopListening()
    }

    fun cancelVoiceInput() {
        _state.update { it.copy(partialVoiceText = "") }
        voiceManager?.cancelListening()
    }

    override fun onCleared() {
        super.onCleared()
        voiceManager?.onSpeechDoneListener = null
        voiceManager?.stopSpeaking()
        voiceManager?.stopListening()
    }


    private var consentCountdownJob: Job? = null

    private fun startToolConsentCountdown(requestId: String, toolName: String, toolDescription: String, requiresExplicitConfirmation: Boolean) {
        consentCountdownJob?.cancel()
        _state.update {
            it.copy(
                pendingToolConsent = ToolConsentState(
                    requestId = requestId,
                    toolName = toolName,
                    toolDescription = toolDescription,
                    secondsRemaining = 30,
                    requiresExplicitConfirmation = requiresExplicitConfirmation,
                )
            )
        }
        consentCountdownJob = viewModelScope.launch {
            for (sec in 29 downTo 1) {
                delay(1000L)
                _state.update {
                    if (it.pendingToolConsent?.requestId == requestId) {
                        it.copy(pendingToolConsent = it.pendingToolConsent.copy(secondsRemaining = sec))
                    } else it
                }
            }
            delay(1000L)
            if (_state.value.pendingToolConsent?.requestId == requestId) {
                denyToolConsent(requestId)
            }
        }
    }

    fun approveToolConsent(requestId: String) {
        consentCountdownJob?.cancel()
        _state.update { if (it.pendingToolConsent?.requestId == requestId) it.copy(pendingToolConsent = null) else it }
        viewModelScope.launch {
            repository.sendToolConsentResponse(requestId, approved = true)
        }
    }

    fun denyToolConsent(requestId: String) {
        consentCountdownJob?.cancel()
        _state.update { if (it.pendingToolConsent?.requestId == requestId) it.copy(pendingToolConsent = null) else it }
        viewModelScope.launch {
            repository.sendToolConsentResponse(requestId, approved = false)
        }
    }

    // ------------------------------------------------------------------
    // Verified Local Phone Actions (Plan F5 / A01–A06)
    // ------------------------------------------------------------------

    fun selectLocalActionAppChoice(choice: com.aura.companion.data.actions.InstalledAppChoice) {
        val current = _state.value.activeLocalAction ?: return
        val updatedParams = current.params.toMutableMap().apply {
            put("package_name", choice.packageName)
            put("app_label", choice.appLabel)
        }
        val next = current.withUpdatedParams(
            updated = updatedParams,
            newSummary = "Mở ứng dụng ${choice.appLabel} (${choice.packageName})",
        ).copy(
            title = "Mở ${choice.appLabel}",
            ambiguousChoices = emptyList(),
            status = com.aura.companion.data.actions.ActionTaskStatus.AWAITING_CONFIRMATION,
        )
        _state.update { it.copy(activeLocalAction = next) }
    }

    fun updateLocalActionParam(key: String, value: String) {
        val current = _state.value.activeLocalAction ?: return
        val updatedParams = current.params.toMutableMap().apply { put(key, value) }
        val next = current.withUpdatedParams(updatedParams)
        _state.update { it.copy(activeLocalAction = next) }
    }

    fun approveLocalAction(proposalId: String, expectedFingerprint: String) {
        val current = _state.value.activeLocalAction ?: return
        if (current.id != proposalId) return
        val outcome = actionExecutor.execute(current, expectedFingerprint)
        _state.update { st ->
            val appendedMessages = if (outcome.resultDetail != null) {
                st.messages + ChatMessage(
                    id = UUID.randomUUID().toString(),
                    text = outcome.resultDetail,
                    author = ChatMessage.Author.AURA,
                    verified = outcome.status == com.aura.companion.data.actions.ActionTaskStatus.VERIFIED_SUCCESS,
                )
            } else {
                st.messages
            }
            st.copy(
                activeLocalAction = outcome,
                messages = appendedMessages,
            )
        }
    }

    fun cancelLocalAction() {
        val current = _state.value.activeLocalAction ?: return
        _state.update {
            it.copy(
                activeLocalAction = current.copy(
                    status = com.aura.companion.data.actions.ActionTaskStatus.CANCELLED,
                    resultDetail = "Đã hủy theo yêu cầu của bạn.",
                )
            )
        }
    }

    fun dismissLocalAction() {
        _state.update { it.copy(activeLocalAction = null) }
    }

    companion object {

        /** How long a request may take before we explain the wait. */
        private const val WAKE_NOTICE_MS = 4_000L

        fun factory(
            repository: AuraRepository,
            settings: SettingsProvider,
            transcript: Transcript = Transcript.None,
            isOnline: () -> Boolean = { true },
            context: Context? = null,
            voiceManager: AuraVoiceManager? = null,
            attachmentStore: com.aura.companion.data.chat.AttachmentStore? = null,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {

            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T =
                ChatViewModel(repository, settings, transcript, isOnline, context, voiceManager, attachmentStore) as T
        }
    }
}
