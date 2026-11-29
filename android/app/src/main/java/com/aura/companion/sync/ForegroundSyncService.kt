package com.aura.companion.sync

import android.app.*
import android.content.Intent
import android.net.*
import android.os.IBinder
import androidx.core.app.NotificationCompat
import com.aura.companion.AuraApplication
import com.aura.companion.MainActivity
import com.aura.companion.R
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** User-started sync window. Never treats DNS-SD as permission to move a token. */
class ForegroundSyncService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private var loop: Job? = null
    private var registered = false
    private val connectivity by lazy { getSystemService(ConnectivityManager::class.java) }
    private val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) { wake.trySend(Unit) }
    }
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            SyncFallbackWorker.cancel(this); stopSelf(); return START_NOT_STICKY
        }
        val container = (application as AuraApplication).container
        if (!container.settings.current.isConfigured || !container.settings.current.syncEnabled) {
            stopSelf(); return START_NOT_STICKY
        }
        val channel = NotificationChannel(CHANNEL, "Aura đồng bộ", NotificationManager.IMPORTANCE_LOW)
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, ForegroundSyncService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        startForeground(ID, NotificationCompat.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Aura đang đồng bộ").setContentText("Giữ kết nối với Core đã cấu hình")
            .setContentIntent(open).setOngoing(true).addAction(0, "Dừng", stop).build())
        running.value = true
        if (!registered) {
            try { connectivity.registerDefaultNetworkCallback(callback); registered = true } catch (_: RuntimeException) {}
        }
        if (loop == null) loop = scope.launch {
            while (isActive) {
                val settings = container.settings.current
                if (!settings.isConfigured || !settings.syncEnabled) { stopSelf(); break }
                if (connectivity.activeNetwork != null) {
                    try {
                        val profiles=container.settings.trustedProfiles()
                        if(profiles.isNotEmpty()) {
                            val expectedCoreId=container.settings.trustedCoreId()
                            val selected=TrustedCoreRoaming { profile -> TrustedCoreRoaming.identity(profile,container.settings.current) }
                                .choose(expectedCoreId,profiles)
                            if(selected!=null && selected.url!=container.settings.current.serverUrl)
                                container.settings.activateTrustedProfile(selected,expectedCoreId)
                        }
                        withTimeout(25_000) {
                            // SyncClient's shared mutex serializes with the Accessibility loop.
                            container.repository.health()
                            container.syncClient.syncCycle()
                        }
                    } catch (cancelled: CancellationException) {
                        if (!isActive) throw cancelled
                    } catch (_: Exception) { /* Durable outbox survives failed cycles. */ }
                }
                withTimeoutOrNull(30_000) { wake.receive() }
            }
        }
        return START_NOT_STICKY
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        // Android 15 dataSync windows are finite. Use scheduled work afterward.
        SyncFallbackWorker.schedule(this)
        scope.cancel(); stopSelf()
    }

    override fun onDestroy() {
        scope.cancel(); wake.close(); running.value = false
        if (registered) runCatching { connectivity.unregisterNetworkCallback(callback) }
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    companion object {
        const val ACTION_STOP = "com.aura.companion.STOP_SYNC"
        private const val CHANNEL = "aura_sync"
        private const val ID = 19030
        private val running = MutableStateFlow(false)
        val isRunning = running.asStateFlow()
    }
}
