package com.aura.companion.data.remote

import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.StoredMessage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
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
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.BufferedReader
import java.io.InputStreamReader
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * Direct standalone OpenAI Chat Completions streaming client (zero Render/PC server).
 *
 * Calls `POST /v1/chat/completions` directly from Android using the user's OpenAI API key,
 * defaulting to OpenAI's lowest-cost chat model (`gpt-5-nano`).
 */
object DirectOpenAiClient {

    const val DEFAULT_BASE_URL = "https://api.openai.com/v1/chat/completions"
    const val DEFAULT_MODEL = "gpt-5-nano"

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
            .retryOnConnectionFailure(true)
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
    ): JsonObject {
        val timeFmt = SimpleDateFormat("EEEE, dd/MM/yyyy HH:mm", Locale("vi", "VN"))
        val nowText = timeFmt.format(Date(nowMillis))
        val systemPrompt = buildString {
            append("Bạn là Yuna — người bạn đồng hành AI thân thiện, tinh tế, ấm áp và tự nhiên của người dùng trên điện thoại. ")
            append("Xưng hô tự nhiên (em/anh hoặc tớ/cậu theo ngữ cảnh), trả lời trực tiếp, súc tích, không kiểu cách robot, không nói nhảm dài dòng. ")
            append("Thời gian hiện tại trên thiết bị: $nowText.")
        }

        val recent = history
            .filter { !it.failed && it.text.isNotBlank() }
            .takeLast(10)

        val messages: JsonArray = buildJsonArray {
            add(
                buildJsonObject {
                    put("role", JsonPrimitive("system"))
                    put("content", JsonPrimitive(systemPrompt))
                }
            )
            for (turn in recent) {
                val role = if (turn.author == Author.USER) "user" else "assistant"
                add(
                    buildJsonObject {
                        put("role", JsonPrimitive(role))
                        put("content", JsonPrimitive(turn.text.trim().take(1200)))
                    }
                )
            }
            add(
                buildJsonObject {
                    put("role", JsonPrimitive("user"))
                    put("content", JsonPrimitive(userMessage.trim()))
                }
            )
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

    internal fun formatHttpError(code: Int, rawBody: String, model: String): String {
        val apiMessage = runCatching {
            json.parseToJsonElement(rawBody).jsonObject["error"]?.jsonObject?.get("message")?.jsonPrimitive?.contentOrNull
        }.getOrNull().orEmpty()
        val apiCode = runCatching {
            json.parseToJsonElement(rawBody).jsonObject["error"]?.jsonObject?.get("code")?.jsonPrimitive?.contentOrNull
        }.getOrNull().orEmpty()
        val lower = "$apiCode $apiMessage $rawBody".lowercase(Locale.US)

        return when {
            code == 401 ->
                "OpenAI API Key không hợp lệ hoặc đã bị thu hồi (401). Hãy kiểm tra lại key trong AI & Mô hình."
            code == 429 && (lower.contains("insufficient_quota") || lower.contains("no credits") || lower.contains("billing")) ->
                "Tài khoản OpenAI API đã hết credit (429). Hãy nạp credit tại platform.openai.com/settings/organization/billing hoặc đổi API key khác trong AI & Mô hình."
            code == 429 ->
                "OpenAI API đang giới hạn tốc độ (429). Chờ vài giây rồi thử lại."
            code == 404 ->
                "Model '$model' không khả dụng với API key này (404). Hãy đổi sang gpt-5-nano hoặc gpt-4o-mini."
            apiMessage.isNotBlank() ->
                "OpenAI API lỗi ($code): $apiMessage"
            else ->
                "OpenAI API trả về lỗi HTTP $code."
        }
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
        onChunk: (String) -> Unit,
    ): Result<String> = withContext(Dispatchers.IO) {
        val trimmedKey = apiKey.trim()
        if (trimmedKey.isBlank()) {
            return@withContext Result.failure(
                IllegalStateException("Chưa nhập OpenAI API Key. Vào AI & Mô hình → OpenAI API Key để dán key.")
            )
        }
        val resolvedModel = model.trim().ifBlank { DEFAULT_MODEL }
        val payload = buildPayload(
            userMessage = userMessage,
            history = history,
            model = resolvedModel,
            stream = true,
        )
        val request = Request.Builder()
            .url(baseUrl)
            .header("Authorization", "Bearer $trimmedKey")
            .header("Content-Type", "application/json")
            .header("Accept", "text/event-stream")
            .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        runCatching {
            httpClient.newCall(request).execute().use { response ->
                val body = response.body
                if (!response.isSuccessful) {
                    val errText = body?.string().orEmpty()
                    throw IllegalStateException(formatHttpError(response.code, errText, resolvedModel))
                }
                if (body == null) {
                    throw IllegalStateException("OpenAI API trả về phản hồi rỗng.")
                }

                val contentType = response.header("Content-Type").orEmpty().lowercase(Locale.US)
                if (!contentType.contains("text/event-stream")) {
                    // Handle standard non-streaming JSON fallback gracefully
                    val raw = body.string()
                    val parsed = json.parseToJsonElement(raw).jsonObject
                    val text = parsed["choices"]?.jsonArray?.firstOrNull()?.jsonObject
                        ?.get("message")?.jsonObject?.get("content")?.jsonPrimitive?.contentOrNull
                        .orEmpty()
                        .trim()
                    if (text.isBlank()) throw IllegalStateException("OpenAI API không trả về nội dung.")
                    onChunk(text)
                    return@use text
                }

                val full = StringBuilder()
                BufferedReader(InputStreamReader(body.byteStream(), Charsets.UTF_8)).use { reader ->
                    while (true) {
                        val line = reader.readLine() ?: break
                        if (!line.startsWith("data:")) continue
                        val data = line.removePrefix("data:").trim()
                        if (data.isEmpty() || data == "[DONE]") break
                        val delta = runCatching {
                            val obj = json.parseToJsonElement(data).jsonObject
                            obj["choices"]?.jsonArray?.firstOrNull()?.jsonObject
                                ?.get("delta")?.jsonObject?.get("content")?.jsonPrimitive?.contentOrNull
                        }.getOrNull()
                        if (!delta.isNullOrEmpty()) {
                            full.append(delta)
                            onChunk(delta)
                        }
                    }
                }
                val resultText = full.toString().trim()
                if (resultText.isBlank()) {
                    throw IllegalStateException("OpenAI API không trả về nội dung.")
                }
                resultText
            }
        }
    }
}
