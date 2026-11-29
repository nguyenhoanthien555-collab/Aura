package com.aura.companion

import android.os.Bundle
import android.os.Build
import androidx.test.runner.AndroidJUnitRunner
import com.aura.companion.data.settings.SettingsStore
import android.app.UiAutomation

/**
 * Requires the Gate A launcher to isolate emulator networking before app
 * startup. Aura normally primes its configured ChatGPT WebView and may start a
 * service-owned poller, so this runner disables Device Integration before the
 * target Application is created and leaves it disabled after the run.
 */
class GateAAndroidJUnitRunner : AndroidJUnitRunner() {
    override fun getUiAutomation(): UiAutomation? =
        super.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)

    override fun getUiAutomation(flags: Int): UiAutomation? =
        super.getUiAutomation(flags or UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)

    override fun onCreate(arguments: Bundle) {
        check(isEmulator()) { "Gate A instrumentation is restricted to an Android emulator" }
        check(
            android.provider.Settings.Global.getInt(
                targetContext.contentResolver,
                android.provider.Settings.Global.AIRPLANE_MODE_ON,
                0,
            ) == 1,
        ) { "Gate A instrumentation requires airplane mode to be enabled before app startup" }

        val targetSettings = SettingsStore(targetContext)
        targetSettings.setDeviceIntegration(false)
        arguments.putString(ARG_NETWORK_ISOLATION, "enabled")
        super.onCreate(arguments)
    }

    private fun isEmulator(): Boolean =
        Build.FINGERPRINT.startsWith("generic") ||
            Build.FINGERPRINT.contains("emulator", ignoreCase = true) ||
            Build.MODEL.contains("sdk_gphone", ignoreCase = true) ||
            Build.MODEL.contains("Emulator", ignoreCase = true)

    companion object {
        const val ARG_NETWORK_ISOLATION = "gateA.networkIsolation"
    }
}
