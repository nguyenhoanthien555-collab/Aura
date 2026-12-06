package com.aura.companion

import android.content.pm.ShortcutManager
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.arm.aichat.AiChat
import com.arm.aichat.InferenceEngine
import com.aura.companion.voice.VoskWakeModel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class AndroidCompatibilityInstrumentedTest {
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun nativeSpeechAndInferenceLibrariesInitialize() = runBlocking {
        val nativeFiles = File(context.applicationInfo.nativeLibraryDir).list().orEmpty()
        assertTrue(nativeFiles.any { it.startsWith("libggml-cpu-") && it.endsWith(".so") })
        val engine = AiChat.getInferenceEngine(context)
        val state = withTimeout(20_000L) {
            engine.state.first { it == InferenceEngine.State.Initialized || it is InferenceEngine.State.Error }
        }
        assertEquals(InferenceEngine.State.Initialized, state)
        VoskWakeModel.load(context).close()
    }

    @Test
    fun manifestShortcutsTargetTheInstalledApplication() {
        val shortcuts = requireNotNull(context.getSystemService(ShortcutManager::class.java)).manifestShortcuts
        assertEquals(
            setOf("shortcut_chat", "shortcut_voice", "shortcut_alarm", "shortcut_memory"),
            shortcuts.map { it.id }.toSet(),
        )
        for (shortcut in shortcuts) {
            val component = requireNotNull(shortcut.intent?.component)
            assertEquals(context.packageName, component.packageName)
            assertEquals(MainActivity::class.java.name, component.className)
        }
    }
}
