package com.aura.companion.notifications

import org.junit.Assert.*
import org.junit.Test

class NotificationReplyInboxTest {
    private var now = 1000L
    private val inbox = NotificationReplyInbox { now }
    private val sent = mutableListOf<String>()
    private fun capture(revision: String = "v1", submit: ((String) -> Unit)? = { sent.add(it) }) {
        inbox.capture("notification-1", revision, "com.zing.zalo", "Sender", "Incoming", submit)
    }
    private fun send(draft: NotificationReplyInbox.Draft, message: String = draft.message) =
        inbox.submit(draft.id, draft.fingerprint, draft.packageName, draft.recipient, message)

    @Test fun `content requires opt in and unsupported packages never enter the inbox`() {
        capture(); assertTrue(inbox.snapshot().isEmpty())
        inbox.setEnabled(true); capture()
        inbox.capture("bank", "v1", "com.bank.app", "Bank", "Private code")
        assertEquals(1, inbox.snapshot().size)
        inbox.setEnabled(false); assertTrue(inbox.snapshot().isEmpty())
    }
    @Test fun `exact draft is submitted once and replay never calls transport`() {
        inbox.setEnabled(true); capture()
        val draft = inbox.prepare("notification-1", "Exact body") ?: error("Missing draft")
        assertEquals("Sender", draft.recipient)
        assertEquals("com.zing.zalo", draft.packageName)
        assertTrue(send(draft)); assertFalse(send(draft))
        assertEquals(listOf("Exact body"), sent)
    }
    @Test fun `revised body sender or fingerprint never reaches transport`() {
        inbox.setEnabled(true); capture()
        val draft = inbox.prepare("notification-1", "Reviewed") ?: error("Missing draft")
        assertFalse(send(draft, "Different"))
        assertFalse(inbox.submit(draft.id, draft.fingerprint, draft.packageName, "Different sender", draft.message))
        assertFalse(inbox.submit(draft.id, "different", draft.packageName, draft.recipient, draft.message))
        assertTrue(sent.isEmpty())
    }
    @Test fun `notification replacement removal expiry and disable invalidate old drafts`() {
        for (invalidate in listOf<() -> Unit>({capture("v2")}, {inbox.remove("notification-1")},
            {now += 16*60*1000}, {inbox.setEnabled(false)})) {
            now = 1000L; inbox.setEnabled(true); capture()
            val draft = inbox.prepare("notification-1", "Old draft") ?: error("Missing draft")
            invalidate(); assertFalse(send(draft)); assertTrue(sent.isEmpty())
        }
    }
    @Test fun `no native reply action means no draft and capture remains bounded`() {
        inbox.setEnabled(true); capture(submit = null)
        assertNull(inbox.prepare("notification-1", "A reply"))
        repeat(130) { inbox.capture("n-$it", "v1", "com.facebook.orca", "Sender", "Body") }
        assertTrue(inbox.snapshot().size <= 100)
    }
    @Test fun `throwing transport consumes draft and preserves uncertain outcome`() {
        inbox.setEnabled(true); capture(submit = { throw IllegalStateException("After enqueue") })
        val draft = inbox.prepare("notification-1", "Once") ?: error("Missing draft")
        try { send(draft); fail("Expected uncertain outcome") } catch (_: NotificationReplyOutcomeUnknown) {}
        assertFalse(send(draft))
    }
    @Test fun `parallel confirmation races submit at most once`() {
        inbox.setEnabled(true); capture(submit = { synchronized(sent) { sent.add(it) } })
        val draft = inbox.prepare("notification-1", "Once") ?: error("Missing draft")
        val threads = List(8) { Thread { send(draft) } }
        threads.forEach { it.start() }; threads.forEach { it.join() }
        assertEquals(listOf("Once"), sent)
    }
}
