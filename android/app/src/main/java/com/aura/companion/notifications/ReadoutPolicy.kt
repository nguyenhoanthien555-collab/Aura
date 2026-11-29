package com.aura.companion.notifications

object ReadoutPolicy {
    fun allows(packageName: String, ageMs: Long, optedIn: Boolean, locked: Boolean,
        externalMediaOutput: Boolean): Boolean = optedIn && !locked && externalMediaOutput &&
        ageMs in 0..30_000 && packageName in NotificationReplyInbox.SUPPORTED_PACKAGES
}
