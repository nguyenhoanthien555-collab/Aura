package com.aura.companion.notifications

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.Switch
import androidx.compose.foundation.layout.Row
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalContext
import org.json.JSONObject

@Composable
fun NotificationShieldCard() {
    val context = LocalContext.current
    val prefs = context.getSharedPreferences(AuraNotificationListener.STORE, android.content.Context.MODE_PRIVATE)
    val data = runCatching { JSONObject(prefs.getString("items", "{}") ?: "{}") }.getOrDefault(JSONObject())
    val counts = data.keys().asSequence().map { data.optString(it) }.groupingBy { it }.eachCount()
    var contentEnabled by remember { mutableStateOf(prefs.getBoolean(NotificationReplyBridge.CONTENT_ENABLED, false)) }
    var readLocked by remember { mutableStateOf(prefs.getBoolean(MessageReadoutService.READ_LOCKED, false)) }
    val readoutRunning by MessageReadoutService.isRunning.collectAsStateWithLifecycle()
    val readoutStatus by MessageReadoutService.status.collectAsStateWithLifecycle()
    var serviceError by remember { mutableStateOf("") }
    Column {
        com.aura.companion.voice.BackgroundWakeCard()
        Text("Phân nhóm thông báo trên thiết bị")
        Text("Quan trọng: ${counts["IMPORTANT"] ?: 0} · Thường: ${counts["NORMAL"] ?: 0} · Quảng bá: ${counts["PROMOTIONAL"] ?: 0}")
        Text("Mặc định chỉ lưu nhóm ưu tiên. Nếu bật đọc/trả lời, nội dung Zalo/Messenger/SMS được giữ tạm và có thể gửi tới Core khi cậu yêu cầu; lịch sử tác vụ có thể lưu kết quả đọc.")
        Row {
            Switch(checked = contentEnabled, onCheckedChange = {
                contentEnabled = it; NotificationReplyBridge.setContentEnabled(context, it)
            })
            Text("Cho phép công cụ đọc và soạn trả lời tin nhắn")
        }
        Text("Mỗi lần gửi cần xác nhận đúng bản nháp. Chỉ trả lời được khi ứng dụng có notification action; phải mở khóa điện thoại trước khi gửi.")
        Text(readoutStatus)
        if (serviceError.isNotBlank()) Text(serviceError)
        OutlinedButton(onClick = {
            if (readoutRunning) context.stopService(Intent(context, MessageReadoutService::class.java))
            else if (!NotificationReplyBridge.allowed(context)) serviceError = "Bật quyền notification và chia sẻ nội dung trước."
            else runCatching { androidx.core.content.ContextCompat.startForegroundService(context, Intent(context, MessageReadoutService::class.java)) }
                .onFailure { serviceError = "Android chưa cho phép bắt đầu đọc tin. Thử lại khi Aura đang mở." }
        }) { Text(if (readoutRunning) "Dừng đọc tin qua tai nghe" else "Bật đọc tin mới qua tai nghe") }
        Row {
            Switch(checked = readLocked, onCheckedChange = { readLocked = it
                prefs.edit().putBoolean(MessageReadoutService.READ_LOCKED, it).apply() })
            Text("Cho phép đọc qua tai nghe cả khi khóa màn hình")
        }
        Text("Dùng giọng Việt ngoại tuyến; bỏ qua khi mất tai nghe hoặc thiếu voice. Mặc định không đọc khi khóa máy. Audio tạm được xóa sau lượt đọc. Không tự trả lời tin nhắn.")
        OutlinedButton(onClick = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }) {
            Text("Quản lý quyền truy cập thông báo")
        }
    }
}
