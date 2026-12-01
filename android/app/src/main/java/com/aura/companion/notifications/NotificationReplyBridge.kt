package com.aura.companion.notifications

import android.app.KeyguardManager
import android.app.Notification
import android.app.RemoteInput
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat
import kotlinx.serialization.json.*

/** Platform adapter. It only uses reply actions supplied by the posting app. */
object NotificationReplyBridge {
    const val PERMISSION = "aura.permission.NOTIFICATION_ACCESS"
    const val CONTENT_ENABLED = "message_content_enabled"
    val inbox = NotificationReplyInbox()
    @Volatile var listener: AuraNotificationListener? = null
        private set

    fun allowed(context: Context): Boolean = listener != null &&
        context.getSharedPreferences(AuraNotificationListener.STORE, Context.MODE_PRIVATE).getBoolean(CONTENT_ENABLED, false) &&
        context.packageName in NotificationManagerCompat.getEnabledListenerPackages(context)

    fun setContentEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences(AuraNotificationListener.STORE, Context.MODE_PRIVATE).edit()
            .putBoolean(CONTENT_ENABLED, enabled).apply()
        inbox.setEnabled(false)
        if (!enabled) MessageReadoutService.revoke(context)
        if (enabled) listener?.refreshMessageInbox()
    }

    fun connected(service: AuraNotificationListener) {
        listener = service
        inbox.setEnabled(allowed(service))
    }
    fun disconnected(service: AuraNotificationListener) {
        if (listener === service) { listener = null; inbox.setEnabled(false); MessageReadoutService.revoke(service) }
    }
    fun notificationId(rawKey: String): String = java.security.MessageDigest.getInstance("SHA-256")
        .digest(rawKey.toByteArray()).joinToString("") { "%02x".format(it) }

    fun capture(service: AuraNotificationListener, sbn: StatusBarNotification) {
        if (!allowed(service)) { inbox.setEnabled(false); return }
        if (sbn.packageName !in NotificationReplyInbox.SUPPORTED_PACKAGES) return
        val notification = sbn.notification
        val id = notificationId(sbn.key)
        if (notification.flags and Notification.FLAG_GROUP_SUMMARY != 0) { inbox.remove(id); return }
        val title = notification.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val text = notification.extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()
            ?: notification.extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
        val actions = notification.actions.orEmpty().filter { action ->
            action.actionIntent?.creatorPackage == sbn.packageName &&
                action.remoteInputs?.count { it.allowFreeFormInput } == 1
        }
        // Multiple input actions are ambiguous; never guess which action sends a message.
        val action = actions.singleOrNull()
        val revision = java.util.UUID.randomUUID().toString()
        val input = action?.remoteInputs?.singleOrNull { it.allowFreeFormInput }
        val submit: ((String) -> Unit)? = if (action != null && input != null) { body ->
            check(allowed(service)) { "Notification content access was revoked" }
            check(service.getSystemService(KeyguardManager::class.java)?.isDeviceLocked != true) { "Unlock the phone before replying" }
            val current = service.activeNotifications?.singleOrNull { it.key == sbn.key }
                ?: error("Notification no longer exists")
            check(current.postTime == sbn.postTime && current.notification.actions.orEmpty().any {
                it.actionIntent == action.actionIntent && it.remoteInputs?.any { ri -> ri.resultKey == input.resultKey } == true
            }) { "Notification reply action changed" }
            val currentTitle = current.notification.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
            val currentText = current.notification.extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()
                ?: current.notification.extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
            check(currentTitle == title && currentText == text) { "Notification content changed" }
            val response = Intent()
            RemoteInput.addResultsToIntent(arrayOf(input), response, Bundle().apply { putCharSequence(input.resultKey, body) })
            RemoteInput.setResultsSource(response, RemoteInput.SOURCE_FREE_FORM_INPUT)
            action.actionIntent.send(service, 0, response)
        } else null
        inbox.setEnabled(true)
        inbox.capture(id, revision, sbn.packageName, title, text, submit)
    }

    fun observe(context: Context): JsonObject {
        requireAccess(context)
        return buildJsonObject {
            put("source", "Android NotificationListenerService")
            put("history_available", false)
            put("messages", buildJsonArray {
                inbox.snapshot().forEach { item -> add(buildJsonObject {
                    put("notification_id", item.id); put("package_name", item.packageName)
                    put("recipient", item.recipient); put("text", item.text); put("can_reply", item.canReply)
                    put("content_may_be_truncated", item.text.length >= 4000)
                }) }
            })
        }
    }

    fun prepare(context: Context, notificationId: String, message: String): JsonObject {
        requireAccess(context)
        val draft = inbox.prepare(notificationId, message) ?: throw IllegalArgumentException("Notification has no available reply action or draft is invalid")
        return buildJsonObject {
            put("draft_id", draft.id); put("fingerprint", draft.fingerprint); put("package_name", draft.packageName)
            put("recipient", draft.recipient); put("message", draft.message)
            put("status", "draft"); put("sent", false)
            put("expires_in_seconds", maxOf(0, (draft.expiresAt - System.nanoTime()/1_000_000)/1000))
        }
    }

    fun submit(context: Context, args: JsonObject): JsonObject {
        requireAccess(context)
        if (context.getSystemService(KeyguardManager::class.java)?.isDeviceLocked == true)
            throw SecurityException("Unlock the phone before replying")
        val submitted = inbox.submit(args.getValue("draft_id").jsonPrimitive.content,
            args.getValue("fingerprint").jsonPrimitive.content, args.getValue("package_name").jsonPrimitive.content,
            args.getValue("recipient").jsonPrimitive.content, args.getValue("message").jsonPrimitive.content)
        require(submitted) { "Draft changed, expired, was consumed, or notification was replaced; prepare and review again" }
        return buildJsonObject { put("status", "submitted"); put("delivery_confirmed", false); put("source", "Android RemoteInput") }
    }

    private fun requireAccess(context: Context) {
        if (!allowed(context)) { inbox.setEnabled(false); throw SecurityException("Enable notification access and content sharing on the phone first") }
    }
}
