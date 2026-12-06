package com.aura.companion.voice

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.aura.companion.AuraApplication
import com.aura.companion.data.AuraError
import com.aura.companion.data.AuraResult
import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.ChatTurn
import com.aura.companion.data.chat.ModeCapabilities
import com.aura.companion.data.chat.StoredMessage
import com.aura.companion.data.local.TurnLatencyMetrics
import com.aura.companion.data.local.TurnLatencyStage
import com.aura.companion.data.remote.StreamEvent
import com.aura.companion.ui.components.YunaCrystalCrest
import com.aura.companion.ui.theme.AuraIcons
import com.aura.companion.ui.theme.AuraTheme
import com.aura.companion.ui.theme.auraBackgroundBrush
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference

/**
 * Foreground full-duplex voice call with Yuna (Plan UX-12, F3-05, F3-07, §21.5).
 *
 * Key guarantees:
 *  - Matches Yuna Warm Silk / Obsidian & Terracotta tokens (zero neon holdovers).
 *  - Shares the exact same [com.aura.companion.data.chat.ConversationStore], memory, and persona as ChatScreen.
 *  - Uses [SpeechSegmenter] + bounded sentence TTS queue so Yuna begins speaking sentence 1 while streaming.
 *  - Immediate barge-in stops speech & generation cleanly; stops mic/audio on exit.
 */
class LiveDuplexCallActivity : ComponentActivity() {

    private data class CallEntry(val fromUser: Boolean, val text: String)

    private lateinit var voice: AuraVoiceManager
    private var turn: Job? = null
    private var activeVoiceTurnId: String? = null
    private var rearm: Job? = null
    private var consentTimeout: Job? = null
    private var pendingConsent by mutableStateOf<StreamEvent.ToolConsentRequest?>(null)
    private var consentDeadline = 0L
    private var previewingConsent = false
    private var active by mutableStateOf(false)
    private var awaitingWake by mutableStateOf(false)
    private var isThinking by mutableStateOf(false)
    private var mindSupported by mutableStateOf(false)
    private var killSwitchActive by mutableStateOf(false)
    private var killSwitchPending by mutableStateOf(false)
    private var status by mutableStateOf("Sẵn sàng trò chuyện")
    private var livePartial by mutableStateOf("")
    private var liveAssistantStreaming by mutableStateOf("")
    private val callEntries = mutableStateListOf<CallEntry>()
    private val pendingPlaybackTiming = AtomicReference<Pair<String, Long>?>(null)
    private var playbackMode = "cloud"

    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            active = true
            listen()
        } else {
            status = "Cần quyền micro để bắt đầu cuộc gọi với Yuna"
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val container = (application as AuraApplication).container
        voice = AuraVoiceManager(
            context = this,
            serverUrlProvider = { container.settings.current.serverUrl },
            tokenProvider = { container.settings.current.authToken },
            settingsProvider = container.settings,
        )
        voice.onSpeechStartedListener = {
            if (!previewingConsent) {
                stopSpeechForBargeIn()
                if (pendingConsent == null) {
                    turn?.cancel()
                    isThinking = false
                }
                status = "Yuna đang nghe..."
            }
        }
        voice.onPlaybackStartedListener = {
            pendingPlaybackTiming.getAndSet(null)?.let { (mode, speechEnded) ->
                TurnLatencyMetrics.local.record(mode, TurnLatencyStage.SPEECH_TO_PLAYBACK, System.nanoTime() - speechEnded)
            }
        }
        voice.onSpeechDoneListener = {
            if (active && pendingConsent != null) {
                previewingConsent = false
                scheduleListen(500)
            } else if (active && !isThinking && pendingConsent == null) {
                scheduleListen(400)
            }
        }

        if (!container.settings.current.isStandalone && container.settings.current.isConfigured) {
            lifecycleScope.launch {
                when (val mind = container.repository.mindState()) {
                    is AuraResult.Ok -> {
                        mindSupported = true
                        killSwitchActive = mind.value.killSwitch.active
                    }
                    else -> mindSupported = false
                }
            }
        }

        setContent {
            val settings by container.settings.settings.collectAsState()
            val rms by voice.rmsDb.collectAsState()
            val speaking by voice.isSpeaking.collectAsState()
            val listening by voice.isListening.collectAsState()
            val caps = ModeCapabilities.resolve(settings)

            AuraTheme(themeMode = settings.themeMode, dynamicColour = settings.dynamicColour) {
                LiveCallScreen(
                    modeName = caps.displayName,
                    active = active,
                    listening = listening,
                    speaking = speaking,
                    thinking = isThinking,
                    awaitingWake = awaitingWake,
                    rmsDb = rms,
                    status = status,
                    livePartial = livePartial,
                    liveAssistantStreaming = liveAssistantStreaming,
                    entries = callEntries,
                    pendingConsent = pendingConsent,
                    showKillSwitch = mindSupported,
                    killSwitchActive = killSwitchActive,
                    killSwitchPending = killSwitchPending,
                    onToggleKillSwitch = ::toggleEmergencyKillSwitch,
                    onPrimaryAction = {
                        if (pendingConsent != null) {
                            voice.stopSpeaking()
                            previewingConsent = false
                            scheduleListen(500)
                        } else if (speaking) {
                            // Explicit one-tap barge-in
                            stopSpeechForBargeIn()
                            turn?.cancel()
                            isThinking = false
                            active = true
                            listen()
                        } else {
                            awaitingWake = false
                            requestMicAndListen()
                        }
                    },
                    onToggleWakeListen = {
                        awaitingWake = true
                        requestMicAndListen()
                    },
                    onDecideConsent = ::decideConsent,
                    onEndCall = {
                        stopCall()
                        finish()
                    },
                )
            }
        }
    }

    private fun requestMicAndListen() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            active = true
            listen()
        } else {
            permission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun listen() {
        if (!active) return
        if (pendingConsent != null && previewingConsent) return
        livePartial = ""
        status = if (awaitingWake) "Đang chờ “Aura ơi” trên thiết bị..." else "Yuna đang nghe..."
        var speechEnded: Long? = null
        voice.startListening(
            onResult = { text ->
                livePartial = ""
                if (!active || previewingConsent) return@startListening
                pendingConsent?.let { draft ->
                    val decision = ConsentWords.decision(text, draft.requiresExplicitConfirmation)
                    if (decision != null) {
                        decideConsent(decision)
                    } else {
                        status = "Chưa nghe rõ xác nhận. Hãy nói lại hoặc bấm nút bên dưới."
                        scheduleListen(500)
                    }
                    return@startListening
                }
                val commandText = if (awaitingWake) {
                    val command = WakePhrase.command(text)
                    if (command == null) {
                        scheduleListen(400)
                        return@startListening
                    }
                    awaitingWake = false
                    if (command.isBlank()) {
                        scheduleListen(300)
                        return@startListening
                    }
                    command
                } else text
                if (AuraVoiceManager.isExitPhrase(commandText)) {
                    stopCall()
                    finish()
                    return@startListening
                }
                handleSpokenTurn(commandText, speechEnded)
            },
            onPartialResult = { partial ->
                if (active && !previewingConsent) {
                    livePartial = partial
                }
            },
            onError = { err ->
                livePartial = ""
                status = err
            },
            onSilenceTimeout = {
                livePartial = ""
                if (active && !isThinking && !voice.isSpeaking.value) {
                    scheduleListen(700)
                }
            },
            onDeviceOnly = awaitingWake,
            onSpeechEnded = { speechEnded = it },
        )
    }

    private fun stopSpeechForBargeIn() {
        val started = System.nanoTime()
        val wasSpeaking = voice.isSpeaking.value
        pendingPlaybackTiming.set(null)
        voice.stopSpeaking()
        if (wasSpeaking) TurnLatencyMetrics.local.record(playbackMode, TurnLatencyStage.BARGE_IN_STOP, System.nanoTime() - started)
    }

    private fun handleSpokenTurn(spokenText: String, speechEnded: Long?) {
        val container = (application as AuraApplication).container
        val destination = container.repository.captureChatDestination()
        val store = container.conversationStore
        val conversation = destination.conversation ?: store.currentConversation()
        val userMsgId = UUID.randomUUID().toString()
        val now = System.currentTimeMillis()

        val savedUserMessage = store.appendMessage(
            conversation.id,
            conversation.activeBranchId,
            StoredMessage(
                id = userMsgId,
                text = spokenText,
                author = Author.USER,
                timestamp = now,
                failed = false,
            ),
        )
        callEntries.add(CallEntry(fromUser = true, text = spokenText))

        isThinking = true
        liveAssistantStreaming = ""
        status = "Yuna đang suy nghĩ..."

        val turnToken = UUID.randomUUID().toString()
        activeVoiceTurnId = turnToken
        turn?.cancel()
        val request = ChatTurn(destination, spokenText, JsonObject(emptyMap()), requestId = turnToken, messageId = userMsgId)
        playbackMode = destination.capabilities.modeId
        turn = lifecycleScope.launch {
            var reply = ""
            val segmenter = SpeechSegmenter()
            var streamedSentenceCount = 0
            try {
                container.repository.stream(request).collect { event ->
                    kotlinx.coroutines.currentCoroutineContext().ensureActive()
                    if (!active || activeVoiceTurnId != turnToken) return@collect
                    when (event) {
                        is StreamEvent.Chunk -> {
                            reply += event.text
                            liveAssistantStreaming = reply
                            val ready = segmenter.pushDelta(event.text)
                            for (sentence in ready) {
                                if (streamedSentenceCount == 0) {
                                    speechEnded?.let { pendingPlaybackTiming.set(playbackMode to it) }
                                    status = "Yuna đang nói — bạn có thể ngắt lời"
                                }
                                runCatching { voice.enqueueSentence(sentence, turnToken) }
                                streamedSentenceCount++
                            }
                        }

                        is StreamEvent.ToolConsentRequest -> {
                            voice.cancelListening()
                            rearm?.cancel()
                            pendingConsent = event
                            previewingConsent = true
                            consentDeadline = android.os.SystemClock.elapsedRealtime() + 29_000
                            status = "Chờ xác nhận thao tác — hết giờ sẽ tự hủy"
                            consentTimeout?.cancel()
                            consentTimeout = lifecycleScope.launch {
                                delay(29_000)
                                decideConsent(false)
                            }
                            runCatching { voice.speak(event.toolDescription) }
                        }

                        is StreamEvent.ProviderChanged -> playbackMode = event.modeId

                        is StreamEvent.Complete -> {
                            clearConsent()
                            isThinking = false
                            val finalText = event.text?.takeIf { it.isNotBlank() } ?: reply
                            liveAssistantStreaming = ""
                            if (finalText.isNotBlank()) {
                                callEntries.add(CallEntry(fromUser = false, text = finalText))
                                if (savedUserMessage) {
                                    store.appendMessage(
                                        conversation.id,
                                        conversation.activeBranchId,
                                        StoredMessage(
                                            id = UUID.randomUUID().toString(),
                                            text = finalText,
                                            author = Author.AURA,
                                            timestamp = System.currentTimeMillis(),
                                            failed = false,
                                        ),
                                        requiredMessageId = userMsgId,
                                    )
                                }
                                status = "Yuna đang nói — bạn có thể ngắt lời"
                                if (streamedSentenceCount > 0) {
                                    segmenter.flush().forEach { tail ->
                                        runCatching { voice.enqueueSentence(tail, turnToken) }
                                    }
                                } else {
                                    speechEnded?.let { pendingPlaybackTiming.set(playbackMode to it) }
                                    runCatching { voice.speak(finalText) }
                                }
                            } else {
                                status = "Yuna đang nghe..."
                                scheduleListen(400)
                            }
                        }

                        is StreamEvent.Failed -> {
                            pendingPlaybackTiming.set(null)
                            clearConsent()
                            isThinking = false
                            liveAssistantStreaming = ""
                            status = event.error.userMessage
                            scheduleListen(1200)
                        }

                        else -> Unit
                    }
                }
            } catch (error: kotlinx.coroutines.CancellationException) {
                if (activeVoiceTurnId == turnToken) {
                    isThinking = false
                    liveAssistantStreaming = ""
                }
                throw error
            } catch (_: Exception) {
                if (activeVoiceTurnId != turnToken) return@launch
                clearConsent()
                isThinking = false
                liveAssistantStreaming = ""
                status = "Cuộc gọi bị gián đoạn. Yuna không tự gửi lại yêu cầu."
            } finally {
                if (activeVoiceTurnId == turnToken) activeVoiceTurnId = null
            }
        }
    }

    private fun scheduleListen(delayMs: Long) {
        rearm?.cancel()
        rearm = lifecycleScope.launch {
            delay(delayMs)
            if (active && !isThinking && !voice.isSpeaking.value) listen()
        }
    }

    private fun toggleEmergencyKillSwitch() {
        if (killSwitchPending) return
        val nextActive = !killSwitchActive
        if (nextActive) {
            stopSpeechForBargeIn()
            turn?.cancel()
            isThinking = false
        }
        killSwitchPending = true
        val container = (application as AuraApplication).container
        lifecycleScope.launch {
            val reason = if (nextActive) "live_call_emergency_stop" else "live_call_resume"
            when (val res = container.repository.setKillSwitch(active = nextActive, reason = reason)) {
                is AuraResult.Ok -> {
                    killSwitchActive = res.value.killSwitch.active
                    status = if (killSwitchActive) {
                        "Đã tạm dừng tự chủ khẩn cấp (Kill-Switch)"
                    } else {
                        "Đã mở lại tự chủ cho Yuna"
                    }
                }
                is AuraResult.Failed -> {
                    if (res.error == AuraError.NotSupported) {
                        mindSupported = false
                    } else {
                        status = res.error.userMessage
                    }
                }
            }
            killSwitchPending = false
        }
    }

    private fun stopCall() {
        active = false
        activeVoiceTurnId = null
        pendingPlaybackTiming.set(null)
        isThinking = false
        livePartial = ""
        liveAssistantStreaming = ""
        decideConsent(false)
        turn?.cancel()
        rearm?.cancel()
        voice.cancelListening()
        voice.stopSpeaking()
        status = "Đã kết thúc cuộc gọi"
    }

    private fun clearConsent() {
        pendingConsent = null
        previewingConsent = false
        consentTimeout?.cancel()
        consentTimeout = null
    }

    private fun decideConsent(approved: Boolean) {
        val pending = pendingConsent ?: return
        val allowed = approved && android.os.SystemClock.elapsedRealtime() < consentDeadline
        clearConsent()
        voice.stopSpeaking()
        voice.cancelListening()
        rearm?.cancel()
        val sent = (application as AuraApplication).container.repository.sendToolConsentResponse(pending.requestId, allowed)
        status = if (sent) {
            if (allowed) "Đã gửi xác nhận, đang chờ kết quả..." else "Đã hủy thao tác"
        } else {
            "Mất kết nối xác nhận; chưa rõ kết quả. Không tự gửi lại."
        }
    }

    override fun onStop() {
        stopCall()
        super.onStop()
    }

    override fun onDestroy() {
        voice.destroy()
        super.onDestroy()
    }

    @Composable
    private fun LiveCallScreen(
        modeName: String,
        active: Boolean,
        listening: Boolean,
        speaking: Boolean,
        thinking: Boolean,
        awaitingWake: Boolean,
        rmsDb: Float,
        status: String,
        livePartial: String,
        liveAssistantStreaming: String,
        entries: List<CallEntry>,
        pendingConsent: StreamEvent.ToolConsentRequest?,
        showKillSwitch: Boolean,
        killSwitchActive: Boolean,
        killSwitchPending: Boolean,
        onToggleKillSwitch: () -> Unit,
        onPrimaryAction: () -> Unit,
        onToggleWakeListen: () -> Unit,
        onDecideConsent: (Boolean) -> Unit,
        onEndCall: () -> Unit,
    ) {
        val primary = MaterialTheme.colorScheme.primary
        val tertiary = MaterialTheme.colorScheme.tertiary
        val secondary = MaterialTheme.colorScheme.secondary
        val surface = MaterialTheme.colorScheme.surface
        val outline = MaterialTheme.colorScheme.outlineVariant

        val pulseTransition = rememberInfiniteTransition(label = "yunaCallPulse")
        val breath by pulseTransition.animateFloat(
            initialValue = 0.94f,
            targetValue = 1.06f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 1500, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "orbBreath",
        )

        val scrollState = rememberScrollState()
        LaunchedEffect(entries.size, livePartial, liveAssistantStreaming) {
            scrollState.animateScrollTo(scrollState.maxValue)
        }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(auraBackgroundBrush())
                .statusBarsPadding()
                .navigationBarsPadding()
                .padding(horizontal = 20.dp, vertical = 14.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // Top bar: Back + Title + Grounded Mode Pill
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                IconButton(onClick = onEndCall) {
                    Icon(
                        imageVector = AuraIcons.Close,
                        contentDescription = "Đóng cuộc gọi",
                        tint = MaterialTheme.colorScheme.onBackground,
                    )
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = "Trò chuyện trực tiếp",
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onBackground,
                    )
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = if (killSwitchActive) {
                            MaterialTheme.colorScheme.errorContainer
                        } else {
                            MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.85f)
                        },
                        modifier = Modifier.padding(top = 4.dp),
                    ) {
                        Text(
                            text = if (killSwitchActive) "$modeName · Đã ngắt tự chủ" else modeName,
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                            color = if (killSwitchActive) {
                                MaterialTheme.colorScheme.error
                            } else {
                                MaterialTheme.colorScheme.primary
                            },
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
                        )
                    }
                }
                if (showKillSwitch) {
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = if (killSwitchActive) {
                            MaterialTheme.colorScheme.primaryContainer
                        } else {
                            MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.80f)
                        },
                        border = BorderStroke(
                            1.dp,
                            if (killSwitchActive) {
                                MaterialTheme.colorScheme.primary.copy(alpha = 0.55f)
                            } else {
                                MaterialTheme.colorScheme.error.copy(alpha = 0.55f)
                            },
                        ),
                        enabled = !killSwitchPending,
                        onClick = onToggleKillSwitch,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                imageVector = if (killSwitchActive) AuraIcons.Refresh else AuraIcons.Stop,
                                contentDescription = if (killSwitchActive) "Mở lại tự chủ" else "Ngắt khẩn cấp",
                                tint = if (killSwitchActive) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.error
                                },
                                modifier = Modifier.size(14.dp),
                            )
                            Text(
                                text = if (killSwitchActive) "Mở lại" else "Ngắt AI",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = if (killSwitchActive) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.error
                                },
                            )
                        }
                    }
                } else {
                    Spacer(Modifier.size(48.dp))
                }
            }

            Spacer(Modifier.height(14.dp))

            // PRISMA Crystal Presence Core + Reactive Voice Halo
            Box(
                modifier = Modifier.size(168.dp),
                contentAlignment = Alignment.Center,
            ) {
                val intensity = (rmsDb / 20f).coerceIn(0f, 1f)
                val orbColor = when {
                    speaking -> primary
                    listening -> tertiary
                    thinking -> secondary
                    else -> primary.copy(alpha = 0.72f)
                }
                val outerScale = if (active || speaking || listening) breath else 0.96f
                Canvas(modifier = Modifier.fillMaxSize()) {
                    drawCircle(
                        color = orbColor.copy(alpha = 0.12f),
                        radius = (size.minDimension / 2f) * outerScale,
                    )
                    drawCircle(
                        color = orbColor.copy(alpha = 0.20f),
                        radius = size.minDimension * (0.36f + intensity * 0.10f),
                    )
                }
                YunaCrystalCrest(
                    size = 112.dp,
                    pulseScale = (1f + intensity * 0.12f).coerceIn(0.95f, 1.12f),
                    accentOverride = orbColor,
                )
            }

            Spacer(Modifier.height(10.dp))

            Text(
                text = status,
                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Medium),
                color = MaterialTheme.colorScheme.onBackground,
                textAlign = TextAlign.Center,
            )

            Spacer(Modifier.height(14.dp))

            // Unified Live Transcript Card
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
                shape = RoundedCornerShape(14.dp),
                color = surface,
                border = BorderStroke(1.dp, outline),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(scrollState)
                        .padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    if (entries.isEmpty() && livePartial.isBlank() && liveAssistantStreaming.isBlank()) {
                        Text(
                            text = "Bấm \"Bắt đầu\" để nói chuyện tự nhiên với Yuna. Toàn bộ nội dung cuộc gọi sẽ được lưu chung vào cuộc trò chuyện hiện tại.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            textAlign = TextAlign.Center,
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(top = 24.dp),
                        )
                    }
                    entries.takeLast(12).forEach { entry ->
                        Column(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalAlignment = if (entry.fromUser) Alignment.End else Alignment.Start,
                        ) {
                            Text(
                                text = if (entry.fromUser) "Bạn" else "Yuna",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = if (entry.fromUser) primary else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            Surface(
                                shape = RoundedCornerShape(14.dp),
                                color = if (entry.fromUser) {
                                    MaterialTheme.colorScheme.primaryContainer
                                } else {
                                    MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.65f)
                                },
                                modifier = Modifier.padding(top = 2.dp),
                            ) {
                                Text(
                                    text = entry.text,
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                                )
                            }
                        }
                    }

                    if (livePartial.isNotBlank()) {
                        Text(
                            text = "Bạn (đang nghe): $livePartial",
                            style = MaterialTheme.typography.bodySmall,
                            color = primary,
                            maxLines = 3,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }

                    if (liveAssistantStreaming.isNotBlank()) {
                        Column(modifier = Modifier.fillMaxWidth()) {
                            Text(
                                text = "Yuna",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            Text(
                                text = liveAssistantStreaming,
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                        }
                    }
                }
            }

            pendingConsent?.let { draft ->
                Spacer(Modifier.height(12.dp))
                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.35f),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.4f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = draft.toolDescription,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.heightIn(max = 120.dp),
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Button(onClick = { onDecideConsent(true) }, modifier = Modifier.weight(1f)) {
                                Text(if (draft.requiresExplicitConfirmation) "Xác nhận gửi" else "Đồng ý")
                            }
                            OutlinedButton(onClick = { onDecideConsent(false) }, modifier = Modifier.weight(1f)) {
                                Text("Hủy")
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(14.dp))

            val primaryLabel = when {
                pendingConsent != null -> "Nghe xác nhận"
                speaking -> "Dừng nói & Nghe tiếp"
                active && listening -> "Đang nghe..."
                active -> "Nghe tiếp"
                else -> "Bắt đầu"
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Button(
                    onClick = onPrimaryAction,
                    modifier = Modifier
                        .weight(1f)
                        .height(48.dp),
                    shape = RoundedCornerShape(10.dp),
                ) {
                    Icon(
                        imageVector = if (speaking) AuraIcons.Stop else AuraIcons.Mic,
                        contentDescription = null,
                        modifier = Modifier.size(18.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(primaryLabel, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }

                OutlinedButton(
                    onClick = onEndCall,
                    modifier = Modifier.height(48.dp),
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                ) {
                    Text("Kết thúc")
                }
            }

            Spacer(Modifier.height(6.dp))

            TextButton(onClick = onToggleWakeListen) {
                Text(
                    text = if (awaitingWake) "Đang chờ “Aura ơi” ngoại tuyến..." else "Chờ “Aura ơi” ngoại tuyến",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
