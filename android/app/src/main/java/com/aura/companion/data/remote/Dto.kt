package com.aura.companion.data.remote

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/**
 * Wire types.
 *
 * These mirror `server/models.py` and the response models in
 * `server/routes/`. They are deliberately separate from the domain types
 * in `data.model`: the wire format belongs to the server, the domain
 * belongs to the app, and a change to one should not silently reshape the
 * other.
 */

@Serializable
data class ChatRequestDto(
    @SerialName("session_id") val sessionId: String? = null,
    val message: String,
    val context: JsonObject = JsonObject(emptyMap()),
    val metadata: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class ChatResponseDto(
    @SerialName("session_id") val sessionId: String,
    val reply: String,
    @SerialName("message_id") val messageId: String,
    val metadata: Map<String, JsonElement> = emptyMap(),
)

/**
 * The single frame a streaming client sends after the socket opens.
 *
 * The session id is not in here: the WebSocket route takes it from the
 * query string at handshake time (`server/routes/ws_chat.py`), so putting
 * it in the body as well would create two sources of truth for which
 * conversation this is.
 */
@Serializable
data class StreamRequestDto(
    val message: String,
    val context: JsonObject = JsonObject(emptyMap()),
    val metadata: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class HealthDto(
    val status: String,
    val version: String = "",
    @SerialName("uptime_seconds") val uptimeSeconds: Double = 0.0,
    val runtime: Map<String, String> = emptyMap(),
)

@Serializable
data class ScreenRequestDto(
    @SerialName("session_id") val sessionId: String = "",
    @SerialName("device_id") val deviceId: String = "",
    val application: String? = null,
    @SerialName("package") val packageName: String? = null,
    @SerialName("screen_text") val screenText: String? = null,
    @SerialName("accessibility_context") val accessibilityContext: JsonObject? = null,
    val timestamp: Double? = null,
)

@Serializable
data class DecisionDto(
    @SerialName("should_notify") val shouldNotify: Boolean = false,
    val reason: String = "",
    val priority: String = "normal",
    val message: String = "",
    val confidence: Double = 0.0,
    val cooldown: Double = 0.0,
)

@Serializable
data class ScreenResponseDto(
    @SerialName("session_id") val sessionId: String = "",
    val status: String = "",
    val accepted: Boolean = false,
    @SerialName("observation_id") val observationId: String? = null,
    val decision: DecisionDto? = null,
)

/**
 * The reply to a multipart screenshot upload.
 *
 * A concrete type rather than a `Map<String, JsonElement>`: Retrofit's
 * converter resolves a serializer from the erased Java `Type`, and a
 * generic map is exactly the shape that resolution is least reliable for.
 */
@Serializable
data class UploadResponseDto(
    @SerialName("session_id") val sessionId: String = "",
    val status: String = "",
    val accepted: Boolean = false,
    @SerialName("size_bytes") val sizeBytes: Long = 0,
    val decision: DecisionDto? = null,
)

@Serializable
data class NotificationDto(
    @SerialName("notification_id") val notificationId: String,
    val message: String,
    val reason: String = "",
    val priority: String = "normal",
    val confidence: Double = 0.0,
    val source: String = "",
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("lease_token") val leaseToken: String? = null,
)

@Serializable
data class NotificationsResponseDto(
    val notifications: List<NotificationDto> = emptyList(),
    val count: Int = 0,
    @SerialName("companion_enabled") val companionEnabled: Boolean = true,
)

@Serializable
data class NotificationClaimDto(@SerialName("device_id") val deviceId: String)

@Serializable
data class NotificationAcknowledgementDto(
    @SerialName("device_id") val deviceId: String,
    @SerialName("notification_id") val notificationId: String,
    @SerialName("lease_token") val leaseToken: String,
)

@Serializable
data class NotificationAcknowledgementResponseDto(val acknowledged: Boolean)

// ---------------------------------------------------------------------------
// Agent tool protocol - the structured migration's wire types.
//
// These mirror `server/routes/agent.py` and `server/routes/device.py`.
// Nothing here is parsed out of prose in either direction: directives
// arrive as named tools with typed arguments, results leave as
// envelopes with verdicts and error codes.
// ---------------------------------------------------------------------------

@Serializable
data class ObservationDto(
    val kind: String,
    val source: String = "device",
    val data: JsonObject = JsonObject(emptyMap()),
    @SerialName("observation_id") val observationId: String = "",
    @SerialName("observed_at") val observedAt: Double = 0.0,
    @SerialName("content_hash") val contentHash: String = "",
)

/** Distinct work classes; only ACTION and RECOVERY consume their own budget. */
@Serializable
enum class DeviceActionStepKind {
    ACTION,
    RECOVERY,
    OBSERVATION,
}

/**
 * Opaque reference back to an Android-owned action lifecycle. Limits and
 * counters are deliberately absent so AgentJev cannot author or mutate them.
 */
@Serializable
data class DeviceActionDispatchContext(
    @SerialName("logical_run_id") val logicalRunId: String? = null,
    @SerialName("logical_action_id") val logicalActionId: String? = null,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    val kind: DeviceActionStepKind,
    @SerialName("candidate_set_hash") val candidateSetHash: String,
    @SerialName("candidate_id") val candidateId: String,
    @SerialName("expected_state_version") val expectedStateVersion: Long = 0,
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String = "",
    val candidates: List<DeviceActionCandidateDto> = emptyList(),
    @SerialName("counts_as_observation") val countsAsObservation: Boolean = false,
)

/** Full Aura-authored set transported only for device-side lifecycle revalidation. */
@Serializable
data class DeviceActionCandidateDto(
    @SerialName("candidate_id") val candidateId: String,
    val tool: String,
    @SerialName("canonical_args") val canonicalArgs: JsonObject = JsonObject(emptyMap()),
)

/** Bounded candidate identity carried across the wire without exposing arguments. */
@Serializable
data class DeviceActionCandidateIdentityDto(
    @SerialName("candidate_id") val candidateId: String,
    val tool: String,
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String,
)

/** Bounded state snapshot returned with ToolResult for the next decision. */
@Serializable
data class DeviceActionLifecycleSnapshot(
    @SerialName("logical_action_id") val logicalActionId: String,
    @SerialName("logical_run_id") val logicalRunId: String,
    val status: String,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    @SerialName("tool_call_id") val toolCallId: String? = null,
    @SerialName("invocation_id") val invocationId: String? = null,
    @SerialName("candidate_set_hash") val candidateSetHash: String = "",
    @SerialName("candidate_id") val candidateId: String = "",
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String? = null,
    @SerialName("logical_action_attempts") val logicalActionAttempts: Int,
    @SerialName("max_logical_action_attempts") val maxLogicalActionAttempts: Int,
    @SerialName("recovery_steps") val recoverySteps: Int,
    @SerialName("max_recovery_steps") val maxRecoverySteps: Int,
    @SerialName("observation_count") val observationCount: Int,
    @SerialName("max_observations") val maxObservations: Int,
    @SerialName("tool_invocations") val toolInvocations: Int,
    @SerialName("max_tool_invocations") val maxToolInvocations: Int,
    @SerialName("recovery_budget_remaining") val recoveryBudgetRemaining: Int,
    val cancelled: Boolean,
    val stale: Boolean,
    @SerialName("deadline_epoch_ms") val deadlineEpochMs: Long? = null,
    @SerialName("verification_status") val verificationStatus: String,
    @SerialName("terminal_reason") val terminalReason: String? = null,
    val terminal: Boolean = false,
    @SerialName("state_version") val stateVersion: Long = 0,
    @SerialName("prepared_state_version") val preparedStateVersion: Long = 0,
    val candidates: List<DeviceActionCandidateIdentityDto> = emptyList(),
)

/** One executed tool call, as the server's runtime expects it back. */
@Serializable
data class ToolResultEnvelopeDto(
    @SerialName("tool_call_id") val toolCallId: String,
    @SerialName("call_id") val callId: String = "",
    val tool: String,
    val arguments: JsonObject = JsonObject(emptyMap()),
    val ok: Boolean,
    val result: JsonObject? = null,
    val error: JsonObject? = null,
    val postcondition: JsonObject? = null,
    @SerialName("observation_id") val observationId: String? = null,
    @SerialName("action_lifecycle") val actionLifecycle: DeviceActionLifecycleSnapshot? = null,
)

@Serializable
data class AgentStepRequestDto(
    @SerialName("session_id") val sessionId: String,
    /** Required only on the first step of a run. */
    val goal: String = "",
    @SerialName("run_id") val runId: String = "",
    val observations: List<ObservationDto> = emptyList(),
    @SerialName("tool_results") val toolResults: List<ToolResultEnvelopeDto> =
        emptyList(),
)

@Serializable
data class ToolCallDto(
    @SerialName("tool_call_id") val toolCallId: String,
    val tool: String,
    val arguments: JsonObject = JsonObject(emptyMap()),
    @SerialName("action_context") val actionContext: DeviceActionDispatchContext? = null,
)

@Serializable
data class AgentDirectiveDto(
    /** "tool_calls" or "final". */
    val type: String = "",
    val text: String? = null,
    @SerialName("tool_calls") val toolCalls: List<ToolCallDto> = emptyList(),
)

/** The run snapshot every step response carries. */
@Serializable
data class AgentRunSnapshotDto(
    @SerialName("run_id") val runId: String = "",
    @SerialName("task_id") val taskId: String = "",
    @SerialName("session_id") val sessionId: String = "",
    val goal: String = "",
    val status: String = "",
    @SerialName("stop_reason") val stopReason: String? = null,
    @SerialName("stop_detail") val stopDetail: String = "",
    val rounds: Int = 0,
    @SerialName("tool_call_count") val toolCallCount: Int = 0,
    val directive: AgentDirectiveDto? = null,
)

@Serializable
data class DevicePollRequestDto(
    @SerialName("device_id") val deviceId: String = "",
    @SerialName("timeout_s") val timeoutS: Double = 0.0,
    /** Runtime facts used by the server capability registry. */
    val capabilities: Map<String, DeviceCapabilityStatusDto> = emptyMap(),
    @SerialName("device_context") val deviceContext: DeviceCapabilityContextDto? = null,
)

@Serializable
data class DeviceCapabilityStatusDto(
    val state: String = "UNKNOWN",
    val healthy: Boolean = false,
    val reason: String = "",
    val permissions: Map<String, Boolean> = emptyMap(),
    val readiness: DeviceCapabilityReadinessDto? = null,
)

@Serializable
data class DeviceCapabilityReadinessDto(
    val state: String = "UNKNOWN",
    val reason: String = "",
    @SerialName("missing_dependencies") val missingDependencies: List<String> = emptyList(),
    @SerialName("unknown_dependencies") val unknownDependencies: List<String> = emptyList(),
    @SerialName("execution_mode") val executionMode: String = "DIRECT",
)

/** Only observed runtime facts are sent; absent facts remain null/unknown. */
@Serializable
data class DeviceCapabilityContextDto(
    @SerialName("api_level") val apiLevel: Int? = null,
    val manufacturer: String? = null,
    val model: String? = null,
    val permissions: Map<String, Boolean?> = emptyMap(),
    val roles: Map<String, Boolean?> = emptyMap(),
    @SerialName("special_access") val specialAccess: Map<String, Boolean?> = emptyMap(),
    val features: Map<String, Boolean?> = emptyMap(),
    val services: Map<String, Boolean?> = emptyMap(),
    @SerialName("runtime_states") val runtimeStates: Map<String, String?> = emptyMap(),
    val foreground: Boolean? = null,
    @SerialName("accessibility_service_connected") val accessibilityServiceConnected: Boolean? = null,
    @SerialName("background_restricted") val backgroundRestricted: Boolean? = null,
)

/** URI-scoped SAF grant returned only after a user selects one resource. */
@Serializable
data class UserSelectedResourceDto(
    @SerialName("resource_uri") val resourceUri: String,
    @SerialName("display_name") val displayName: String? = null,
    @SerialName("mime_type") val mimeType: String? = null,
    @SerialName("read_granted") val readGranted: Boolean,
    @SerialName("write_granted") val writeGranted: Boolean,
    @SerialName("persistable_grant") val persistableGrant: Boolean,
    @SerialName("authorization_source") val authorizationSource: String = "ACTION_OPEN_DOCUMENT",
    @SerialName("selected_at_epoch_ms") val selectedAtEpochMs: Long,
) {
    init {
        require(resourceUri.startsWith("content://")) {
            "selected resources must use a content URI, not a filesystem path"
        }
        require(readGranted || writeGranted) { "a selected resource must carry an explicit URI grant" }
        require(selectedAtEpochMs > 0) { "selected resource timestamp must be positive" }
    }
}

/** One queued invocation from `/api/device/poll`. */
@Serializable
data class DeviceInvocationDto(
    @SerialName("invocation_id") val invocationId: String,
    @SerialName("run_id") val runId: String = "",
    @SerialName("tool_call_id") val toolCallId: String = "",
    val tool: String,
    val arguments: JsonObject = JsonObject(emptyMap()),
    @SerialName("action_context") val actionContext: DeviceActionDispatchContext? = null,
)

@Serializable
data class DevicePollResponseDto(
    val invocations: List<DeviceInvocationDto> = emptyList(),
)

@Serializable
data class DeviceResultReportDto(
    @SerialName("invocation_id") val invocationId: String,
    val ok: Boolean = false,
    val result: JsonObject? = null,
    val error: JsonObject? = null,
    val postcondition: JsonObject? = null,
    @SerialName("observation_id") val observationId: String? = null,
    /**
     * What the device saw while answering.
     *
     * The gateway forwards it verbatim to the agent runtime, which mints
     * its own observation record from it - so the payload is how a tool
     * result on the polling transport carries the same evidence a
     * directly-executed one does.
     */
    val observation: JsonObject? = null,
    @SerialName("action_lifecycle") val actionLifecycle: DeviceActionLifecycleSnapshot? = null,
)

@Serializable
data class DeviceResultSubmissionDto(
    @SerialName("device_id") val deviceId: String = "",
    val reports: List<DeviceResultReportDto> = emptyList(),
)

@Serializable
data class DeviceResultAckDto(
    val accepted: Int = 0,
    val rejected: List<String> = emptyList(),
)
