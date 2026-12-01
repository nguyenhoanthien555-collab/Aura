package com.aura.companion.voice

class BackgroundWakePolicy(private val clock: () -> Long = { System.nanoTime()/1_000_000 }) {
    private var until = Long.MIN_VALUE
    fun accept(text: String, assistantSpeaking: Boolean = false): String? {
        if (assistantSpeaking || text.isBlank()) return null
        val wake = WakePhrase.command(text)
        if (wake == null && clock() >= until) return null
        arm()
        return (wake ?: text).trim().take(4000)
    }
    fun arm() { until = clock() + 20_000 }
    fun clear() { until = Long.MIN_VALUE }
}

object VoiceCapturePriority {
    private val owners = mutableSetOf<Any>()
    private var background: Pair<Any, () -> Unit>? = null
    fun beginForeground(owner: Any) {
        val yield = synchronized(this) { owners.add(owner); background?.second }
        yield?.let { runCatching { it() } }
    }
    @Synchronized fun endForeground(owner: Any) { owners.remove(owner) }
    @Synchronized fun backgroundAllowed(): Boolean = owners.isEmpty()
    @Synchronized fun startBackground(start: () -> Unit): Boolean {
        if (owners.isNotEmpty()) return false
        start(); return true
    }
    fun attachBackground(owner: Any, yield: () -> Unit) {
        val mustYield = synchronized(this) { background = owner to yield; owners.isNotEmpty() }
        if (mustYield) yield()
    }
    @Synchronized fun detachBackground(owner: Any) { if (background?.first === owner) background = null }
}
