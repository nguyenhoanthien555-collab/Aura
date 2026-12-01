package com.aura.companion.voice
import org.junit.Assert.*
import org.junit.Test
class WakePhraseTest {
    @Test fun `explicit wake phrase accepts Vietnamese and retains the command`() {
        assertEquals("", WakePhrase.command("Aura ơi"))
        assertEquals("mở YouTube", WakePhrase.command("Aura ơi, mở YouTube"))
        assertEquals("hello", WakePhrase.command("AURA oi hello"))
    }
    @Test fun `ordinary speech and partial names never arm the call`() {
        assertNull(WakePhrase.command("aural sounds"))
        assertNull(WakePhrase.command("gọi Aura giúp tớ"))
        assertNull(WakePhrase.command("hello there"))
    }
}
