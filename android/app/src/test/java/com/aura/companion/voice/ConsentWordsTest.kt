package com.aura.companion.voice

import org.junit.Assert.*
import org.junit.Test

class ConsentWordsTest {
    @Test fun `only exact send decision approves a message`() {
        assertEquals(true, ConsentWords.decision(" Gửi! ", true))
        assertEquals(true, ConsentWords.decision("gui", true))
        assertNull(ConsentWords.decision("đồng ý", true))
        assertNull(ConsentWords.decision("đừng gửi vội", true))
        assertNull(ConsentWords.decision("cậu gửi gì vậy", true))
        assertNull(ConsentWords.decision("gửi gửi", true))
        assertEquals(false, ConsentWords.decision("Không gửi", true))
        assertEquals(false, ConsentWords.decision("Hủy", true))
    }
    @Test fun `ordinary tools require a different explicit decision`() {
        assertEquals(true, ConsentWords.decision("Đồng ý.", false))
        assertNull(ConsentWords.decision("gửi", false))
    }
}
