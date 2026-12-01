package com.aura.companion.voice

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle

@Composable
fun BackgroundWakeCard() {
    val context = LocalContext.current
    val running by BackgroundWakeService.isRunning.collectAsStateWithLifecycle()
    val status by BackgroundWakeService.currentStatus.collectAsStateWithLifecycle()
    val echo by BackgroundWakeService.hasEchoCancellation.collectAsStateWithLifecycle()
    var error by remember { mutableStateOf("") }
    fun start() {
        runCatching { ContextCompat.startForegroundService(context, Intent(context, BackgroundWakeService::class.java)) }
            .onFailure { error = "Android chưa cho phép bật micro nền. Mở Aura rồi thử lại." }
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { if (it) start() else error = "Cần quyền micro để bật wake nền" }
    Column {
        Text("Wake ngoại tuyến · Aura ơi")
        Text(status)
        Text("Model Việt Vosk được đóng gói sẵn. Có thể nhận tên Aura gần âm ‘âu ra ơi’, ‘ao ra ơi’, ‘ô ra ơi’. Chỉ câu lệnh sau tên gọi được gửi tới Core; không lưu hoặc tải bản ghi micro lên mạng.")
        Text(if (echo) "AEC của thiết bị đang bật; cần đo ngắt lời trên máy thật." else "Chưa có AEC hoạt động; không nhận lệnh trong lúc Aura đang phát giọng đọc.")
        if (error.isNotBlank()) Text(error)
        OutlinedButton(onClick = {
            if (running) context.stopService(Intent(context, BackgroundWakeService::class.java))
            else if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) start()
            else permission.launch(Manifest.permission.RECORD_AUDIO)
        }) { Text(if (running) "Dừng micro wake nền" else "Bật micro wake nền") }
    }
}
