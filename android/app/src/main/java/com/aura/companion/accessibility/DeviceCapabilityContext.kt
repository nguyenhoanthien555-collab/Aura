package com.aura.companion.accessibility

import android.Manifest
import android.app.ActivityManager
import android.media.AudioManager
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.wifi.WifiManager
import android.os.Build
import com.aura.companion.data.remote.DeviceCapabilityContextDto

/** Collects only Android facts that can be read from public platform APIs. */
internal object DeviceCapabilityContextProbe {
    fun collect(context: Context, accessibilityServiceConnected: Boolean): DeviceCapabilityContextDto {
        val app = context.applicationContext
        val permissions = linkedMapOf<String, Boolean?>()
        permissions["android.accessibility"] = accessibilityServiceConnected
        val messageAccess = com.aura.companion.notifications.NotificationReplyBridge.allowed(app)
        permissions["aura.permission.NOTIFICATION_ACCESS"] = messageAccess
        val permissionNames = buildList {
            add(Manifest.permission.ACCESS_NETWORK_STATE)
            add(Manifest.permission.ACCESS_WIFI_STATE)
            add(Manifest.permission.READ_CONTACTS)
            add(Manifest.permission.SEND_SMS)
            add(Manifest.permission.READ_SMS)
            add(Manifest.permission.READ_CALENDAR)
            add(Manifest.permission.WRITE_CALENDAR)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                add(Manifest.permission.BLUETOOTH_CONNECT)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        permissionNames.forEach { permission ->
            permissions[permission] = runCatching {
                app.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
            }.getOrNull()
        }

        val packageManager = app.packageManager
        val features = linkedMapOf<String, Boolean?>(
            "android.hardware.wifi" to runCatching {
                packageManager.hasSystemFeature(PackageManager.FEATURE_WIFI)
            }.getOrNull(),
            "android.hardware.bluetooth" to runCatching {
                packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH)
            }.getOrNull(),
        )
        val services = linkedMapOf<String, Boolean?>(
            "connectivity" to runCatching {
                app.getSystemService(ConnectivityManager::class.java) != null
            }.getOrNull(),
            "wifi" to runCatching {
                app.getSystemService(WifiManager::class.java) != null
            }.getOrNull(),
            "bluetooth" to runCatching {
                app.getSystemService(BluetoothManager::class.java)?.adapter != null
            }.getOrNull(),
            "audio" to runCatching {
                app.getSystemService(AudioManager::class.java) != null
            }.getOrNull(),
        )
        val backgroundRestricted = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            runCatching {
                app.getSystemService(ActivityManager::class.java)?.isBackgroundRestricted
            }.getOrNull()
        } else {
            null
        }
        val foreground = runCatching {
            val process = app.getSystemService(ActivityManager::class.java)
                ?.runningAppProcesses
                ?.firstOrNull { it.processName == app.packageName }
            process?.importance?.let { it == ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND }
        }.getOrNull()
        val runtimeStates = linkedMapOf<String, String?>()
        if (permissions[Manifest.permission.ACCESS_NETWORK_STATE] == true) {
            runCatching {
                val connectivity = app.getSystemService(ConnectivityManager::class.java)
                    ?: return@runCatching null
                val network = connectivity.activeNetwork
                    ?: return@runCatching false to false
                val capabilities = connectivity.getNetworkCapabilities(network)
                    ?: return@runCatching false to false
                (true to capabilities.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED))
            }.getOrNull()?.let { (connected, validated) ->
                runtimeStates["android.network.connected"] = if (connected) "CONNECTED" else "DISCONNECTED"
                runtimeStates["android.network.validated"] = if (validated) "VALIDATED" else "NOT_VALIDATED"
            }
        }
        runCatching { app.getSystemService(android.net.wifi.WifiManager::class.java)?.isWifiEnabled }
            .getOrNull()?.let { runtimeStates["android.wifi.enabled"] = if (it) "ON" else "OFF" }
        runCatching { app.getSystemService(BluetoothManager::class.java)?.adapter?.isEnabled }
            .getOrNull()?.let { runtimeStates["android.bluetooth.enabled"] = if (it) "ON" else "OFF" }
        val notificationsEnabled = runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                app.getSystemService(android.app.NotificationManager::class.java)?.areNotificationsEnabled()
            } else null
        }.getOrNull()
        return DeviceCapabilityContextDto(
            apiLevel = Build.VERSION.SDK_INT,
            manufacturer = Build.MANUFACTURER,
            model = Build.MODEL,
            permissions = permissions,
            roles = emptyMap(),
            specialAccess = mapOf(
                "android.notification_listener" to messageAccess,
                "android.app_notifications" to notificationsEnabled,
            ),
            features = features,
            services = services,
            runtimeStates = runtimeStates,
            foreground = foreground,
            accessibilityServiceConnected = accessibilityServiceConnected,
            backgroundRestricted = backgroundRestricted,
        )
    }
}
