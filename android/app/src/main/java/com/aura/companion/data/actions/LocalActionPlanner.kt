package com.aura.companion.data.actions

import com.aura.companion.data.chat.VietnameseTextNormalizer
import java.security.MessageDigest
import java.util.Calendar
import java.util.Locale
import java.util.UUID

enum class LocalActionKind(val label: String) {
    SET_ALARM("Đặt báo thức"),
    OPEN_APP("Mở ứng dụng"),
    CREATE_CALENDAR("Tạo sự kiện lịch"),
    COMPOSE_SMS("Soạn tin nhắn"),
    SCREEN_AUTOMATION_UNAVAILABLE("Tự động hóa màn hình"),
}

enum class ActionTaskStatus(val label: String) {
    PREPARING("Đang chuẩn bị"),
    NEEDS_INPUT("Cần chọn thêm"),
    AWAITING_CONFIRMATION("Chờ bạn xác nhận"),
    RUNNING("Đang thực hiện"),
    VERIFIED_SUCCESS("Đã xác minh thành công"),
    FAILED("Không thực hiện được"),
    CANCELLED("Đã hủy"),
    UNKNOWN_RESULT("Chưa rõ kết quả — không tự chạy lại"),
}

data class InstalledAppChoice(
    val packageName: String,
    val appLabel: String,
)

data class LocalActionProposal(
    val id: String = UUID.randomUUID().toString(),
    val kind: LocalActionKind,
    val title: String,
    val summary: String,
    val params: Map<String, String>,
    val fingerprint: String = computeFingerprint(kind, params),
    val requiresConfirmation: Boolean = true,
    val status: ActionTaskStatus = ActionTaskStatus.AWAITING_CONFIRMATION,
    val ambiguousChoices: List<InstalledAppChoice> = emptyList(),
    val approvedFingerprint: String? = null,
    val resultDetail: String? = null,
) {
    fun withUpdatedParams(updated: Map<String, String>, newSummary: String = summary): LocalActionProposal {
        val nextFp = computeFingerprint(kind, updated)
        val fpChanged = nextFp != fingerprint
        return copy(
            params = updated,
            summary = newSummary,
            fingerprint = nextFp,
            // Editing any parameter invalidates prior approval fingerprint (Plan A03)
            approvedFingerprint = if (fpChanged) null else approvedFingerprint,
            status = if (fpChanged && status == ActionTaskStatus.AWAITING_CONFIRMATION) {
                ActionTaskStatus.AWAITING_CONFIRMATION
            } else if (fpChanged) {
                ActionTaskStatus.AWAITING_CONFIRMATION
            } else {
                status
            },
        )
    }

    fun isApprovedForCurrentFingerprint(): Boolean =
        approvedFingerprint != null && approvedFingerprint == fingerprint

    companion object {
        fun computeFingerprint(kind: LocalActionKind, params: Map<String, String>): String {
            val canonical = buildString {
                append(kind.name)
                append('|')
                params.entries.sortedBy { it.key }.forEach { (k, v) ->
                    append(k.trim())
                    append('=')
                    append(v.trim())
                    append(';')
                }
            }
            val digest = MessageDigest.getInstance("SHA-256").digest(canonical.toByteArray(Charsets.UTF_8))
            return digest.joinToString("") { "%02x".format(it) }.take(24)
        }
    }
}

/**
 * Deterministic planner for verified on-device phone actions (Plan F5 / §9, A01–A06).
 *
 * Guarantees:
 *  - Strictly distinguishes "hướng dẫn cách làm" (informational question) from imperative commands (F5-01).
 *  - Never executes Web DOM text automatically; only parses direct user commands into structured proposals.
 *  - Produces canonical SHA-256 fingerprints bound to normalized parameters (A03).
 *  - Disambiguates multi-app matches before launching (A01).
 *  - Computes midnight/timezone-safe alarm times and live next-ring summaries (A02).
 *  - Honestly reports Accessibility unavailability on `standard` builds (A06).
 */
object LocalActionPlanner {

    private val INSTRUCTIONAL_PATTERNS = listOf(
        "huong dan",
        "cach dat",
        "cach mo",
        "cach tao",
        "cach nhan tin",
        "lam sao de",
        "lam the nao",
        "how to ",
        "explain how",
        "chi cho anh cach",
        "chi cho em cach",
        "chi cach",
    )

    private val AUTOMATION_PATTERNS = listOf(
        "bam nut ",
        "cham vao nut",
        "tu luot ",
        "tu cuon ",
        "tu dong bam",
        "click vao ",
        "tap on screen",
    )

    private val ALARM_CUE = Regex("""\b(bao thuc|goi (?:anh|em|minh|to|toi) day|hen gio day|dat gio day|alarm)\b""")
    private val CALENDAR_CUE = Regex("""\b(tao lich|dat lich|them lich|lich hop|them su kien|nhac lich|calendar)\b""")
    private val SMS_CUE = Regex("""\b(nhan tin|gui tin nhan|gui sms|soan tin nhan|send sms)\b""")
    private val OPEN_APP_REGEX = Regex(
        """^(?:yuna\s+oi[,\s]*)?(?:hay\s+)?mo\s+(?:giup\s+(?:anh|em|minh|to|toi)\s+)?(?:ung\s+dung\s+|app\s+)?([a-z0-9\s._-]{2,36}?)(?:\s+giup\s+(?:anh|em|minh|to|toi)|\s+nhe|\s+nha|\s+di)?[.!?]*$"""
    )

    /**
     * Plans a structured local action proposal from [rawInput], or returns null if the message
     * is conversational or asks for a how-to explanation (Plan F5-01).
     */
    fun plan(
        rawInput: String,
        installedApps: List<InstalledAppChoice> = emptyList(),
        accessibilityAutomationAvailable: Boolean = true,
        nowMillis: Long = System.currentTimeMillis(),
    ): LocalActionProposal? {
        val trimmed = rawInput.trim()
        if (trimmed.length < 4) return null
        val folded = VietnameseTextNormalizer.normalize(trimmed)

        // F5-01: Never trigger an action when user asks "how to" / "hướng dẫn"
        if (INSTRUCTIONAL_PATTERNS.any { folded.contains(it) }) {
            return null
        }

        // A06: Honest flavor boundary for Accessibility UI automation
        if (AUTOMATION_PATTERNS.any { folded.contains(it) } && !accessibilityAutomationAvailable) {
            return LocalActionProposal(
                kind = LocalActionKind.SCREEN_AUTOMATION_UNAVAILABLE,
                title = "Không thể tự bấm trên màn hình ở bản Standard",
                summary = "Bản Standard không tích hợp quyền Trợ năng (Accessibility) để tương tác tự động với màn hình ứng dụng khác.",
                params = mapOf("request" to trimmed.take(120)),
                requiresConfirmation = false,
                status = ActionTaskStatus.FAILED,
                resultDetail = "Hãy dùng bản Automation hoặc tự thao tác trực tiếp trên thiết bị.",
            )
        }

        // 1. Alarm
        if (ALARM_CUE.containsMatchIn(folded)) {
            return planAlarm(trimmed, folded, nowMillis)
        }

        // 2. Compose SMS (Play-Protect safe system Messages composer)
        if (SMS_CUE.containsMatchIn(folded)) {
            return planComposeSms(trimmed, folded)
        }

        // 3. Calendar Event
        if (CALENDAR_CUE.containsMatchIn(folded)) {
            return planCalendar(trimmed, folded, nowMillis)
        }

        // 4. Open App (with disambiguation when multiple installed apps match — A01)
        val openMatch = OPEN_APP_REGEX.matchEntire(folded)
        if (openMatch != null) {
            val query = openMatch.groupValues[1].trim()
            if (query.length >= 2 && query !in NON_APP_NOUNS) {
                return planOpenApp(query, installedApps)
            }
        }

        return null
    }

    private val NON_APP_NOUNS = setOf(
        "cua", "den", "loa", "nhac", "bai", "link", "trang", "mat", "long", "dau",
    )

    private fun planAlarm(original: String, folded: String, nowMillis: Long): LocalActionProposal? {
        val parsedTime = parseTimeOfDay(folded, nowMillis) ?: return null
        val (hour, minute) = parsedTime
        val repeatDays = parseRepeatDays(folded)
        val label = extractAlarmLabel(original) ?: "Báo thức Yuna"
        val formattedTime = String.format(Locale.US, "%02d:%02d", hour, minute)
        val nextRing = formatNextRingSummary(hour, minute, repeatDays, nowMillis)

        val params = buildMap {
            put("hour", hour.toString())
            put("minute", minute.toString())
            put("time", formattedTime)
            put("label", label)
            put("repeat_days", repeatDays.joinToString(","))
        }
        return LocalActionProposal(
            kind = LocalActionKind.SET_ALARM,
            title = "Đặt báo thức $formattedTime",
            summary = "$label · $nextRing",
            params = params,
            requiresConfirmation = true,
            status = ActionTaskStatus.AWAITING_CONFIRMATION,
        )
    }

    private fun planOpenApp(query: String, installedApps: List<InstalledAppChoice>): LocalActionProposal {
        val matches = matchInstalledApps(query, installedApps)
        return when {
            matches.size == 1 -> {
                val app = matches.first()
                LocalActionProposal(
                    kind = LocalActionKind.OPEN_APP,
                    title = "Mở ${app.appLabel}",
                    summary = "Mở ứng dụng ${app.appLabel} (${app.packageName})",
                    params = mapOf(
                        "query" to query,
                        "package_name" to app.packageName,
                        "app_label" to app.appLabel,
                    ),
                    requiresConfirmation = true,
                    status = ActionTaskStatus.AWAITING_CONFIRMATION,
                )
            }
            matches.size > 1 -> {
                LocalActionProposal(
                    kind = LocalActionKind.OPEN_APP,
                    title = "Chọn ứng dụng cần mở",
                    summary = "Tìm thấy ${matches.size} ứng dụng khớp với \"$query\". Hãy chọn đúng ứng dụng bạn muốn mở.",
                    params = mapOf("query" to query),
                    requiresConfirmation = true,
                    status = ActionTaskStatus.NEEDS_INPUT,
                    ambiguousChoices = matches.take(5),
                )
            }
            else -> {
                LocalActionProposal(
                    kind = LocalActionKind.OPEN_APP,
                    title = "Không tìm thấy ứng dụng \"$query\"",
                    summary = "Không thấy ứng dụng nào khớp với \"$query\" trên điện thoại này.",
                    params = mapOf("query" to query),
                    requiresConfirmation = false,
                    status = ActionTaskStatus.FAILED,
                    resultDetail = "Kiểm tra lại tên ứng dụng hoặc cài đặt trước khi thử lại.",
                )
            }
        }
    }

    private fun planComposeSms(original: String, folded: String): LocalActionProposal {
        val phoneMatch = Regex("""(\+?\d[\d\s-]{7,14}\d)""").find(original)
        val recipient = phoneMatch?.groupValues?.get(1)?.replace(Regex("[\\s-]"), "")
            ?: Regex("""(?:cho|toi|to)\s+([a-z0-9\s]{2,24}?)(?:\s+noi\s+dung|\s+la|\s+rang|:|$)""")
                .find(folded)?.groupValues?.get(1)?.trim().orEmpty()
        val body = Regex("""(?:noi\s+dung|la|rang|:)\s*(.+)$""", RegexOption.IGNORE_CASE)
            .find(original)?.groupValues?.get(1)?.trim().orEmpty()

        val needsRecipient = recipient.isBlank()
        val params = mapOf(
            "recipient" to recipient,
            "message" to body,
        )
        return LocalActionProposal(
            kind = LocalActionKind.COMPOSE_SMS,
            title = if (recipient.isNotBlank()) "Soạn tin nhắn gửi $recipient" else "Soạn tin nhắn SMS",
            summary = if (body.isNotBlank()) {
                "Mở ứng dụng Tin nhắn (bạn sẽ tự bấm gửi): \"$body\""
            } else {
                "Mở ứng dụng Tin nhắn để bạn xem và gửi."
            },
            params = params,
            requiresConfirmation = true,
            status = if (needsRecipient) ActionTaskStatus.NEEDS_INPUT else ActionTaskStatus.AWAITING_CONFIRMATION,
        )
    }

    private fun planCalendar(original: String, folded: String, nowMillis: Long): LocalActionProposal {
        val parsedTime = parseTimeOfDay(folded, nowMillis)
        val cal = Calendar.getInstance().apply { timeInMillis = nowMillis }
        if (folded.contains("ngay mai") || folded.contains("sang mai") || folded.contains("toi mai")) {
            cal.add(Calendar.DAY_OF_YEAR, 1)
        }
        if (parsedTime != null) {
            cal.set(Calendar.HOUR_OF_DAY, parsedTime.first)
            cal.set(Calendar.MINUTE, parsedTime.second)
            cal.set(Calendar.SECOND, 0)
            cal.set(Calendar.MILLISECOND, 0)
            if (!folded.contains("ngay mai") && cal.timeInMillis <= nowMillis) {
                cal.add(Calendar.DAY_OF_YEAR, 1)
            }
        }
        val title = original
            .replace(Regex("""^(?:yuna\s+ơi[,\s]*)?(?:hãy\s+)?(?:tạo|đặt|thêm)\s+(?:giúp\s+(?:anh|em)\s+)?(?:lịch|sự kiện)\s*""", RegexOption.IGNORE_CASE), "")
            .trim()
            .ifBlank { "Sự kiện mới" }
            .take(80)
        val timeLabel = String.format(Locale.US, "%02d:%02d", cal.get(Calendar.HOUR_OF_DAY), cal.get(Calendar.MINUTE))
        return LocalActionProposal(
            kind = LocalActionKind.CREATE_CALENDAR,
            title = "Tạo sự kiện lịch ($timeLabel)",
            summary = "$title · mở Lịch hệ thống để lưu",
            params = mapOf(
                "title" to title,
                "start_millis" to cal.timeInMillis.toString(),
                "time_label" to timeLabel,
            ),
            requiresConfirmation = true,
            status = ActionTaskStatus.AWAITING_CONFIRMATION,
        )
    }

    /**
     * Parses Vietnamese/24h time expressions cleanly including midnight rollover and relative offsets (Plan A02).
     */
    fun parseTimeOfDay(folded: String, nowMillis: Long = System.currentTimeMillis()): Pair<Int, Int>? {
        // Relative offset: "sau 15 phút" / "sau 2 tiếng"
        Regex("""sau\s+(\d{1,3})\s*(phut|p\b|tieng|gio)""").find(folded)?.let { m ->
            val amount = m.groupValues[1].toIntOrNull() ?: return@let
            val unit = m.groupValues[2]
            val deltaMinutes = if (unit.startsWith("tieng") || unit.startsWith("gio")) amount * 60 else amount
            val cal = Calendar.getInstance().apply {
                timeInMillis = nowMillis
                add(Calendar.MINUTE, deltaMinutes)
            }
            return cal.get(Calendar.HOUR_OF_DAY) to cal.get(Calendar.MINUTE)
        }

        // Explicit HH:MM or HHhMM or HH giờ MM
        val match = Regex("""\b(\d{1,2})\s*(?:h|gio|:)\s*(\d{1,2})?\b""").find(folded) ?: return null
        var hour = match.groupValues[1].toIntOrNull() ?: return null
        val minute = match.groupValues[2].takeIf { it.isNotBlank() }?.toIntOrNull() ?: 0
        if (hour !in 0..23 || minute !in 0..59) return null

        val afterMatch = folded.substring(match.range.last + 1).take(18)
        val isPm = afterMatch.contains("chieu") || afterMatch.contains("toi") || afterMatch.contains("pm")
        val isMidnight = afterMatch.contains("dem") || afterMatch.contains("khuya")
        val isNoon = afterMatch.contains("trua")
        val isAm = afterMatch.contains("sang") || afterMatch.contains("am")

        hour = when {
            isMidnight && hour == 12 -> 0
            isPm && hour in 1..11 -> hour + 12
            isNoon && hour in 1..11 -> if (hour == 12) 12 else hour + 12
            isAm && hour == 12 -> 0
            else -> hour
        }
        return hour to minute
    }

    fun parseRepeatDays(folded: String): List<Int> {
        if (folded.contains("hang ngay") || folded.contains("moi ngay") || folded.contains("every day")) {
            return listOf(1, 2, 3, 4, 5, 6, 7)
        }
        if (folded.contains("trong tuan") || folded.contains("thu 2 den thu 6") || folded.contains("t2-t6")) {
            return listOf(1, 2, 3, 4, 5)
        }
        if (folded.contains("cuoi tuan")) {
            return listOf(6, 7)
        }
        return emptyList()
    }

    private fun extractAlarmLabel(original: String): String? {
        val m = Regex("""(?:nhắc|để|ghi chú|nhãn)\s+(.+)$""", RegexOption.IGNORE_CASE).find(original)
        return m?.groupValues?.get(1)?.trim()?.trimEnd('.', '!', '?')?.take(48)?.takeIf { it.length >= 2 }
    }

    /**
     * Computes exact next trigger timestamp and human-readable Vietnamese countdown
     * (Plan A02 & UX-10 / §21.4).
     */
    fun computeNextTriggerMillis(
        hour: Int,
        minute: Int,
        repeatDays: List<Int>,
        nowMillis: Long = System.currentTimeMillis(),
    ): Long {
        val cal = Calendar.getInstance().apply {
            timeInMillis = nowMillis
            set(Calendar.HOUR_OF_DAY, hour.coerceIn(0, 23))
            set(Calendar.MINUTE, minute.coerceIn(0, 59))
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }
        if (repeatDays.isEmpty()) {
            if (cal.timeInMillis <= nowMillis) {
                cal.add(Calendar.DAY_OF_YEAR, 1)
            }
            return cal.timeInMillis
        }
        for (offset in 0..7) {
            val candidate = (cal.clone() as Calendar).apply { add(Calendar.DAY_OF_YEAR, offset) }
            if (candidate.timeInMillis <= nowMillis) continue
            val isoDay = when (candidate.get(Calendar.DAY_OF_WEEK)) {
                Calendar.MONDAY -> 1
                Calendar.TUESDAY -> 2
                Calendar.WEDNESDAY -> 3
                Calendar.THURSDAY -> 4
                Calendar.FRIDAY -> 5
                Calendar.SATURDAY -> 6
                Calendar.SUNDAY -> 7
                else -> 1
            }
            if (isoDay in repeatDays) return candidate.timeInMillis
        }
        cal.add(Calendar.DAY_OF_YEAR, 1)
        return cal.timeInMillis
    }

    fun formatNextRingSummary(
        hour: Int,
        minute: Int,
        repeatDays: List<Int>,
        nowMillis: Long = System.currentTimeMillis(),
    ): String {
        val nextMs = computeNextTriggerMillis(hour, minute, repeatDays, nowMillis)
        val deltaMinutes = ((nextMs - nowMillis) / 60_000L).coerceAtLeast(1L)
        val days = deltaMinutes / (24 * 60)
        val hours = (deltaMinutes % (24 * 60)) / 60
        val mins = deltaMinutes % 60

        val nowCal = Calendar.getInstance().apply { timeInMillis = nowMillis }
        val nextCal = Calendar.getInstance().apply { timeInMillis = nextMs }
        val dayText = when {
            nowCal.get(Calendar.YEAR) == nextCal.get(Calendar.YEAR) &&
                nowCal.get(Calendar.DAY_OF_YEAR) == nextCal.get(Calendar.DAY_OF_YEAR) -> "hôm nay"
            days <= 1L && nextCal.get(Calendar.DAY_OF_YEAR) == (nowCal.clone() as Calendar).apply { add(Calendar.DAY_OF_YEAR, 1) }.get(Calendar.DAY_OF_YEAR) -> "ngày mai"
            else -> {
                val dow = when (nextCal.get(Calendar.DAY_OF_WEEK)) {
                    Calendar.MONDAY -> "Thứ 2"
                    Calendar.TUESDAY -> "Thứ 3"
                    Calendar.WEDNESDAY -> "Thứ 4"
                    Calendar.THURSDAY -> "Thứ 5"
                    Calendar.FRIDAY -> "Thứ 6"
                    Calendar.SATURDAY -> "Thứ 7"
                    else -> "Chủ nhật"
                }
                dow
            }
        }
        val countdown = buildString {
            if (days > 0) append("${days} ngày ")
            if (hours > 0) append("${hours} giờ ")
            if (mins > 0 || (days == 0L && hours == 0L)) append("${mins} phút")
        }.trim()
        val hhmm = String.format(Locale.US, "%02d:%02d", hour, minute)
        return "Sẽ reo lúc $hhmm $dayText (còn $countdown)"
    }

    fun matchInstalledApps(query: String, installedApps: List<InstalledAppChoice>): List<InstalledAppChoice> {
        val q = VietnameseTextNormalizer.normalize(query)
        if (q.isBlank()) return emptyList()
        val exact = installedApps.filter {
            VietnameseTextNormalizer.normalize(it.appLabel) == q ||
                it.packageName.equals(q, ignoreCase = true)
        }
        if (exact.isNotEmpty()) return exact
        return installedApps.filter {
            VietnameseTextNormalizer.normalize(it.appLabel).contains(q) ||
                it.packageName.lowercase(Locale.US).contains(q)
        }.distinctBy { it.packageName }
    }
}
