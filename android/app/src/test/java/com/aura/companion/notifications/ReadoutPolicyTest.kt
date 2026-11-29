package com.aura.companion.notifications

import org.junit.Assert.*
import org.junit.Test

class ReadoutPolicyTest {
    @Test fun `recent messages require explicit opt in an unlocked phone and external media output`() {
        assertTrue(ReadoutPolicy.allows("com.zing.zalo", 1000, true, false, true))
        assertTrue(ReadoutPolicy.allows("com.facebook.orca", 30000, true, false, true))
        assertFalse(ReadoutPolicy.allows("com.zing.zalo", 1000, false, false, true))
        assertFalse(ReadoutPolicy.allows("com.zing.zalo", 1000, true, true, true))
        assertFalse(ReadoutPolicy.allows("com.zing.zalo", 1000, true, false, false))
        assertFalse(ReadoutPolicy.allows("com.zing.zalo", 30001, true, false, true))
        assertFalse(ReadoutPolicy.allows("com.zing.zalo", -1, true, false, true))
        assertFalse(ReadoutPolicy.allows("com.bank.app", 1, true, false, true))
    }
}
