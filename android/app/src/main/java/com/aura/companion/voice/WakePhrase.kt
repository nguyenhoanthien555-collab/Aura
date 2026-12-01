package com.aura.companion.voice

/** A foreground on-device recognizer supplies text; only an explicit Aura prefix arms the call. */
object WakePhrase {
    private val pattern = Regex("(?iu)^\\s*(?:aura\\b(?:\\s*(?:ơi|oi)\\b)?|(?:âu\\s+ra|ao\\s+ra|ô\\s+ra)\\s+(?:ơi|oi)\\b)[\\s,!.:]*")
    fun command(text: String): String? {
        val match = pattern.find(text) ?: return null
        return text.substring(match.range.last + 1).trim()
    }
}
