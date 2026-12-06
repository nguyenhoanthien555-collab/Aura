package com.aura.companion.voice

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import com.aura.companion.data.settings.SettingsProvider
import com.aura.companion.data.remote.ApiFactory
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.io.FileOutputStream
import java.net.URLEncoder
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * Mobile Voice Engine for Aura Companion.
 * Provides on-device Text-to-Speech (TTS) and Speech-to-Text (STT) for hands-free audio conversation.
 * Optimized for natural Vietnamese (vi-VN) with English (en-US) fallback.
 */
class AuraVoiceManager(
    private val context: Context,
    private val serverUrlProvider: (() -> String)? = null,
    private val tokenProvider: (() -> String)? = null,
    private val settingsProvider: SettingsProvider? = null,
) : TextToSpeech.OnInitListener {

    companion object {
        private const val TAG = "AuraVoiceManager"
        private const val UTTERANCE_PREFIX = "aura_voice_"
        const val MAX_TTS_QUEUE_DEPTH = 6

        /** Clean text for speech synthesis so symbols and markdown don't sound awkward. */
        fun cleanForSpeech(raw: String): String {
            return raw
                // Strip code fences: ```language ... ```
                .replace(Regex("```[\\s\\S]*?```"), " ")
                // Strip inline code: `code`
                .replace(Regex("`[^`]*`"), " ")
                // Strip markdown images: ![alt](url)
                .replace(Regex("!\\[[^\\]]*\\]\\([^)]*\\)"), " ")
                // Convert markdown links: [label](url) -> label
                .replace(Regex("\\[([^\\]]+)\\]\\([^)]*\\)"), "$1")
                // Strip headers, bullet markers, blockquotes, bold/italic markers
                .replace(Regex("[#*~_>|]"), " ")
                // Strip extra consecutive whitespace
                .replace(Regex("\\s+"), " ")
                .trim()
        }

        /** Detects standard exit/goodbye phrases in Vietnamese and English. */
        fun isExitPhrase(phrase: String): Boolean {
            val p = phrase.lowercase(Locale.ROOT).trim()
            val exits = listOf(
                "tạm biệt", "dừng lại", "nghỉ thôi", "dừng cuộc gọi",
                "kết thúc", "goodbye", "stop", "bye bye", "tắt micro",
                "hẹn gặp lại", "thôi nhé", "nghỉ ngơi đi"
            )
            return exits.any { p.contains(it) }
        }
    }


    private val mainHandler = Handler(Looper.getMainLooper())

    // --- Neural Cloud Speech & Local Audio Player ---
    private val voiceScope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private var activeTtsJob: Job? = null
    private var mediaPlayer: MediaPlayer? = null
    private var currentAudioFile: File? = null
    private var prefetchedAudioFile: File? = null
    private val prefetchLock = Any()
    private val prefetchGeneration = java.util.concurrent.atomic.AtomicLong(0)
    private var prefetchedSpeechKey = ""

    fun adoptPrefetched(file: File, text: String) {
        prefetchGeneration.incrementAndGet()
        synchronized(prefetchLock) {
            if(file.exists() && file.length()>0) {
                prefetchedAudioFile=file
                prefetchedSpeechKey="${serverUrlProvider?.invoke()?.trimEnd('/')}|vi-VN-HoaiMyNeural|+8Hz|+5%|${cleanForSpeech(text)}"
            }
        }
    }
    private val audioManager = context.getSystemService(AudioManager::class.java)
    private var audioFocusRequest: AudioFocusRequest? = null
    private val audioFocusListener = AudioManager.OnAudioFocusChangeListener { change ->
        if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
            stopSpeaking()
        }
    }

    // --- Bounded Sentence TTS Queue (Plan F2-04, F3-05, V03, V04) ---
    private data class QueuedSentence(val text: String, val turnToken: String, val generation: Long)
    private val speechGeneration = java.util.concurrent.atomic.AtomicLong(0)
    private val queueLock = Any()
    private val sentenceQueue = ArrayDeque<QueuedSentence>()
    private var activeQueueTurnToken: String? = null
    private var queuePlaying = false
    private var speechRateOverride: Float? = null

    private fun effectiveSpeechRate(): Float =
        (speechRateOverride ?: settingsProvider?.current?.voiceSpeechRate ?: 1.0f).coerceIn(0.75f, 1.5f)

    fun setSpeechRate(rate: Float) {
        val clamped = rate.coerceIn(0.75f, 1.5f)
        speechRateOverride = clamped
        runCatching { tts?.setSpeechRate(clamped) }
    }

    /** Formats [effectiveSpeechRate] into Edge-TTS percentage string, e.g. "+15%" or "-15%". */
    private fun edgeRateString(): String {
        val pct = kotlin.math.round((effectiveSpeechRate() - 1.0f) * 100f).toInt()
        return if (pct >= 0) "+${pct}%" else "${pct}%"
    }

    /**
     * Enqueues a clean sentence for sequential streaming playback bound to [turnToken].
     * Switching to a new [turnToken] flushes any stale previous turn automatically.
     * Queue depth is bounded to [MAX_TTS_QUEUE_DEPTH] to prevent runaway backlog.
     */
    fun enqueueSentence(sentence: String, turnToken: String) {
        val cleaned = cleanForSpeech(sentence)
        if (cleaned.isBlank()) return

        var shouldStartDrain = false
        synchronized(queueLock) {
            if (activeQueueTurnToken != null && activeQueueTurnToken != turnToken) {
                sentenceQueue.clear()
                speechGeneration.incrementAndGet()
                queuePlaying = false
            }
            activeQueueTurnToken = turnToken
            val gen = speechGeneration.get()
            if (sentenceQueue.size >= MAX_TTS_QUEUE_DEPTH) {
                val tail = sentenceQueue.removeLast()
                val merged = "${tail.text} $cleaned".take(500)
                sentenceQueue.addLast(tail.copy(text = merged))
            } else {
                sentenceQueue.addLast(QueuedSentence(cleaned, turnToken, gen))
            }
            if (!queuePlaying) {
                queuePlaying = true
                shouldStartDrain = true
            }
        }
        if (shouldStartDrain) {
            drainNextQueuedSentence()
        }
    }

    /** Current pending sentence count (useful for unit tests & diagnostics). */
    fun pendingQueueSize(): Int = synchronized(queueLock) { sentenceQueue.size }

    private fun drainNextQueuedSentence() {
        val next = synchronized(queueLock) {
            while (sentenceQueue.isNotEmpty()) {
                val head = sentenceQueue.removeFirst()
                if (head.generation == speechGeneration.get()) {
                    return@synchronized head
                }
            }
            queuePlaying = false
            null
        }
        if (next == null) {
            _isSpeaking.value = false
            abandonAudioFocus()
            mainHandler.postDelayed({
                if (!_isSpeaking.value) onSpeechDoneListener?.invoke()
            }, 350L)
            return
        }
        if (!requestAudioFocus()) {
            synchronized(queueLock) {
                sentenceQueue.clear()
                queuePlaying = false
            }
            return
        }

        val serverUrl = serverUrlProvider?.invoke()?.trimEnd('/')
        val useCloud = settingsProvider?.current?.isStandalone != true &&
            !serverUrl.isNullOrBlank() &&
            (serverUrl.startsWith("http://") || serverUrl.startsWith("https://"))

        if (useCloud && serverUrl != null) {
            activeTtsJob = voiceScope.launch {
                val success = synthesizeAndPlayCloud(
                    text = next.text,
                    serverUrl = serverUrl,
                    rate = edgeRateString(),
                    fromQueue = true,
                    generation = next.generation,
                )
                if (!success && next.generation == speechGeneration.get()) {
                    withContext(Dispatchers.Main) {
                        speakNativeInternal(next.text, TextToSpeech.QUEUE_FLUSH, fromQueue = true, generation = next.generation)
                    }
                }
            }
        } else {
            runOnMain {
                speakNativeInternal(next.text, TextToSpeech.QUEUE_FLUSH, fromQueue = true, generation = next.generation)
            }
        }
    }
    private val httpClient: OkHttpClient by lazy {
        (settingsProvider?.let { ApiFactory.client(it).newBuilder() } ?: OkHttpClient.Builder())
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .followRedirects(false)
            .followSslRedirects(false)
            .build()
    }

    // --- Text-to-Speech (TTS) ---
    private var tts: TextToSpeech? = null
    private var isTtsInitialized = false
    private var activeLocale = Locale("vi", "VN")

    private val _isSpeaking = MutableStateFlow(false)
    val isSpeaking: StateFlow<Boolean> = _isSpeaking.asStateFlow()

    /** Callback invoked when Aura finishes speaking an utterance (with echo mitigation delay). */
    var onSpeechDoneListener: (() -> Unit)? = null
    var onSpeechStartedListener: (() -> Unit)? = null
    @Volatile internal var onPlaybackStartedListener: (() -> Unit)? = null

    // --- Speech-to-Text (STT) ---
    private var speechRecognizer: SpeechRecognizer? = null
    private var speechRequest = 0L
    private var speechClosed = false

    private val _isListening = MutableStateFlow(false)
    val isListening: StateFlow<Boolean> = _isListening.asStateFlow()

    private val _rmsDb = MutableStateFlow(0f)
    val rmsDb: StateFlow<Float> = _rmsDb.asStateFlow()

    private val _partialTranscript = MutableStateFlow("")
    val partialTranscript: StateFlow<String> = _partialTranscript.asStateFlow()

    // --- JNI VAD & Bounded PCM16 Recovery Hook (rust/mobile-rs S5.3) ---
    private val vadRecoveryLock = Any()
    private var vadSessionHandle: Long = 0L
    private var pcmRingHandle: Long = 0L
    private var vadRingCapacitySamples: Int = 32_000

    private val _vadSpeechActive = MutableStateFlow(false)
    val vadSpeechActive: StateFlow<Boolean> = _vadSpeechActive.asStateFlow()

    private val _vadRecoveryActive = MutableStateFlow(false)
    val vadRecoveryActive: StateFlow<Boolean> = _vadRecoveryActive.asStateFlow()

    var onVadSpeechEndedListener: ((ByteArray) -> Unit)? = null
    var onVadRecoveryNeededListener: ((Int) -> Unit)? = null

    init {
        initTts()
    }

    private fun initTts() {
        try {
            tts = TextToSpeech(context.applicationContext, this)
        } catch (e: Exception) {
            Log.e(TAG, "Failed to instantiate TextToSpeech", e)
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            val ttsEngine = tts ?: return
            val viLocale = Locale("vi", "VN")
            val viResult = ttsEngine.isLanguageAvailable(viLocale)

            if (viResult >= TextToSpeech.LANG_AVAILABLE) {
                ttsEngine.language = viLocale
                activeLocale = viLocale
                Log.d(TAG, "TTS initialized with Vietnamese locale")
            } else {
                val enLocale = Locale.US
                ttsEngine.language = enLocale
                activeLocale = enLocale
                Log.d(TAG, "Vietnamese not available on device TTS, falling back to US English")
            }

            ttsEngine.setPitch(1.0f)
            ttsEngine.setSpeechRate(effectiveSpeechRate())

            ttsEngine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {
                    _isSpeaking.value = true
                    onPlaybackStartedListener?.invoke()
                }

                override fun onDone(utteranceId: String?) {
                    if (utteranceId?.startsWith("${UTTERANCE_PREFIX}q_") == true) {
                        drainNextQueuedSentence()
                        return
                    }
                    _isSpeaking.value = false
                    abandonAudioFocus()
                    mainHandler.postDelayed({
                        onSpeechDoneListener?.invoke()
                    }, 400L)
                }

                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) {
                    if (utteranceId?.startsWith("${UTTERANCE_PREFIX}q_") == true) {
                        drainNextQueuedSentence()
                        return
                    }
                    _isSpeaking.value = false
                    abandonAudioFocus()
                }

                override fun onError(utteranceId: String?, errorCode: Int) {
                    if (utteranceId?.startsWith("${UTTERANCE_PREFIX}q_") == true) {
                        drainNextQueuedSentence()
                        return
                    }
                    _isSpeaking.value = false
                    abandonAudioFocus()
                    Log.w(TAG, "TTS error on utterance: $utteranceId, code: $errorCode")
                }
            })

            isTtsInitialized = true
        } else {
            Log.e(TAG, "TextToSpeech initialization failed with status: $status")
            isTtsInitialized = false
        }
    }

    /**
     * Pre-fetches speech audio in background without playing it, saving to a local cache file.
     * Ideal for morning briefing or alarm dismiss to achieve 0ms playback latency.
     */
    fun prefetch(
        text: String,
        voice: String = "vi-VN-HoaiMyNeural",
        pitch: String = "+8Hz",
        rate: String = "+5%"
    ) {
        val cleaned = cleanForSpeech(text)
        if (cleaned.isBlank()) return
        val serverUrl = serverUrlProvider?.invoke()?.trimEnd('/') ?: return
        if (!serverUrl.startsWith("http://") && !serverUrl.startsWith("https://")) return
        val generation = prefetchGeneration.incrementAndGet()
        val speechKey = "$serverUrl|$voice|$pitch|$rate|$cleaned"

        voiceScope.launch {
            try {
                val response = httpClient.newCall(speechRequest(cleaned,serverUrl,voice,pitch,rate)).execute()
                if (response.isSuccessful) {
                    val body = response.body
                    if (body != null) {
                        val tempFile = File(context.cacheDir, "aura_prefetched_briefing_${System.currentTimeMillis()}.mp3")
                        FileOutputStream(tempFile).use { fos ->
                            body.byteStream().use { bis -> bis.copyTo(fos) }
                        }
                        if (tempFile.length() > 0L) {
                            synchronized(prefetchLock) {
                                if (generation == prefetchGeneration.get()) {
                                    prefetchedAudioFile?.delete()
                                    prefetchedAudioFile = tempFile
                                    prefetchedSpeechKey = speechKey
                                } else {
                                    tempFile.delete()
                                }
                            }
                            Log.i(TAG, "Prefetched cute morning briefing audio successfully (${tempFile.length()} bytes)")
                        }
                    }
                }
                response.close()
            } catch (e: Exception) {
                Log.w(TAG, "Prefetch cute TTS audio encountered exception: ${e.message}")
            }
        }
    }

    /**
     * Plays the pre-fetched audio file if ready, or immediately initiates speech synthesis.
     */
    fun playPrefetchedOrSpeak(
        text: String,
        voice: String = "vi-VN-HoaiMyNeural",
        pitch: String = "+8Hz",
        rate: String = "+5%",
        queueMode: Int = TextToSpeech.QUEUE_FLUSH
    ) {
        val speechKey = "${serverUrlProvider?.invoke()?.trimEnd('/')}|$voice|$pitch|$rate|${cleanForSpeech(text)}"
        val prefetched = synchronized(prefetchLock) {
            if (speechKey == prefetchedSpeechKey) prefetchedAudioFile.also {
                prefetchedAudioFile = null
                prefetchedSpeechKey = ""
            } else null
        }
        if (prefetched != null && prefetched.exists() && prefetched.length() > 0L) {
            stopSpeaking()
            if (requestAudioFocus()) {
                playAudioFile(prefetched)
                return
            }
        }
        speak(text, voice = voice, pitch = pitch, rate = rate, queueMode = queueMode)
    }

    /**
     * Speaks the given text.
     * Prioritizes high-fidelity Vietnamese Microsoft Edge neural TTS via server with tuned natural/cute pitch.
     * Automatically and transparently falls back to on-device Android TextToSpeech if offline or on error.
     */
    fun speak(
        text: String,
        voice: String = "vi-VN-HoaiMyNeural",
        pitch: String = "+8Hz",
        rate: String = "+5%",
        queueMode: Int = TextToSpeech.QUEUE_FLUSH
    ) {
        val cleaned = cleanForSpeech(text)
        if (cleaned.isBlank()) return

        stopSpeaking()
        if (!requestAudioFocus()) return

        val serverUrl = serverUrlProvider?.invoke()?.trimEnd('/')
        val useCloud = settingsProvider?.current?.isStandalone != true &&
            !serverUrl.isNullOrBlank() &&
            (serverUrl.startsWith("http://") || serverUrl.startsWith("https://"))
        if (useCloud && serverUrl != null) {
            val gen = speechGeneration.get()
            activeTtsJob = voiceScope.launch {
                val success = synthesizeAndPlayCloud(
                    text = cleaned,
                    serverUrl = serverUrl,
                    voice = voice,
                    pitch = pitch,
                    rate = rate,
                    fromQueue = false,
                    generation = gen,
                )
                if (!success && gen == speechGeneration.get()) {
                    withContext(Dispatchers.Main) {
                        speakNative(cleaned, queueMode)
                    }
                }
            }
        } else {
            speakNative(cleaned, queueMode)
        }
    }

    /**
     * Speaks the given text using Android's native on-device TTS engine.
     */
    fun speakNative(text: String, queueMode: Int = TextToSpeech.QUEUE_FLUSH) {
        speakNativeInternal(text, queueMode, fromQueue = false, generation = speechGeneration.get())
    }

    private fun speakNativeInternal(
        text: String,
        queueMode: Int,
        fromQueue: Boolean,
        generation: Long,
    ) {
        if (generation != speechGeneration.get()) return
        if (!isTtsInitialized || tts == null) {
            Log.w(TAG, "Cannot speak natively: TTS not initialized yet")
            if (fromQueue) drainNextQueuedSentence()
            return
        }

        val cleaned = cleanForSpeech(text)
        if (cleaned.isBlank()) {
            if (fromQueue) drainNextQueuedSentence()
            return
        }
        if (!requestAudioFocus()) {
            if (fromQueue) {
                synchronized(queueLock) {
                    sentenceQueue.clear()
                    queuePlaying = false
                }
            }
            return
        }

        val prefix = if (fromQueue) "${UTTERANCE_PREFIX}q_" else UTTERANCE_PREFIX
        val utteranceId = "${prefix}${System.currentTimeMillis()}"
        val params = Bundle().apply {
            putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1.0f)
        }

        try {
            tts?.setSpeechRate(effectiveSpeechRate())
            val status = tts?.speak(cleaned, queueMode, params, utteranceId)
            if (status != TextToSpeech.SUCCESS) {
                _isSpeaking.value = false
                if (fromQueue) drainNextQueuedSentence()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Exception during tts.speak", e)
            _isSpeaking.value = false
            if (fromQueue) drainNextQueuedSentence()
        }
    }

    private suspend fun synthesizeAndPlayCloud(
        text: String,
        serverUrl: String,
        voice: String = "vi-VN-HoaiMyNeural",
        pitch: String = "+8Hz",
        rate: String = "+5%",
        fromQueue: Boolean = false,
        generation: Long = speechGeneration.get(),
    ): Boolean {
        return withContext(Dispatchers.IO) {
            var tempFile: File? = null
            try {
                val response = httpClient.newCall(speechRequest(text,serverUrl,voice,pitch,rate)).execute()
                if (!response.isSuccessful) {
                    Log.w(TAG, "Cloud TTS returned non-200 status: ${response.code}")
                    response.close()
                    return@withContext false
                }

                val body = response.body ?: run {
                    response.close()
                    return@withContext false
                }

                tempFile = File(context.cacheDir, "aura_tts_${System.currentTimeMillis()}.mp3")
                FileOutputStream(tempFile).use { fos ->
                    body.byteStream().use { bis ->
                        bis.copyTo(fos)
                    }
                }
                response.close()

                if (tempFile.length() == 0L) {
                    tempFile.delete()
                    return@withContext false
                }

                val audioFile = tempFile
                if (generation != speechGeneration.get()) {
                    audioFile.delete()
                    return@withContext true
                }
                withContext(Dispatchers.Main) {
                    playAudioFile(audioFile, fromQueue = fromQueue, generation = generation)
                }
                true
            } catch (e: Exception) {
                Log.w(TAG, "Cloud TTS synthesis failed, will fallback to native TTS: ${e.message}")
                try {
                    tempFile?.delete()
                } catch (_: Exception) {}
                false
            }
        }
    }

    private fun speechRequest(text:String,serverUrl:String,voice:String,pitch:String,rate:String):Request {
        val snapshot=settingsProvider?.current
        val configured=(snapshot?.serverUrl ?: serverUrlProvider?.invoke()).orEmpty().trimEnd('/')
        if(configured!=serverUrl.trimEnd('/')) throw java.io.IOException("Server configuration changed")
        val payload=buildJsonObject {
            put("text",text.take(4000));put("voice",voice);put("pitch",pitch);put("rate",rate)
        }.toString().toRequestBody("application/json".toMediaType())
        val request=Request.Builder().url("$serverUrl/api/voice/tts").post(payload)
        val token=(snapshot?.authToken ?: tokenProvider?.invoke()).orEmpty().trim()
        if(token.isNotEmpty())request.header("Authorization","Bearer $token")
        return request.build()
    }

    private fun playAudioFile(
        file: File,
        fromQueue: Boolean = false,
        generation: Long = speechGeneration.get(),
    ) {
        if (generation != speechGeneration.get()) {
            runCatching { file.delete() }
            return
        }
        try {
            val mp = MediaPlayer().apply {
                setDataSource(file.absolutePath)
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .build()
                )
                setOnCompletionListener { player ->
                    try {
                        player.release()
                    } catch (_: Exception) {}
                    if (mediaPlayer == player) {
                        mediaPlayer = null
                    }
                    try {
                        file.delete()
                    } catch (_: Exception) {}
                    if (currentAudioFile == file) currentAudioFile = null
                    if (fromQueue && generation == speechGeneration.get()) {
                        drainNextQueuedSentence()
                        return@setOnCompletionListener
                    }
                    _isSpeaking.value = false
                    abandonAudioFocus()
                    mainHandler.postDelayed({
                        onSpeechDoneListener?.invoke()
                    }, 400L)
                }
                setOnErrorListener { player, what, extra ->
                    Log.w(TAG, "MediaPlayer error: what=$what, extra=$extra")
                    try {
                        player.release()
                    } catch (_: Exception) {}
                    if (mediaPlayer == player) {
                        mediaPlayer = null
                    }
                    try {
                        file.delete()
                    } catch (_: Exception) {}
                    if (currentAudioFile == file) currentAudioFile = null
                    if (fromQueue && generation == speechGeneration.get()) {
                        drainNextQueuedSentence()
                        return@setOnErrorListener true
                    }
                    _isSpeaking.value = false
                    abandonAudioFocus()
                    true
                }
                prepare()
                start()
            }
            mediaPlayer = mp
            currentAudioFile = file
            _isSpeaking.value = true
            onPlaybackStartedListener?.invoke()
        } catch (e: Exception) {
            Log.e(TAG, "Failed to start MediaPlayer for synthesized speech", e)
            try {
                file.delete()
            } catch (_: Exception) {}
            _isSpeaking.value = false
            if (fromQueue && generation == speechGeneration.get()) {
                drainNextQueuedSentence()
            }
        }
    }

    /** Stops any currently ongoing speech playback and clears queued sentences immediately. */
    fun stopSpeaking() {
        speechGeneration.incrementAndGet()
        synchronized(queueLock) {
            sentenceQueue.clear()
            queuePlaying = false
            activeQueueTurnToken = null
        }
        activeTtsJob?.cancel()
        activeTtsJob = null
        abandonAudioFocus()

        runOnMain {
            try {
                mediaPlayer?.let { mp ->
                    if (mp.isPlaying) {
                        mp.stop()
                    }
                    mp.release()
                }
            } catch (e: Exception) {
                Log.e(TAG, "Exception during mediaPlayer stop", e)
            } finally {
                mediaPlayer = null
                currentAudioFile?.let { file ->
                    try {
                        file.delete()
                    } catch (_: Exception) {}
                }
                currentAudioFile = null
            }
        }

        try {
            tts?.stop()
        } catch (e: Exception) {
            Log.e(TAG, "Exception during tts.stop", e)
        } finally {
            _isSpeaking.value = false
        }
    }

    private fun runOnMain(action: () -> Unit) {
        if (Looper.myLooper() == Looper.getMainLooper()) action() else mainHandler.post { action() }
    }

    private fun requestAudioFocus(): Boolean {
        val manager = audioManager ?: return false
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            val request = audioFocusRequest ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANCE_ACCESSIBILITY)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setOnAudioFocusChangeListener(audioFocusListener)
                .setWillPauseWhenDucked(false)
                .build()
                .also { audioFocusRequest = it }
            return manager.requestAudioFocus(request) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        }
        @Suppress("DEPRECATION")
        return manager.requestAudioFocus(
            audioFocusListener,
            AudioManager.STREAM_MUSIC,
            AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK,
        ) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
    }

    private fun abandonAudioFocus() {
        val manager = audioManager ?: return
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O) {
            audioFocusRequest?.let(manager::abandonAudioFocusRequest)
        } else {
            @Suppress("DEPRECATION")
            manager.abandonAudioFocus(audioFocusListener)
        }
    }

    /** Captures a spoken query through the Android speech service. */
    fun startListening(
        onResult: (String) -> Unit,
        onError: (String) -> Unit,
        onSilenceTimeout: (() -> Unit)? = null,
        onDeviceOnly: Boolean = false,
        onPartialResult: ((String) -> Unit)? = null,
        onSpeechEnded: ((Long) -> Unit)? = null,
    ) {
        runOnMain {
            if (speechClosed) return@runOnMain
            finishSpeechCapture(SpeechRecognizer::cancel)
            val request = speechRequest
            val hasOnDeviceService = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
            if (onDeviceOnly && !hasOnDeviceService) {
                onError("Thiết bị chưa có nhận diện giọng nói ngoại tuyến. Cậu có thể bắt đầu cuộc gọi thông thường.")
                return@runOnMain
            }
            val useSystemService = !onDeviceOnly && SpeechRecognizer.isRecognitionAvailable(context)
            if (!useSystemService && !hasOnDeviceService) {
                onError("Thiết bị không hỗ trợ nhận diện giọng nói (SpeechRecognizer)")
                return@runOnMain
            }

            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "vi-VN")
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "vi-VN")
                putExtra(RecognizerIntent.EXTRA_ONLY_RETURN_LANGUAGE_PREFERENCE, false)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            }
            VoiceCapturePriority.beginForeground(this@AuraVoiceManager)

            fun startAttempt(attempt: SpeechRecognitionAttempt) {
                if (speechRequest != request) return
                try {
                    val recognizer = if (attempt.onDevice) {
                        check(Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
                        SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
                    } else {
                        SpeechRecognizer.createSpeechRecognizer(context)
                    }
                    speechRecognizer = recognizer
                    var speechStarted = false
                    fun isCurrent() = speechRequest == request && speechRecognizer === recognizer

                    recognizer.setRecognitionListener(object : RecognitionListener {
                        override fun onReadyForSpeech(params: Bundle?) {
                            if (!isCurrent()) return
                            _isListening.value = true
                            _rmsDb.value = 0f
                            _partialTranscript.value = ""
                        }

                        override fun onBeginningOfSpeech() {
                            if (!isCurrent()) return
                            speechStarted = true
                            onSpeechStartedListener?.invoke()
                        }

                        override fun onRmsChanged(rmsdB: Float) {
                            if (isCurrent()) _rmsDb.value = rmsdB.coerceAtLeast(0f)
                        }

                        override fun onBufferReceived(buffer: ByteArray?) {}

                        override fun onEndOfSpeech() {
                            if (!isCurrent()) return
                            speechStarted = true
                            _rmsDb.value = 0f
                            onSpeechEnded?.invoke(System.nanoTime())
                        }

                        override fun onError(error: Int) {
                            if (!isCurrent()) return
                            val retry = attempt.afterError(error, speechStarted, hasOnDeviceService)
                            if (retry != null) {
                                releaseSpeechRecognizer()
                                Log.i(TAG, "Speech service disconnected before speech. Next attempt: $retry")
                                mainHandler.postDelayed({ startAttempt(retry) }, 250L)
                                return
                            }
                            finishSpeechCapture()
                            if (error == SpeechRecognizer.ERROR_SERVER_DISCONNECTED ||
                                error == SpeechRecognizer.ERROR_AUDIO
                            ) {
                                resetVadRecoverySession()
                                onVadRecoveryNeededListener?.invoke(error)
                            }
                            if (onSilenceTimeout != null && (error == SpeechRecognizer.ERROR_NO_MATCH ||
                                    error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT)
                            ) {
                                onSilenceTimeout()
                            } else {
                                onError(mapSpeechError(error))
                            }
                        }

                        override fun onResults(results: Bundle?) {
                            if (!isCurrent()) return
                            val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                            val recognized = matches?.firstOrNull()?.trim()
                            finishSpeechCapture()
                            if (!recognized.isNullOrBlank()) {
                                onResult(recognized)
                            } else {
                                onSilenceTimeout?.invoke() ?: onError(mapSpeechError(SpeechRecognizer.ERROR_NO_MATCH))
                            }
                        }

                        override fun onPartialResults(partialResults: Bundle?) {
                            if (!isCurrent()) return
                            val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                            val partial = matches?.firstOrNull()?.trim().orEmpty()
                            if (partial.isNotBlank() && partial != _partialTranscript.value) {
                                speechStarted = true
                                _partialTranscript.value = partial
                                onPartialResult?.invoke(partial)
                            }
                        }

                        override fun onEvent(eventType: Int, params: Bundle?) {}
                    })
                    recognizer.startListening(intent)
                } catch (error: RuntimeException) {
                    if (speechRequest != request) return
                    Log.w(TAG, "Could not start speech recognition (${error.javaClass.simpleName})")
                    finishSpeechCapture()
                    onError("Không khởi động được nhận diện giọng nói. Hãy thử lại.")
                }
            }

            startAttempt(if (useSystemService) SpeechRecognitionAttempt.SYSTEM else SpeechRecognitionAttempt.ON_DEVICE)
        }
    }

    /** Stops the capture and invalidates events from its recognizer. */
    fun stopListening() {
        runOnMain { finishSpeechCapture(SpeechRecognizer::stopListening) }
    }

    /** Cancels listening immediately without processing. */
    fun cancelListening() {
        runOnMain { finishSpeechCapture(SpeechRecognizer::cancel) }
    }

    private fun finishSpeechCapture(stop: ((SpeechRecognizer) -> Unit)? = null) {
        speechRequest++
        releaseSpeechRecognizer(stop)
        VoiceCapturePriority.endForeground(this)
    }

    private fun releaseSpeechRecognizer(stop: ((SpeechRecognizer) -> Unit)? = null) {
        val recognizer = speechRecognizer
        speechRecognizer = null
        _isListening.value = false
        _rmsDb.value = 0f
        _partialTranscript.value = ""
        if (recognizer != null) {
            runCatching { stop?.invoke(recognizer) }
            runCatching { recognizer.destroy() }
        }
    }


    private fun mapSpeechError(errorCode: Int): String = when (errorCode) {
        SpeechRecognizer.ERROR_AUDIO -> "Lỗi âm thanh đầu vào"
        SpeechRecognizer.ERROR_CLIENT -> "Lỗi từ client nhận diện"
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Chưa cấp quyền Micro (RECORD_AUDIO)"
        SpeechRecognizer.ERROR_NETWORK -> "Lỗi kết nối mạng khi nhận diện"
        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Hết thời gian chờ mạng"
        SpeechRecognizer.ERROR_NO_MATCH -> "Không nghe rõ câu lệnh"
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "Bộ nhận diện đang bận"
        SpeechRecognizer.ERROR_SERVER -> "Lỗi từ máy chủ nhận diện"
        SpeechRecognizer.ERROR_SERVER_DISCONNECTED -> "Dịch vụ nhận diện giọng nói đã ngắt. Hãy bấm micro để kết nối lại."
        SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED, SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE ->
            "Bộ nhận diện chưa có tiếng Việt. Hãy kiểm tra ngôn ngữ nhận diện trong cài đặt Android."
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Không nhận thấy giọng nói"
        else -> "Lỗi nhận diện giọng nói (Mã $errorCode)"
    }

    // ------------------------------------------------------------------
    // JNI VAD & Bounded PCM16 Recovery (rust/mobile-rs S5.3)
    // ------------------------------------------------------------------

    fun isUsingNativeVad(): Boolean = VoiceNativeBridge.isNativeLoaded

    fun startVadRecoverySession(
        thresholdDb: Float = -38.0f,
        onsetFrames: Int = 2,
        hangoverFrames: Int = 8,
        ringCapacitySamples: Int = 32_000,
    ): Boolean {
        synchronized(vadRecoveryLock) {
            if (vadSessionHandle != 0L) {
                VoiceNativeBridge.destroyVadSession(vadSessionHandle)
                vadSessionHandle = 0L
            }
            if (pcmRingHandle != 0L) {
                VoiceNativeBridge.destroyPcmRingBuffer(pcmRingHandle)
                pcmRingHandle = 0L
            }
            vadRingCapacitySamples = ringCapacitySamples.coerceAtLeast(160)
            vadSessionHandle = VoiceNativeBridge.createVadSession(thresholdDb, onsetFrames, hangoverFrames)
            pcmRingHandle = VoiceNativeBridge.createPcmRingBuffer(vadRingCapacitySamples)
            _vadSpeechActive.value = false
            _vadRecoveryActive.value = vadSessionHandle != 0L && pcmRingHandle != 0L
            return _vadRecoveryActive.value
        }
    }

    fun processRecoveryPcmFrame(pcm16LeBytes: ByteArray): VoiceNativeBridge.VadFrameResult {
        val (vadHandle, ringHandle) = synchronized(vadRecoveryLock) {
            if (vadSessionHandle == 0L || pcmRingHandle == 0L) {
                startVadRecoverySession(ringCapacitySamples = vadRingCapacitySamples)
            }
            vadSessionHandle to pcmRingHandle
        }

        if (ringHandle != 0L && pcm16LeBytes.isNotEmpty()) {
            VoiceNativeBridge.writePcmRingBuffer(ringHandle, pcm16LeBytes)
        }
        val result = if (vadHandle != 0L) {
            VoiceNativeBridge.processVadFrame(vadHandle, pcm16LeBytes)
        } else {
            VoiceNativeBridge.classifyFrameVad(pcm16LeBytes)
        }

        _vadSpeechActive.value = result.isSpeech
        _rmsDb.value = ((result.rmsDb + 96.0f) / 4.8f).coerceIn(0f, 20f)

        if (result.speechStarted) {
            onSpeechStartedListener?.invoke()
        }
        if (result.speechEnded) {
            val captured = if (ringHandle != 0L) {
                VoiceNativeBridge.readPcmRingBuffer(ringHandle, vadRingCapacitySamples)
            } else {
                ByteArray(0)
            }
            onVadSpeechEndedListener?.invoke(captured)
        }
        return result
    }

    fun drainRecoveryAudio(maxSamples: Int = vadRingCapacitySamples): ByteArray {
        val ringHandle = synchronized(vadRecoveryLock) { pcmRingHandle }
        return if (ringHandle != 0L) VoiceNativeBridge.readPcmRingBuffer(ringHandle, maxSamples) else ByteArray(0)
    }

    fun availableRecoverySamples(): Int {
        val ringHandle = synchronized(vadRecoveryLock) { pcmRingHandle }
        return if (ringHandle != 0L) VoiceNativeBridge.availablePcmRingBuffer(ringHandle) else 0
    }

    fun resetVadRecoverySession() {
        synchronized(vadRecoveryLock) {
            if (vadSessionHandle != 0L) VoiceNativeBridge.resetVadSession(vadSessionHandle)
            if (pcmRingHandle != 0L) VoiceNativeBridge.clearPcmRingBuffer(pcmRingHandle)
            _vadSpeechActive.value = false
        }
    }

    fun stopVadRecoverySession() {
        synchronized(vadRecoveryLock) {
            if (vadSessionHandle != 0L) {
                VoiceNativeBridge.destroyVadSession(vadSessionHandle)
                vadSessionHandle = 0L
            }
            if (pcmRingHandle != 0L) {
                VoiceNativeBridge.destroyPcmRingBuffer(pcmRingHandle)
                pcmRingHandle = 0L
            }
            _vadSpeechActive.value = false
            _vadRecoveryActive.value = false
        }
    }

    fun destroy() {
        prefetchGeneration.incrementAndGet()
        synchronized(prefetchLock) {
            prefetchedAudioFile?.delete()
            prefetchedAudioFile = null
            prefetchedSpeechKey = ""
        }
        onSpeechDoneListener = null
        onSpeechStartedListener = null
        onVadSpeechEndedListener = null
        onVadRecoveryNeededListener = null
        stopVadRecoverySession()
        stopSpeaking()
        runOnMain {
            speechClosed = true
            finishSpeechCapture(SpeechRecognizer::cancel)
        }
        voiceScope.cancel()
        try {
            tts?.shutdown()
        } catch (e: Exception) {
            Log.e(TAG, "Error shutting down TTS", e)
        } finally {
            tts = null
            isTtsInitialized = false
        }
    }
}
