package com.aura.companion.alarm.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class CachedMorningBriefing(val text: String, val serverUrl: String, val expiresAt: Long, val audioSha256: String = "")

/** Private app cache; invalid/incomplete records are never used as fresh audio. */
class MorningBriefingCache(private val directory: File, alarmId: String) {
    private val key = MessageDigest.getInstance("SHA-256").digest(alarmId.toByteArray()).take(12)
        .joinToString("") { "%02x".format(it) }
    val audio = File(directory,"briefing-$key.mp3")
    private val metadata = File(directory,"briefing-$key.json")
    fun write(value: CachedMorningBriefing, bytes: ByteArray) {
        require(bytes.isNotEmpty() && bytes.size <= 2*1024*1024)
        directory.mkdirs()
        val tmpAudio=File(directory,"briefing-$key.audio.tmp")
        val tmpMetadata=File(directory,"briefing-$key.metadata.tmp")
        tmpAudio.writeBytes(bytes)
        tmpMetadata.writeText(Json.encodeToString(CachedMorningBriefing.serializer(),value.copy(audioSha256=hash(bytes))))
        java.nio.file.Files.move(tmpAudio.toPath(),audio.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING)
        java.nio.file.Files.move(tmpMetadata.toPath(),metadata.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING)
    }
    fun read(serverUrl: String, now: Long): CachedMorningBriefing? = runCatching {
        val value=Json.decodeFromString(CachedMorningBriefing.serializer(),metadata.readText())
        value.takeIf { it.serverUrl==serverUrl && it.expiresAt>now && it.expiresAt-now<=3*60*60*1000 &&
            it.text.isNotBlank() && audio.length() in 1..2*1024*1024 && hash(audio.readBytes())==it.audioSha256 }
    }.getOrNull()
    private fun hash(bytes:ByteArray)=MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {"%02x".format(it)}
}
