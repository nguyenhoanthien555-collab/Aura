package com.aura.companion.notifications

enum class NotificationPriority { IMPORTANT, NORMAL, PROMOTIONAL }

/** Local ranking only. It never dismisses, forwards, reads aloud or sends a reply. */
object NotificationRanker {
    private val messages = setOf("com.zing.zalo", "com.facebook.orca", "com.google.android.apps.messaging")
    private val promotions = Regex("(?i)(khuyến mãi|giảm giá|quảng cáo|mua ngay|flash sale|limited offer|discount|promotion)")

    fun rank(packageName: String, category: String?, text: String,
        trustedPackages: Set<String> = emptySet()): NotificationPriority = when {
        packageName in trustedPackages || packageName in messages || category in setOf("call", "alarm", "msg") ->
            NotificationPriority.IMPORTANT
        promotions.containsMatchIn(text.take(4000)) -> NotificationPriority.PROMOTIONAL
        else -> NotificationPriority.NORMAL
    }
}
