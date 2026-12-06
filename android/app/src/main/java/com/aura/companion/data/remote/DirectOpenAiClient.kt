package com.aura.companion.data.remote

import com.aura.companion.data.AuraError
import com.aura.companion.data.ProviderIssue
import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.ContextMemoryRef
import com.aura.companion.data.chat.PersonaOverride
import com.aura.companion.data.chat.PersonaPreferences
import com.aura.companion.data.chat.SharedContextBuilder
import com.aura.companion.data.chat.SharedContextSpec
import com.aura.companion.data.chat.StoredMessage
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.ResponseBody
import java.io.EOFException
import java.io.IOException
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

/**
 * Direct standalone OpenAI Chat Completions streaming client (zero Render/PC server).
 *
 * Consumes [SharedContextBuilder] for unified persona, memory, summary, and history
 * budgets, supports multimodal `image_url` payloads on vision-capable models, and
 * propagates coroutine cancellation straight to OkHttp `Call.cancel()`.
 */
object DirectOpenAiClient {

    const val DEFAULT_BASE_URL = "https://api.openai.com/v1/chat/completions"
    const val DEFAULT_MODEL = "gpt-5-nano"
    private const val MODE = "direct_openai"
    private const val MAX_RESPONSE_BYTES = 256 * 1024L
    private const val MAX_REPLY_CHARS = 128 * 1024

    data class ModelOption(
        val id: String,
        val label: String,
    )

    val CHEAPEST_MODELS: List<ModelOption> = listOf(
        ModelOption("gpt-5-nano", "gpt-5-nano (Rẻ nhất · khuyên dùng)"),
        ModelOption("gpt-5.4-nano", "gpt-5.4-nano (Rẻ · đời mới)"),
        ModelOption("gpt-4o-mini", "gpt-4o-mini (Ổn định · giá rẻ)"),
        ModelOption("gpt-4.1-mini", "gpt-4.1-mini"),
        ModelOption("gpt-5-mini", "gpt-5-mini"),
        ModelOption("gpt-4o", "gpt-4o"),
    )

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    private val defaultHttpClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(90, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .callTimeout(120, TimeUnit.SECONDS)
            .retryOnConnectionFailure(false)
            .build()
    }

    internal fun isReasoningStyleModel(model: String): Boolean {
        val m = model.trim().lowercase(Locale.US)
        return m.startsWith("gpt-5") ||
            m.startsWith("o1") ||
            m.startsWith("o3") ||
            m.startsWith("o4")
    }

    internal fun buildPayload(
        userMessage: String,
        history: List<StoredMessage>,
        model: String,
        stream: Boolean = true,
        nowMillis: Long = System.currentTimeMillis(),
        persona: PersonaPreferences = PersonaPreferences(),
        perChatOverride: PersonaOverride? = null,
        summaryText: String? = null,
        memories: List<ContextMemoryRef> = emptyList(),
        imageBase64: String? = null,
        imageMimeType: String = "image/jpeg",
    ): JsonObject {
        val built = SharedContextBuilder.build(
            SharedContextSpec(
                userMessage = userMessage,
                recentMessages = history,
                summaryText = summaryText,
                memories = memories,
                persona = persona,
                perChatOverride = perChatOverride,
                maxHistoryMessages = 14,
                maxCharsPerMessage = 1200,
                totalCharBudget = 20_000,
                nowMillis = nowMillis,
            )
        )

        val messages: JsonArray = buildJsonArray {
            add(
                buildJsonObject {
                    put("role", JsonPrimitive("system"))
                    put("content", JsonPrimitive(built.systemPrompt))
                }
            )
            for (turn in built.includedHistory) {
                val role = if (turn.author == Author.USER) "user" else "assistant"
                add(
                    buildJsonObject {
                        put("role", JsonPrimitive(role))
                        put("content", JsonPrimitive(turn.text))
                    }
                )
            }
            val cleanImage = imageBase64?.trim()?.takeIf { it.isNotBlank() }
            if (cleanImage != null) {
                val mime = imageMimeType.trim().ifBlank { "image/jpeg" }
                val dataUrl = if (cleanImage.startsWith("data:")) cleanImage else "data:$mime;base64,$cleanImage"
                add(
                    buildJsonObject {
                        put("role", JsonPrimitive("user"))
                        put(
                            "content",
                            buildJsonArray {
                                add(
                                    buildJsonObject {
                                        put("type", JsonPrimitive("text"))
                                        put("text", JsonPrimitive(userMessage.trim()))
                                    }
                                )
                                add(
                                    buildJsonObject {
                                        put("type", JsonPrimitive("image_url"))
                                        put(
                                            "image_url",
                                            buildJsonObject {
                                                put("url", JsonPrimitive(dataUrl))
                                                put("detail", JsonPrimitive("auto"))
                                            }
                                        )
                                    }
                                )
                            }
                        )
                    }
                )
            } else {
                add(
                    buildJsonObject {
                        put("role", JsonPrimitive("user"))
                        put("content", JsonPrimitive(userMessage.trim()))
                    }
                )
            }
        }

        val resolvedModel = model.trim().ifBlank { DEFAULT_MODEL }
        return buildJsonObject {
            put("model", JsonPrimitive(resolvedModel))
            put("messages", messages)
            put("stream", JsonPrimitive(stream))
            put("max_completion_tokens", JsonPrimitive(1024))
            if (!isReasoningStyleModel(resolvedModel)) {
                put("temperature", JsonPrimitive(0.7))
            }
        }
    }

    internal fun classifyHttpError(code: Int, rawBody: String, retryAfter: String? = null): AuraError.Provider {
        val error = runCatching { json.parseToJsonElement(rawBody).jsonObject["error"]?.jsonObject }.getOrNull()
        val quotaExceeded = listOf("code", "type").any { field ->
            (error?.get(field) as? JsonPrimitive)?.contentOrNull in setOf("insufficient_quota", "billing_hard_limit_reached")
        }
        val issue = when {
            code == 401 || code == 403 -> ProviderIssue.CREDENTIAL
            (code == 429 || code == 400) && quotaExceeded -> ProviderIssue.QUOTA
            code == 429 -> ProviderIssue.RATE_LIMIT
            code == 404 -> ProviderIssue.MODEL
            else -> ProviderIssue.UNAVAILABLE
        }
        val seconds = retryAfter?.trim()?.toLongOrNull()?.takeIf { it > 0 && issue == ProviderIssue.RATE_LIMIT }
        return AuraError.Provider(MODE, issue, httpStatus = code, retryAfterSeconds = seconds)
    }

    fun maskApiKey(key: String): String {
        val trimmed = key.trim()
        if (trimmed.isBlank()) return "Chưa nhập"
        if (trimmed.length <= 12) return "••••" + trimmed.takeLast(4)
        return "${trimmed.take(8)}…${trimmed.takeLast(4)}"
    }

    suspend fun streamChat(
        apiKey: String,
        model: String,
        userMessage: String,
        history: List<StoredMessage>,
        baseUrl: String = DEFAULT_BASE_URL,
        httpClient: OkHttpClient = defaultHttpClient,
        persona: PersonaPreferences = PersonaPreferences(),
        perChatOverride: PersonaOverride? = null,
        summaryText: String? = null,
        memories: List<ContextMemoryRef> = emptyList(),
        imageBase64: String? = null,
        imageMimeType: String = "image/jpeg",
        onRequestAccepted: () -> Unit = {},
        onChunk: (String) -> Unit,
    ): Result<String> {
        val trimmedKey = apiKey.trim()
        if (trimmedKey.isBlank()) {
            return Result.failure(failure(ProviderIssue.CREDENTIAL))
        }
        val resolvedModel = model.trim().ifBlank { DEFAULT_MODEL }
        val payload = buildPayload(
            userMessage = userMessage,
            history = history,
            model = resolvedModel,
            stream = true,
            persona = persona,
            perChatOverride = perChatOverride,
            summaryText = summaryText,
            memories = memories,
            imageBase64 = imageBase64,
            imageMimeType = imageMimeType,
        )
        val request = Request.Builder()
            .url(baseUrl)
            .header("Authorization", "Bearer $trimmedKey")
            .header("Content-Type", "application/json")
            .header("Accept", "text/event-stream")
            .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        return suspendCancellableCoroutine { continuation ->
            val call = httpClient.newCall(request)
            continuation.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (continuation.isActive) continuation.resume(Result.failure(e))
                }

                override fun onResponse(call: Call, response: Response) {
                    val result = try {
                        response.use {
                            Result.success(readResponse(
                                response = it,
                                onRequestAccepted = { if (continuation.isActive) onRequestAccepted() },
                                onChunk = { if (continuation.isActive) onChunk(it) },
                            ))
                        }
                    } catch (cancelled: CancellationException) {
                        continuation.cancel(cancelled)
                        return
                    } catch (error: IOException) {
                        Result.failure(error)
                    } catch (_: IllegalArgumentException) {
                        Result.failure(failure(ProviderIssue.PROTOCOL))
                    } catch (_: IllegalStateException) {
                        Result.failure(failure(ProviderIssue.PROTOCOL))
                    }
                    if (continuation.isActive) continuation.resume(result)
                }
            })
        }
    }

    private fun readResponse(response: Response, onRequestAccepted: () -> Unit, onChunk: (String) -> Unit): String {
        val body = response.body
        if (!response.isSuccessful) {
            val detail = body?.let { runCatching { readBody(it) }.getOrNull() }.orEmpty()
            throw ProviderTurnException(classifyHttpError(response.code, detail, response.header("Retry-After")))
        }
        if (body == null) throw failure(ProviderIssue.PROTOCOL)
        onRequestAccepted()

        if (!response.header("Content-Type").orEmpty().startsWith("text/event-stream", ignoreCase = true)) {
            val parsed = json.parseToJsonElement(readBody(body)).jsonObject
            val reply = parsed["choices"]?.jsonArray?.firstOrNull()?.jsonObject
                ?.get("message")?.jsonObject?.get("content")?.jsonPrimitive?.contentOrNull.orEmpty().trim()
            if (reply.isBlank()) throw failure(ProviderIssue.PROTOCOL)
            onChunk(reply)
            return reply
        }

        val source = body.source()
        val full = StringBuilder()
        try {
            while (!source.exhausted()) {
                val line = source.readUtf8LineStrict(MAX_RESPONSE_BYTES)
                if (!line.startsWith("data:")) continue
                val data = line.removePrefix("data:").trim()
                if (data == "[DONE]") return completeReply(full)
                if (data.isEmpty()) continue
                val payload = json.parseToJsonElement(data).jsonObject
                if (payload.containsKey("error")) throw failure(ProviderIssue.UNAVAILABLE)
                val choice = payload["choices"]?.jsonArray?.firstOrNull()?.jsonObject ?: continue
                val delta = choice["delta"]?.jsonObject?.get("content")?.jsonPrimitive?.contentOrNull
                if (!delta.isNullOrEmpty()) {
                    if (full.length + delta.length > MAX_REPLY_CHARS) throw failure(ProviderIssue.PROTOCOL)
                    full.append(delta)
                    onChunk(delta)
                }
                when (choice["finish_reason"]?.jsonPrimitive?.contentOrNull) {
                    "stop", "length" -> return completeReply(full)
                    "content_filter" -> throw failure(ProviderIssue.INTERRUPTED)
                }
            }
        } catch (_: EOFException) {
            throw failure(ProviderIssue.INTERRUPTED)
        }
        throw failure(ProviderIssue.INTERRUPTED)
    }

    private fun completeReply(full: StringBuilder): String = full.toString().trim().ifBlank {
        throw failure(ProviderIssue.PROTOCOL)
    }

    private fun readBody(body: ResponseBody): String {
        val source = body.source()
        if (source.request(MAX_RESPONSE_BYTES + 1)) throw failure(ProviderIssue.PROTOCOL)
        return source.readUtf8()
    }

    private fun failure(issue: ProviderIssue) = ProviderTurnException(AuraError.Provider(MODE, issue))
}
