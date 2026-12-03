package com.aura.companion.data.actions

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.CalendarContract
import com.aura.companion.alarm.data.AlarmStore
import com.aura.companion.alarm.data.IAlarmStore
import com.aura.companion.alarm.model.AuraAlarm
import com.aura.companion.alarm.service.AlarmScheduler
import java.util.Collections

/**
 * Verified local action executor enforcing fingerprint-bound confirmation and
 * unknown-result anti-replay (Plan F5 / §9.3, A01–A06).
 */
class LocalActionExecutor(
    private val context: Context? = null,
    private val alarmStoreOverride: IAlarmStore? = null,
    private val alarmScheduleAction: ((AuraAlarm) -> Unit)? = null,
    private val launchPackageAction: ((String) -> Boolean)? = null,
    private val openCalendarAction: ((title: String, startMillis: Long) -> Boolean)? = null,
    private val openSmsComposerAction: ((recipient: String, message: String) -> Boolean)? = null,
) {
    /** Fingerprints that already completed or ended in UNKNOWN_RESULT — never auto-replayed (A04). */
    private val terminalFingerprints: MutableSet<String> = Collections.synchronizedSet(mutableSetOf())

    /** Lists launchable apps on the device for [LocalActionPlanner] disambiguation (A01). */
    fun queryLaunchableApps(): List<InstalledAppChoice> {
        val ctx = context ?: return emptyList()
        return runCatching {
            val pm = ctx.packageManager
            val mainIntent = Intent(Intent.ACTION_MAIN, null).apply { addCategory(Intent.CATEGORY_LAUNCHER) }
            pm.queryIntentActivities(mainIntent, 0)
                .mapNotNull { info ->
                    val pkg = info.activityInfo?.packageName ?: return@mapNotNull null
                    val label = info.loadLabel(pm)?.toString()?.trim().orEmpty().ifBlank { pkg }
                    InstalledAppChoice(packageName = pkg, appLabel = label)
                }
                .distinctBy { it.packageName }
        }.getOrDefault(emptyList())
    }

    /**
     * Marks a proposal as UNKNOWN_RESULT (e.g. after timeout) and locks its fingerprint against replay (A04).
     */
    fun recordUnknownResult(proposal: LocalActionProposal, detail: String): LocalActionProposal {
        terminalFingerprints.add(proposal.fingerprint)
        return proposal.copy(
            status = ActionTaskStatus.UNKNOWN_RESULT,
            resultDetail = detail,
        )
    }

    /**
     * Executes [proposal] ONLY when its [approvedFingerprint] matches the current [proposal.fingerprint]
     * and the fingerprint has not already entered a terminal/unknown state (A03, A04).
     */
    fun execute(proposal: LocalActionProposal, approvedFingerprint: String): LocalActionProposal {
        if (approvedFingerprint != proposal.fingerprint) {
            return proposal.copy(
                approvedFingerprint = null,
                status = ActionTaskStatus.AWAITING_CONFIRMATION,
                resultDetail = "Thông số đã thay đổi so với bản bạn vừa xác nhận. Vui lòng xác nhận lại.",
            )
        }
        if (proposal.fingerprint in terminalFingerprints) {
            return proposal.copy(
                status = ActionTaskStatus.UNKNOWN_RESULT,
                resultDetail = "Yêu cầu này đã được xử lý trước đó hoặc chưa rõ kết quả, Yuna không tự chạy lại để tránh trùng lặp.",
            )
        }

        return when (proposal.kind) {
            LocalActionKind.SET_ALARM -> executeSetAlarm(proposal)
            LocalActionKind.OPEN_APP -> executeOpenApp(proposal)
            LocalActionKind.CREATE_CALENDAR -> executeCreateCalendar(proposal)
            LocalActionKind.COMPOSE_SMS -> executeComposeSms(proposal)
            LocalActionKind.SCREEN_AUTOMATION_UNAVAILABLE -> proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Bản Standard không hỗ trợ tự động hóa màn hình.",
            )
        }
    }

    private fun executeSetAlarm(proposal: LocalActionProposal): LocalActionProposal {
        val hour = proposal.params["hour"]?.toIntOrNull()
        val minute = proposal.params["minute"]?.toIntOrNull()
        if (hour == null || minute == null || hour !in 0..23 || minute !in 0..59) {
            return proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Giờ báo thức không hợp lệ.",
            )
        }
        val label = proposal.params["label"]?.takeIf { it.isNotBlank() } ?: "Báo thức Yuna"
        val repeatDays = proposal.params["repeat_days"]
            ?.split(",")
            ?.mapNotNull { it.trim().toIntOrNull() }
            ?.filter { it in 1..7 }
            .orEmpty()

        val store: IAlarmStore = alarmStoreOverride ?: context?.let { AlarmStore(it) } ?: return proposal.copy(
            status = ActionTaskStatus.FAILED,
            resultDetail = "Không truy cập được kho báo thức trên thiết bị.",
        )

        return try {
            val alarm = AuraAlarm(
                hour = hour,
                minute = minute,
                label = label,
                repeatDays = repeatDays,
                isEnabled = true,
            )
            store.save(alarm)
            if (alarmScheduleAction != null) {
                alarmScheduleAction.invoke(alarm)
            } else if (context != null && store is AlarmStore) {
                AlarmScheduler(context, store).schedule(alarm)
            }

            // Postcondition verification: confirm alarm exists in AlarmStore (Plan F5-04 / A02)
            val verified = store.getAll().any { it.id == alarm.id && it.isEnabled }
            if (!verified) {
                return proposal.copy(
                    status = ActionTaskStatus.FAILED,
                    resultDetail = "Không xác minh được báo thức vừa lưu trong hệ thống.",
                )
            }
            terminalFingerprints.add(proposal.fingerprint)
            val nextRing = LocalActionPlanner.formatNextRingSummary(hour, minute, repeatDays)
            proposal.copy(
                approvedFingerprint = proposal.fingerprint,
                status = ActionTaskStatus.VERIFIED_SUCCESS,
                resultDetail = "Đã lưu & kích hoạt báo thức ${alarm.formattedTime} ($label). $nextRing.",
            )
        } catch (e: Exception) {
            proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Lỗi khi đặt báo thức: ${e.message ?: "không xác định"}",
            )
        }
    }

    private fun executeOpenApp(proposal: LocalActionProposal): LocalActionProposal {
        val pkg = proposal.params["package_name"].orEmpty()
        val label = proposal.params["app_label"].orEmpty().ifBlank { pkg }
        if (pkg.isBlank()) {
            return proposal.copy(
                status = ActionTaskStatus.NEEDS_INPUT,
                resultDetail = "Hãy chọn ứng dụng bạn muốn mở.",
            )
        }
        val launched = if (launchPackageAction != null) {
            launchPackageAction.invoke(pkg)
        } else {
            val ctx = context
            if (ctx == null) {
                false
            } else {
                runCatching {
                    val intent = ctx.packageManager.getLaunchIntentForPackage(pkg) ?: return@runCatching false
                    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    ctx.startActivity(intent)
                    true
                }.getOrDefault(false)
            }
        }
        return if (launched) {
            terminalFingerprints.add(proposal.fingerprint)
            proposal.copy(
                approvedFingerprint = proposal.fingerprint,
                status = ActionTaskStatus.VERIFIED_SUCCESS,
                resultDetail = "Đã gửi lệnh mở ứng dụng $label.",
            )
        } else {
            proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Không mở được ứng dụng $label trên thiết bị này.",
            )
        }
    }

    private fun executeCreateCalendar(proposal: LocalActionProposal): LocalActionProposal {
        val title = proposal.params["title"].orEmpty().ifBlank { "Sự kiện mới" }
        val startMillis = proposal.params["start_millis"]?.toLongOrNull() ?: System.currentTimeMillis()
        val opened = if (openCalendarAction != null) {
            openCalendarAction.invoke(title, startMillis)
        } else {
            val ctx = context ?: return proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Không mở được ứng dụng Lịch.",
            )
            runCatching {
                val intent = Intent(Intent.ACTION_INSERT).apply {
                    data = CalendarContract.Events.CONTENT_URI
                    putExtra(CalendarContract.Events.TITLE, title)
                    putExtra(CalendarContract.EXTRA_EVENT_BEGIN_TIME, startMillis)
                    putExtra(CalendarContract.EXTRA_EVENT_END_TIME, startMillis + 3_600_000L)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                ctx.startActivity(intent)
                true
            }.getOrDefault(false)
        }
        return if (opened) {
            terminalFingerprints.add(proposal.fingerprint)
            proposal.copy(
                approvedFingerprint = proposal.fingerprint,
                status = ActionTaskStatus.VERIFIED_SUCCESS,
                resultDetail = "Đã mở Lịch hệ thống với sự kiện \"$title\" để bạn kiểm tra và lưu.",
            )
        } else {
            proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Không tìm thấy ứng dụng Lịch phù hợp trên máy.",
            )
        }
    }

    private fun executeComposeSms(proposal: LocalActionProposal): LocalActionProposal {
        val recipient = proposal.params["recipient"].orEmpty()
        val body = proposal.params["message"].orEmpty()
        val opened = if (openSmsComposerAction != null) {
            openSmsComposerAction.invoke(recipient, body)
        } else {
            val ctx = context ?: return proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Không mở được ứng dụng Tin nhắn.",
            )
            runCatching {
                val intent = Intent(Intent.ACTION_SENDTO).apply {
                    data = Uri.parse("smsto:${Uri.encode(recipient)}")
                    if (body.isNotBlank()) putExtra("sms_body", body)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                ctx.startActivity(intent)
                true
            }.getOrDefault(false)
        }
        return if (opened) {
            terminalFingerprints.add(proposal.fingerprint)
            proposal.copy(
                approvedFingerprint = proposal.fingerprint,
                status = ActionTaskStatus.VERIFIED_SUCCESS,
                resultDetail = "Đã mở ứng dụng Tin nhắn (gửi $recipient) với nội dung soạn sẵn để bạn tự bấm gửi.",
            )
        } else {
            proposal.copy(
                status = ActionTaskStatus.FAILED,
                resultDetail = "Không mở được trình soạn tin nhắn hệ thống.",
            )
        }
    }
}
