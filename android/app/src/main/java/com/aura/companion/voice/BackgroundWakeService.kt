package com.aura.companion.voice

import android.Manifest
import android.app.*
import android.content.Intent
import android.content.pm.PackageManager
import android.media.*
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.*
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.aura.companion.AuraApplication
import com.aura.companion.MainActivity
import com.aura.companion.R
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.remote.StreamEvent
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import kotlin.math.sqrt

/** Offline microphone loop, explicitly started while visible; no boot restart. */
class BackgroundWakeService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val policy = BackgroundWakePolicy()
    private lateinit var voice: AuraVoiceManager
    private lateinit var repository: AuraRepository
    private var capture: Job? = null
    private var turn: Job? = null
    private var expiry: Job? = null
    private var pending: StreamEvent.ToolConsentRequest? = null
    private var consentDeadline = 0L
    @Volatile private var previewing = false
    @Volatile private var quietUntil = 0L
    @Volatile private var recorder: AudioRecord? = null
    private var closed = false

    override fun onBind(intent: Intent?): IBinder? = null
    override fun onCreate() {
        super.onCreate()
        val settings = (application as AuraApplication).container.settings
        // Standard repository/transport, independent voice session; no alternate executor.
        repository = AuraRepository(settings)
        voice = AuraVoiceManager(this, { settings.current.serverUrl }, { settings.current.authToken }, settings)
        voice.onSpeechDoneListener = { scope.launch {
            previewing = false; quietUntil = SystemClock.elapsedRealtime()+600; policy.arm()
        } }
        VoiceCapturePriority.attachBackground(this) {
            runCatching { recorder?.stop() }
            scope.launch { suspendConversation() }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { stopSelf(); return START_NOT_STICKY }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            status.value = "Cần quyền micro để bật wake nền"; stopSelf(); return START_NOT_STICKY
        }
        val channel = "aura_offline_wake"
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(channel, "Yuna wake ngoại tuyến", NotificationManager.IMPORTANCE_LOW))
        val stop = PendingIntent.getService(this, 201, Intent(this, BackgroundWakeService::class.java).setAction(STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val open = PendingIntent.getActivity(this, 202, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        startForeground(20020, NotificationCompat.Builder(this, channel).setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Aura đang chờ tên gọi ngoại tuyến").setContentText("Micro đang bật; chỉ gửi câu lệnh sau tên gọi. Chạm Dừng để tắt.")
            .setContentIntent(open).setOngoing(true).addAction(0, "Dừng micro", stop).build())
        running.value = true
        if (capture == null) capture = scope.launch(Dispatchers.IO) {
            var model: Model? = null
            try {
                status.value = "Đang kiểm tra model Việt ngoại tuyến…"
                model = VoskWakeModel.load(this@BackgroundWakeService)
                while (isActive) {
                    if (!VoiceCapturePriority.backgroundAllowed()) { delay(100); continue }
                    captureAudio(model)
                    delay(150)
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { status.value = "Không khởi động được wake ngoại tuyến; micro đã dừng"; stopSelf() }
            finally { model?.close() }
        }
        return START_NOT_STICKY
    }

    @android.annotation.SuppressLint("MissingPermission")
    private suspend fun captureAudio(model: Model) {
        val minimum = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        check(minimum > 0)
        val audio = AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_COMMUNICATION)
            .setAudioFormat(AudioFormat.Builder().setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(maxOf(minimum, 2560)).build()
        recorder = audio
        var echo: AcousticEchoCanceler? = null; var noise: NoiseSuppressor? = null
        var recognizer: Recognizer? = null
        try {
            check(audio.state == AudioRecord.STATE_INITIALIZED)
            echo = runCatching { if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(audio.audioSessionId) else null }.getOrNull()
            noise = runCatching { if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(audio.audioSessionId) else null }.getOrNull()
            runCatching { echo?.enabled = true; noise?.enabled = true }
            echoCancellation.value = echo?.enabled == true
            recognizer = Recognizer(model, 16000f)
            if (!VoiceCapturePriority.startBackground { audio.startRecording() }) return
            status.value = "Chờ ‘Aura ơi’ ngoại tuyến"
            val samples = ShortArray(320) // 20ms; hardware barge-in latency is measured separately.
            var highFrames = 0; var muted = false
            while (currentCoroutineContext().isActive && VoiceCapturePriority.backgroundAllowed()) {
                val count = audio.read(samples, 0, samples.size, AudioRecord.READ_BLOCKING)
                if (count <= 0) break
                val energy = sqrt((0 until count).sumOf { val v = samples[it]/32768.0; v*v } / count)
                val speaking = voice.isSpeaking.value
                val canBarge = speaking && !previewing && echoCancellation.value
                highFrames = if (canBarge && energy > .04) highFrames+1 else 0
                if (highFrames >= 2) {
                    withContext(Dispatchers.Main.immediate) {
                        voice.stopSpeaking(); turn?.cancel(); quietUntil = 0; policy.arm()
                        status.value = "Đang nghe sau khi ngắt lời…"
                    }
                    recognizer.reset(); highFrames = 0
                }
                if (voice.isSpeaking.value || previewing || SystemClock.elapsedRealtime() < quietUntil) {
                    if (!muted) recognizer.reset()
                    muted = true; continue
                }
                muted = false
                if (recognizer.acceptWaveForm(samples, count)) {
                    val text = runCatching { JSONObject(recognizer.result).optString("text") }.getOrDefault("")
                    if (text.isNotBlank()) withContext(Dispatchers.Main.immediate) { accept(text) }
                }
            }
        } finally {
            if (recorder === audio) recorder = null
            runCatching { audio.stop() }; runCatching { audio.release() }
            runCatching { echo?.release() }; runCatching { noise?.release() }
            runCatching { recognizer?.close() }; echoCancellation.value = false
        }
    }

    private fun accept(text: String) {
        if (closed || previewing || voice.isSpeaking.value || SystemClock.elapsedRealtime() < quietUntil) return
        pending?.let { request ->
            ConsentWords.decision(text, request.requiresExplicitConfirmation)?.let { decide(it) }
            return
        }
        val command = policy.accept(text) ?: return
        if (command.isBlank()) { status.value = "Đã nghe tên gọi; đang chờ câu lệnh"; return }
        if (AuraVoiceManager.isExitPhrase(command)) { stopSelf(); return }
        if (!(application as AuraApplication).container.settings.current.isConfigured) {
            status.value = "Đã nghe câu lệnh; cần cấu hình Core trong Yuna"; return
        }
        voice.stopSpeaking(); turn?.cancel()
        status.value = "Đã nhận câu lệnh; đang chờ Core"
        turn = scope.launch {
            var answer = ""
            try {
                repository.stream(command, buildJsonObject { put("source", "background_wake"); put("require_fresh_confirmation", true) }).collect { event ->
                    ensureActive()
                    when (event) {
                        is StreamEvent.Chunk -> answer += event.text
                        is StreamEvent.ToolConsentRequest -> {
                            pending = event; previewing = true
                            consentDeadline = SystemClock.elapsedRealtime()+29_000
                            expiry?.cancel(); expiry = scope.launch { delay(29_000); decide(false) }
                            status.value = "Chờ xác nhận; hết giờ sẽ từ chối"
                            voice.speak(event.toolDescription)
                        }
                        is StreamEvent.Complete -> {
                            clearPending(); policy.arm()
                            status.value = "Đã nhận phản hồi; đang phát giọng đọc"
                            voice.speak(event.text?.takeIf { it.isNotBlank() } ?: answer)
                        }
                        is StreamEvent.Failed -> { clearPending(); status.value = event.error.userMessage }
                        else -> Unit
                    }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { clearPending(); status.value = "Kết nối gián đoạn; không tự gửi lại câu lệnh" }
        }
    }
    private fun decide(approved: Boolean) {
        val request = pending ?: return
        val allowed = approved && SystemClock.elapsedRealtime() < consentDeadline
        clearPending(); voice.stopSpeaking(); policy.arm()
        val submitted = repository.sendToolConsentResponse(request.requestId, allowed)
        status.value = if (submitted) "Đã gửi quyết định; đang chờ kết quả" else "Chưa biết kết quả xác nhận; không tự gửi lại"
    }
    private fun clearPending() { pending = null; previewing = false; expiry?.cancel(); expiry = null }
    private fun suspendConversation() { decide(false); turn?.cancel(); voice.stopSpeaking(); policy.clear() }
    override fun onDestroy() {
        closed = true; running.value = false; VoiceCapturePriority.detachBackground(this)
        if (!status.value.startsWith("Không") && !status.value.startsWith("Cần")) status.value = "Wake nền đã dừng"
        suspendConversation(); scope.cancel(); runCatching { recorder?.stop() }
        voice.destroy(); stopForeground(STOP_FOREGROUND_REMOVE); super.onDestroy()
    }
    companion object {
        const val STOP = "com.aura.companion.STOP_OFFLINE_WAKE"
        private val running = MutableStateFlow(false)
        val isRunning = running.asStateFlow()
        private val status = MutableStateFlow("Wake nền chưa bật")
        val currentStatus = status.asStateFlow()
        private val echoCancellation = MutableStateFlow(false)
        val hasEchoCancellation = echoCancellation.asStateFlow()
    }
}
