package com.aura.companion.notifications

import org.junit.Assert.assertEquals
import org.junit.Test

class NotificationPriorityTest {
    @Test fun `messaging and alarms outrank promotional wording`() {
        assertEquals(NotificationPriority.IMPORTANT, NotificationRanker.rank("com.zing.zalo", "msg", "mua ngay"))
        assertEquals(NotificationPriority.IMPORTANT, NotificationRanker.rank("clock", "alarm", "wake up"))
    }
    @Test fun `explicit trusted packages outrank marketing heuristics`() {
        assertEquals(NotificationPriority.IMPORTANT, NotificationRanker.rank("bank", null, "discount", setOf("bank")))
    }
    @Test fun `promotions and unknown notifications remain distinguishable`() {
        assertEquals(NotificationPriority.PROMOTIONAL, NotificationRanker.rank("shop", null, "Khuyến mãi hôm nay"))
        assertEquals(NotificationPriority.NORMAL, NotificationRanker.rank("unknown", null, "An update is ready"))
    }
}
