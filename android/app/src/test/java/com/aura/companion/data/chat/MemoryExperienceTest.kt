package com.aura.companion.data.chat

import com.aura.companion.data.AuraRepository
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatMessage
import com.aura.companion.ui.chat.ChatViewModel
import com.aura.companion.ui.hub.MemoryHubViewModel
import com.aura.companion.ui.hub.MemoryLoadState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class MemoryExperienceTest {

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `M01 M02 M06 explicit remember update and forget work cleanly across conversations`() = runBlocking {
        val store = InMemoryConversationStore()
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val capturedPrompts = mutableListOf<String>()
        val repo = AuraRepository(
            settings = settings,
            session = store,
            directGeminiWebChat = { prompt, _, _ ->
                capturedPrompts += prompt
                Result.success("Em ghi nhận rồi ạ.")
            },
        )
        val vm = ChatViewModel(
            repository = repo,
            settings = settings,
            transcript = store,
            isOnline = { true },
        )

        // M01: Remember in Chat A
        vm.onDraftChanged("Nhớ giúp anh là anh thích uống trà ô long ít đường")
        vm.send()
        Thread.sleep(100)

        val savedAfterRemember = store.listMemories(includeDeleted = false)
        assertEquals(1, savedAfterRemember.size)
        assertEquals("favorite_drink", savedAfterRemember.first().keySlug)
        assertTrue(savedAfterRemember.first().value.contains("trà ô long", ignoreCase = true))
        assertEquals(LocalMemorySyncState.LOCAL_ONLY, savedAfterRemember.first().syncState)
        assertTrue(vm.state.value.infoNotice.orEmpty().contains("trên máy"))

        // Switch to fresh Chat B and verify cross-conversation recall in prompt
        vm.newConversation(excludeFromMemory = false)
        vm.onDraftChanged("Hôm nay uống gì hợp khẩu vị anh nhỉ?")
        vm.send()
        Thread.sleep(100)

        val chatBPrompt = capturedPrompts.last()
        assertTrue(chatBPrompt.contains("trà ô long", ignoreCase = true))
        assertTrue(chatBPrompt.contains("DỮ LIỆU TRÍ NHỚ"))

        // M02: Superseding correction updates same slot with revision increment instead of duplicating
        vm.onDraftChanged("Sửa lại, giờ anh thích uống cà phê sữa đá hơn")
        vm.send()
        Thread.sleep(100)

        val afterUpdate = store.listMemories(includeDeleted = false)
        assertEquals(1, afterUpdate.size)
        assertTrue(afterUpdate.first().value.contains("cà phê sữa đá", ignoreCase = true))
        assertTrue(afterUpdate.first().revision >= 2)

        // M06: Forget removes item permanently and invalidates matching summary
        store.saveWorkingSummary(
            ConversationWorkingSummary(
                conversationId = store.currentConversation().id,
                summaryText = "Người dùng thích cà phê sữa đá vào buổi sáng.",
                watermarkMessageId = "m1",
                sourceMessageCount = 1,
            )
        )
        vm.onDraftChanged("Quên chuyện cà phê sữa đá đi")
        vm.send()
        Thread.sleep(100)

        assertTrue(store.listMemories(includeDeleted = false).isEmpty())
        assertNull(store.getWorkingSummary(store.currentConversation().id))
    }

    @Test
    fun `M03 ambiguous project cue injects disambiguation hint when multiple projects exist`() = runBlocking {
        val store = InMemoryConversationStore()
        store.upsertMemory(
            LocalMemoryItem(
                id = "p1",
                kind = LocalMemoryKind.PROJECT,
                keySlug = "project_yuna_android",
                label = "Dự án",
                value = "Dự án nâng cấp app Yuna Android",
            )
        )
        store.upsertMemory(
            LocalMemoryItem(
                id = "p2",
                kind = LocalMemoryKind.PROJECT,
                keySlug = "project_rust_transport",
                label = "Dự án",
                value = "Dự án tối ưu Rust yuna-transport",
            )
        )

        val ambiguous = MemoryCommandParser.detectAmbiguousProjectReference(
            userText = "Việc hôm qua mình làm tới đâu rồi em?",
            activeMemories = store.listMemories(),
        )
        assertEquals(2, ambiguous.size)

        // When user names one project explicitly, it is no longer ambiguous
        val specific = MemoryCommandParser.detectAmbiguousProjectReference(
            userText = "Việc hôm qua bên Rust transport tới đâu rồi?",
            activeMemories = store.listMemories(),
        )
        assertTrue(specific.isEmpty())

        // Verify AuraRepository injects disambiguation note into prompt
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val prompts = mutableListOf<String>()
        val repo = AuraRepository(
            settings = settings,
            session = store,
            directGeminiWebChat = { prompt, _, _ ->
                prompts += prompt
                Result.success("Anh muốn hỏi dự án Yuna Android hay Rust yuna-transport ạ?")
            },
        )
        repo.send("Việc hôm qua tiến triển sao rồi em?")
        assertTrue(prompts.last().contains("nhiều dự án", ignoreCase = true))
        assertTrue(prompts.last().contains("hỏi lại", ignoreCase = true))
    }

    @Test
    fun `M04 M05 secrets and hypotheticals are rejected before storage`() {
        val secretRes = MemoryCommandParser.parse("Nhớ giúp anh khóa API sk-proj-1234567890abcdef1234")
        assertTrue(secretRes is MemoryCommandResult.RejectedSensitive)

        val pwRes = MemoryCommandParser.parse("Hãy nhớ mật khẩu ngân hàng của anh là 998877")
        assertTrue(pwRes is MemoryCommandResult.RejectedSensitive)

        val hypoRes = MemoryCommandParser.parse("Giả sử anh thích ăn sầu riêng thì em nhớ nhé")
        assertTrue(hypoRes is MemoryCommandResult.IgnoredHypothetical)

        assertNull(MemoryCommandParser.buildNaturalItem("API key AIzaSyAbCdEfGhIjKlMnOpQrStUvWx"))
    }

    @Test
    fun `M07 private chat blocks reading and writing memory and rememberMessage blocks assistant messages`() = runBlocking {
        val store = InMemoryConversationStore()
        store.upsertMemory(
            LocalMemoryItem(
                id = "prof1",
                kind = LocalMemoryKind.FACT,
                keySlug = "user_name",
                label = "Tên gọi",
                value = "Hoàn Thiện",
            )
        )
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val prompts = mutableListOf<String>()
        val repo = AuraRepository(
            settings = settings,
            session = store,
            directGeminiWebChat = { prompt, _, _ ->
                prompts += prompt
                Result.success("Chào anh!")
            },
        )
        val vm = ChatViewModel(
            repository = repo,
            settings = settings,
            transcript = store,
            isOnline = { true },
        )

        // Start Private Chat (excludeFromMemory = true)
        vm.newConversation(excludeFromMemory = true)
        vm.onDraftChanged("Nhớ giúp anh là anh chuẩn bị đi Đà Lạt")
        vm.send()
        Thread.sleep(100)

        // Neither read nor write occurred
        assertEquals(1, store.listMemories(includeDeleted = false).size)
        assertFalse(prompts.last().contains("Hoàn Thiện"))
        assertTrue(vm.state.value.infoNotice.orEmpty().contains("riêng tư", ignoreCase = true))

        // Message-level remember ignores assistant messages even in normal chat (F1-04)
        vm.newConversation(excludeFromMemory = false)
        vm.rememberMessage(
            ChatMessage(
                id = "a1",
                text = "Em nghĩ anh thích mùa thu",
                author = ChatMessage.Author.AURA,
            )
        )
        Thread.sleep(50)
        assertEquals(1, store.listMemories(includeDeleted = false).size)

        // Message-level remember accepts valid user message (F1-03)
        vm.rememberMessage(
            ChatMessage(
                id = "u1",
                text = "Anh sống ở TP Hồ Chí Minh",
                author = ChatMessage.Author.USER,
            )
        )
        Thread.sleep(50)
        assertEquals(2, store.listMemories(includeDeleted = false).size)
    }

    @Test
    fun `M09 M10 working summary generates with watermark and invalidates on branch edit`() {
        val messages = (1..14).map { idx ->
            StoredMessage(
                id = "m$idx",
                text = if (idx % 2 == 1) "Câu hỏi số $idx về kiến trúc Yuna" else "Câu trả lời số $idx chi tiết.",
                author = if (idx % 2 == 1) Author.USER else Author.AURA,
                timestamp = idx * 1000L,
                failed = false,
            )
        }
        val summary = WorkingSummaryBuilder.buildIfNeeded("conv-1", messages)
        assertNotNull(summary)
        assertEquals("m8", summary!!.watermarkMessageId) // 14 - 6 = 8
        assertTrue(summary.summaryText.contains("8 tin nhắn"))

        // Calling again with same messages returns null (watermark already current)
        assertNull(WorkingSummaryBuilder.buildIfNeeded("conv-1", messages, existing = summary))

        // Branch edit removes m8 -> summary becomes stale (M10)
        val truncated = messages.take(4)
        assertTrue(WorkingSummaryBuilder.isStale(summary, truncated))
    }

    @Test
    fun `UX-03 MemoryHubViewModel never masks server failure as empty state and supports standalone local memory`() = runBlocking {
        // 1. Failing Server Core must produce FAILED (not CONFIRMED_EMPTY)
        val failingServer = MockWebServer()
        repeat(4) { failingServer.enqueue(MockResponse().setResponseCode(500).setBody("Internal Error")) }
        failingServer.start()
        try {
            val cloudSettings = FakeSettings(
                serverUrl = failingServer.url("/").toString(),
                authToken = "tok",
                intelligenceMode = "cloud",
            )
            val store = InMemoryConversationStore()
            val repo = AuraRepository(cloudSettings, session = store)
            val vm = MemoryHubViewModel(repo, conversationStore = store, settings = cloudSettings)
            Thread.sleep(200)

            assertEquals(MemoryLoadState.FAILED, vm.state.value.loadState)
            assertNotNull(vm.state.value.error)
            assertTrue(vm.state.value.error!!.contains("Không tải được trí nhớ"))
        } finally {
            failingServer.shutdown()
        }

        // 2. Standalone mode works cleanly with local memories & zero server error
        val standaloneSettings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val localStore = InMemoryConversationStore()
        val standaloneRepo = AuraRepository(standaloneSettings, session = localStore)
        val standaloneVm = MemoryHubViewModel(standaloneRepo, conversationStore = localStore, settings = standaloneSettings)
        Thread.sleep(100)

        assertTrue(standaloneVm.state.value.isStandaloneMode)
        assertEquals(MemoryLoadState.CONFIRMED_EMPTY, standaloneVm.state.value.loadState)
        assertNull(standaloneVm.state.value.error)

        standaloneVm.rememberNaturalMemory("Anh thích làm việc buổi tối", LocalMemoryKind.PREFERENCE)
        Thread.sleep(100)
        assertEquals(MemoryLoadState.LOADED, standaloneVm.state.value.loadState)
        assertEquals(1, standaloneVm.state.value.localMemories.size)

        // Sensitive secret blocked in UI flow too
        standaloneVm.rememberNaturalMemory("API key sk-live-1234567890abcdef", LocalMemoryKind.FACT)
        Thread.sleep(50)
        assertEquals(1, standaloneVm.state.value.localMemories.size)
        assertNotNull(standaloneVm.state.value.error)
    }
}
