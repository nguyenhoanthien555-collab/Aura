package com.aura.companion.voice

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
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

    // --- Speech-to-Text (STT) ---
    private var speechRecognizer: SpeechRecognizer? = null

    private val _isListening = MutableStateFlow(false)
    val isListening: StateFlow<Boolean> = _isListening.asStateFlow()

    private val _rmsDb = MutableStateFlow(0f)
    val rmsDb: StateFlow<Float> = _rmsDb.asStateFlow()

    private val _partialTranscript = MutableStateFlow("")
    val partialTranscript: StateFlow<String> = _partialTranscript.asStateFlow()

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

    /**
     * Activates on-device speech recognition to capture spoken user query.
     */
    fun startListening(
        onResult: (String) -> Unit,
        onError: (String) -> Unit,
        onSilenceTimeout: (() -> Unit)? = null,
        onDeviceOnly: Boolean = false,
        onPartialResult: ((String) -> Unit)? = null,
    ) {
        mainHandler.post {
            if (onDeviceOnly && (android.os.Build.VERSION.SDK_INT < 31 ||
                    !SpeechRecognizer.isOnDeviceRecognitionAvailable(context))) {
                onError("Thiết bị chưa có nhận diện giọng nói ngoại tuyến. Cậu có thể bắt đầu cuộc gọi thông thường.")
                return@post
            }
            if (!onDeviceOnly && !SpeechRecognizer.isRecognitionAvailable(context)) {
                onError("Thiết bị không hỗ trợ nhận diện giọng nói (SpeechRecognizer)")
                return@post
            }

            stopListening()
            _partialTranscript.value = ""
            val finalDelivered = java.util.concurrent.atomic.AtomicBoolean(false)
            VoiceCapturePriority.beginForeground(this@AuraVoiceManager)

            try {
                speechRecognizer = (if (onDeviceOnly && android.os.Build.VERSION.SDK_INT >= 31)
                    SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
                    else SpeechRecognizer.createSpeechRecognizer(context)).apply {
                    setRecognitionListener(object : RecognitionListener {
                        override fun onReadyForSpeech(params: Bundle?) {
                            _isListening.value = true
                            _rmsDb.value = 0f
                            _partialTranscript.value = ""
                        }

                        override fun onBeginningOfSpeech() { onSpeechStartedListener?.invoke() }

                        override fun onRmsChanged(rmsdB: Float) {
                            _rmsDb.value = rmsdB.coerceAtLeast(0f)
                        }

                        override fun onBufferReceived(buffer: ByteArray?) {}

                        override fun onEndOfSpeech() {
                            _rmsDb.value = 0f
                        }

                        override fun onError(error: Int) {
                            _isListening.value = false
                            _rmsDb.value = 0f
                            _partialTranscript.value = ""
                            try {
                                speechRecognizer?.destroy()
                            } catch (_: Exception) {}
                            speechRecognizer = null
                            VoiceCapturePriority.endForeground(this@AuraVoiceManager)
                            if (!finalDelivered.compareAndSet(false, true)) return
                            val errorMsg = mapSpeechError(error)
                            if (error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                                onSilenceTimeout?.invoke()
                            } else {
                                onError(errorMsg)
                            }
                        }

                        override fun onResults(results: Bundle?) {
                            _isListening.value = false
                            _rmsDb.value = 0f
                            val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                            val recognized = matches?.firstOrNull()?.trim()
                            _partialTranscript.value = ""
                            try {
                                speechRecognizer?.destroy()
                            } catch (_: Exception) {}
                            speechRecognizer = null
                            VoiceCapturePriority.endForeground(this@AuraVoiceManager)
                            if (!recognized.isNullOrBlank() && finalDelivered.compareAndSet(false, true)) {
                                onResult(recognized)
                            }
                        }

                        override fun onPartialResults(partialResults: Bundle?) {
                            if (finalDelivered.get()) return
                            val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                            val partial = matches?.firstOrNull()?.trim().orEmpty()
                            if (partial.isNotBlank() && partial != _partialTranscript.value) {
                                _partialTranscript.value = partial
                                onPartialResult?.invoke(partial)
                            }
                        }

                        override fun onEvent(eventType: Int, params: Bundle?) {}
                    })
                }

                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, "vi-VN")
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "vi-VN")
                    putExtra(RecognizerIntent.EXTRA_ONLY_RETURN_LANGUAGE_PREFERENCE, false)
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
                }

                speechRecognizer?.startListening(intent)
            } catch (e: Exception) {
                Log.e(TAG, "Failed to start speech recognition", e)
                _isListening.value = false
                VoiceCapturePriority.endForeground(this@AuraVoiceManager)
                onError("Lỗi khởi động micro: ${e.message}")
            }
        }
    }

    /** Stops recording and processes speech input. */
    fun stopListening() {
        runOnMain {
            try {
                speechRecognizer?.stopListening()
                speechRecognizer?.destroy()
            } catch (e: Exception) {
                Log.e(TAG, "Error stopping speech recognizer", e)
            } finally {
                speechRecognizer = null
                VoiceCapturePriority.endForeground(this@AuraVoiceManager)
                _isListening.value = false
                _rmsDb.value = 0f
            }
        }
    }

    /** Cancels listening immediately without processing. */
    fun cancelListening() {
        runOnMain {
            try {
                speechRecognizer?.cancel()
                speechRecognizer?.destroy()
            } catch (e: Exception) {
                Log.e(TAG, "Error cancelling speech recognizer", e)
            } finally {
                speechRecognizer = null
                VoiceCapturePriority.endForeground(this@AuraVoiceManager)
                _isListening.value = false
                _rmsDb.value = 0f
            }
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
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Không nhận thấy giọng nói"
        else -> "Lỗi nhận diện giọng nói (Mã $errorCode)"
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
        stopSpeaking()
        stopListening()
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
