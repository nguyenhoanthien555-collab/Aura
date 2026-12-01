package com.aura.companion.notifications

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONObject
import java.security.MessageDigest

/** Default: local priority metadata. Optional content is opt-in and routed through the reply bridge. */
class AuraNotificationListener : NotificationListenerService() {
    private val guard = Any()
    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        record(sbn, announce = true)
    }
    private fun record(sbn: StatusBarNotification?, announce: Boolean) {
        if (sbn == null || sbn.packageName == packageName) return
        val notification = sbn.notification
        val text = listOf(notification.extras.getCharSequence(Notification.EXTRA_TITLE),
            notification.extras.getCharSequence(Notification.EXTRA_TEXT)).joinToString(" ")
        val priority = NotificationRanker.rank(sbn.packageName, notification.category, text)
        update(sbn.key, priority.name)
        NotificationReplyBridge.capture(this, sbn)
        if (announce) MessageReadoutService.offer(NotificationReplyBridge.notificationId(sbn.key))
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification?) { sbn?.let {
        update(it.key, null); NotificationReplyBridge.inbox.remove(NotificationReplyBridge.notificationId(it.key))
    } }

    override fun onListenerConnected() {
        NotificationReplyBridge.connected(this)
        getSharedPreferences(STORE, MODE_PRIVATE).edit().remove("items").apply()
        activeNotifications?.takeLast(200)?.forEach { record(it, announce = false) }
    }

    fun refreshMessageInbox() {
        NotificationReplyBridge.connected(this)
        activeNotifications?.takeLast(100)?.forEach { NotificationReplyBridge.capture(this, it) }
    }

    override fun onListenerDisconnected() { NotificationReplyBridge.disconnected(this); super.onListenerDisconnected() }
    override fun onDestroy() { NotificationReplyBridge.disconnected(this); super.onDestroy() }

    private fun update(rawKey: String, priority: String?) = synchronized(guard) {
        val prefs = getSharedPreferences(STORE, MODE_PRIVATE)
        val data = runCatching { JSONObject(prefs.getString("items", "{}") ?: "{}") }.getOrDefault(JSONObject())
        val key = MessageDigest.getInstance("SHA-256").digest(rawKey.toByteArray())
            .joinToString("") { "%02x".format(it) }
        if (priority == null) data.remove(key)
        else if (data.has(key) || data.length() < 200) data.put(key, priority)
        prefs.edit().putString("items", data.toString()).apply()
    }

    companion object { const val STORE = "aura_notification_priorities" }
}
