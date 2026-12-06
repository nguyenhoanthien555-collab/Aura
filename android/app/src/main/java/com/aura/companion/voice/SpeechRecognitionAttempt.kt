package com.aura.companion.voice

import android.speech.SpeechRecognizer

internal enum class SpeechRecognitionAttempt(val onDevice: Boolean) {
    SYSTEM(false),
    RECONNECT_SYSTEM(false),
    ON_DEVICE(true),
    RECONNECT_ON_DEVICE(true);

    fun afterError(error: Int, speechStarted: Boolean, hasOnDeviceService: Boolean): SpeechRecognitionAttempt? {
        if (error != SpeechRecognizer.ERROR_SERVER_DISCONNECTED || speechStarted) return null
        return when (this) {
            SYSTEM -> RECONNECT_SYSTEM
            RECONNECT_SYSTEM, ON_DEVICE -> RECONNECT_ON_DEVICE.takeIf { hasOnDeviceService }
            RECONNECT_ON_DEVICE -> null
        }
    }
}
