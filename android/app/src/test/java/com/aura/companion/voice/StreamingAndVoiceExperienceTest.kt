package com.aura.companion.voice

import com.aura.companion.data.AuraRepository
import com.aura.companion.data.chat.InMemoryConversationStore
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatMessage
import com.aura.companion.ui.chat.ChatViewModel
import com.aura.companion.ui.chat.TurnPhase
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class StreamingAndVoiceExperienceTest {

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `R06 SpeechSegmenter preserves Vietnamese abbreviations decimals ellipses URLs and skips code fences`() {
        val seg = SpeechSegmenter()
        val out = mutableListOf<String>()
        out += seg.pushDelta("Chào anh, hôm nay ở TP. Hồ Chí Minh nhiệt độ khoảng 31.5 độ ")
        // Still inside sentence 1 — must NOT split after "TP." or "31."
        assertTrue(out.isEmpty())

        out += seg.pushDelta("theo TS. Nguyễn Văn A cho biết. ")
        assertEquals(1, out.size)
        assertTrue(out[0].contains("TP. Hồ Chí Minh"))
        assertTrue(out[0].contains("31.5"))
        assertTrue(out[0].contains("TS. Nguyễn Văn A"))

        out += seg.pushDelta("Xem chi tiết tại https://example.com/docs/v2.1.0 nhé! ")
        assertEquals(2, out.size)
        assertFalse(out[1].contains("https://"))

        out += seg.pushDelta("```kotlin\nval x = 1\n```\n")
        out += seg.pushDelta("Đoạn code trên đã được bỏ qua khi đọc... Xong rồi nhé!")
        out += seg.flush()
        assertTrue(out.none { it.contains("val x = 1") })
        assertTrue(out.any { it.contains("Đoạn code trên") })
    }

    @Test
    fun `R06 SpeechSegmenter DOM revision snapshot waits for stability lag before speaking`() {
        val seg = SpeechSegmenter()
        val s1 = seg.pushRevisionSnapshot("Chào anh, em đang kiểm tra thông tin.", stabilityLagChars = 24)
        // Only 37 chars total -> only first 13 chars are past lag -> sentence not committed yet
        assertTrue(s1.isEmpty())

        val full = "Chào anh, em đang kiểm tra thông tin. Kết quả đã sẵn sàng để anh xem ngay bây giờ nhé."
        val s2 = seg.pushRevisionSnapshot(full, stabilityLagChars = 24)
        assertEquals(1, s2.size)
        assertEquals("Chào anh, em đang kiểm tra thông tin.", s2[0])

        val tail = seg.flush(finalFullText = full)
        assertEquals(1, tail.size)
        assertTrue(tail[0].contains("Kết quả đã sẵn sàng"))
    }

    @Test
    fun `R06 SpeechSegmenter skips pure JSON blocks`() {
        val seg = SpeechSegmenter()
        val emitted = seg.pushDelta("""{"status":"ok","items":[1,2,3]}""") + seg.flush()
        assertTrue(emitted.isEmpty())
    }

    @Test
    fun `R03 F2-05 cancelCurrentTurn preserves partial text and supports continueInterruptedMessage`() = runBlocking {
        val store = InMemoryConversationStore()
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val seenPrompts = mutableListOf<String>()
        val repo = AuraRepository(
            settings = settings,
            session = store,
            directGeminiWebChat = { prompt, _, onChunk ->
                seenPrompts += prompt
                if (seenPrompts.size == 1) {
                    onChunk("Đoạn mở đầu đã được trả về ")
                    delay(500)
                    onChunk("và đoạn sau bị hủy.")
                    Result.success("Đoạn mở đầu đã được trả về và đoạn sau bị hủy.")
                } else {
                    onChunk("Phần tiếp theo hoàn chỉnh.")
                    Result.success("Phần tiếp theo hoàn chỉnh.")
                }
            },
        )
        val vm = ChatViewModel(
            repository = repo,
            settings = settings,
            transcript = store,
            isOnline = { true },
        )

        vm.onDraftChanged("Kể cho anh nghe về kiến trúc Yuna")
        vm.send()
        delay(80)
        vm.cancelCurrentTurn()
        delay(50)

        val partial = vm.state.value.messages.lastOrNull { it.author == ChatMessage.Author.AURA }
        assertNotNull(partial)
        assertTrue(partial!!.text.contains("Đoạn mở đầu"))
        assertTrue(partial.interrupted)
        assertFalse(partial.streaming)
        assertEquals(TurnPhase.CANCELLED, vm.state.value.turnPhase)

        // Continue from interrupted message
        vm.continueInterruptedMessage(partial.id)
        delay(120)
        assertTrue(seenPrompts.size >= 2)
        assertTrue(seenPrompts.last().contains("viết tiếp", ignoreCase = true))
        assertTrue(vm.state.value.messages.last().text.contains("Phần tiếp theo hoàn chỉnh"))
    }

    @Test
    fun `V04 FakeSettings voiceSpeechRate clamps cleanly within 0_75x to 1_5x`() {
        val settings = FakeSettings()
        assertEquals(1.0f, settings.current.voiceSpeechRate, 0.001f)
        settings.setVoiceSpeechRate(2.5f)
        assertEquals(1.5f, settings.current.voiceSpeechRate, 0.001f)
        settings.setVoiceSpeechRate(0.2f)
        assertEquals(0.75f, settings.current.voiceSpeechRate, 0.001f)
        settings.setVoiceSpeechRate(1.15f)
        assertEquals(1.15f, settings.current.voiceSpeechRate, 0.001f)
    }
}
