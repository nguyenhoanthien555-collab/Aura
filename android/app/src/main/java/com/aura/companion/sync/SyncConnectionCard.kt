package com.aura.companion.sync

import android.content.Intent
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat

@Composable
fun SyncConnectionCard() {
    val context = LocalContext.current
    val running by ForegroundSyncService.isRunning.collectAsState()
    var notice by remember { mutableStateOf("") }
    Column {
        Text(if (running) "Đồng bộ đang hoạt động" else "Đồng bộ khi ứng dụng ở nền")
        OutlinedButton(onClick = {
            if (running) {
                context.stopService(Intent(context, ForegroundSyncService::class.java))
                SyncFallbackWorker.cancel(context)
            } else {
                try {
                    ContextCompat.startForegroundService(context, Intent(context, ForegroundSyncService::class.java))
                    notice = ""
                } catch (_: RuntimeException) {
                    SyncFallbackWorker.schedule(context)
                    notice = "Android đang giới hạn chạy nền; Yuna sẽ đồng bộ định kỳ."
                }
            }
        }) { Text(if (running) "Dừng đồng bộ nền" else "Giữ kết nối với Core") }
        if (notice.isNotEmpty()) Text(notice)
    }
}
