package com.aura.companion.data.local

import org.junit.Assert.assertEquals
import org.junit.Test

class TurnLatencyMetricsTest {
    @Test
    fun `local percentiles are isolated by destination and duration stage`() {
        val metrics = TurnLatencyMetrics()
        for (millis in 1L..200L) {
            metrics.record("direct_web", TurnLatencyStage.IMAGE_READY, millis * 1_000_000L)
        }
        metrics.record("direct_web", TurnLatencyStage.FIRST_CONTENT, 400_000_000L)
        metrics.record("direct_gemini_web", TurnLatencyStage.IMAGE_READY, 500_000_000L)

        assertEquals(listOf(
            TurnLatencySummary("direct_web", TurnLatencyStage.IMAGE_READY, 128, 136, 194),
            TurnLatencySummary("direct_web", TurnLatencyStage.FIRST_CONTENT, 1, 400, 400),
            TurnLatencySummary("direct_gemini_web", TurnLatencyStage.IMAGE_READY, 1, 500, 500),
        ), metrics.snapshot())
    }
}
