package com.aura.companion.notifications

import android.app.*
import android.content.Intent
import android.media.*
import android.os.*
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import androidx.core.app.NotificationCompat
import com.aura.companion.MainActivity
import com.aura.companion.R
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.File

/** Explicit user-started readout. Never starts on boot or a notification callback. */
class MessageReadoutService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private data class Item(val notificationId: String, val revision: String, val receivedAt: Long)
    private val queue = Channel<Item>(4, BufferOverflow.DROP_OLDEST)
    private val handler = Handler(Looper.getMainLooper())
    private val audio by lazy { getSystemService(AudioManager::class.java) }
    private var tts: TextToSpeech? = null
    private val ready = CompletableDeferred<Boolean>()
    @Volatile private var synthesis: Pair<String, CompletableDeferred<Boolean>>? = null
    private var player: MediaPlayer? = null
    private var playback: CompletableDeferred<Boolean>? = null
    private var focus: AudioFocusRequest? = null
    private var worker: Job? = null
    private val deviceCallback = object : AudioDeviceCallback() {
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) {
            if (removed.any { it.id == player?.preferredDevice?.id }) stopAudio()
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null
    override fun onCreate() {
        super.onCreate()
        audio.registerAudioDeviceCallback(deviceCallback, handler)
        tts = TextToSpeech(this) { status ->
            val engine = tts
            val voice = if (status == TextToSpeech.SUCCESS) engine?.voices?.firstOrNull {
                it.locale.language == "vi" && !it.isNetworkConnectionRequired &&
                    TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty()
            } else null
            if (voice != null) { engine?.voice = voice; ready.complete(true) }
            else { ready.complete(false); state.value = "Thiếu giọng tiếng Việt ngoại tuyến" }
        }
        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) { synthesis?.takeIf { it.first == id }?.second?.complete(true) }
            @Deprecated("Platform callback") override fun onError(id: String?) { synthesis?.takeIf { it.first == id }?.second?.complete(false) }
        })
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { stopSelf(); return START_NOT_STICKY }
        if (!NotificationReplyBridge.allowed(this)) { stopSelf(); return START_NOT_STICKY }
        val channel = "aura_message_readout"
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(channel, "Aura đọc tin qua tai nghe", NotificationManager.IMPORTANCE_LOW))
        val stop = PendingIntent.getService(this, 211, Intent(this, MessageReadoutService::class.java).setAction(STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val open = PendingIntent.getActivity(this, 212, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        startForeground(21121, NotificationCompat.Builder(this, channel).setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Aura đọc tin qua tai nghe").setContentText("Tin mới qua đầu ra ngoài; áp dụng cài đặt đọc khi khóa màn hình")
            .setContentIntent(open).setOngoing(true).addAction(0, "Dừng đọc tin", stop).build())
        current = this; running.value = true; state.value = "Chờ tin nhắn mới qua tai nghe"
        if (worker == null) worker = scope.launch {
            if (withTimeoutOrNull(10_000) { ready.await() } != true) { stopSelf(); return@launch }
            for (item in queue) {
                try { read(item) } catch (cancelled: CancellationException) { throw cancelled }
                catch (_: Exception) { state.value = "Chưa đọc được tin; không phát qua loa điện thoại" }
            }
        }
        return START_NOT_STICKY
    }

    private fun externalOutput() = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS).firstOrNull {
        it.type in setOf(AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_WIRED_HEADSET,
            AudioDeviceInfo.TYPE_USB_HEADSET, AudioDeviceInfo.TYPE_BLUETOOTH_A2DP, AudioDeviceInfo.TYPE_BLE_HEADSET)
    }
    private fun locked() = getSystemService(KeyguardManager::class.java)?.isDeviceLocked != false &&
        !getSharedPreferences(AuraNotificationListener.STORE, MODE_PRIVATE).getBoolean(READ_LOCKED, false)
    private suspend fun read(item: Item) {
        val message = NotificationReplyBridge.inbox.snapshot().singleOrNull {
            it.id == item.notificationId && it.revision == item.revision } ?: return
        val output = externalOutput()
        if (!ReadoutPolicy.allows(message.packageName, SystemClock.elapsedRealtime()-item.receivedAt,
                NotificationReplyBridge.allowed(this), locked(), output != null)) return
        val file = File.createTempFile("message-readout-", ".wav", cacheDir)
        try {
            val id = java.util.UUID.randomUUID().toString()
            val completed = CompletableDeferred<Boolean>()
            synthesis = id to completed
            val text = "${message.recipient}: ${message.text}".take(700)
            if (tts?.synthesizeToFile(text, Bundle(), file, id) != TextToSpeech.SUCCESS) return
            if (withTimeoutOrNull(15_000) { completed.await() } != true || file.length() !in 1..4_000_000) return
            if (locked() || !NotificationReplyBridge.allowed(this) || externalOutput()?.id != output?.id ||
                NotificationReplyBridge.inbox.snapshot().none { it.id == item.notificationId && it.revision == item.revision } ||
                SystemClock.elapsedRealtime()-item.receivedAt > 30_000) return
            // Do not compete with a foreground voice capture. Mute background wake
            // before this app's own notification audio can reach its microphone.
            if (!com.aura.companion.voice.VoiceCapturePriority.backgroundAllowed()) return
            com.aura.companion.voice.VoiceCapturePriority.beginForeground(this)
            val attrs = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
            focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(attrs).setOnAudioFocusChangeListener({ change ->
                    if (change < 0) stopAudio()
                }, handler).build()
            if (audio.requestAudioFocus(focus!!) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) return
            val done = CompletableDeferred<Boolean>(); playback = done
            val media = MediaPlayer(); player = media
            media.setAudioAttributes(attrs); media.setVolume(0f, 0f)
            if (!media.setPreferredDevice(output)) return
            fun verifyRoute() {
                if (player !== media) return
                if (!media.isPlaying) return
                val routed = media.routedDevice
                if (routed?.id == output?.id && !locked() && NotificationReplyBridge.allowed(this)) media.setVolume(1f, 1f)
                else stopAudio()
            }
            media.addOnRoutingChangedListener({ verifyRoute() }, handler)
            media.setOnPreparedListener { it.start(); handler.postDelayed({ verifyRoute() }, 100) }
            media.setOnCompletionListener { done.complete(true) }
            media.setOnErrorListener { _, _, _ -> done.complete(false); true }
            media.setDataSource(file.absolutePath); media.prepareAsync()
            state.value = "Đang đọc tin qua đầu ra ngoài đã chọn"
            withTimeoutOrNull(60_000) { done.await() }
        } finally {
            synthesis = null
            stopAudio(); tts?.stop()
            com.aura.companion.voice.VoiceCapturePriority.endForeground(this)
            // This file was created only for this utterance in this app's cache.
            file.delete()
            if (running.value) state.value = "Chờ tin nhắn mới qua tai nghe"
        }
    }

    private fun stopAudio() {
        val media = player; player = null
        runCatching { media?.setVolume(0f, 0f); media?.release() }
        playback?.complete(false); playback = null
        focus?.let { audio.abandonAudioFocusRequest(it) }; focus = null
    }
    override fun onDestroy() {
        if (current === this) current = null
        running.value = false; queue.close(); scope.cancel(); stopAudio()
        if (!state.value.startsWith("Thiếu")) state.value = "Đã dừng đọc tin qua tai nghe"
        com.aura.companion.voice.VoiceCapturePriority.endForeground(this)
        tts?.stop(); tts?.shutdown(); tts = null
        runCatching { audio.unregisterAudioDeviceCallback(deviceCallback) }
        stopForeground(STOP_FOREGROUND_REMOVE); super.onDestroy()
    }
    companion object {
        const val STOP = "com.aura.companion.STOP_MESSAGE_READOUT"
        const val READ_LOCKED = "read_messages_when_locked"
        @Volatile private var current: MessageReadoutService? = null
        private val running = MutableStateFlow(false)
        val isRunning = running.asStateFlow()
        private val state = MutableStateFlow("Chưa bật đọc tin")
        val status = state.asStateFlow()
        fun revoke(context: android.content.Context) {
            current?.let { service ->
                if (Looper.myLooper() == Looper.getMainLooper()) service.stopAudio()
                else service.handler.post { service.stopAudio() }
            }
            context.stopService(Intent(context, MessageReadoutService::class.java))
        }
        fun offer(notificationId: String) {
            val service = current ?: return
            val message = NotificationReplyBridge.inbox.snapshot().singleOrNull { it.id == notificationId } ?: return
            service.queue.trySend(Item(message.id, message.revision, SystemClock.elapsedRealtime()))
        }
    }
}
