package com.aura.companion.voice

import org.junit.Assert.*
import org.junit.Test

class BackgroundWakePolicyTest {
    @Test fun `only an explicit wake prefix opens a finite local command window`() {
        var now = 1000L
        val policy = BackgroundWakePolicy { now }
        assertNull(policy.accept("ordinary private speech"))
        assertEquals("", policy.accept("Aura ơi"))
        assertEquals("mở nhạc", policy.accept("mở nhạc"))
        now += 21_000
        assertNull(policy.accept("private speech after timeout"))
        assertEquals("mở YouTube", policy.accept("âu ra ơi mở YouTube"))
        assertNull(policy.accept("gửi", assistantSpeaking = true))
        policy.clear(); assertNull(policy.accept("gửi"))
    }
    @Test fun `phonetic aliases require the whole vocative prefix`() {
        val policy = BackgroundWakePolicy()
        assertNull(policy.accept("ô ra ngoài rồi"))
        assertNull(policy.accept("tớ gọi Aura ơi"))
        assertEquals("", policy.accept("ao ra ơi"))
        assertEquals("hỏi giờ", policy.accept("ô ra ơi, hỏi giờ"))
    }
    @Test fun `foreground microphone owners preempt background without releasing each other`() {
        val first = Any(); val second = Any(); val background = Any(); var yielded = 0
        VoiceCapturePriority.attachBackground(background) { yielded++ }
        try {
            VoiceCapturePriority.beginForeground(first)
            assertFalse(VoiceCapturePriority.backgroundAllowed())
            assertTrue(yielded > 0)
            var started = false
            assertFalse(VoiceCapturePriority.startBackground { started = true })
            assertFalse(started)
            VoiceCapturePriority.beginForeground(second)
            VoiceCapturePriority.endForeground(first)
            assertFalse(VoiceCapturePriority.backgroundAllowed())
            VoiceCapturePriority.endForeground(second)
            assertTrue(VoiceCapturePriority.backgroundAllowed())
            assertTrue(VoiceCapturePriority.startBackground { started = true })
            assertTrue(started)
        } finally {
            VoiceCapturePriority.endForeground(first); VoiceCapturePriority.endForeground(second)
            VoiceCapturePriority.detachBackground(background)
        }
    }
}
