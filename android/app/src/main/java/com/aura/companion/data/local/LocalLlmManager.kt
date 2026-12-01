package com.aura.companion.data.local

import android.content.Context
import android.util.Log
import com.arm.aichat.AiChat
import com.arm.aichat.InferenceEngine
import com.aura.companion.data.AuraError
import com.aura.companion.data.AuraResult
import com.aura.companion.data.ChatReply
import com.aura.companion.data.remote.StreamEvent
import com.aura.companion.data.settings.SettingsProvider
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonObject
import java.io.File

/**
 * Native On-Device LLM Inference Manager using embedded llama.cpp C++ runtime.
 *
 * Runs completely locally on the device (CPU/Neon/KleidiAI) with ZERO network egress.
 * Connects directly to Aura-VL-2B (Liquid AI LFM3-VL-2B distilled GGUF weights).
 */
class LocalLlmManager(
    private val context: Context,
    private val settings: SettingsProvider,
) {
    companion object {
        private const val TAG = "LocalLlmManager"

        private val CANDIDATE_PATHS = listOf(
            "/sdcard/Download/Aura-VL-2B/Aura-VL-2B-Q8_0.gguf",
            "/storage/emulated/0/Download/Aura-VL-2B/Aura-VL-2B-Q8_0.gguf",
            "/sdcard/Download/Aura-VL-2B/Aura-VL-2B-BF16.gguf",
            "/storage/emulated/0/Download/Aura-VL-2B/Aura-VL-2B-BF16.gguf",
        )
    }

    private val engine: InferenceEngine by lazy {
        AiChat.getInferenceEngine(context)
    }

    private val loadMutex = Mutex()
    private var isLoaded = false
    private var activeModelPath: String? = null

    /**
     * Resolves the active GGUF model file on disk.
     */
    fun findModelFile(): File? {
        // 1. Check candidate sdcard paths
        for (path in CANDIDATE_PATHS) {
            val file = File(path)
            if (file.exists() && file.canRead() && file.length() > 0) {
                return file
            }
        }

        // 2. Check external files dir (app-specific storage, always readable without permissions)
        context.getExternalFilesDir("models")?.let { dir ->
            val file = File(dir, "Aura-VL-2B-Q8_0.gguf")
            if (file.exists() && file.canRead() && file.length() > 0) {
                return file
            }
        }

        // 3. Check internal files dir
        val internalFile = File(context.filesDir, "models/Aura-VL-2B-Q8_0.gguf")
        if (internalFile.exists() && internalFile.canRead() && internalFile.length() > 0) {
            return internalFile
        }

        return null
    }

    val isModelAvailable: Boolean
        get() = findModelFile() != null

    /**
     * Ensures the local model is loaded into memory.
     */
    suspend fun ensureModelLoaded(): Boolean = loadMutex.withLock {
        if (isLoaded) return true

        val modelFile = findModelFile()
        if (modelFile == null) {
            Log.e(TAG, "No GGUF model file found on device! Checked: $CANDIDATE_PATHS")
            return false
        }

        try {
            Log.i(TAG, "Loading local GGUF model from ${modelFile.absolutePath} (${modelFile.length() / (1024 * 1024)} MB)...")
            engine.loadModel(modelFile.absolutePath)
            activeModelPath = modelFile.absolutePath
            isLoaded = true
            Log.i(TAG, "Local GGUF model loaded successfully!")
            true
        } catch (e: Exception) {
            Log.e(TAG, "Failed to load GGUF model from ${modelFile.absolutePath}", e)
            isLoaded = false
            false
        }
    }

    /**
     * Streams tokens from on-device LFM3 model.
     */
    fun stream(
        message: String,
        sessionId: String?,
        context: JsonObject = JsonObject(emptyMap()),
    ): Flow<StreamEvent> = flow {
        val sid = sessionId?.ifBlank { "on-device-session" } ?: "on-device-session"
        val mid = "msg_${System.currentTimeMillis()}"

        emit(StreamEvent.Started(sessionId = sid, messageId = mid))

        val loaded = ensureModelLoaded()
        if (!loaded) {
            val modelFile = findModelFile()
            val errorMsg = if (modelFile == null) {
                "Model GGUF không tìm thấy tại /sdcard/Download/Aura-VL-2B/"
            } else {
                "Không thể nạp model GGUF vào bộ nhớ: ${modelFile.name}"
            }
            emit(StreamEvent.Failed(AuraError.Unavailable(errorMsg)))
            return@flow
        }

        val startTime = System.nanoTime()
        var firstChunkTime: Double? = null
        var chunkIndex = 0
        val sb = StringBuilder()

        try {
            engine.sendUserPrompt(message).collect { token ->
                if (firstChunkTime == null) {
                    firstChunkTime = (System.nanoTime() - startTime) / 1_000_000_000.0
                }
                sb.append(token)
                emit(StreamEvent.Chunk(text = token, index = chunkIndex++))
            }

            val elapsed = (System.nanoTime() - startTime) / 1_000_000_000.0
            emit(
                StreamEvent.Complete(
                    sessionId = sid,
                    messageId = mid,
                    totalChunks = chunkIndex,
                    elapsedSeconds = elapsed,
                    firstChunkSeconds = firstChunkTime,
                    text = sb.toString(),
                    provider = "on_device_lfm3",
                )
            )
        } catch (e: Exception) {
            Log.e(TAG, "Error during on-device token generation", e)
            emit(StreamEvent.Failed(AuraError.Unavailable("Lỗi suy luận On-Device: ${e.message}")))
        }
    }

    /**
     * Synchronous turn for on-device inference.
     */
    suspend fun send(
        message: String,
        sessionId: String?,
        context: JsonObject = JsonObject(emptyMap()),
    ): AuraResult<ChatReply> {
        val loaded = ensureModelLoaded()
        if (!loaded) {
            return AuraResult.Failed(AuraError.Unavailable("Model On-Device chưa sẵn sàng"))
        }

        val sid = sessionId?.ifBlank { "on-device-session" } ?: "on-device-session"
        val mid = "msg_${System.currentTimeMillis()}"
        val sb = StringBuilder()

        return try {
            engine.sendUserPrompt(message).collect { token ->
                sb.append(token)
            }
            AuraResult.Ok(
                ChatReply(
                    sessionId = sid,
                    reply = sb.toString(),
                    messageId = mid,
                )
            )
        } catch (e: Exception) {
            Log.e(TAG, "Error in send()", e)
            AuraResult.Failed(AuraError.Unavailable("Lỗi On-Device: ${e.message}"))
        }
    }
}
