package com.aura.companion.data.remote

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Wire DTOs for YUNA v2.2 Rust Mind, Autonomy Dial, and Kill-Switch APIs
 * (`rust/yuna-transport/src/mind_routes.rs`).
 *
 * Every field carries a safe default so older/partial server payloads parse cleanly.
 */

@Serializable
data class MindStateDto(
    @SerialName("autonomy_level") val autonomyLevel: String = "L1",
    @SerialName("kill_switch") val killSwitch: KillSwitchStateDto = KillSwitchStateDto(),
    val affect: MindAffectDto = MindAffectDto(),
    val mood: String = "neutral",
    @SerialName("tick_count") val tickCount: Long = 0L,
    @SerialName("pending_impulses") val pendingImpulses: Int = 0,
    @SerialName("in_focus_mode") val inFocusMode: Boolean = false,
    @SerialName("in_voice_call") val inVoiceCall: Boolean = false,
    @SerialName("last_event") val lastEvent: InnerMindEventDto? = null,
) {
    /**
     * Extracts the latest concise inner thought summary from `last_event.outcome` when present.
     */
    fun latestThoughtSummary(): String? {
        val outcome = lastEvent?.outcome ?: return null
        return outcome.thought?.innerThought?.trim()?.takeIf { it.isNotEmpty() }
            ?: outcome.spokenText?.trim()?.takeIf { it.isNotEmpty() }
            ?: outcome.reason?.trim()?.takeIf { it.isNotEmpty() }
    }
}

@Serializable
data class KillSwitchStateDto(
    val active: Boolean = false,
    val reason: String = "",
    val generation: Long = 0L,
)

@Serializable
data class MindAffectDto(
    val pad: PadStateDto = PadStateDto(),
    val drives: DriveStateDto = DriveStateDto(),
)

@Serializable
data class PadStateDto(
    val pleasure: Double = 0.0,
    val arousal: Double = 0.0,
    val dominance: Double = 0.0,
)

@Serializable
data class DriveStateDto(
    val boredom: Double = 0.0,
    val curiosity: Double = 0.0,
    @SerialName("social_energy") val socialEnergy: Double = 0.0,
    val playfulness: Double = 0.0,
)

@Serializable
data class InnerMindEventDto(
    @SerialName("tick_index") val tickIndex: Long = 0L,
    @SerialName("now_ms") val nowMs: Long = 0L,
    val outcome: TickOutcomeDto? = null,
    val mood: String = "",
    @SerialName("autonomy_level") val autonomyLevel: String = "",
)

@Serializable
data class TickOutcomeDto(
    val status: String = "",
    val thought: MindThoughtDto? = null,
    @SerialName("effective_intent") val effectiveIntent: String? = null,
    @SerialName("spoken_text") val spokenText: String? = null,
    val reason: String? = null,
)

@Serializable
data class MindThoughtDto(
    @SerialName("inner_thought") val innerThought: String = "",
    val intent: String = "",
    @SerialName("spoken_text") val spokenText: String? = null,
)

@Serializable
data class AutonomyLevelRequestDto(
    val level: String,
)

@Serializable
data class AutonomyLevelResponseDto(
    @SerialName("autonomy_level") val autonomyLevel: String = "L1",
    val label: String = "",
)

@Serializable
data class KillSwitchRequestDto(
    val active: Boolean? = null,
    val action: String? = null,
    val reason: String? = null,
)

@Serializable
data class KillSwitchResponseDto(
    @SerialName("kill_switch") val killSwitch: KillSwitchStateDto = KillSwitchStateDto(),
)
