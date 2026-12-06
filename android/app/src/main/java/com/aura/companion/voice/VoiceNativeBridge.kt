package com.aura.companion.voice

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * High-performance Native Audio DSP & VAD Recovery Bridge for Android Voice Processing.
 * Uses `libyuna_mobile` (Rust NDK `rust/mobile-rs`) when available, falling back to
 * bit-aligned pure Kotlin implementations when the native library is absent (e.g. JVM unit tests).
 */
object VoiceNativeBridge {

    private const val MIN_RING_CAPACITY_SAMPLES = 160
    private const val MAX_RING_CAPACITY_SAMPLES = 480_000

    val isNativeLoaded: Boolean = try {
        System.loadLibrary("yuna_mobile")
        true
    } catch (e: Throwable) {
        false
    }

    data class VadFrameResult(
        val rmsDb: Float,
        val zcr: Float,
        val speechProb: Float,
        val isSpeech: Boolean,
        val speechStarted: Boolean = false,
        val speechEnded: Boolean = false,
        val noiseFloorDb: Float = -50.0f,
    )

    private val nextFallbackHandle = AtomicLong(-1L)
    private val fallbackVads = ConcurrentHashMap<Long, JvmFrameVad>()
    private val fallbackRings = ConcurrentHashMap<Long, JvmPcm16RingBuffer>()

    @JvmStatic
    private external fun computeEnergyAndZcrNative(pcmBytes: ByteArray): FloatArray

    @JvmStatic
    private external fun classifyFrameVadNative(pcmBytes: ByteArray, thresholdDb: Float): FloatArray

    @JvmStatic
    private external fun createVadSessionNative(thresholdDb: Float, onsetFrames: Int, hangoverFrames: Int): Long

    @JvmStatic
    private external fun processVadFrameNative(handle: Long, pcmBytes: ByteArray): FloatArray

    @JvmStatic
    private external fun resetVadSessionNative(handle: Long)

    @JvmStatic
    private external fun destroyVadSessionNative(handle: Long)

    @JvmStatic
    private external fun createPcmRingBufferNative(capacitySamples: Int): Long

    @JvmStatic
    private external fun writePcmRingBufferNative(handle: Long, pcmBytes: ByteArray): Int

    @JvmStatic
    private external fun readPcmRingBufferNative(handle: Long, maxSamples: Int): ByteArray

    @JvmStatic
    private external fun availablePcmRingBufferNative(handle: Long): Int

    @JvmStatic
    private external fun clearPcmRingBufferNative(handle: Long)

    @JvmStatic
    private external fun destroyPcmRingBufferNative(handle: Long)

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
            } catch (_: Throwable) {
                // Fallback to Kotlin
            }
        }
        return computeEnergyAndZcrKotlin(pcmBytes)
    }

    /** Stateless single-frame VAD classification matching `rust/mobile-rs`. */
    fun classifyFrameVad(pcmBytes: ByteArray, thresholdDb: Float = -38.0f): VadFrameResult {
        if (isNativeLoaded) {
            try {
                val res = classifyFrameVadNative(pcmBytes, thresholdDb)
                if (res.size >= 4) {
                    return VadFrameResult(
                        rmsDb = res[0],
                        zcr = res[1],
                        speechProb = res[2],
                        isSpeech = res[3] >= 0.5f,
                    )
                }
            } catch (_: Throwable) {
                // Fallback to Kotlin
            }
        }
        return JvmFrameVad(thresholdDb, onsetFrames = 1, hangoverFrames = 1).processPcm16Le(pcmBytes)
    }

    /** Creates a stateful frame-level VAD session (negative handle denotes JVM fallback). */
    fun createVadSession(
        thresholdDb: Float = -38.0f,
        onsetFrames: Int = 2,
        hangoverFrames: Int = 8,
    ): Long {
        if (isNativeLoaded) {
            try {
                val handle = createVadSessionNative(thresholdDb, onsetFrames, hangoverFrames)
                if (handle > 0L) return handle
            } catch (_: Throwable) {
                // Fallback to Kotlin
            }
        }
        val fallbackId = nextFallbackHandle.getAndDecrement()
        fallbackVads[fallbackId] = JvmFrameVad(thresholdDb, onsetFrames, hangoverFrames)
        return fallbackId
    }

    /** Processes one 16-bit little-endian PCM frame against a stateful VAD session. */
    fun processVadFrame(handle: Long, pcmBytes: ByteArray): VadFrameResult {
        if (handle > 0L && isNativeLoaded) {
            try {
                val res = processVadFrameNative(handle, pcmBytes)
                if (res.size >= 6) {
                    val edge = res[4]
                    return VadFrameResult(
                        rmsDb = res[0],
                        zcr = res[1],
                        speechProb = res[2],
                        isSpeech = res[3] >= 0.5f,
                        speechStarted = edge > 0.5f,
                        speechEnded = edge < -0.5f,
                        noiseFloorDb = res[5],
                    )
                }
            } catch (_: Throwable) {
                // Fall through to neutral result or JVM session if available
            }
        }
        val jvmVad = fallbackVads[handle] ?: return VadFrameResult(-96.0f, 0.0f, 0.0f, isSpeech = false)
        return jvmVad.processPcm16Le(pcmBytes)
    }

    fun resetVadSession(handle: Long) {
        if (handle > 0L && isNativeLoaded) {
            try {
                resetVadSessionNative(handle)
                return
            } catch (_: Throwable) {
                // Ignore
            }
        }
        fallbackVads[handle]?.reset()
    }

    fun destroyVadSession(handle: Long) {
        if (handle > 0L && isNativeLoaded) {
            try {
                destroyVadSessionNative(handle)
            } catch (_: Throwable) {
                // Ignore
            }
        }
        fallbackVads.remove(handle)
    }

    /** Creates a bounded PCM16 circular ring buffer for STT/AudioRecord recovery. */
    fun createPcmRingBuffer(capacitySamples: Int = 32_000): Long {
        if (isNativeLoaded) {
            try {
                val handle = createPcmRingBufferNative(capacitySamples)
                if (handle > 0L) return handle
            } catch (_: Throwable) {
                // Fallback to Kotlin
            }
        }
        val fallbackId = nextFallbackHandle.getAndDecrement()
        fallbackRings[fallbackId] = JvmPcm16RingBuffer(capacitySamples)
        return fallbackId
    }

    fun writePcmRingBuffer(handle: Long, pcmBytes: ByteArray): Int {
        if (handle > 0L && isNativeLoaded) {
            try {
                return writePcmRingBufferNative(handle, pcmBytes)
            } catch (_: Throwable) {
                // Fallback below
            }
        }
        return fallbackRings[handle]?.writeLeBytes(pcmBytes) ?: 0
    }

    fun readPcmRingBuffer(handle: Long, maxSamples: Int): ByteArray {
        if (handle > 0L && isNativeLoaded) {
            try {
                return readPcmRingBufferNative(handle, maxSamples)
            } catch (_: Throwable) {
                // Fallback below
            }
        }
        return fallbackRings[handle]?.readLeBytes(maxSamples) ?: ByteArray(0)
    }

    fun availablePcmRingBuffer(handle: Long): Int {
        if (handle > 0L && isNativeLoaded) {
            try {
                return availablePcmRingBufferNative(handle)
            } catch (_: Throwable) {
                // Fallback below
            }
        }
        return fallbackRings[handle]?.available() ?: 0
    }

    fun clearPcmRingBuffer(handle: Long) {
        if (handle > 0L && isNativeLoaded) {
            try {
                clearPcmRingBufferNative(handle)
                return
            } catch (_: Throwable) {
                // Ignore
            }
        }
        fallbackRings[handle]?.clear()
    }

    fun destroyPcmRingBuffer(handle: Long) {
        if (handle > 0L && isNativeLoaded) {
            try {
                destroyPcmRingBufferNative(handle)
            } catch (_: Throwable) {
                // Ignore
            }
        }
        fallbackRings.remove(handle)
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

    /** Pure Kotlin parity implementation of `rust/mobile-rs::MobileFrameVad`. */
    internal class JvmFrameVad(
        thresholdDb: Float,
        onsetFrames: Int,
        hangoverFrames: Int,
    ) {
        private val thresholdDb: Float = if (thresholdDb.isFinite()) {
            thresholdDb.coerceIn(-80.0f, -5.0f)
        } else {
            -38.0f
        }
        private val onsetFrames: Int = onsetFrames.coerceIn(1, 25)
        private val hangoverFrames: Int = hangoverFrames.coerceIn(1, 100)
        private var noiseFloorDb: Float = (this.thresholdDb - 12.0f).coerceAtLeast(-90.0f)
        private var speechActive: Boolean = false
        private var activeStreak: Int = 0
        private var hangoverLeft: Int = 0

        @Synchronized
        fun reset() {
            noiseFloorDb = (thresholdDb - 12.0f).coerceAtLeast(-90.0f)
            speechActive = false
            activeStreak = 0
            hangoverLeft = 0
        }

        @Synchronized
        fun processPcm16Le(bytes: ByteArray): VadFrameResult {
            val numSamples = bytes.size / 2
            if (numSamples == 0) {
                return VadFrameResult(
                    rmsDb = -96.0f,
                    zcr = 0.0f,
                    speechProb = 0.0f,
                    isSpeech = speechActive,
                    speechStarted = false,
                    speechEnded = false,
                    noiseFloorDb = noiseFloorDb,
                )
            }

            var mean = 0.0
            for (i in 0 until numSamples) {
                val sample = (((bytes[i * 2 + 1].toInt()) shl 8) or (bytes[i * 2].toInt() and 0xFF)).toShort()
                mean += sample.toDouble()
            }
            mean /= numSamples.toDouble()

            var sumSq = 0.0
            var crossings = 0
            var prevCentered = 0.0
            for (i in 0 until numSamples) {
                val sample = (((bytes[i * 2 + 1].toInt()) shl 8) or (bytes[i * 2].toInt() and 0xFF)).toShort()
                val centered = sample.toDouble() - mean
                sumSq += centered * centered
                if (i > 0 && ((centered >= 0.0 && prevCentered < 0.0) || (centered < 0.0 && prevCentered >= 0.0))) {
                    crossings++
                }
                prevCentered = centered
            }

            val rms = sqrt(sumSq / numSamples.toDouble())
            val rmsDb = if (rms > 0.0) {
                (20.0 * log10(rms / 32768.0)).toFloat().coerceIn(-96.0f, 0.0f)
            } else {
                -96.0f
            }
            val zcr = crossings.toFloat() / numSamples.toFloat()

            if (rmsDb < noiseFloorDb) {
                noiseFloorDb = (0.75f * noiseFloorDb + 0.25f * rmsDb).coerceAtLeast(-96.0f)
            } else if (!speechActive && rmsDb < noiseFloorDb + 6.0f) {
                noiseFloorDb = 0.98f * noiseFloorDb + 0.02f * rmsDb
            }

            val dynamicFloor = maxOf(thresholdDb, noiseFloorDb + 8.0f)
            val marginDb = rmsDb - dynamicFloor
            val zcrOk = zcr in 0.01f..0.45f
            val rawProb = (1.0 / (1.0 + exp(-0.35 * marginDb.toDouble()))).toFloat()
            val speechProb = (if (zcrOk) rawProb else rawProb * 0.5f).coerceIn(0.0f, 1.0f)

            val frameSpeech = rmsDb >= dynamicFloor && speechProb >= 0.5f
            var speechStarted = false
            var speechEnded = false

            if (speechActive) {
                if (frameSpeech || rmsDb >= dynamicFloor - 4.0f) {
                    hangoverLeft = hangoverFrames
                } else if (hangoverLeft > 0) {
                    hangoverLeft--
                } else {
                    speechActive = false
                    activeStreak = 0
                    speechEnded = true
                }
            } else if (frameSpeech) {
                activeStreak++
                if (activeStreak >= onsetFrames) {
                    speechActive = true
                    activeStreak = 0
                    hangoverLeft = hangoverFrames
                    speechStarted = true
                }
            } else {
                activeStreak = 0
            }

            return VadFrameResult(
                rmsDb = rmsDb,
                zcr = zcr,
                speechProb = speechProb,
                isSpeech = speechActive,
                speechStarted = speechStarted,
                speechEnded = speechEnded,
                noiseFloorDb = noiseFloorDb,
            )
        }
    }

    /** Pure Kotlin parity implementation of `rust/mobile-rs::Pcm16RingBuffer`. */
    internal class JvmPcm16RingBuffer(capacitySamples: Int) {
        private val buf = ShortArray(capacitySamples.coerceIn(MIN_RING_CAPACITY_SAMPLES, MAX_RING_CAPACITY_SAMPLES))
        private var head = 0
        private var tail = 0
        private var len = 0

        @Synchronized
        fun available(): Int = len

        @Synchronized
        fun clear() {
            head = 0
            tail = 0
            len = 0
        }

        @Synchronized
        fun writeLeBytes(bytes: ByteArray): Int {
            val count = bytes.size / 2
            val cap = buf.size
            for (i in 0 until count) {
                val sample = (((bytes[i * 2 + 1].toInt()) shl 8) or (bytes[i * 2].toInt() and 0xFF)).toShort()
                if (len == cap) {
                    head = (head + 1) % cap
                    len--
                }
                buf[tail] = sample
                tail = (tail + 1) % cap
                len++
            }
            return count
        }

        @Synchronized
        fun readLeBytes(maxSamples: Int): ByteArray {
            val count = maxSamples.coerceAtLeast(0).coerceAtMost(len)
            val out = ByteArray(count * 2)
            val cap = buf.size
            for (i in 0 until count) {
                val sample = buf[head].toInt()
                head = (head + 1) % cap
                len--
                out[i * 2] = (sample and 0xFF).toByte()
                out[i * 2 + 1] = ((sample shr 8) and 0xFF).toByte()
            }
            return out
        }
    }
}
