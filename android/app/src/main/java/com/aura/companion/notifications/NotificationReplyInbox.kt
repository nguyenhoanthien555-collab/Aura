package com.aura.companion.notifications

/** Volatile notification data, separate from the authoritative action lifecycle. */
class NotificationReplyInbox(private val clock: () -> Long = { System.nanoTime() / 1_000_000 }) {
    data class Message(val id: String, val revision: String, val packageName: String,
        val recipient: String, val text: String, val canReply: Boolean) {
        override fun toString() = "Message(id=$id, packageName=$packageName, content=<private>)"
    }
    data class Draft(val id: String, val fingerprint: String, val packageName: String,
        val recipient: String, val message: String, val notificationId: String, val expiresAt: Long) {
        override fun toString() = "Draft(id=$id, packageName=$packageName, content=<private>)"
    }
    private data class Entry(val message: Message, val expiresAt: Long, val submit: ((String) -> Unit)?)
    private data class Pending(val draft: Draft, val revision: String)
    private val messages = LinkedHashMap<String, Entry>()
    private val drafts = LinkedHashMap<String, Pending>()
    private var enabled = false
    private val ttl = 15 * 60 * 1000L
    @Synchronized fun setEnabled(enabled: Boolean) {
        this.enabled = enabled
        if (!enabled) { messages.clear(); drafts.clear() }
    }
    @Synchronized
    fun capture(id: String, revision: String, packageName: String, recipient: String,
        text: String, submit: ((String) -> Unit)? = null) {
        prune()
        if (!enabled || packageName !in SUPPORTED_PACKAGES || id.isBlank() || recipient.isBlank()) return
        if (messages[id]?.message?.revision != revision) remove(id)
        if (id !in messages && messages.size >= 100) messages.keys.firstOrNull()?.let(::remove)
        messages[id] = Entry(Message(id, revision, packageName, recipient.take(256), text.take(4000), submit != null), clock()+ttl, submit)
    }
    @Synchronized fun remove(id: String) {
        messages.remove(id)
        drafts.entries.removeAll { it.value.draft.notificationId == id }
    }
    @Synchronized fun snapshot(): List<Message> { prune(); return if (enabled) messages.values.map { it.message }.reversed() else emptyList() }
    @Synchronized fun prepare(notificationId: String, message: String): Draft? {
        prune()
        if (!enabled || message.isBlank() || message.length > 4000) return null
        val entry = messages[notificationId]?.takeIf { it.submit != null } ?: return null
        val id = java.util.UUID.randomUUID().toString()
        val fingerprint = fingerprint(listOf(id, notificationId, entry.message.revision,
            entry.message.packageName, entry.message.recipient, message))
        val draft = Draft(id, fingerprint, entry.message.packageName, entry.message.recipient,
            message, notificationId, minOf(clock()+ttl, entry.expiresAt))
        if (drafts.size >= 20) drafts.remove(drafts.keys.first())
        drafts[id] = Pending(draft, entry.message.revision)
        return draft
    }
    fun submit(draftId: String, fingerprint: String, packageName: String, recipient: String, message: String): Boolean {
        val dispatch = synchronized(this) {
            prune()
            if (!enabled) return false
            val pending = drafts[draftId] ?: return false
            val draft = pending.draft
            if (draft.fingerprint != fingerprint || draft.packageName != packageName ||
                draft.recipient != recipient || draft.message != message) return false
            val entry = messages[draft.notificationId] ?: return false
            if (entry.message.revision != pending.revision) return false
            val sender = entry.submit ?: return false
            // Consume before the external call. Even a late exception cannot replay it.
            remove(draft.notificationId)
            sender
        }
        try { dispatch(message) } catch (_: Exception) { throw NotificationReplyOutcomeUnknown() }
        return true
    }
    private fun prune() {
        val now = clock()
        messages.entries.filter { it.value.expiresAt <= now }.map { it.key }.forEach(::remove)
        drafts.entries.removeAll { it.value.draft.expiresAt <= now }
    }
    companion object {
        val SUPPORTED_PACKAGES = setOf("com.zing.zalo", "com.facebook.orca", "com.google.android.apps.messaging", "com.samsung.android.messaging")
        private fun fingerprint(values: List<String>): String {
            val digest = java.security.MessageDigest.getInstance("SHA-256")
            for (value in values) {
                val bytes = value.toByteArray(Charsets.UTF_8)
                digest.update((bytes.size.toString()+":").toByteArray(Charsets.US_ASCII)); digest.update(bytes)
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}

class NotificationReplyOutcomeUnknown : RuntimeException("Notification reply submission outcome is unknown; do not replay")
