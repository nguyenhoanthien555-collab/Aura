package com.aura.companion.voice

import android.content.ContextWrapper
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sin

class VoiceVadRecoveryTest {

    private fun pcm16LeFromShorts(samples: ShortArray): ByteArray {
        val out = ByteArray(samples.size * 2)
        for (i in samples.indices) {
            val s = samples[i].toInt()
            out[i * 2] = (s and 0xFF).toByte()
            out[i * 2 + 1] = ((s shr 8) and 0xFF).toByte()
        }
        return out
    }

    private fun shortsFromPcm16Le(bytes: ByteArray): ShortArray {
        val count = bytes.size / 2
        return ShortArray(count) { i ->
            (((bytes[i * 2 + 1].toInt()) shl 8) or (bytes[i * 2].toInt() and 0xFF)).toShort()
        }
    }

    private fun syntheticSpeechFrame(numSamples: Int = 320, amplitude: Double = 9000.0): ByteArray {
        val samples = ShortArray(numSamples) { i ->
            (sin(i * 0.3) * amplitude).toInt().toShort()
        }
        return pcm16LeFromShorts(samples)
    }

    @Test
    fun `VoiceNativeBridge classifyFrameVad rejects DC bias and detects speech tone`() {
        val dcBias = pcm16LeFromShorts(ShortArray(320) { 4000 })
        val dcRes = VoiceNativeBridge.classifyFrameVad(dcBias, thresholdDb = -38.0f)
        assertFalse(dcRes.isSpeech)
        assertEquals(-96.0f, dcRes.rmsDb, 0.01f)

        val speech = syntheticSpeechFrame()
        val speechRes = VoiceNativeBridge.classifyFrameVad(speech, thresholdDb = -38.0f)
        assertTrue(speechRes.isSpeech)
        assertTrue(speechRes.speechProb >= 0.5f)
        assertTrue(speechRes.rmsDb > -30.0f)
    }

    @Test
    fun `VoiceNativeBridge stateful VAD enforces onset and hangover transitions`() {
        val handle = VoiceNativeBridge.createVadSession(
            thresholdDb = -38.0f,
            onsetFrames = 2,
            hangoverFrames = 3,
        )
        assertTrue(handle != 0L)
        try {
            val speech = syntheticSpeechFrame()
            val r1 = VoiceNativeBridge.processVadFrame(handle, speech)
            assertFalse(r1.isSpeech)
            assertFalse(r1.speechStarted)

            val r2 = VoiceNativeBridge.processVadFrame(handle, speech)
            assertTrue(r2.isSpeech)
            assertTrue(r2.speechStarted)

            val silence = ByteArray(640)
            repeat(3) {
                val hang = VoiceNativeBridge.processVadFrame(handle, silence)
                assertTrue(hang.isSpeech)
                assertFalse(hang.speechEnded)
            }

            val ended = VoiceNativeBridge.processVadFrame(handle, silence)
            assertFalse(ended.isSpeech)
            assertTrue(ended.speechEnded)

            VoiceNativeBridge.resetVadSession(handle)
            val afterReset = VoiceNativeBridge.processVadFrame(handle, speech)
            assertFalse(afterReset.isSpeech)
        } finally {
            VoiceNativeBridge.destroyVadSession(handle)
        }
    }

    @Test
    fun `VoiceNativeBridge ring buffer wraps around and preserves newest samples`() {
        val ring = VoiceNativeBridge.createPcmRingBuffer(capacitySamples = 160)
        assertTrue(ring != 0L)
        try {
            val samples = ShortArray(200) { it.toShort() }
            val written = VoiceNativeBridge.writePcmRingBuffer(ring, pcm16LeFromShorts(samples))
            assertEquals(200, written)
            assertEquals(160, VoiceNativeBridge.availablePcmRingBuffer(ring))

            val readBytes = VoiceNativeBridge.readPcmRingBuffer(ring, maxSamples = 4)
            assertArrayEquals(shortArrayOf(40, 41, 42, 43), shortsFromPcm16Le(readBytes))
            assertEquals(156, VoiceNativeBridge.availablePcmRingBuffer(ring))

            VoiceNativeBridge.clearPcmRingBuffer(ring)
            assertEquals(0, VoiceNativeBridge.availablePcmRingBuffer(ring))
        } finally {
            VoiceNativeBridge.destroyPcmRingBuffer(ring)
        }
    }

    @Test
    fun `AuraVoiceManager VAD recovery hook triggers barge-in, buffers audio, and cleans up`() {
        val manager = AuraVoiceManager(ContextWrapper(null))
        var speechStarts = 0
        var endedCaptured: ByteArray? = null

        manager.onSpeechStartedListener = { speechStarts++ }
        manager.onVadSpeechEndedListener = { bytes -> endedCaptured = bytes }

        try {
            assertTrue(
                manager.startVadRecoverySession(
                    thresholdDb = -38.0f,
                    onsetFrames = 2,
                    hangoverFrames = 2,
                    ringCapacitySamples = 3200,
                )
            )
            assertTrue(manager.vadRecoveryActive.value)

            val speech = syntheticSpeechFrame()
            val f1 = manager.processRecoveryPcmFrame(speech)
            assertFalse(f1.isSpeech)
            assertEquals(0, speechStarts)

            val f2 = manager.processRecoveryPcmFrame(speech)
            assertTrue(f2.isSpeech)
            assertTrue(manager.vadSpeechActive.value)
            assertEquals(1, speechStarts)
            assertTrue(manager.availableRecoverySamples() >= 640)

            val silence = ByteArray(640)
            manager.processRecoveryPcmFrame(silence)
            manager.processRecoveryPcmFrame(silence)
            val end = manager.processRecoveryPcmFrame(silence)
            assertTrue(end.speechEnded)
            assertFalse(manager.vadSpeechActive.value)
            assertTrue((endedCaptured?.size ?: 0) > 0)
            assertEquals(0, manager.availableRecoverySamples())

            manager.resetVadRecoverySession()
            assertFalse(manager.vadSpeechActive.value)
        } finally {
            manager.destroy()
            assertFalse(manager.vadRecoveryActive.value)
            assertFalse(manager.vadSpeechActive.value)
        }
    }
}
