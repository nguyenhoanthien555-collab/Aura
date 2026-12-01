package com.aura.companion.voice

import kotlin.math.log10
import kotlin.math.sqrt

/**
 * High-performance Native Audio DSP Bridge for Android Voice Processing.
 * Uses libyuna_mobile (Rust NDK) when available, falling back to pure Kotlin.
 */
object VoiceNativeBridge {

    val isNativeLoaded: Boolean = try {
        System.loadLibrary("yuna_mobile")
        true
    } catch (e: Throwable) {
        false
    }

    @JvmStatic
    private external fun computeEnergyAndZcrNative(pcmBytes: ByteArray): FloatArray

    /**
     * Compute RMS dBFS and Zero-Crossing Rate for 16-bit PCM byte array.
     * @return Pair<Float, Float>: (rms_db, zcr)
     */
    fun computeEnergyAndZcr(pcmBytes: ByteArray): Pair<Float, Float> {
        if (isNativeLoaded) {
            try {
                val res = computeEnergyAndZcrNative(pcmBytes)
                if (res.size == 2) {
                    return Pair(res[0], res[1])
                }
            } catch (e: Throwable) {
                // Fallback to Kotlin
            }
        }
        return computeEnergyAndZcrKotlin(pcmBytes)
    }

    /**
     * Pure Kotlin fallback matching duplex-rs / Python audio vad algorithm.
     */
    fun computeEnergyAndZcrKotlin(bytes: ByteArray): Pair<Float, Float> {
        val numSamples = bytes.size / 2
        if (numSamples == 0) {
            return Pair(-96.0f, 0.0f)
        }

        var sumSq = 0.0
        var prevSample: Short = 0
        var crossings = 0

        for (i in 0 until numSamples) {
            val low = bytes[i * 2].toInt() and 0xFF
            val high = bytes[i * 2 + 1].toInt()
            val sample = ((high shl 8) or low).toShort()
            val sf = sample.toDouble()
            sumSq += sf * sf

            if (i > 0 && ((sample >= 0 && prevSample < 0) || (sample < 0 && prevSample >= 0))) {
                crossings++
            }
            prevSample = sample
        }

        val meanSq = sumSq / numSamples.toDouble()
        val rms = sqrt(meanSq)
        val rmsDb = if (rms > 0.0) {
            (20.0 * log10(rms / 32768.0)).toFloat()
        } else {
            -96.0f
        }
        val zcr = crossings.toFloat() / numSamples.toFloat()
        return Pair(rmsDb, zcr)
    }
}
