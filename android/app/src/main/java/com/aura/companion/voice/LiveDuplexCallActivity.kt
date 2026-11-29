package com.aura.companion.voice

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.aura.companion.AuraApplication
import com.aura.companion.data.remote.StreamEvent
import com.aura.companion.ui.theme.AuraTheme
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.collect

/** Explicit foreground call. Stops microphone, playback and generation on exit. */
class LiveDuplexCallActivity : ComponentActivity() {
    private lateinit var voice: AuraVoiceManager
    private var turn: Job? = null
    private var rearm: Job? = null
    private var consentTimeout: Job? = null
    private var pendingConsent by mutableStateOf<StreamEvent.ToolConsentRequest?>(null)
    private var consentDeadline = 0L
    private var previewingConsent = false
    private var active = false
    private var awaitingWake by mutableStateOf(false)
    private var status by mutableStateOf("Sẵn sàng")
    private var transcript by mutableStateOf("")
    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) { active = true; listen() } else status = "Cần quyền micro để bắt đầu cuộc gọi"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val container = (application as AuraApplication).container
        voice = AuraVoiceManager(this,
            serverUrlProvider = { container.settings.current.serverUrl },
            tokenProvider = { container.settings.current.authToken }, settingsProvider=container.settings)
        voice.onSpeechStartedListener = {
            if (!previewingConsent) {
                voice.stopSpeaking()
                if (pendingConsent == null) turn?.cancel()
                status = "Đang nghe cậu…"
            }
        }
        voice.onSpeechDoneListener = {
            if (pendingConsent != null && active) { previewingConsent = false; scheduleListen(600) }
        }
        setContent {
            val rms by voice.rmsDb.collectAsState()
            val speaking by voice.isSpeaking.collectAsState()
            AuraTheme {
                Column(Modifier.fillMaxSize().background(Color(0xFF030712)).padding(28.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.SpaceEvenly) {
                    Text("Cuộc gọi Aura", style = MaterialTheme.typography.headlineMedium, color = Color.White)
                    Canvas(Modifier.size(220.dp)) {
                        val intensity = (rms / 20f).coerceIn(0f, 1f)
                        drawCircle(Color(0xFF8B5CF6).copy(alpha = .15f), radius = size.minDimension / 2)
                        drawCircle(if (speaking) Color(0xFFEC4899) else Color(0xFF22D3EE),
                            radius = size.minDimension * (.25f + intensity * .2f))
                    }
                    Text(status, color = Color.White)
                    Text(transcript.takeLast(1000), color = Color(0xFFCBD5E1), maxLines = 10)
                    pendingConsent?.let { draft ->
                        Column {
                            Text(draft.toolDescription, color = Color.White,
                                modifier = Modifier.heightIn(max = 160.dp).verticalScroll(rememberScrollState()))
                            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                                Button(onClick = { decideConsent(true) }) {
                                    Text(if (draft.requiresExplicitConfirmation) "Gửi" else "Đồng ý")
                                }
                                OutlinedButton(onClick = { decideConsent(false) }) { Text("Hủy") }
                            }
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        Button(onClick = {
                            if (pendingConsent != null) {
                                voice.stopSpeaking(); previewingConsent = false
                                scheduleListen(600)
                                return@Button
                            }
                            awaitingWake = false
                            if (ContextCompat.checkSelfPermission(this@LiveDuplexCallActivity, Manifest.permission.RECORD_AUDIO)
                                == PackageManager.PERMISSION_GRANTED) { active = true; listen() }
                            else permission.launch(Manifest.permission.RECORD_AUDIO)
                        }) { Text("Bắt đầu / nghe tiếp") }
                        OutlinedButton(onClick = { stopCall(); finish() }) { Text("Kết thúc") }
                    }
                    OutlinedButton(onClick = {
                        awaitingWake = true
                        if (ContextCompat.checkSelfPermission(this@LiveDuplexCallActivity, Manifest.permission.RECORD_AUDIO)
                            == PackageManager.PERMISSION_GRANTED) { active=true; listen() }
                        else permission.launch(Manifest.permission.RECORD_AUDIO)
                    }) { Text("Chờ ‘Aura ơi’ ngoại tuyến") }
                }
            }
        }
    }

    private fun listen() {
        if (!active) return
        if (pendingConsent != null && previewingConsent) return
        status = if (awaitingWake) "Đang chờ ‘Aura ơi’ trên thiết bị…" else "Đang nghe…"
        voice.startListening(onResult = { text ->
            if (!active) return@startListening
            if (previewingConsent) return@startListening
            pendingConsent?.let { draft ->
                val decision = ConsentWords.decision(text, draft.requiresExplicitConfirmation)
                if (decision != null) decideConsent(decision)
                else { status = "Chưa xác nhận. Nói đúng lựa chọn hoặc bấm nút."; scheduleListen(500) }
                return@startListening
            }
            if (awaitingWake) {
                val command = WakePhrase.command(text)
                if (command == null) { scheduleListen(400); return@startListening }
                awaitingWake = false
                if (command.isBlank()) { scheduleListen(300); return@startListening }
            }
            if (AuraVoiceManager.isExitPhrase(text)) { stopCall(); finish(); return@startListening }
            transcript = "Cậu: $text"
            status = "Aura đang suy nghĩ…"
            turn?.cancel()
            turn = lifecycleScope.launch {
                var reply = ""
                try {
                    (application as AuraApplication).container.repository.stream(text).collect { event ->
                        kotlinx.coroutines.currentCoroutineContext().ensureActive()
                        if (!active) return@collect
                        when (event) {
                            is StreamEvent.Chunk -> reply += event.text
                            is StreamEvent.ToolConsentRequest -> {
                                // Stop recognition during the spoken preview. Its own audio must
                                // never become the user's decision. Listen again after playback.
                                voice.cancelListening(); rearm?.cancel()
                                pendingConsent = event
                                previewingConsent = true
                                consentDeadline = android.os.SystemClock.elapsedRealtime() + 29_000
                                status = "Chờ xác nhận bản nháp — hết giờ sẽ hủy"
                                consentTimeout?.cancel()
                                consentTimeout = lifecycleScope.launch { delay(29_000); decideConsent(false) }
                                voice.speak(event.toolDescription)
                                // The visible listen button remains available if speech cannot play.
                            }
                            is StreamEvent.Complete -> {
                                clearConsent()
                                val final = event.text?.takeIf { it.isNotBlank() } ?: reply
                                transcript += "\nAura: $final"
                                status = "Aura đang nói — cậu có thể ngắt lời"
                                voice.speak(final); scheduleListen(300)
                            }
                            is StreamEvent.Failed -> {
                                clearConsent(); status = event.error.userMessage; scheduleListen(1200)
                            }
                            else -> Unit
                        }
                    }
                } catch (error: kotlinx.coroutines.CancellationException) {
                    throw error
                } catch (_: Exception) {
                    clearConsent(); status = "Cuộc gọi bị gián đoạn. Không tự gửi lại yêu cầu."
                }
            }
        }, onError = { status = it }, onSilenceTimeout = { scheduleListen(600) }, onDeviceOnly=awaitingWake)
    }

    private fun scheduleListen(delayMs: Long) {
        rearm?.cancel()
        rearm = lifecycleScope.launch { delay(delayMs); if (active) listen() }
    }

    private fun stopCall() {
        active = false
        decideConsent(false)
        turn?.cancel(); rearm?.cancel()
        voice.cancelListening(); voice.stopSpeaking()
    }

    private fun clearConsent() {
        pendingConsent = null
        previewingConsent = false
        consentTimeout?.cancel(); consentTimeout = null
    }

    private fun decideConsent(approved: Boolean) {
        val pending = pendingConsent ?: return
        val allowed = approved && android.os.SystemClock.elapsedRealtime() < consentDeadline
        clearConsent()
        voice.stopSpeaking(); voice.cancelListening(); rearm?.cancel()
        val sent = (application as AuraApplication).container.repository.sendToolConsentResponse(pending.requestId, allowed)
        status = if (sent) { if (allowed) "Đã gửi xác nhận; đang đợi kết quả" else "Đã từ chối" }
            else "Mất kết nối xác nhận; chưa biết kết quả. Không tự gửi lại."
    }

    override fun onStop() { stopCall(); super.onStop() }
    override fun onDestroy() { voice.destroy(); super.onDestroy() }
}
