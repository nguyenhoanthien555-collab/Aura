package com.aura.companion.data.local

import kotlin.math.ceil

internal enum class TurnLatencyStage(val label: String) {
    IMAGE_READY("Gửi đến khi đính kèm sẵn sàng"),
    FIRST_CONTENT("Gửi đến phản hồi đầu tiên"),
    COMPLETED("Gửi đến hoàn tất"),
    SPEECH_TO_PLAYBACK("Dứt lời đến khi phát âm thanh"),
    BARGE_IN_STOP("Ngắt lời đến lệnh dừng phát"),
}

internal data class TurnLatencySummary(
    val mode: String,
    val stage: TurnLatencyStage,
    val count: Int,
    val p50Ms: Long,
    val p95Ms: Long,
)

/** Bounded, process-local timing samples. */
internal class TurnLatencyMetrics {
    private val samples = linkedMapOf<Pair<String, TurnLatencyStage>, ArrayDeque<Long>>()

    @Synchronized
    fun record(mode: String, stage: TurnLatencyStage, elapsedNanos: Long) {
        if (elapsedNanos < 0) return
        val window = samples.getOrPut(mode to stage) { ArrayDeque() }
        if (window.size >= SAMPLE_LIMIT) window.removeFirst()
        window.addLast(elapsedNanos / 1_000_000)
    }

    @Synchronized
    fun snapshot(): List<TurnLatencySummary> = samples.map { (key, values) ->
        val ordered = values.sorted()
        fun percentile(fraction: Double) = ordered[ceil(fraction * ordered.size).toInt() - 1]
        TurnLatencySummary(key.first, key.second, values.size, percentile(0.50), percentile(0.95))
    }

    companion object {
        private const val SAMPLE_LIMIT = 128
        val local = TurnLatencyMetrics()
    }
}
