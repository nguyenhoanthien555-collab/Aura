package com.aura.companion.data.chat

import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.ImageBitmapConfig
import androidx.compose.ui.graphics.colorspace.ColorSpace
import androidx.lifecycle.viewModelScope
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.concurrent.atomic.AtomicInteger

@OptIn(ExperimentalCoroutinesApi::class)
class VisionAttachmentTest {

    private val viewModels = mutableListOf<ChatViewModel>()

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() = runBlocking {
        viewModels.forEach { it.viewModelScope.coroutineContext[Job]?.cancelAndJoin() }
        Dispatchers.resetMain()
    }

    private fun stubImageBitmap(): ImageBitmap = object : ImageBitmap {
        override val width: Int = 8
        override val height: Int = 8
        override val config: ImageBitmapConfig = ImageBitmapConfig.Argb8888
        override val colorSpace: ColorSpace = androidx.compose.ui.graphics.colorspace.ColorSpaces.Srgb
        override val hasAlpha: Boolean = true
        override fun readPixels(buffer: IntArray, startX: Int, startY: Int, width: Int, height: Int, bufferOffset: Int, stride: Int) {}
        override fun prepareToDraw() {}
    }

    @Test
    fun `I05 H06 AttachmentStore persists files, handles missing files safely after restart, and cleans up on delete`() {
        val root = tempFolder.newFolder("yuna_att")
        val attStore = AttachmentStore(root)
        val convStore = InMemoryConversationStore()
        val convId = convStore.currentConversation().id

        val sampleBytes = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 0xE0.toByte(), 1, 2, 3, 4)
        val record = attStore.saveJpegBytes(
            conversationId = convId,
            messageId = "msg-img-1",
            fullJpegBytes = sampleBytes,
            thumbnailJpegBytes = sampleBytes,
            width = 640,
            height = 480,
            store = convStore,
        )
        assertTrue(attStore.existsOnDisk(record))
        assertNotNull(attStore.readAttachmentBase64(record))
        assertEquals(1, convStore.listAttachments(convId).size)

        // Persist message referencing msg-img-1 and then delete underlying file -> restart must NOT crash (I05)
        convStore.write(
            listOf(
                StoredMessage(
                    id = "msg-img-1",
                    text = "Xem ảnh này giúp anh",
                    author = Author.USER,
                    timestamp = 1000L,
                    failed = false,
                )
            )
        )
        assertTrue(File(record.localPath).delete())
        assertFalse(attStore.existsOnDisk(record))
        assertNull(attStore.readAttachmentBase64(record))

        val settings = FakeSettings(intelligenceMode = "direct_openai", directOpenAiApiKey = "sk-test")
        val repo = AuraRepository(settings, session = convStore)
        val vm = ChatViewModel(
            repository = repo,
            settings = settings,
            transcript = convStore,
            isOnline = { true },
            attachmentStore = attStore,
        )
        viewModels += vm
        assertEquals(1, vm.state.value.messages.size)
        assertTrue(vm.state.value.messages.first().attachmentMissing)

        // Delete conversation with LOCAL_HISTORY_AND_ATTACHMENTS cleans folder (H06)
        vm.deleteConversation(convId, DeleteConversationScope.LOCAL_HISTORY_AND_ATTACHMENTS)
        assertFalse(File(root, "attachments/$convId").exists())
    }

    @Test
    fun `I06 follow-up image reference resolves latest valid attachment only when referenced`() {
        val root = tempFolder.newFolder("yuna_att_followup")
        val attStore = AttachmentStore(root)
        val convStore = InMemoryConversationStore()
        val convId = convStore.currentConversation().id

        val destination = "direct_openai"
        val older = attStore.saveJpegBytes(convId, "m1", byteArrayOf(1, 2, 3), store = convStore, destinationKey = destination)
        Thread.sleep(15)
        val newer = attStore.saveJpegBytes(convId, "m2", byteArrayOf(4, 5, 6), store = convStore, destinationKey = destination)
        val first = StoredMessage("m1", "Ảnh đầu", Author.USER, 1L)
        convStore.write(listOf(first, StoredMessage("m2", "Ảnh sau", Author.USER, 2L)))

        // Explicit follow-up references latest image
        assertTrue(AttachmentStore.isFollowUpImageReference("Nút đó ở đâu trong ảnh trên vậy em?"))
        val resolved = attStore.resolveFollowUpAttachment("Nút đó ở đâu trong ảnh trên vậy em?", convId, convStore, destination)
        assertNotNull(resolved)
        assertEquals(newer.id, resolved!!.id)

        // Unrelated text does NOT re-send old images
        assertFalse(AttachmentStore.isFollowUpImageReference("Hôm nay Sài Gòn có mưa không em?"))
        assertNull(attStore.resolveFollowUpAttachment("Hôm nay Sài Gòn có mưa không em?", convId, convStore, destination))
        assertNull(attStore.resolveFollowUpAttachment("Nút nào ở trong ảnh trên?", convId, convStore, "cloud:http://another/"))

        convStore.write(listOf(first))
        assertEquals(older.id, attStore.resolveFollowUpAttachment("Nút nào ở trong ảnh trên?", convId, convStore, destination)?.id)

        // Older record still exists but newer won
        assertTrue(attStore.existsOnDisk(older))
    }

    @Test
    fun `retry of an image-only Web turn reuses the same attachment and outgoing message`() = runBlocking {
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val conversation = InMemoryConversationStore()
        val attachments = AttachmentStore(tempFolder.newFolder("web_retry"))
        val base64 = AttachmentStore.encodeBase64Bytes(byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 5, 6, 7))
        val attempts = AtomicInteger()
        val repo = AuraRepository(settings, session = conversation, directGeminiWebChat = { prompt, image, _ ->
            assertTrue(prompt.contains("Phân tích và cho tôi biết về hình ảnh này."))
            assertEquals(base64 to "image/jpeg", image)
            if (attempts.incrementAndGet() == 1) Result.failure(IllegalStateException("Upload failed"))
            else Result.success("Tớ đã xem ảnh.")
        })
        val vm = ChatViewModel(repo, settings, transcript = conversation, isOnline = { true }, attachmentStore = attachments)
        viewModels += vm
        vm.attachImage(stubImageBitmap(), base64)
        vm.send()

        val first = withTimeout(3_000) { vm.state.first { it.messages.any { message -> message.failed } } }
        val failed = first.messages.single()
        assertNotNull(failed.attachmentId)

        vm.retry(failed.id)
        val end = withTimeout(3_000) { vm.state.first { !it.isSending && it.messages.size == 2 } }
        assertEquals(failed.id, end.messages.first().id)
        assertFalse(end.messages.first().failed)
        assertEquals(failed.attachmentId, end.messages.first().attachmentId)
        assertEquals(2, attempts.get())
        assertEquals(1, conversation.listAttachments(conversation.currentConversation().id).size)
    }

    @Test
    fun `a text reference does not upload an older local image to a Web mode`() = runBlocking {
        val settings = FakeSettings(intelligenceMode = "direct_web")
        val conversation = InMemoryConversationStore()
        val attachments = AttachmentStore(tempFolder.newFolder("web_text_reference"))
        attachments.saveJpegBytes(conversation.currentConversation().id, "older-image", byteArrayOf(1, 2, 3), store = conversation)
        val repo = AuraRepository(settings, session = conversation, directWebChat = { _, _, image, _ ->
            assertNull(image)
            Result.success("Tớ chưa thấy ảnh mới.")
        })
        val vm = ChatViewModel(repo, settings, transcript = conversation, isOnline = { true }, attachmentStore = attachments)
        viewModels += vm
        vm.onDraftChanged("Nút đó ở đâu trong ảnh trên?")
        vm.send()

        withTimeout(3_000) { vm.state.first { state -> state.messages.any { it.text == "Tớ chưa thấy ảnh mới." } } }
        assertEquals(1, conversation.listAttachments(conversation.currentConversation().id).size)
    }

    @Test
    fun `edit and regenerate reuse the original image without adding another file`() = runBlocking {
        val settings = FakeSettings(intelligenceMode = "direct_web")
        val conversation = InMemoryConversationStore()
        val attachments = AttachmentStore(tempFolder.newFolder("web_regenerate"))
        val base64 = AttachmentStore.encodeBase64Bytes(byteArrayOf(1, 2, 3))
        val answers = AtomicInteger()
        val repo = AuraRepository(settings, session = conversation, directWebChat = { _, _, image, _ ->
            assertEquals(base64 to "image/jpeg", image)
            Result.success("Phản hồi ảnh ${answers.incrementAndGet()}")
        })
        val vm = ChatViewModel(repo, settings, transcript = conversation, isOnline = { true }, attachmentStore = attachments)
        viewModels += vm
        vm.attachImage(stubImageBitmap(), base64)
        vm.onDraftChanged("Đọc ảnh")
        vm.send()
        val initial = withTimeout(3_000) { vm.state.first { it.messages.any { msg -> msg.text == "Phản hồi ảnh 1" } } }
        val user = initial.messages.first()
        vm.editAndBranchMessage(user.id, "Đọc dòng cuối của ảnh")
        val edited = withTimeout(3_000) { vm.state.first { it.messages.any { msg -> msg.text == "Phản hồi ảnh 2" } } }
        vm.regenerateAssistantMessage(edited.messages.last().id)
        val regenerated = withTimeout(3_000) { vm.state.first { it.messages.any { msg -> msg.text == "Phản hồi ảnh 3" } } }

        assertEquals(user.attachmentId, regenerated.messages.first().attachmentId)
        assertEquals("Đọc dòng cuối của ảnh", regenerated.messages.first().text)
        assertEquals(1, conversation.listAttachments(conversation.currentConversation().id).size)
    }

    @Test
    fun `I01 I06 ChatViewModel persists sent attachment and attaches follow-up image on vision-capable Server Core`() = runBlocking {
        val server = MockWebServer()
        val bodies = mutableListOf<String>()
        server.dispatcher = object : okhttp3.mockwebserver.Dispatcher() {
            override fun dispatch(request: okhttp3.mockwebserver.RecordedRequest): MockResponse {
                if (request.path?.startsWith("/api/chat") == true && request.method == "POST") {
                    bodies += request.body.readUtf8()
                    return MockResponse()
                        .setResponseCode(200)
                        .setBody("""{"session_id":"s-vis","reply":"Em thấy nút màu cam ở góc trên.","message_id":"m-resp"}""")
                }
                return MockResponse().setResponseCode(404)
            }
        }
        server.start()
        try {
            val root = tempFolder.newFolder("yuna_att_e2e")
            val attStore = AttachmentStore(root)
            val convStore = InMemoryConversationStore()
            val settings = FakeSettings(
                serverUrl = server.url("/").toString(),
                authToken = "tok",
                intelligenceMode = "cloud",
            )
            val repo = AuraRepository(settings, session = convStore)
            val vm = ChatViewModel(
                repository = repo,
                settings = settings,
                transcript = convStore,
                isOnline = { true },
                attachmentStore = attStore,
            )
            viewModels += vm

            // Turn 1: attach image and send
            val b64 = AttachmentStore.encodeBase64Bytes(byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 9, 8, 7))
            vm.attachImage(stubImageBitmap(), b64)
            vm.onDraftChanged("Ảnh này có nút gì?")
            vm.send()
            Thread.sleep(250)

            assertEquals(1, convStore.listAttachments(convStore.currentConversation().id).size)
            assertTrue(bodies.isNotEmpty())
            assertTrue(bodies.first().contains(b64))

            // Turn 2: follow-up asking about "ảnh trên" without picking image again -> re-attaches latest!
            vm.onDraftChanged("Nút đó ở đâu trong ảnh trên?")
            vm.send()
            Thread.sleep(250)

            assertTrue(bodies.size >= 2)
            assertTrue(bodies.last().contains(b64))
        } finally {
            server.shutdown()
        }
    }
}
