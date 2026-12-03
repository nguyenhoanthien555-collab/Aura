package com.aura.companion.data.chat

import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.ImageBitmapConfig
import androidx.compose.ui.graphics.colorspace.ColorSpace
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatViewModel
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
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

@OptIn(ExperimentalCoroutinesApi::class)
class VisionAttachmentTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() {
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

        val older = attStore.saveJpegBytes(convId, "m1", byteArrayOf(1, 2, 3), store = convStore)
        Thread.sleep(15)
        val newer = attStore.saveJpegBytes(convId, "m2", byteArrayOf(4, 5, 6), store = convStore)

        // Explicit follow-up references latest image
        assertTrue(AttachmentStore.isFollowUpImageReference("Nút đó ở đâu trong ảnh trên vậy em?"))
        val resolved = attStore.resolveFollowUpAttachment("Nút đó ở đâu trong ảnh trên vậy em?", convId, convStore)
        assertNotNull(resolved)
        assertEquals(newer.id, resolved!!.id)

        // Unrelated text does NOT re-send old images
        assertFalse(AttachmentStore.isFollowUpImageReference("Hôm nay Sài Gòn có mưa không em?"))
        assertNull(attStore.resolveFollowUpAttachment("Hôm nay Sài Gòn có mưa không em?", convId, convStore))

        // Older record still exists but newer won
        assertTrue(attStore.existsOnDisk(older))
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
