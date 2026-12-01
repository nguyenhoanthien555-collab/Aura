package com.aura.companion.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceNativeBridgeTest {

    @Test
    fun testSilenceAudio() {
        val zeros = ByteArray(640)
        val (rms, zcr) = VoiceNativeBridge.computeEnergyAndZcr(zeros)
        assertEquals(-96.0f, rms, 0.001f)
        assertEquals(0.0f, zcr, 0.001f)
    }

    @Test
    fun testSyntheticSquareWave() {
        // Alternating +10000 and -10000 16-bit PCM samples
        val bytes = ByteArray(640)
        for (i in 0 until 320) {
            val sample: Short = if (i % 2 == 0) 10000 else -10000
            bytes[i * 2] = (sample.toInt() and 0xFF).toByte()
            bytes[i * 2 + 1] = ((sample.toInt() shr 8) and 0xFF).toByte()
        }

        val (rms, zcr) = VoiceNativeBridge.computeEnergyAndZcr(bytes)
        assertTrue(rms > -20.0f)
        assertTrue(zcr > 0.9f)
    }
}
