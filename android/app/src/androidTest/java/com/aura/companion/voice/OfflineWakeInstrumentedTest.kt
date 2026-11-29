package com.aura.companion.voice

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import com.aura.companion.MainActivity
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.vosk.Recognizer

/** Real native library and bundled model; emulator/network isolation enforced by runner. */
class OfflineWakeInstrumentedTest {
    @Test fun bundledVietnameseModelLoadsAndDecodesSilenceWithoutNetwork() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        VoskWakeModel.load(context).use { model ->
            Recognizer(model, 16000f).use { recognizer ->
                val silence = ShortArray(320)
                repeat(100) { recognizer.acceptWaveForm(silence, silence.size) }
                assertTrue(JSONObject(recognizer.finalResult).getString("text").isBlank())
            }
        }
    }

    @Test fun explicitlyStartedForegroundMicrophoneStopsAndYieldsToForegroundCapture() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        assertEquals(PackageManager.PERMISSION_GRANTED, context.checkSelfPermission(Manifest.permission.RECORD_AUDIO))
        val intent = Intent(context, BackgroundWakeService::class.java)
        val owner = Any()
        ActivityScenario.launch(MainActivity::class.java).use {
            try {
                instrumentation.runOnMainSync { context.startForegroundService(intent) }
                await { BackgroundWakeService.currentStatus.value.startsWith("Chờ") }
                assertTrue(BackgroundWakeService.isRunning.value)
                VoiceCapturePriority.beginForeground(owner)
                assertFalse(VoiceCapturePriority.backgroundAllowed())
                VoiceCapturePriority.endForeground(owner)
                assertTrue(VoiceCapturePriority.backgroundAllowed())
            } finally {
                VoiceCapturePriority.endForeground(owner)
                context.stopService(intent)
                await { !BackgroundWakeService.isRunning.value }
            }
        }
    }

    private fun await(condition: () -> Boolean) {
        val deadline = System.nanoTime() + 30_000_000_000L
        while (!condition() && System.nanoTime() < deadline) Thread.sleep(50)
        assertTrue("Offline wake lifecycle condition was not reached: ${BackgroundWakeService.currentStatus.value}", condition())
    }
}
