package com.aura.companion.ui.hub

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import com.aura.companion.alarm.data.AlarmStore
import com.aura.companion.alarm.model.AuraAlarm
import com.aura.companion.alarm.receiver.AuraAlarmReceiver
import com.aura.companion.alarm.service.AlarmScheduler
import com.aura.companion.data.actions.LocalActionPlanner
import com.aura.companion.ui.components.ExpandableSection
import com.aura.companion.ui.theme.AuraIcons

/**
 * Tab Báo thức — Redesigned per Plan UX-10 & §21.4.
 *
 * Improvements over legacy version:
 *  - Single prominent primary CTA ("Thêm báo thức") without competing "Thử sau 5s" button.
 *  - Native Material 3 TimePicker with 24h precision, "Một lần" / "Lặp lại" mode toggle,
 *    and live next-ring summary ("Sẽ reo lúc 07:00 ngày mai (còn ...)") inside dialog & cards.
 *  - Quick 5s test moved cleanly into secondary diagnostic collapsible card.
 *  - Shares [AlarmStore] with Chat-created alarms so both surfaces stay unified.
 */
@Composable
fun AlarmSection(
    onBack: () -> Unit,
    bottomBar: @Composable () -> Unit = {},
) {
    val context = LocalContext.current
    val store = remember { AlarmStore(context) }
    val scheduler = remember { AlarmScheduler(context, store) }
    val alarms by store.alarms.collectAsState()

    var showAddDialog by remember { mutableStateOf(false) }
    var diagnosticsExpanded by remember { mutableStateOf(false) }

    val enabledAlarms = alarms.filter { it.isEnabled }
    val nextSummary = remember(enabledAlarms) {
        enabledAlarms
            .minByOrNull { LocalActionPlanner.computeNextTriggerMillis(it.hour, it.minute, it.repeatDays) }
            ?.let { LocalActionPlanner.formatNextRingSummary(it.hour, it.minute, it.repeatDays) }
    }

    HubSection(
        title = "Báo thức Yuna",
        subtitle = nextSummary ?: "Báo thức cục bộ trên máy & lời chào buổi sáng",
        onBack = onBack,
        bottomBar = bottomBar,
    ) {
        // Single-CTA Hero Overview Card (UX-10)
        AlarmHeroCard(
            activeCount = enabledAlarms.size,
            nextSummary = nextSummary,
            onAddAlarm = { showAddDialog = true },
        )

        Spacer(modifier = Modifier.height(18.dp))

        Text(
            text = "DANH SÁCH BÁO THỨC (${alarms.size})",
            style = MaterialTheme.typography.labelSmall.copy(
                fontWeight = FontWeight.Bold,
                letterSpacing = 0.8.sp,
            ),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        Spacer(modifier = Modifier.height(10.dp))

        if (alarms.isEmpty()) {
            EmptyAlarmsCard(onAddAlarm = { showAddDialog = true })
        } else {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                alarms.forEach { alarm ->
                    AlarmItemCard(
                        alarm = alarm,
                        onToggle = { enabled ->
                            val updated = store.toggle(alarm.id, enabled)
                            if (updated != null) {
                                if (enabled) scheduler.schedule(updated) else scheduler.cancel(alarm.id)
                            }
                        },
                        onDelete = {
                            scheduler.cancel(alarm.id)
                            store.delete(alarm.id)
                            Toast.makeText(context, "Đã xóa báo thức ${alarm.formattedTime}", Toast.LENGTH_SHORT).show()
                        },
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(18.dp))

        // Secondary diagnostic section housing the 5s bell test (moved out of primary CTA — UX-10)
        ExpandableSection(
            title = "Kiểm tra chuông & màn hình khóa",
            subtitle = "Thử nghiệm báo thức sau 5 giây để kiểm tra âm lượng và hiển thị",
            expanded = diagnosticsExpanded,
            onExpandedChange = { diagnosticsExpanded = it },
        ) {
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text(
                    text = "Báo thức hoạt động 100% trên điện thoại (kể cả khi tắt mạng). Bạn cũng có thể nhắn trực tiếp trong Trò chuyện: \"Đặt báo thức 7h30 sáng mai\".",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                OutlinedButton(
                    onClick = { triggerQuickFiveSecondTest(context, scheduler) },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                ) {
                    Icon(AuraIcons.Clock, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("Thử chuông sau 5 giây")
                }
            }
        }
    }

    if (showAddDialog) {
        AddAlarmDialog(
            onDismiss = { showAddDialog = false },
            onConfirm = { hour, minute, label, repeatDays ->
                val newAlarm = AuraAlarm(
                    hour = hour,
                    minute = minute,
                    label = label.ifBlank { "Báo thức Yuna" },
                    repeatDays = repeatDays,
                )
                store.save(newAlarm)
                scheduler.schedule(newAlarm)
                showAddDialog = false
                val summary = LocalActionPlanner.formatNextRingSummary(hour, minute, repeatDays)
                Toast.makeText(context, summary, Toast.LENGTH_LONG).show()
            },
        )
    }
}

private fun triggerQuickFiveSecondTest(context: Context, scheduler: AlarmScheduler) {
    val testAlarm = AuraAlarm(
        hour = 0,
        minute = 0,
        label = "Thử nghiệm Báo thức Yuna",
        repeatDays = emptyList(),
    )
    scheduler.snooze(testAlarm.id, minutes = 0)
    val triggerMillis = System.currentTimeMillis() + 5000L
    val am = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager
    val triggerIntent = Intent(context, AuraAlarmReceiver::class.java).apply {
        action = AuraAlarmReceiver.ACTION_TRIGGER
        putExtra(AuraAlarmReceiver.EXTRA_ALARM_ID, "test_5s")
        putExtra(AuraAlarmReceiver.EXTRA_ALARM_LABEL, "Thử nghiệm Báo thức Yuna (5s)")
    }
    val pi = PendingIntent.getBroadcast(
        context,
        99999,
        triggerIntent,
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
    runCatching {
        val canExact = android.os.Build.VERSION.SDK_INT < android.os.Build.VERSION_CODES.S ||
            am?.canScheduleExactAlarms() == true
        if (canExact) {
            am?.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMillis, pi)
        } else {
            am?.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMillis, pi)
        }
    }
    Toast.makeText(context, "Sẽ reo thử sau 5 giây. Bạn có thể tắt màn hình để kiểm tra.", Toast.LENGTH_LONG).show()
}

@Composable
private fun AlarmHeroCard(
    activeCount: Int,
    nextSummary: String?,
    onAddAlarm: () -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(40.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(MaterialTheme.colorScheme.primary.copy(alpha = 0.12f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = AuraIcons.Alarm,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(20.dp),
                    )
                }
                Spacer(Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = if (activeCount > 0) "$activeCount báo thức đang bật" else "Chưa có báo thức đang bật",
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = nextSummary ?: "Đặt báo thức ngay tại đây hoặc nhờ Yuna trong Trò chuyện.",
                        style = MaterialTheme.typography.bodySmall,
                        color = if (nextSummary != null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            Button(
                onClick = onAddAlarm,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(44.dp),
                shape = RoundedCornerShape(10.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
            ) {
                Icon(AuraIcons.Add, contentDescription = null, modifier = Modifier.size(17.dp))
                Spacer(Modifier.width(7.dp))
                Text("Thêm báo thức", style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold))
            }
        }
    }
}

@Composable
private fun AlarmItemCard(
    alarm: AuraAlarm,
    onToggle: (Boolean) -> Unit,
    onDelete: () -> Unit,
) {
    val shape = RoundedCornerShape(14.dp)
    val dayNames = listOf("T2", "T3", "T4", "T5", "T6", "T7", "CN")
    val nextText = remember(alarm.hour, alarm.minute, alarm.repeatDays, alarm.isEnabled) {
        if (alarm.isEnabled) {
            LocalActionPlanner.formatNextRingSummary(alarm.hour, alarm.minute, alarm.repeatDays)
        } else {
            "Đang tắt"
        }
    }

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .border(
                1.dp,
                if (alarm.isEnabled) MaterialTheme.colorScheme.primary.copy(alpha = 0.45f) else MaterialTheme.colorScheme.outlineVariant,
                shape,
            )
            .background(MaterialTheme.colorScheme.surface)
            .padding(16.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = alarm.formattedTime,
                    fontSize = 32.sp,
                    fontWeight = FontWeight.ExtraBold,
                    fontFamily = FontFamily.Monospace,
                    color = if (alarm.isEnabled) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                    letterSpacing = (-1).sp,
                )

                Spacer(Modifier.height(2.dp))

                Text(
                    text = alarm.label,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = if (alarm.isEnabled) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                )

                Text(
                    text = nextText,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                Spacer(Modifier.height(6.dp))

                if (alarm.repeatDays.isEmpty()) {
                    Text(
                        text = "Một lần",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        (1..7).forEach { dayNum ->
                            val isSelected = alarm.repeatDays.contains(dayNum)
                            Text(
                                text = dayNames[dayNum - 1],
                                fontSize = 10.sp,
                                fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                                color = if (isSelected && alarm.isEnabled) {
                                    MaterialTheme.colorScheme.primary
                                } else if (isSelected) {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                                },
                                modifier = Modifier
                                    .clip(RoundedCornerShape(4.dp))
                                    .background(if (isSelected && alarm.isEnabled) MaterialTheme.colorScheme.primaryContainer else Color.Transparent)
                                    .padding(horizontal = 4.dp, vertical = 2.dp),
                            )
                        }
                    }
                }
            }

            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(
                    checked = alarm.isEnabled,
                    onCheckedChange = onToggle,
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                        checkedTrackColor = MaterialTheme.colorScheme.primary,
                        uncheckedThumbColor = MaterialTheme.colorScheme.onSurfaceVariant,
                        uncheckedTrackColor = MaterialTheme.colorScheme.surfaceVariant,
                    ),
                )
                Spacer(Modifier.width(4.dp))
                IconButton(onClick = onDelete) {
                    Icon(
                        imageVector = AuraIcons.Purge,
                        contentDescription = "Xóa báo thức",
                        tint = MaterialTheme.colorScheme.error,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun EmptyAlarmsCard(onAddAlarm: () -> Unit) {
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onAddAlarm),
        shape = RoundedCornerShape(18.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier.padding(26.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(
                imageVector = AuraIcons.AlarmOff,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(38.dp),
            )
            Text(
                text = "Chưa có báo thức nào",
                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text(
                text = "Bấm \"Thêm báo thức\" ở trên hoặc nhắn với Yuna:\n\"Đặt báo thức 7h sáng mai giúp anh\"",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )
        }
    }
}

/**
 * Native Material 3 TimePicker Alarm Creation Dialog with "Một lần" / "Lặp lại" toggle
 * and live next-ring countdown summary (Plan UX-10 / §21.4).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AddAlarmDialog(
    onDismiss: () -> Unit,
    onConfirm: (hour: Int, minute: Int, label: String, repeatDays: List<Int>) -> Unit,
) {
    val timeState = rememberTimePickerState(initialHour = 7, initialMinute = 0, is24Hour = true)
    var labelText by remember { mutableStateOf("Báo thức sáng") }
    var repeatEnabled by remember { mutableStateOf(false) }
    var selectedDays by remember { mutableStateOf(setOf(1, 2, 3, 4, 5)) }
    val dayLabels = listOf("T2", "T3", "T4", "T5", "T6", "T7", "CN")

    val effectiveRepeatDays = if (repeatEnabled) selectedDays.sorted() else emptyList()
    val nextRingSummary = remember(timeState.hour, timeState.minute, effectiveRepeatDays) {
        LocalActionPlanner.formatNextRingSummary(timeState.hour, timeState.minute, effectiveRepeatDays)
    }

    Dialog(onDismissRequest = onDismiss) {
        Surface(
            shape = RoundedCornerShape(24.dp),
            color = MaterialTheme.colorScheme.surface,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier
                    .verticalScroll(rememberScrollState())
                    .padding(20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    text = "Thêm báo thức mới",
                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                    color = MaterialTheme.colorScheme.onSurface,
                )

                TimePicker(state = timeState)

                // Live next-ring summary pill
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.7f),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = nextRingSummary,
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                        color = MaterialTheme.colorScheme.primary,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    )
                }

                // Clear "Một lần" vs "Lặp lại" mode toggle
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    FilterChip(
                        selected = !repeatEnabled,
                        onClick = { repeatEnabled = false },
                        label = { Text("Một lần") },
                        modifier = Modifier.weight(1f),
                    )
                    FilterChip(
                        selected = repeatEnabled,
                        onClick = { repeatEnabled = true },
                        label = { Text("Lặp lại") },
                        modifier = Modifier.weight(1f),
                    )
                }

                if (repeatEnabled) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        (1..7).forEach { day ->
                            val active = day in selectedDays
                            Surface(
                                shape = CircleShape,
                                color = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant,
                                modifier = Modifier
                                    .size(34.dp)
                                    .clickable {
                                        selectedDays = if (active) {
                                            if (selectedDays.size > 1) selectedDays - day else selectedDays
                                        } else {
                                            selectedDays + day
                                        }
                                    },
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Text(
                                        text = dayLabels[day - 1],
                                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold),
                                        color = if (active) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                            }
                        }
                    }
                }

                OutlinedTextField(
                    value = labelText,
                    onValueChange = { labelText = it },
                    label = { Text("Nhãn báo thức") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    TextButton(onClick = onDismiss) { Text("Hủy") }
                    Spacer(Modifier.width(8.dp))
                    Button(
                        onClick = {
                            onConfirm(
                                timeState.hour,
                                timeState.minute,
                                labelText.trim(),
                                effectiveRepeatDays,
                            )
                        },
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Text("Lưu báo thức")
                    }
                }
            }
        }
    }
}
