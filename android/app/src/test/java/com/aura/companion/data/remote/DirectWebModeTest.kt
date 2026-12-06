package com.aura.companion.data.remote

import androidx.lifecycle.viewModelScope
import com.aura.companion.data.AuraError
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.AuraResult
import com.aura.companion.data.ProviderIssue
import com.aura.companion.data.chat.Author
import com.aura.companion.data.chat.StoredMessage
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatMessage
import com.aura.companion.ui.chat.ChatViewModel
import com.aura.companion.ui.chat.ConnectionState
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.buildDirectOpenAiLoginScript
import com.aura.companion.ui.components.extractIntentFallbackUrl
import com.aura.companion.ui.components.extractSessionCookie
import com.aura.companion.ui.hub.HubUiState
import com.aura.companion.ui.hub.hubBanner
import com.aura.companion.ui.hub.hubHeadline
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import okhttp3.Call
import okhttp3.EventListener
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class DirectWebModeTest {

    private val createdViewModels = mutableListOf<ChatViewModel>()

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() = runBlocking {
        createdViewModels.forEach { vm ->
            vm.viewModelScope.coroutineContext[Job]?.cancelAndJoin()
        }
        Dispatchers.resetMain()
    }

    @Test
    fun `direct_web mode is configured without server url or access token`() {
        val direct = AuraSettings(serverUrl = "", authToken = "", intelligenceMode = "direct_web")
        assertTrue(direct.isDirectWeb)
        assertTrue(direct.isStandalone)
        assertTrue(direct.isConfigured)
        assertFalse(direct.isOnDevice)
    }

    @Test
    fun `both Web modes pass the image and MIME separately from the prompt for send and stream`() = runBlocking {
        val image = "aW1hZ2UtZGF0YQ==" to "image/png"
        val context = JsonObject(mapOf("image" to JsonPrimitive(image.first), "image_mime" to JsonPrimitive(image.second)))
        for (mode in listOf("direct_web", "direct_gemini_web")) {
            val expectedWeb = if (mode == "direct_web") "chatgpt" else "gemini"
            val repo = AuraRepository(
                settings = FakeSettings(intelligenceMode = mode),
                directWebChat = { prompt, _, attachment, chunk ->
                    assertEquals("chatgpt", expectedWeb)
                    assertEquals(image, attachment)
                    assertFalse(prompt.contains(image.first))
                    chunk("Tớ thấy ảnh.")
                    Result.success("Tớ thấy ảnh.")
                },
                directGeminiWebChat = { prompt, attachment, chunk ->
                    assertEquals("gemini", expectedWeb)
                    assertEquals(image, attachment)
                    assertFalse(prompt.contains(image.first))
                    chunk("Tớ thấy ảnh.")
                    Result.success("Tớ thấy ảnh.")
                },
            )

            assertTrue(repo.send("Xem ảnh", context) is AuraResult.Ok)
            val events = repo.stream("Xem ảnh", context).toList()
            assertEquals("Tớ thấy ảnh.", events.filterIsInstance<StreamEvent.Chunk>().single().text)
            assertTrue(events.last() is StreamEvent.Complete)
        }
    }

    @Test
    fun `image upload requires the provider HTTPS origin`() {
        assertTrue(WebImageUpload.isProviderPage("https://chatgpt.com/c/test", "https://chatgpt.com"))
        assertTrue(WebImageUpload.isProviderPage("https://gemini.google.com:443/app", "https://gemini.google.com"))
        for (other in listOf("http://chatgpt.com/", "https://chatgpt.com:8443/", "https://chatgpt.com.example.org/", "https://example.org/chatgpt.com", null)) {
            assertFalse(WebImageUpload.isProviderPage(other, "https://chatgpt.com"))
        }
    }

    @Test
    fun `DirectWebPromptBuilder includes Yuna persona and trims failed history`() {
        val history = listOf(
            StoredMessage(id = "1", author = Author.USER, text = "Chào Yuna", timestamp = 1L),
            StoredMessage(id = "2", author = Author.AURA, text = "Chào anh!", timestamp = 2L),
            StoredMessage(id = "3", author = Author.USER, text = "Lỗi mạng", timestamp = 3L, failed = true),
            StoredMessage(id = "4", author = Author.USER, text = "Hôm nay thế nào", timestamp = 4L),
            StoredMessage(id = "5", author = Author.AURA, text = "Tớ ổn nè", timestamp = 5L),
            StoredMessage(id = "6", author = Author.USER, text = "Kể chuyện đi", timestamp = 6L),
        )
        val prompt = DirectWebPromptBuilder.build("Nhắc anh 9h họp", history, nowMillis = 1_796_131_119_988L)
        assertTrue(prompt.contains("YUNA PERSONA"))
        assertTrue(prompt.contains("Nhắc anh 9h họp"))
        assertFalse("Failed messages must not pollute prompt context", prompt.contains("Lỗi mạng"))
        assertFalse("Oldest message beyond last 4 must be trimmed", prompt.contains("Chào Yuna"))
        assertTrue(prompt.contains("Kể chuyện đi"))
    }

    @Test
    fun `extractSessionCookie reads next-auth and authjs session cookies`() {
        val extracted = extractSessionCookie(
            "cf_clearance=abc; __Secure-next-auth.session-token.0=part0; oai-did=123; __Secure-next-auth.session-token.1=part1"
        )
        assertEquals(
            "__Secure-next-auth.session-token.0=part0; __Secure-next-auth.session-token.1=part1",
            extracted,
        )
        val authJs = extractSessionCookie(
            "cf_clearance=abc; __Secure-authjs.session-token=tok99; oai-did=123"
        )
        assertEquals("__Secure-authjs.session-token=tok99", authJs)
        assertNull(extractSessionCookie("cf_clearance=abc; oai-did=123"))
    }

    @Test
    fun `sanitizeUserAgentForBrowser strips wv marker and Version token`() {
        val raw = "Mozilla/5.0 (Linux; Android 13; CPH2251 Build/TP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.200 Mobile Safari/537.36"
        val sanitized = ChatGPTWebViewBridge.sanitizeUserAgentForBrowser(raw)
        assertFalse(sanitized.contains("; wv"))
        assertFalse(sanitized.contains("Version/4.0"))
        assertTrue(sanitized.contains("Chrome/131.0.6778.200 Mobile Safari/537.36"))
    }

    @Test
    fun `extractIntentFallbackUrl decodes valid https fallback and rejects non-http`() {
        val intentUri = "intent://accounts.google.com/o/oauth2#Intent;scheme=https;S.browser_fallback_url=https%3A%2F%2Fauth.openai.com%2Fcallback%3Fcode%3D1;end"
        assertEquals("https://auth.openai.com/callback?code=1", extractIntentFallbackUrl(intentUri))
        assertNull(extractIntentFallbackUrl("intent://x#Intent;S.browser_fallback_url=javascript%3Aalert(1);end"))
    }

    @Test
    fun `buildDirectOpenAiLoginScript uses NextAuth csrf and signin endpoint`() {
        val script = buildDirectOpenAiLoginScript()
        assertTrue(script.contains("/api/auth/csrf"))
        assertTrue(script.contains("/api/auth/signin/openai"))
        assertTrue(script.contains("window.location.assign(signData.url)"))
    }

    @Test
    fun `stream script targets 2026 ProseMirror textbox and Send submit button`() {
        val script = ChatGPTWebViewBridge.buildStreamConversationScript("\"t1\"", "\"Xin chào\"")
        assertTrue(script.contains("div.ProseMirror[contenteditable=\"true\"]"))
        assertTrue(script.contains("textarea#mobile-composer-prompt"))
        assertTrue(script.contains("[role=\"textbox\"][contenteditable=\"true\"]"))
        assertTrue(script.contains("document.execCommand('insertText'"))
        assertTrue(script.contains("button#composer-submit-button"))
        assertTrue(script.contains("button[aria-label=\"Send\"]"))
        assertTrue(script.contains("button[aria-label=\"Send message\"]"))
        assertTrue(script.contains("composerEl.closest('form')"))
        assertTrue(script.contains("dispatchRobustClick"))
        assertTrue(script.contains("dispatchReactSubmit"))
        assertTrue(script.contains("__yunaFetchHooked"))
        assertTrue(script.contains("form.requestSubmit"))
        assertTrue(script.contains("[data-message-role=\"assistant\"]"))
        assertTrue(script.contains("data-message-complete"))
        assertTrue(script.contains("findPromptAnchoredAssistantNode"))
        assertTrue(ChatGPTWebViewBridge.ENSURE_VIEWPORT_HEIGHT_JS.contains("100vh !important"))
    }

    @Test
    fun `opted-in text turn can fall back to ChatGPT Web on typed insufficient_quota`() = runBlocking {
        val settings = FakeSettings(
            serverUrl = "",
            authToken = "",
            intelligenceMode = "direct_openai",
            directOpenAiApiKey = "sk-test-empty-credits-9999",
            directOpenAiModel = "gpt-5-nano",
            allowChatGptWebFallback = true,
        )
        val repo = AuraRepository(
            settings = settings,
            directOpenAiChat = { _, _, _, _, _ ->
                Result.failure(ProviderTurnException(AuraError.Provider("direct_openai", ProviderIssue.QUOTA)))
            },
            directWebChat = { prompt, _, _, onChunk ->
                assertTrue(prompt.contains("Xin chào Yuna"))
                onChunk("Chào anh, ")
                onChunk("Yuna đang dùng fallback ChatGPT Web!")
                Result.success("Chào anh, Yuna đang dùng fallback ChatGPT Web!")
            },
        )

        val events = repo.stream("Xin chào Yuna").toList()
        val complete = events.last() as StreamEvent.Complete
        assertEquals("chatgpt_web_fallback", complete.provider)
        assertTrue(complete.text.orEmpty().contains("ChatGPT Web"))
        assertEquals(StreamEvent.ProviderChanged("direct_web"), events.filterIsInstance<StreamEvent.ProviderChanged>().single())

        val singleReply = repo.send("Xin chào Yuna") as AuraResult.Ok
        assertEquals(complete.text, singleReply.value.reply)
    }

    @Test
    fun `repository streams and handles NEEDS_WEB_LOGIN in direct_web mode without HTTP server`() = runBlocking {
        val settings = FakeSettings(serverUrl = "", authToken = "", intelligenceMode = "direct_web")
        val okRepo = AuraRepository(
            settings = settings,
            directWebChat = { prompt, _, _, onChunk ->
                assertTrue(prompt.contains("Xin chào"))
                onChunk("Chào anh, ")
                onChunk("em là Yuna!")
                Result.success("Chào anh, em là Yuna!")
            },
        )

        val events = okRepo.stream("Xin chào").toList()
        assertTrue(events.first() is StreamEvent.Started)
        val complete = events.last() as StreamEvent.Complete
        assertEquals("chatgpt_web_direct", complete.provider)
        assertEquals("Chào anh, em là Yuna!", complete.text)

        val loginRequiredRepo = AuraRepository(
            settings = settings,
            directWebChat = { _, _, _, _ ->
                Result.failure(IllegalStateException("NEEDS_WEB_LOGIN:Vui lòng mở ChatGPT Web để đăng nhập."))
            },
        )
        val failResult = loginRequiredRepo.send("Xin chào") as AuraResult.Failed
        assertEquals(AuraError.Provider("direct_web", ProviderIssue.LOGIN), failResult.error)
    }

    @Test
    fun `ChatViewModel connects and sends via direct_web with zero server url or token`() = runBlocking {
        val settings = FakeSettings(serverUrl = "", authToken = "", intelligenceMode = "direct_web")
        val repo = AuraRepository(
            settings = settings,
            directWebChat = { _, _, _, onChunk ->
                onChunk("Trả lời trực tiếp không cần Render.")
                Result.success("Trả lời trực tiếp không cần Render.")
            },
        )
        val vm = ChatViewModel(repository = repo, settings = settings, isOnline = { true })
        createdViewModels += vm

        val settledInit = withTimeout(5_000L) {
            vm.state.first { it.connection is ConnectionState.Connected }
        }
        assertTrue(settledInit.connection is ConnectionState.Connected)
        assertNull(settledInit.error)

        vm.onDraftChanged("Thử direct web")
        vm.send()

        val replied = withTimeout(5_000L) {
            vm.state.first { s ->
                !s.isSending && s.messages.any { m -> m.author == ChatMessage.Author.AURA && !m.streaming }
            }
        }
        val last = replied.messages.lastOrNull()
        assertEquals(ChatMessage.Author.AURA, last?.author)
        assertEquals("Trả lời trực tiếp không cần Render.", last?.text)
        assertEquals("chatgpt_web_direct", (replied.connection as? ConnectionState.Connected)?.provider)
    }

    @Test
    fun `hubHeadline shows Direct Web ready without server`() {
        val directState = HubUiState(device = AuraSettings(serverUrl = "", authToken = "", intelligenceMode = "direct_web"))
        val headline = hubHeadline(directState)
        assertEquals("Direct Web", headline.title)
        assertEquals(StatusTone.Good, headline.tone)
        assertNull("Standalone Direct Web must not show an unreachable server banner", hubBanner(directState))
    }

    @Test
    fun `direct_openai mode defaults to gpt-5-nano and streams via MockWebServer SSE`() = runBlocking {
        val server = MockWebServer()
        server.start()
        try {
            val sseBody = listOf(
                "data: {\"choices\":[{\"delta\":{\"content\":\"Chào anh, \"}}]}\n\n",
                "data: {\"choices\":[{\"delta\":{\"content\":\"Yuna đây!\"}}]}\n\n",
                "data: [DONE]\n\n",
            ).joinToString("")
            server.enqueue(
                MockResponse()
                    .setResponseCode(200)
                    .addHeader("Content-Type", "text/event-stream")
                    .setBody(sseBody)
            )
            val chunks = mutableListOf<String>()
            val result = DirectOpenAiClient.streamChat(
                apiKey = "sk-test-1234567890abcdef",
                model = DirectOpenAiClient.DEFAULT_MODEL,
                userMessage = "Xin chào Yuna",
                history = emptyList(),
                baseUrl = server.url("/v1/chat/completions").toString(),
                onChunk = { chunks += it },
            )
            assertTrue(result.isSuccess)
            assertEquals("Chào anh, Yuna đây!", result.getOrNull())
            assertEquals(listOf("Chào anh, ", "Yuna đây!"), chunks)

            val recorded = server.takeRequest()
            assertEquals("Bearer sk-test-1234567890abcdef", recorded.getHeader("Authorization"))
            val bodyStr = recorded.body.readUtf8()
            assertTrue(bodyStr.contains("\"model\":\"gpt-5-nano\""))
            assertTrue(bodyStr.contains("\"max_completion_tokens\":1024"))
            assertFalse("gpt-5* reasoning-style models should omit custom temperature", bodyStr.contains("\"temperature\""))
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun `DirectOpenAiClient classifies quota from a structured error code and masks keys`() {
        val quota = DirectOpenAiClient.classifyHttpError(
            429,
            """{"error":{"message":"You have no credits remaining.","code":"insufficient_quota"}}""",
        )
        assertEquals(ProviderIssue.QUOTA, quota.issue)
        val rateLimit = DirectOpenAiClient.classifyHttpError(429, """{"error":{"message":"billing service unavailable"}}""", "12")
        assertEquals(ProviderIssue.RATE_LIMIT, rateLimit.issue)
        assertEquals(12L, rateLimit.retryAfterSeconds)
        assertEquals(ProviderIssue.CREDENTIAL, DirectOpenAiClient.classifyHttpError(401, "{}").issue)
        assertEquals("sk-proj-…0yIA", DirectOpenAiClient.maskApiKey("sk-proj-1234567890yIA"))
        assertEquals("Chưa nhập", DirectOpenAiClient.maskApiKey(""))
    }

    @Test
    fun `Web fallback requires explicit permission and a text turn with exhausted quota`() = runBlocking {
        val settings = FakeSettings(intelligenceMode = "direct_openai", directOpenAiApiKey = "sk-test")
        var issue = ProviderIssue.QUOTA
        val repo = AuraRepository(settings, directOpenAiChat = { _, _, _, _, _ ->
            Result.failure(ProviderTurnException(AuraError.Provider("direct_openai", issue)))
        }, directWebChat = { _, _, _, _ -> error("This turn must stay on the API") })

        assertEquals(ProviderIssue.QUOTA, ((repo.send("Xin chào") as AuraResult.Failed).error as AuraError.Provider).issue)
        settings.setAllowChatGptWebFallback(true)
        val image = JsonObject(mapOf("image" to JsonPrimitive("AQID")))
        assertEquals(ProviderIssue.QUOTA, ((repo.stream("Xem ảnh", image).toList().last() as StreamEvent.Failed).error as AuraError.Provider).issue)
        issue = ProviderIssue.RATE_LIMIT
        assertEquals(ProviderIssue.RATE_LIMIT, ((repo.stream("Xin chào").toList().last() as StreamEvent.Failed).error as AuraError.Provider).issue)
    }

    @Test
    fun `OpenAI SSE EOF without terminal leaves a partial reply interrupted`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().addHeader("Content-Type", "text/event-stream")
                .setBody("data: {\"choices\":[{\"delta\":{\"content\":\"Một phần\"}}]}\n\n"))
            val chunks = mutableListOf<String>()
            val result = DirectOpenAiClient.streamChat("sk-test", "gpt-5-nano", "Xin chào", emptyList(), server.url("/").toString()) {
                chunks += it
            }
            assertEquals(listOf("Một phần"), chunks)
            assertEquals(ProviderIssue.INTERRUPTED, (result.exceptionOrNull() as ProviderTurnException).error.issue)
        }
    }

    @Test
    fun `cancelling an OpenAI request cancels the OkHttp call before headers`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
            val pendingCall = kotlinx.coroutines.CompletableDeferred<Call>()
            val client = OkHttpClient.Builder().eventListener(object : EventListener() {
                override fun callStart(call: Call) { pendingCall.complete(call) }
            }).build()
            val run = launch {
                DirectOpenAiClient.streamChat("sk-test", "gpt-5-nano", "Xin chào", emptyList(), server.url("/").toString(), client) {}
                error("The cancelled call returned a reply")
            }
            check(withContext(Dispatchers.IO) { server.takeRequest(3, TimeUnit.SECONDS) } != null)
            withTimeout(2_000) { run.cancelAndJoin() }
            assertTrue(pendingCall.await().isCanceled())
        }
    }

    @Test
    fun `ChatViewModel and HubOverview support standalone direct_openai mode`() = runBlocking {
        val settings = FakeSettings(
            serverUrl = "",
            authToken = "",
            intelligenceMode = "direct_openai",
            directOpenAiApiKey = "sk-test-valid-key-9999",
            directOpenAiModel = "gpt-5-nano",
        )
        assertTrue(settings.current.isDirectOpenAi)
        assertTrue(settings.current.isStandalone)
        assertTrue(settings.current.isConfigured)
        assertFalse("toString must never leak directOpenAiApiKey", settings.current.toString().contains("sk-test-valid"))

        val headline = hubHeadline(HubUiState(device = settings.current))
        assertEquals("OpenAI API", headline.title)
        assertEquals(StatusTone.Good, headline.tone)
        assertNull(hubBanner(HubUiState(device = settings.current)))

        val repo = AuraRepository(
            settings = settings,
            directOpenAiChat = { key, model, _, _, onChunk ->
                assertEquals("sk-test-valid-key-9999", key)
                assertEquals("gpt-5-nano", model)
                onChunk("Đã kết nối OpenAI trực tiếp!")
                Result.success("Đã kết nối OpenAI trực tiếp!")
            },
        )
        val vm = ChatViewModel(repository = repo, settings = settings, isOnline = { true })
        createdViewModels += vm

        val connected = withTimeout(5_000L) {
            vm.state.first { it.connection is ConnectionState.Connected }
        }
        assertEquals("OpenAI · gpt-5-nano", (connected.connection as ConnectionState.Connected).provider)

        vm.onDraftChanged("Chào Yuna")
        vm.send()

        val replied = withTimeout(5_000L) {
            vm.state.first { s ->
                !s.isSending && s.messages.any { m -> m.author == ChatMessage.Author.AURA && !m.streaming }
            }
        }
        assertEquals("Đã kết nối OpenAI trực tiếp!", replied.messages.lastOrNull()?.text)
    }

    @Test
    fun `direct_gemini_web mode builds 16-turn context, targets Gemini Web DOM, and streams cleanly`() = runBlocking {
        val settings = FakeSettings(
            serverUrl = "",
            authToken = "",
            intelligenceMode = "direct_gemini_web",
        )
        assertTrue(settings.current.isDirectGeminiWeb)
        assertTrue(settings.current.isStandalone)
        assertTrue(settings.current.isConfigured)

        val headline = hubHeadline(HubUiState(device = settings.current))
        assertEquals("Gemini Web", headline.title)
        assertEquals(StatusTone.Good, headline.tone)
        assertNull(hubBanner(HubUiState(device = settings.current)))

        val script = GeminiWebViewBridge.buildStreamConversationScript("\"g1\"", "\"Xin chào Gemini\"")
        assertTrue(script.contains("rich-textarea div.ql-editor[contenteditable=\"true\"]"))
        assertTrue(script.contains("button.send-button"))
        assertTrue(script.contains("model-response message-content .markdown"))
        assertTrue(script.contains("__yunaGeminiFetchHooked"))
        assertTrue(script.contains("AuraGeminiBridge"))
        assertTrue(script.contains("isThinkingPlaceholder"))
        assertTrue(script.contains("curText.startsWith(fullText)"))
        assertTrue(script.contains("hasFullPrompt"))
        assertTrue(script.contains("ClipboardEvent"))
        assertFalse("Gemini enforces TrustedHTML CSP; never assign innerHTML", script.contains(".innerHTML"))

        val gptScript = ChatGPTWebViewBridge.buildStreamConversationScript("\"c1\"", "\"Xin chào ChatGPT\"")
        assertTrue(gptScript.contains("isThinkingPlaceholder"))
        assertTrue(gptScript.contains("curText.startsWith(fullText)"))
        assertTrue(gptScript.contains("hasFullPrompt"))
        assertTrue(gptScript.contains("ClipboardEvent"))
        assertFalse("Avoid innerHTML for TrustedHTML safety", gptScript.contains(".innerHTML"))

        val cleaned = GeminiWebViewBridge.cleanGeminiResponse(
            "Show thinking\nChào anh! Yuna dùng Gemini 1M context.\nGemini can make mistakes, so double-check it."
        )
        assertEquals("Chào anh! Yuna dùng Gemini 1M context.", cleaned)

        val repo = AuraRepository(
            settings = settings,
            directGeminiWebChat = { prompt, _, onChunk ->
                assertTrue(prompt.contains("Tóm tắt tài liệu dài"))
                onChunk("Đây là bản tóm tắt ")
                onChunk("từ Gemini Web 1M!")
                Result.success("Đây là bản tóm tắt từ Gemini Web 1M!")
            },
        )
        val vm = ChatViewModel(repository = repo, settings = settings, isOnline = { true })
        createdViewModels += vm

        val connected = withTimeout(5_000L) {
            vm.state.first { it.connection is ConnectionState.Connected }
        }
        assertEquals("Gemini Web · 1M", (connected.connection as ConnectionState.Connected).provider)

        vm.onDraftChanged("Tóm tắt tài liệu dài")
        vm.send()

        val replied = withTimeout(5_000L) {
            vm.state.first { s ->
                !s.isSending && s.messages.any { m -> m.author == ChatMessage.Author.AURA && !m.streaming }
            }
        }
        assertEquals("Đây là bản tóm tắt từ Gemini Web 1M!", replied.messages.lastOrNull()?.text)
        assertEquals("gemini_web_direct", (replied.connection as? ConnectionState.Connected)?.provider)
    }
}
