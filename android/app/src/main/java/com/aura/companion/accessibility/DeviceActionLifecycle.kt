package com.aura.companion.accessibility

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import com.aura.companion.data.remote.DeviceActionDispatchContext
import com.aura.companion.data.remote.DeviceActionCandidateIdentityDto
import com.aura.companion.data.remote.DeviceActionLifecycleSnapshot
import com.aura.companion.data.remote.DeviceActionStepKind
import java.io.File
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.nio.file.StandardOpenOption.CREATE
import java.nio.file.StandardOpenOption.READ
import java.nio.file.StandardOpenOption.WRITE
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/** What kind of work a bounded candidate represents to the device lifecycle. */
/** Durable logical-action states; terminal values are never reopened. */
@Serializable
enum class DeviceActionStatus {
    READY,
    IN_FLIGHT,
    OUTCOME_UNKNOWN,
    AWAITING_VERIFICATION,
    RECOVERY_ALLOWED,
    SUCCEEDED,
    FAILED,
    CANCELLED,
    EXPIRED,
    BUDGET_EXHAUSTED,
    STALE,
}

@Serializable
enum class DeviceActionVerification {
    NOT_REQUESTED,
    PENDING,
    VERIFIED,
    NOT_VERIFIED,
    UNKNOWN,
}

/** Device-result classification; this is not JEV confidence or verification truth. */
@Serializable
enum class DeviceActionOutcome {
    EXECUTION_SUCCEEDED,
    RETRYABLE_FAILURE,
    NODE_NOT_FOUND,
    TERMINAL_FAILURE,
    OUTCOME_UNKNOWN,
    OBSERVATION_COMPLETED,
}

/** Budgets are minted by the Android lifecycle owner and persisted with the action. */
@Serializable
data class DeviceActionLimits(
    val maxLogicalActionAttempts: Int,
    val maxRecoverySteps: Int,
    val maxObservations: Int,
    val maxToolInvocations: Int,
    @SerialName("deadline_epoch_ms") val deadlineEpochMs: Long? = null,
) {
    init {
        require(maxLogicalActionAttempts > 0) { "maxLogicalActionAttempts must be positive" }
        require(maxRecoverySteps >= 0) { "maxRecoverySteps must not be negative" }
        require(maxObservations >= 0) { "maxObservations must not be negative" }
        require(maxToolInvocations > 0) { "maxToolInvocations must be positive" }
    }
}

/** Immutable execution identity supplied for one Aura-authored candidate. */
@Serializable
data class DeviceActionDispatch(
    @SerialName("logical_run_id") val logicalRunId: String,
    @SerialName("logical_action_id") val logicalActionId: String,
    val kind: DeviceActionStepKind,
    @SerialName("tool_call_id") val toolCallId: String,
    @SerialName("invocation_id") val invocationId: String,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    @SerialName("candidate_set_hash") val candidateSetHash: String,
    @SerialName("candidate_id") val candidateId: String,
    val tool: String,
    @SerialName("expected_state_version") val expectedStateVersion: Long,
    @SerialName("canonical_args") val canonicalArgs: JsonObject = JsonObject(emptyMap()),
    @SerialName("counts_as_observation") val countsAsObservation: Boolean = false,
)

fun DeviceActionDispatch.toDispatchContext(): DeviceActionDispatchContext = DeviceActionDispatchContext(
    logicalRunId = logicalRunId,
    logicalActionId = logicalActionId,
    recoveryStepId = recoveryStepId,
    kind = kind,
    candidateSetHash = candidateSetHash,
    candidateId = candidateId,
    expectedStateVersion = expectedStateVersion,
    canonicalArgsSha256 = canonicalArgsHash(canonicalArgs),
    countsAsObservation = countsAsObservation,
)

/** Aura-authored candidate material used to bind a decision before admission. */
data class DeviceActionCandidate(
    val candidateId: String,
    val tool: String,
    val canonicalArgs: JsonObject,
)

/** Candidate-set hash is deterministic over IDs, tools, and canonical arguments. */
data class DeviceActionCandidateSet(
    val candidateSetHash: String,
    val candidates: List<DeviceActionCandidate>,
) {
    fun computedHash(): String = hashCandidateSet(candidates)

    companion object {
        fun create(candidates: List<DeviceActionCandidate>): DeviceActionCandidateSet =
            DeviceActionCandidateSet(hashCandidateSet(candidates), candidates.toList())
    }
}

@Serializable
data class DeviceActionCandidateBinding(
    @SerialName("candidate_id") val candidateId: String,
    val tool: String,
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String,
)

@Serializable
data class DeviceActionCandidateSetBinding(
    @SerialName("candidate_set_hash") val candidateSetHash: String,
    @SerialName("step_kind") val stepKind: DeviceActionStepKind,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    @SerialName("prepared_state_version") val preparedStateVersion: Long,
    @SerialName("counts_as_observation") val countsAsObservation: Boolean = false,
    val candidates: List<DeviceActionCandidateBinding>,
)

/**
 * Result identity returned by the device. Every identity must match the
 * already-persisted started invocation before it can update action state.
 */
@Serializable
data class DeviceActionResult(
    @SerialName("logical_run_id") val logicalRunId: String,
    @SerialName("logical_action_id") val logicalActionId: String,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    @SerialName("tool_call_id") val toolCallId: String,
    @SerialName("invocation_id") val invocationId: String,
    @SerialName("candidate_set_hash") val candidateSetHash: String,
    @SerialName("candidate_id") val candidateId: String,
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String,
    val outcome: DeviceActionOutcome,
    @SerialName("observation_id") val observationId: String? = null,
)

@Serializable
enum class DeviceActionInvocationStatus {
    STARTED,
    RESULT_RECORDED,
    OUTCOME_UNKNOWN,
}

/** Invocation/provider attempts are distinct: this stores the tool dispatch, not transport retries. */
@Serializable
data class DeviceActionInvocation(
    @SerialName("logical_run_id") val logicalRunId: String,
    @SerialName("logical_action_id") val logicalActionId: String,
    @SerialName("recovery_step_id") val recoveryStepId: String? = null,
    @SerialName("tool_call_id") val toolCallId: String,
    @SerialName("invocation_id") val invocationId: String,
    @SerialName("candidate_set_hash") val candidateSetHash: String,
    @SerialName("candidate_id") val candidateId: String,
    @SerialName("canonical_args_sha256") val canonicalArgsSha256: String,
    val tool: String,
    val kind: DeviceActionStepKind,
    val status: DeviceActionInvocationStatus = DeviceActionInvocationStatus.STARTED,
    val outcome: DeviceActionOutcome? = null,
    @SerialName("observation_id") val observationId: String? = null,
    @SerialName("logical_action_attempt") val logicalActionAttempt: Int = 0,
    @SerialName("recovery_step_count") val recoveryStepCount: Int = 0,
    @SerialName("observation_count") val observationCount: Int = 0,
    @SerialName("counts_as_observation") val countsAsObservation: Boolean = false,
    @SerialName("state_before_invocation") val stateBeforeInvocation: DeviceActionStatus = DeviceActionStatus.READY,
    @SerialName("started_at_epoch_ms") val startedAtEpochMs: Long,
)

/** The sole persisted owner record for a logical Android device action. */
@Serializable
data class DeviceActionState(
    @SerialName("logical_action_id") val logicalActionId: String,
    @SerialName("logical_run_id") val logicalRunId: String,
    val version: Long = 0,
    val status: DeviceActionStatus = DeviceActionStatus.READY,
    val limits: DeviceActionLimits,
    @SerialName("logical_action_attempts") val logicalActionAttempts: Int = 0,
    @SerialName("recovery_steps") val recoverySteps: Int = 0,
    @SerialName("observation_count") val observationCount: Int = 0,
    @SerialName("tool_invocations") val toolInvocations: Int = 0,
    val cancelled: Boolean = false,
    val stale: Boolean = false,
    @SerialName("verification_status") val verificationStatus: DeviceActionVerification =
        DeviceActionVerification.NOT_REQUESTED,
    @SerialName("last_candidate_set_hash") val lastCandidateSetHash: String = "",
    @SerialName("last_candidate_id") val lastCandidateId: String = "",
    @SerialName("last_recovery_step_id") val lastRecoveryStepId: String? = null,
    @SerialName("active_invocation_id") val activeInvocationId: String? = null,
    @SerialName("outcome_reconciliation_required") val outcomeReconciliationRequired: Boolean = false,
    @SerialName("last_verification_observation_id") val lastVerificationObservationId: String? = null,
    @SerialName("pending_candidate_set") val pendingCandidateSet: DeviceActionCandidateSetBinding? = null,
    @SerialName("terminal_reason") val terminalReason: String? = null,
    @SerialName("created_at_epoch_ms") val createdAtEpochMs: Long,
    @SerialName("updated_at_epoch_ms") val updatedAtEpochMs: Long,
    val invocations: List<DeviceActionInvocation> = emptyList(),
)

private val TERMINAL_ACTION_STATES = setOf(
    DeviceActionStatus.SUCCEEDED,
    DeviceActionStatus.FAILED,
    DeviceActionStatus.CANCELLED,
    DeviceActionStatus.EXPIRED,
    DeviceActionStatus.BUDGET_EXHAUSTED,
    DeviceActionStatus.STALE,
)

fun DeviceActionState.toSnapshot(): DeviceActionLifecycleSnapshot {
    val latest = invocations.lastOrNull()
    return DeviceActionLifecycleSnapshot(
        logicalActionId = logicalActionId,
        logicalRunId = logicalRunId,
        status = status.name,
        recoveryStepId = latest?.recoveryStepId ?: lastRecoveryStepId,
        toolCallId = latest?.toolCallId,
        invocationId = latest?.invocationId,
        candidateSetHash = pendingCandidateSet?.candidateSetHash ?: latest?.candidateSetHash ?: lastCandidateSetHash,
        candidateId = pendingCandidateSet?.candidates?.singleOrNull()?.candidateId
            ?: latest?.candidateId ?: lastCandidateId,
        canonicalArgsSha256 = latest?.canonicalArgsSha256,
        logicalActionAttempts = logicalActionAttempts,
        maxLogicalActionAttempts = limits.maxLogicalActionAttempts,
        recoverySteps = recoverySteps,
        maxRecoverySteps = limits.maxRecoverySteps,
        observationCount = observationCount,
        maxObservations = limits.maxObservations,
        toolInvocations = toolInvocations,
        maxToolInvocations = limits.maxToolInvocations,
        recoveryBudgetRemaining = (limits.maxRecoverySteps - recoverySteps).coerceAtLeast(0),
        cancelled = cancelled,
        stale = stale,
        deadlineEpochMs = limits.deadlineEpochMs,
        verificationStatus = verificationStatus.name,
        terminalReason = terminalReason,
        terminal = status in TERMINAL_ACTION_STATES,
        stateVersion = version,
        preparedStateVersion = pendingCandidateSet?.preparedStateVersion ?: version,
        candidates = pendingCandidateSet?.candidates.orEmpty().map {
            DeviceActionCandidateIdentityDto(
                candidateId = it.candidateId,
                tool = it.tool,
                canonicalArgsSha256 = it.canonicalArgsSha256,
            )
        },
    )
}

private fun hashCandidateSet(candidates: List<DeviceActionCandidate>): String {
    require(candidates.isNotEmpty()) { "candidate set must not be empty" }
    require(candidates.all { it.candidateId.isNotBlank() && it.tool.isNotBlank() }) {
        "candidate identity and tool are required"
    }
    require(candidates.map { it.candidateId }.toSet().size == candidates.size) {
        "candidate IDs must be unique within a set"
    }
    val canonicalCandidates = candidates.sortedBy { it.candidateId }.map { candidate ->
        JsonObject(
            mapOf(
                "candidate_id" to JsonPrimitive(candidate.candidateId),
                "tool" to JsonPrimitive(candidate.tool),
                "canonical_args_sha256" to JsonPrimitive(canonicalArgsHash(candidate.canonicalArgs)),
            )
        )
    }
    return sha256(canonicalJson(JsonArray(canonicalCandidates)))
}

private fun canonicalArgsHash(arguments: JsonObject): String = sha256(canonicalJson(arguments))

private fun canonicalJson(element: JsonElement): String = when (element) {
    is JsonObject -> element.entries.sortedBy { it.key }.joinToString(prefix = "{", postfix = "}", separator = ",") {
        "${JsonPrimitive(it.key)}:${canonicalJson(it.value)}"
    }
    is JsonArray -> element.joinToString(prefix = "[", postfix = "]", separator = ",") { canonicalJson(it) }
    else -> element.toString()
}

private fun sha256(value: String): String = MessageDigest.getInstance("SHA-256")
    .digest(value.toByteArray(Charsets.UTF_8))
    .joinToString("") { "%02x".format(it) }

data class DeviceActionMutation<R>(val state: DeviceActionState, val result: R)

/** Atomic persistence port owned by the Android Device Action State boundary. */
interface DeviceActionStateStore {
    fun get(logicalActionId: String): DeviceActionState?
    fun all(): List<DeviceActionState>
    fun insert(state: DeviceActionState)
    fun <R> update(
        logicalActionId: String,
        expectedStateVersion: Long? = null,
        transition: (DeviceActionState) -> DeviceActionMutation<R>,
    ): R
    fun <R> updateAll(
        transition: (List<DeviceActionState>) -> Pair<List<DeviceActionState>, R>,
    ): R
}

class InMemoryDeviceActionStateStore : DeviceActionStateStore {
    private val lock = Any()
    private val states = linkedMapOf<String, DeviceActionState>()

    override fun get(logicalActionId: String): DeviceActionState? = synchronized(lock) {
        states[logicalActionId]
    }

    override fun all(): List<DeviceActionState> = synchronized(lock) { states.values.toList() }

    override fun insert(state: DeviceActionState) = synchronized(lock) {
        require(state.logicalActionId !in states) { "logical action already exists" }
        val next = LinkedHashMap(states).apply { put(state.logicalActionId, state) }
        validateUniqueInvocationIdentities(next.values)
        states[state.logicalActionId] = state
    }

    override fun <R> update(
        logicalActionId: String,
        expectedStateVersion: Long?,
        transition: (DeviceActionState) -> DeviceActionMutation<R>,
    ): R = synchronized(lock) {
        val current = states[logicalActionId] ?: throw DeviceActionNotFoundException(logicalActionId)
        if (expectedStateVersion != null && current.version != expectedStateVersion) {
            throw StaleDeviceActionStateException(logicalActionId, expectedStateVersion, current.version)
        }
        val mutation = transition(current)
        require(mutation.state.logicalActionId == logicalActionId)
        val next = LinkedHashMap(states).apply { put(logicalActionId, mutation.state) }
        validateUniqueInvocationIdentities(next.values)
        states[logicalActionId] = mutation.state
        mutation.result
    }

    override fun <R> updateAll(
        transition: (List<DeviceActionState>) -> Pair<List<DeviceActionState>, R>,
    ): R = synchronized(lock) {
        val (nextStates, result) = transition(states.values.toList())
        val next = nextStates.associateByTo(linkedMapOf()) { it.logicalActionId }
        require(next.size == nextStates.size) { "duplicate logical action id" }
        validateUniqueInvocationIdentities(next.values)
        states.clear()
        states.putAll(next)
        result
    }
}

/**
 * Durable JSON snapshot store. Each state transition is serialized under a
 * per-path process lock and OS file lock, fsynced to a sibling temp file,
 * then atomically renamed. Corrupt/unwritable state fails closed.
 */
class FileDeviceActionStateStore(private val storageFile: File) : DeviceActionStateStore {
    private val canonicalFile = storageFile.absoluteFile.toPath().normalize()
    private val lockFile = canonicalFile.resolveSibling(canonicalFile.fileName.toString() + ".lock")
    private val initializedFile = canonicalFile.resolveSibling(canonicalFile.fileName.toString() + ".initialized")
    private val processLock = locks.computeIfAbsent(canonicalFile.toString()) { ReentrantLock() }
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    override fun get(logicalActionId: String): DeviceActionState? = withStateMap(write = false) {
        it[logicalActionId]
    }

    override fun all(): List<DeviceActionState> = withStateMap(write = false) { it.values.toList() }

    override fun insert(state: DeviceActionState) = withStateMap(write = true) { states ->
        check(state.logicalActionId !in states) { "logical action already exists" }
        states[state.logicalActionId] = state
        validateUniqueInvocationIdentities(states.values)
    }

    override fun <R> update(
        logicalActionId: String,
        expectedStateVersion: Long?,
        transition: (DeviceActionState) -> DeviceActionMutation<R>,
    ): R = withStateMap(write = true) { states ->
        val current = states[logicalActionId] ?: throw DeviceActionNotFoundException(logicalActionId)
        if (expectedStateVersion != null && current.version != expectedStateVersion) {
            throw StaleDeviceActionStateException(logicalActionId, expectedStateVersion, current.version)
        }
        val mutation = transition(current)
        require(mutation.state.logicalActionId == logicalActionId)
        states[logicalActionId] = mutation.state
        validateUniqueInvocationIdentities(states.values)
        mutation.result
    }

    override fun <R> updateAll(
        transition: (List<DeviceActionState>) -> Pair<List<DeviceActionState>, R>,
    ): R = withStateMap(write = true) { states ->
        val (nextStates, result) = transition(states.values.toList())
        val next = nextStates.associateByTo(linkedMapOf()) { it.logicalActionId }
        require(next.size == nextStates.size) { "duplicate logical action id" }
        validateUniqueInvocationIdentities(next.values)
        states.clear()
        states.putAll(next)
        result
    }

    private fun <R> withStateMap(write: Boolean, block: (MutableMap<String, DeviceActionState>) -> R): R =
        processLock.withLock {
            val parent = canonicalFile.parent
            Files.createDirectories(parent)
            FileChannel.open(lockFile, CREATE, WRITE).use { channel ->
                channel.lock().use {
                    if (!Files.exists(canonicalFile) && Files.exists(initializedFile)) {
                        throw IllegalStateException(
                            "Device Action State snapshot is missing after store initialization; refusing to reset lifecycle budgets"
                        )
                    }
                    val states = readState()
                    val result = block(states)
                    if (write) {
                        markInitialized()
                        persist(states)
                    }
                    result
                }
            }
        }

    private fun readState(): MutableMap<String, DeviceActionState> {
        if (!Files.exists(canonicalFile)) return linkedMapOf()
        try {
            val storedJson = Files.newInputStream(canonicalFile).bufferedReader(Charsets.UTF_8).use { it.readText() }
            val snapshot = json.decodeFromString(DeviceActionStoreSnapshot.serializer(), storedJson)
            check(snapshot.schemaVersion == SCHEMA_VERSION) { "unsupported device action state schema" }
            val states = snapshot.actions.associateByTo(linkedMapOf()) { it.logicalActionId }
            check(states.size == snapshot.actions.size) { "duplicate logical action id in persisted state" }
            validateUniqueInvocationIdentities(states.values)
            return states
        } catch (error: Exception) {
            throw IllegalStateException("Device Action State is unreadable; refusing to reset lifecycle budgets", error)
        }
    }

    private fun persist(states: Map<String, DeviceActionState>) {
        val bytes = json.encodeToString(
            DeviceActionStoreSnapshot(schemaVersion = SCHEMA_VERSION, actions = states.values.toList())
        ).toByteArray(Charsets.UTF_8)
        val temp = canonicalFile.resolveSibling(canonicalFile.fileName.toString() + ".tmp")
        try {
            FileChannel.open(temp, CREATE, WRITE).use { channel ->
                channel.truncate(0)
                var buffer = java.nio.ByteBuffer.wrap(bytes)
                while (buffer.hasRemaining()) channel.write(buffer)
                channel.force(true)
            }
            Files.move(temp, canonicalFile, ATOMIC_MOVE, REPLACE_EXISTING)
        } catch (error: Exception) {
            runCatching { Files.deleteIfExists(temp) }
            throw IllegalStateException("Could not persist Device Action State; refusing dispatch", error)
        }
    }

    /** Durable tombstone proving that this path has held lifecycle state before. */
    private fun markInitialized() {
        try {
            FileChannel.open(initializedFile, CREATE, WRITE).use { channel -> channel.force(true) }
        } catch (error: Exception) {
            throw IllegalStateException("Could not persist Device Action State initialization marker", error)
        }
    }

    private companion object {
        const val SCHEMA_VERSION = 2
        val locks = ConcurrentHashMap<String, ReentrantLock>()
    }
}

@Serializable
private data class DeviceActionStoreSnapshot(
    val schemaVersion: Int,
    val actions: List<DeviceActionState>,
)

class DeviceActionRejectedException(val reason: String) : IllegalStateException(reason)
class StaleDeviceActionStateException(
    actionId: String,
    expectedVersion: Long,
    actualVersion: Long,
) : IllegalStateException(
    "stale Device Action State for $actionId: expected version $expectedVersion, found $actualVersion"
)
class DeviceActionNotFoundException(actionId: String) : IllegalArgumentException("unknown logical action: $actionId")
class StaleDeviceActionResultException(message: String) : IllegalArgumentException(message)
private sealed interface InvocationAdmission {
    data class Accepted(val state: DeviceActionState) : InvocationAdmission
    data class Denied(val reason: String) : InvocationAdmission
}

private sealed interface CandidateSetRegistration {
    data class Accepted(val binding: DeviceActionCandidateSetBinding) : CandidateSetRegistration
    data class Denied(val reason: String) : CandidateSetRegistration
}

/**
 * State-machine authority for logical Android device actions. ToolExecutor
 * and Android APIs remain outside this class; callers must persist admission
 * before dispatch and must supply evidence-based results/verification.
 */
class DeviceActionLifecycle(
    private val store: DeviceActionStateStore,
    private val idFactory: () -> String = { UUID.randomUUID().toString() },
    private val clock: () -> Long = System::currentTimeMillis,
) {
    fun startAction(logicalRunId: String, limits: DeviceActionLimits): DeviceActionState {
        val logicalActionId = idFactory().trim()
        require(logicalActionId.isNotEmpty()) { "logicalActionId generator returned a blank identity" }
        return startAction(logicalRunId, logicalActionId, limits)
    }

    /**
     * Start the Android-owned durable state for an identity minted at the
     * Aura/AgentJev action boundary. Reuse is never treated as a fresh action.
     */
    fun startAction(
        logicalRunId: String,
        logicalActionId: String,
        limits: DeviceActionLimits,
    ): DeviceActionState {
        require(logicalRunId.isNotBlank()) { "logicalRunId is required" }
        require(logicalActionId.isNotBlank()) { "logicalActionId is required" }
        val now = clock()
        val state = DeviceActionState(
            logicalActionId = logicalActionId,
            logicalRunId = logicalRunId,
            limits = limits,
            createdAtEpochMs = now,
            updatedAtEpochMs = now,
        )
        store.insert(state)
        return state
    }

    fun state(logicalActionId: String): DeviceActionState? = store.get(logicalActionId)

    /**
     * Persist the exact Aura-authored choice set before a selector sees it.
     * The returned state version is the decision's compare-and-set token.
     */
    fun registerCandidateSet(
        logicalActionId: String,
        expectedStateVersion: Long,
        stepKind: DeviceActionStepKind,
        recoveryStepId: String? = null,
        countsAsObservation: Boolean = false,
        candidateSet: DeviceActionCandidateSet,
    ): DeviceActionCandidateSetBinding {
        val registration = store.update(logicalActionId, expectedStateVersion) { current ->
            val now = clock()
            val expired = expireIfDue(current, now)
            if (expired != current) {
                return@update DeviceActionMutation(expired, CandidateSetRegistration.Denied("ACTION_DEADLINE_EXPIRED"))
            }
            validateActionDispatchability(current, stepKind, recoveryStepId, countsAsObservation)
            if (candidateSet.candidateSetHash != candidateSet.computedHash()) {
                reject("CANDIDATE_SET_HASH_MISMATCH")
            }
            val nextVersion = current.version + 1
            val binding = DeviceActionCandidateSetBinding(
                candidateSetHash = candidateSet.candidateSetHash,
                stepKind = stepKind,
                recoveryStepId = recoveryStepId,
                preparedStateVersion = nextVersion,
                countsAsObservation = countsAsObservation,
                candidates = candidateSet.candidates.map {
                    DeviceActionCandidateBinding(
                        candidateId = it.candidateId,
                        tool = it.tool,
                        canonicalArgsSha256 = canonicalArgsHash(it.canonicalArgs),
                    )
                }.sortedBy { it.candidateId },
            )
            val next = current.copy(
                version = nextVersion,
                pendingCandidateSet = binding,
                updatedAtEpochMs = now,
            )
            DeviceActionMutation(next, CandidateSetRegistration.Accepted(binding))
        }
        return when (registration) {
            is CandidateSetRegistration.Accepted -> registration.binding
            is CandidateSetRegistration.Denied -> reject(registration.reason)
        }
    }

    private fun validateActionDispatchability(
        current: DeviceActionState,
        kind: DeviceActionStepKind,
        recoveryStepId: String?,
        countsAsObservation: Boolean,
    ) {
        if (isTerminal(current.status)) reject("ACTION_TERMINAL")
        if (countsAsObservation && kind != DeviceActionStepKind.RECOVERY) {
            reject("INVALID_OBSERVATION_CLASSIFICATION")
        }
        if (kind == DeviceActionStepKind.RECOVERY && recoveryStepId.isNullOrBlank()) {
            reject("RECOVERY_STEP_ID_REQUIRED")
        }
        if (kind != DeviceActionStepKind.RECOVERY && recoveryStepId != null) {
            reject("UNEXPECTED_RECOVERY_STEP_ID")
        }
        val allowedStatus = when (current.status) {
            DeviceActionStatus.READY,
            DeviceActionStatus.RECOVERY_ALLOWED -> true
            DeviceActionStatus.OUTCOME_UNKNOWN,
            DeviceActionStatus.AWAITING_VERIFICATION -> kind == DeviceActionStepKind.OBSERVATION
            else -> false
        }
        if (!allowedStatus || (kind == DeviceActionStepKind.RECOVERY &&
                current.status != DeviceActionStatus.RECOVERY_ALLOWED)
        ) reject("ACTION_NOT_DISPATCHABLE")
        when (kind) {
            DeviceActionStepKind.ACTION -> if (current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts) {
                reject("ACTION_ATTEMPT_BUDGET_EXHAUSTED")
            }
            DeviceActionStepKind.RECOVERY -> {
                if (current.recoverySteps >= current.limits.maxRecoverySteps) reject("RECOVERY_BUDGET_EXHAUSTED")
                if (current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts) {
                    reject("ACTION_ATTEMPT_BUDGET_EXHAUSTED")
                }
            }
            DeviceActionStepKind.OBSERVATION -> if (current.observationCount >= current.limits.maxObservations) {
                reject("OBSERVATION_BUDGET_EXHAUSTED")
            }
        }
        if (countsAsObservation && current.observationCount >= current.limits.maxObservations) {
            reject("OBSERVATION_BUDGET_EXHAUSTED")
        }
        if (current.toolInvocations >= current.limits.maxToolInvocations) {
            reject("TOOL_INVOCATION_BUDGET_EXHAUSTED")
        }
    }

    /** JEV/recovery layer can query budget before ranking, but admission rechecks it atomically. */
    fun recoverySelectionAllowed(logicalActionId: String): Boolean = store.update(logicalActionId) { current ->
        val now = clock()
        val expired = expireIfDue(current, now)
        if (expired != current) {
            return@update DeviceActionMutation(expired, false)
        }
        if (current.status == DeviceActionStatus.RECOVERY_ALLOWED &&
            current.toolInvocations >= current.limits.maxToolInvocations
        ) {
            val exhausted = terminal(current, DeviceActionStatus.BUDGET_EXHAUSTED,
                "tool invocation budget exhausted", now)
            return@update DeviceActionMutation(exhausted, false)
        }
        val allowed = current.status == DeviceActionStatus.RECOVERY_ALLOWED &&
            !current.cancelled && !current.stale &&
            current.recoverySteps < current.limits.maxRecoverySteps &&
            current.logicalActionAttempts < current.limits.maxLogicalActionAttempts &&
            current.toolInvocations < current.limits.maxToolInvocations
        DeviceActionMutation(current, allowed)
    }

    /** Persist this record before the caller crosses into ToolExecutor or Android. */
    fun beginInvocation(dispatch: DeviceActionDispatch): DeviceActionState {
        val admission = store.update(dispatch.logicalActionId, dispatch.expectedStateVersion) { current ->
            rejectIfIdentityMismatch(current, dispatch.logicalRunId)
            val now = clock()
            val expired = expireIfDue(current, now)
            if (expired != current) {
                return@update DeviceActionMutation(expired, InvocationAdmission.Denied("ACTION_DEADLINE_EXPIRED"))
            }
            if (isTerminal(current.status)) reject("ACTION_TERMINAL")
            if (dispatch.toolCallId.isBlank() || dispatch.invocationId.isBlank() ||
                dispatch.candidateSetHash.isBlank() || dispatch.candidateId.isBlank() || dispatch.tool.isBlank()
            ) reject("INVALID_DISPATCH_IDENTITY")
            if (dispatch.kind == DeviceActionStepKind.RECOVERY && dispatch.recoveryStepId.isNullOrBlank()) {
                reject("RECOVERY_STEP_ID_REQUIRED")
            }
            if (dispatch.kind != DeviceActionStepKind.RECOVERY && dispatch.recoveryStepId != null) {
                reject("UNEXPECTED_RECOVERY_STEP_ID")
            }

            if (current.invocations.any {
                    it.invocationId == dispatch.invocationId || it.toolCallId == dispatch.toolCallId ||
                        (dispatch.recoveryStepId != null && it.recoveryStepId == dispatch.recoveryStepId)
                }
            ) reject("INVOCATION_ALREADY_RECORDED")

            val allowedStatus = when (current.status) {
                DeviceActionStatus.READY,
                DeviceActionStatus.RECOVERY_ALLOWED -> true
                DeviceActionStatus.OUTCOME_UNKNOWN -> dispatch.kind == DeviceActionStepKind.OBSERVATION
                DeviceActionStatus.AWAITING_VERIFICATION -> dispatch.kind == DeviceActionStepKind.OBSERVATION
                else -> false
            }
            if (!allowedStatus) {
                val reason = when (current.status) {
                    DeviceActionStatus.OUTCOME_UNKNOWN -> "OUTCOME_RECONCILIATION_REQUIRED"
                    DeviceActionStatus.AWAITING_VERIFICATION -> "VERIFICATION_REQUIRED"
                    else -> "ACTION_NOT_DISPATCHABLE"
                }
                reject(reason)
            }
            if (dispatch.kind == DeviceActionStepKind.RECOVERY &&
                current.status != DeviceActionStatus.RECOVERY_ALLOWED
            ) {
                reject("ACTION_NOT_DISPATCHABLE")
            }

            val candidateBinding = current.pendingCandidateSet
                ?: reject("CANDIDATE_SET_NOT_REGISTERED")
            if (candidateBinding.preparedStateVersion != dispatch.expectedStateVersion ||
                candidateBinding.candidateSetHash != dispatch.candidateSetHash ||
                candidateBinding.stepKind != dispatch.kind ||
                candidateBinding.recoveryStepId != dispatch.recoveryStepId ||
                candidateBinding.countsAsObservation != dispatch.countsAsObservation
            ) reject("STALE_CANDIDATE_DECISION")
            val selectedCandidate = candidateBinding.candidates.singleOrNull {
                it.candidateId == dispatch.candidateId
            } ?: reject("CANDIDATE_NOT_IN_REGISTERED_SET")
            if (selectedCandidate.tool != dispatch.tool ||
                selectedCandidate.canonicalArgsSha256 != canonicalArgsHash(dispatch.canonicalArgs)
            ) reject("CANDIDATE_ARGUMENTS_MISMATCH")

            when (dispatch.kind) {
                DeviceActionStepKind.ACTION -> {
                    if (current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts) {
                        val exhausted = terminal(current, DeviceActionStatus.BUDGET_EXHAUSTED,
                            "logical action attempt budget exhausted", now)
                        return@update DeviceActionMutation(exhausted,
                            InvocationAdmission.Denied("ACTION_ATTEMPT_BUDGET_EXHAUSTED"))
                    }
                }
                DeviceActionStepKind.RECOVERY -> {
                    if (current.recoverySteps >= current.limits.maxRecoverySteps) reject("RECOVERY_BUDGET_EXHAUSTED")
                    if (current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts) {
                        val exhausted = terminal(current, DeviceActionStatus.BUDGET_EXHAUSTED,
                            "no logical action attempts remain", now)
                        return@update DeviceActionMutation(exhausted,
                            InvocationAdmission.Denied("ACTION_ATTEMPT_BUDGET_EXHAUSTED"))
                    }
                }
                DeviceActionStepKind.OBSERVATION -> {
                    if (current.observationCount >= current.limits.maxObservations) reject("OBSERVATION_BUDGET_EXHAUSTED")
                }
            }
            if (dispatch.countsAsObservation && current.observationCount >= current.limits.maxObservations) {
                reject("OBSERVATION_BUDGET_EXHAUSTED")
            }
            if (current.toolInvocations >= current.limits.maxToolInvocations) {
                val exhausted = terminal(current, DeviceActionStatus.BUDGET_EXHAUSTED,
                    "tool invocation budget exhausted", now)
                return@update DeviceActionMutation(exhausted,
                    InvocationAdmission.Denied("TOOL_INVOCATION_BUDGET_EXHAUSTED"))
            }

            val attempts = current.logicalActionAttempts + if (dispatch.kind == DeviceActionStepKind.ACTION) 1 else 0
            val recoveries = current.recoverySteps + if (dispatch.kind == DeviceActionStepKind.RECOVERY) 1 else 0
            val observations = current.observationCount +
                if (dispatch.kind == DeviceActionStepKind.OBSERVATION || dispatch.countsAsObservation) 1 else 0
            val record = DeviceActionInvocation(
                logicalRunId = dispatch.logicalRunId,
                logicalActionId = dispatch.logicalActionId,
                recoveryStepId = dispatch.recoveryStepId,
                toolCallId = dispatch.toolCallId,
                invocationId = dispatch.invocationId,
                candidateSetHash = dispatch.candidateSetHash,
                candidateId = dispatch.candidateId,
                canonicalArgsSha256 = canonicalArgsHash(dispatch.canonicalArgs),
                tool = dispatch.tool,
                kind = dispatch.kind,
                logicalActionAttempt = attempts,
                recoveryStepCount = recoveries,
                observationCount = observations,
                countsAsObservation = dispatch.countsAsObservation,
                stateBeforeInvocation = current.status,
                startedAtEpochMs = now,
            )
            val next = current.copy(
                version = current.version + 1,
                status = DeviceActionStatus.IN_FLIGHT,
                logicalActionAttempts = attempts,
                recoverySteps = recoveries,
                observationCount = observations,
                toolInvocations = current.toolInvocations + 1,
                lastCandidateSetHash = dispatch.candidateSetHash,
                lastCandidateId = dispatch.candidateId,
                lastRecoveryStepId = dispatch.recoveryStepId,
                pendingCandidateSet = null,
                activeInvocationId = dispatch.invocationId,
                verificationStatus = if (dispatch.kind == DeviceActionStepKind.ACTION)
                    DeviceActionVerification.NOT_REQUESTED else current.verificationStatus,
                updatedAtEpochMs = now,
                invocations = current.invocations + record,
            )
            DeviceActionMutation(next, InvocationAdmission.Accepted(next))
        }
        return when (admission) {
            is InvocationAdmission.Accepted -> admission.state
            is InvocationAdmission.Denied -> reject(admission.reason)
        }
    }

    fun recordResult(result: DeviceActionResult): DeviceActionState =
        store.update(result.logicalActionId) { current ->
            if (current.logicalRunId != result.logicalRunId) stale("action identity does not match logical run")
            val index = current.invocations.indexOfFirst { it.invocationId == result.invocationId }
            if (index < 0) stale("action identity has no matching invocation")
            val invocation = current.invocations[index]
            if (invocation.logicalActionId != result.logicalActionId ||
                invocation.logicalRunId != result.logicalRunId ||
                invocation.recoveryStepId != result.recoveryStepId ||
                invocation.toolCallId != result.toolCallId ||
                invocation.candidateSetHash != result.candidateSetHash ||
                invocation.candidateId != result.candidateId ||
                invocation.canonicalArgsSha256 != result.canonicalArgsSha256
            ) stale("action identity or candidate identity does not match invocation")
            if (invocation.kind == DeviceActionStepKind.OBSERVATION &&
                result.outcome == DeviceActionOutcome.OBSERVATION_COMPLETED && result.observationId.isNullOrBlank()
            ) stale("observation result identity is required")

            if (invocation.status == DeviceActionInvocationStatus.RESULT_RECORDED) {
                if (invocation.outcome == result.outcome && invocation.observationId == result.observationId) {
                    return@update DeviceActionMutation(current, current)
                }
                stale("a conflicting result already exists for invocation")
            }
            if (invocation.status !in setOf(
                    DeviceActionInvocationStatus.STARTED,
                    DeviceActionInvocationStatus.OUTCOME_UNKNOWN,
                )
            ) {
                stale("invocation is not awaiting a result")
            }
            if (invocation.status == DeviceActionInvocationStatus.STARTED &&
                !isTerminal(current.status) &&
                (current.status != DeviceActionStatus.IN_FLIGHT || current.activeInvocationId != result.invocationId)
            ) stale("invocation is not the active action step")
            if (invocation.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN &&
                (!current.outcomeReconciliationRequired || current.status != DeviceActionStatus.OUTCOME_UNKNOWN)
            ) stale("unknown invocation has already been reconciled")

            if (invocation.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN &&
                result.outcome == DeviceActionOutcome.OUTCOME_UNKNOWN &&
                invocation.outcome == result.outcome && invocation.observationId == result.observationId
            ) {
                return@update DeviceActionMutation(current, current)
            }

            val nextInvocationStatus = if (result.outcome == DeviceActionOutcome.OUTCOME_UNKNOWN)
                DeviceActionInvocationStatus.OUTCOME_UNKNOWN else DeviceActionInvocationStatus.RESULT_RECORDED
            val updatedInvocation = invocation.copy(
                status = nextInvocationStatus,
                outcome = result.outcome,
                observationId = result.observationId,
            )
            val invocations = current.invocations.toMutableList().also { it[index] = updatedInvocation }
            val now = clock()
            val nextStatus = when {
                current.cancelled -> DeviceActionStatus.CANCELLED
                isTerminal(current.status) -> current.status
                result.outcome == DeviceActionOutcome.OUTCOME_UNKNOWN -> DeviceActionStatus.OUTCOME_UNKNOWN
                invocation.kind == DeviceActionStepKind.OBSERVATION && current.outcomeReconciliationRequired ->
                    DeviceActionStatus.OUTCOME_UNKNOWN
                invocation.kind == DeviceActionStepKind.OBSERVATION &&
                    invocation.stateBeforeInvocation == DeviceActionStatus.AWAITING_VERIFICATION ->
                    DeviceActionStatus.AWAITING_VERIFICATION
                result.outcome == DeviceActionOutcome.TERMINAL_FAILURE -> DeviceActionStatus.FAILED
                result.outcome == DeviceActionOutcome.EXECUTION_SUCCEEDED &&
                    invocation.kind == DeviceActionStepKind.ACTION -> DeviceActionStatus.AWAITING_VERIFICATION
                result.outcome in setOf(DeviceActionOutcome.RETRYABLE_FAILURE, DeviceActionOutcome.NODE_NOT_FOUND) &&
                    invocation.kind == DeviceActionStepKind.ACTION &&
                    current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts ->
                    DeviceActionStatus.BUDGET_EXHAUSTED
                current.toolInvocations >= current.limits.maxToolInvocations -> DeviceActionStatus.BUDGET_EXHAUSTED
                invocation.kind == DeviceActionStepKind.OBSERVATION -> DeviceActionStatus.RECOVERY_ALLOWED
                else -> DeviceActionStatus.RECOVERY_ALLOWED
            }
            val terminalReason = when (nextStatus) {
                DeviceActionStatus.BUDGET_EXHAUSTED -> when {
                    current.toolInvocations >= current.limits.maxToolInvocations -> "tool invocation budget exhausted"
                    else -> "logical action attempt budget exhausted"
                }
                DeviceActionStatus.FAILED -> "device action failed terminally"
                else -> current.terminalReason
            }
            val next = current.copy(
                version = current.version + 1,
                status = nextStatus,
                activeInvocationId = null,
                outcomeReconciliationRequired = result.outcome == DeviceActionOutcome.OUTCOME_UNKNOWN ||
                    (invocation.kind == DeviceActionStepKind.OBSERVATION && current.outcomeReconciliationRequired),
                verificationStatus = when {
                    nextStatus == DeviceActionStatus.AWAITING_VERIFICATION -> DeviceActionVerification.PENDING
                    invocation.kind == DeviceActionStepKind.ACTION && result.outcome != DeviceActionOutcome.EXECUTION_SUCCEEDED ->
                        DeviceActionVerification.NOT_REQUESTED
                    else -> current.verificationStatus
                },
                terminalReason = terminalReason,
                updatedAtEpochMs = now,
                invocations = invocations,
            )
            DeviceActionMutation(next, next)
        }

    /** Store the verifier's result; the lifecycle does not create verification truth. */
    fun recordVerification(
        logicalActionId: String,
        invocationId: String,
        verification: DeviceActionVerification,
        observationId: String,
    ): DeviceActionState = store.update(logicalActionId) { current ->
        val invocation = current.invocations.firstOrNull { it.invocationId == invocationId }
            ?: stale("verification has no matching action invocation")
        val verificationOfKnownSuccess = invocation.status == DeviceActionInvocationStatus.RESULT_RECORDED &&
            invocation.outcome == DeviceActionOutcome.EXECUTION_SUCCEEDED &&
            current.status == DeviceActionStatus.AWAITING_VERIFICATION
        val verificationOfUnknownOutcome = invocation.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN &&
            invocation.outcome == DeviceActionOutcome.OUTCOME_UNKNOWN &&
            current.status == DeviceActionStatus.OUTCOME_UNKNOWN && current.outcomeReconciliationRequired
        val verificationAfterUnknownVerdict = invocation.status == DeviceActionInvocationStatus.RESULT_RECORDED &&
            invocation.outcome == DeviceActionOutcome.EXECUTION_SUCCEEDED &&
            current.status == DeviceActionStatus.OUTCOME_UNKNOWN && current.outcomeReconciliationRequired
        if (invocation.kind != DeviceActionStepKind.ACTION ||
            (!verificationOfKnownSuccess && !verificationOfUnknownOutcome && !verificationAfterUnknownVerdict)
        ) stale("verification does not match pending action outcome")
        if (observationId.isBlank()) stale("verification observation identity is required")
        val latestRecordedObservationId = current.invocations.asReversed().firstOrNull { evidence ->
            evidence.observationId != null && (
                (evidence.kind == DeviceActionStepKind.OBSERVATION &&
                    evidence.status == DeviceActionInvocationStatus.RESULT_RECORDED &&
                    evidence.outcome == DeviceActionOutcome.OBSERVATION_COMPLETED) ||
                    (evidence.invocationId == invocationId &&
                        evidence.status == DeviceActionInvocationStatus.RESULT_RECORDED &&
                        evidence.outcome == DeviceActionOutcome.EXECUTION_SUCCEEDED)
                )
        }?.observationId
        if (latestRecordedObservationId != observationId) {
            stale("verification observation identity is not the latest recorded evidence")
        }
        val now = clock()
        val nextStatus = when (verification) {
            DeviceActionVerification.VERIFIED -> DeviceActionStatus.SUCCEEDED
            DeviceActionVerification.NOT_VERIFIED -> if (
                current.logicalActionAttempts >= current.limits.maxLogicalActionAttempts
            ) DeviceActionStatus.BUDGET_EXHAUSTED else if (
                current.toolInvocations >= current.limits.maxToolInvocations
            ) DeviceActionStatus.BUDGET_EXHAUSTED else DeviceActionStatus.RECOVERY_ALLOWED
            DeviceActionVerification.UNKNOWN -> DeviceActionStatus.OUTCOME_UNKNOWN
            else -> stale("verification must be a final verifier verdict")
        }
        val reconciledOutcome = when (verification) {
            DeviceActionVerification.VERIFIED -> DeviceActionOutcome.EXECUTION_SUCCEEDED
            DeviceActionVerification.NOT_VERIFIED -> DeviceActionOutcome.RETRYABLE_FAILURE
            else -> invocation.outcome
        }
        val invocations = if (
            verification != DeviceActionVerification.UNKNOWN &&
            invocation.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN
        ) {
            current.invocations.map {
                if (it.invocationId == invocationId) it.copy(
                    status = DeviceActionInvocationStatus.RESULT_RECORDED,
                    outcome = reconciledOutcome,
                    observationId = observationId,
                ) else it
            }
        } else current.invocations
        val next = current.copy(
            version = current.version + 1,
            status = nextStatus,
            verificationStatus = verification,
            outcomeReconciliationRequired = verification == DeviceActionVerification.UNKNOWN,
            lastVerificationObservationId = observationId,
            invocations = invocations,
            terminalReason = if (nextStatus == DeviceActionStatus.BUDGET_EXHAUSTED) when {
                current.toolInvocations >= current.limits.maxToolInvocations -> "tool invocation budget exhausted"
                else -> "logical action attempt budget exhausted after failed verification"
            } else current.terminalReason,
            updatedAtEpochMs = now,
        )
        DeviceActionMutation(next, next)
    }

    fun cancel(logicalActionId: String, reason: String): DeviceActionState =
        store.update(logicalActionId) { current ->
            if (isTerminal(current.status)) return@update DeviceActionMutation(current, current)
            val now = clock()
            val next = terminal(current.copy(cancelled = true), DeviceActionStatus.CANCELLED,
                reason.ifBlank { "cancelled" }, now)
            DeviceActionMutation(next, next)
        }

    fun markStale(logicalActionId: String, reason: String): DeviceActionState =
        store.update(logicalActionId) { current ->
            if (isTerminal(current.status)) return@update DeviceActionMutation(current, current)
            val next = terminal(current.copy(stale = true), DeviceActionStatus.STALE,
                reason.ifBlank { "stale action state" }, clock())
            DeviceActionMutation(next, next)
        }

    /** End an action when the decision layer abstains or no safe candidate remains. */
    fun abort(logicalActionId: String, reason: String): DeviceActionState =
        store.update(logicalActionId) { current ->
            if (isTerminal(current.status)) return@update DeviceActionMutation(current, current)
            val next = terminal(current, DeviceActionStatus.FAILED,
                reason.ifBlank { "action aborted by decision layer" }, clock())
            DeviceActionMutation(next, next)
        }

    /** Convert any interrupted dispatch to unknown after a new process opens the store. */
    fun onProcessRestart(): List<DeviceActionState> = store.updateAll { states ->
        val now = clock()
        var changed = false
        val restored = states.map { current ->
            val afterInterruption = if (current.status != DeviceActionStatus.IN_FLIGHT) current else {
                changed = true
                val invocations = current.invocations.map { invocation ->
                    if (invocation.invocationId == current.activeInvocationId &&
                        invocation.status == DeviceActionInvocationStatus.STARTED
                    ) invocation.copy(status = DeviceActionInvocationStatus.OUTCOME_UNKNOWN,
                        outcome = DeviceActionOutcome.OUTCOME_UNKNOWN) else invocation
                }
                current.copy(
                    version = current.version + 1,
                    status = DeviceActionStatus.OUTCOME_UNKNOWN,
                    activeInvocationId = null,
                    outcomeReconciliationRequired = true,
                    updatedAtEpochMs = now,
                    invocations = invocations,
                )
            }
            val expired = expireIfDue(afterInterruption, now)
            if (expired != afterInterruption) changed = true
            expired
        }
        restored to if (changed) restored else states
    }

    private fun rejectIfIdentityMismatch(state: DeviceActionState, logicalRunId: String) {
        if (state.logicalRunId != logicalRunId) reject("ACTION_IDENTITY_MISMATCH")
    }

    private fun expireIfDue(state: DeviceActionState, now: Long): DeviceActionState =
        if (!isTerminal(state.status) && state.limits.deadlineEpochMs?.let { now >= it } == true) {
            terminal(state, DeviceActionStatus.EXPIRED, "action deadline expired", now)
        } else state

    private fun terminal(
        state: DeviceActionState,
        status: DeviceActionStatus,
        reason: String,
        now: Long,
    ): DeviceActionState {
        val activeInvocationId = state.activeInvocationId
        val invocations = if (activeInvocationId == null) state.invocations else {
            state.invocations.map { invocation ->
                if (invocation.invocationId == activeInvocationId &&
                    invocation.status == DeviceActionInvocationStatus.STARTED
                ) invocation.copy(
                    status = DeviceActionInvocationStatus.OUTCOME_UNKNOWN,
                    outcome = DeviceActionOutcome.OUTCOME_UNKNOWN,
                ) else invocation
            }
        }
        val interrupted = invocations.any { it.status == DeviceActionInvocationStatus.OUTCOME_UNKNOWN }
        return state.copy(
            version = state.version + 1,
            status = status,
            activeInvocationId = null,
            outcomeReconciliationRequired = state.outcomeReconciliationRequired || interrupted,
            terminalReason = reason,
            updatedAtEpochMs = now,
            invocations = invocations,
        )
    }

    private fun isTerminal(status: DeviceActionStatus) = status in TERMINAL_ACTION_STATES

    private fun reject(reason: String): Nothing = throw DeviceActionRejectedException(reason)
    private fun stale(message: String): Nothing = throw StaleDeviceActionResultException(message)
}

private fun validateUniqueInvocationIdentities(states: Collection<DeviceActionState>) {
    val invocationIds = HashSet<String>()
    val toolCallIds = HashSet<String>()
    val recoveryStepIds = HashSet<String>()
    for (state in states) {
        validateDeviceActionState(state)
        for (invocation in state.invocations) {
            check(invocationIds.add(invocation.invocationId)) { "duplicate invocation_id in Device Action State" }
            check(toolCallIds.add(invocation.toolCallId)) { "duplicate tool_call_id in Device Action State" }
            invocation.recoveryStepId?.let {
                check(recoveryStepIds.add("${state.logicalActionId}/$it")) {
                    "duplicate recovery_step_id in logical action"
                }
            }
        }
    }
}

private fun validateDeviceActionState(state: DeviceActionState) {
    check(state.logicalActionId.isNotBlank() && state.logicalRunId.isNotBlank()) {
        "Device Action State is missing its action/run identity"
    }
    check(state.version >= 0 && state.createdAtEpochMs > 0 && state.updatedAtEpochMs >= state.createdAtEpochMs) {
        "Device Action State has invalid version/timestamps"
    }
    check(state.logicalActionAttempts in 0..state.limits.maxLogicalActionAttempts) {
        "Device Action State logical-action budget is outside its configured limit"
    }
    check(state.recoverySteps in 0..state.limits.maxRecoverySteps) {
        "Device Action State recovery budget is outside its configured limit"
    }
    check(state.observationCount in 0..state.limits.maxObservations) {
        "Device Action State observation budget is outside its configured limit"
    }
    check(state.toolInvocations in 0..state.limits.maxToolInvocations) {
        "Device Action State tool-invocation budget is outside its configured limit"
    }

    val actionAttempts = state.invocations.count { it.kind == DeviceActionStepKind.ACTION }
    val recoverySteps = state.invocations.count { it.kind == DeviceActionStepKind.RECOVERY }
    val observations = state.invocations.count {
        it.kind == DeviceActionStepKind.OBSERVATION || it.countsAsObservation
    }
    check(state.logicalActionAttempts == actionAttempts && state.recoverySteps == recoverySteps &&
        state.observationCount == observations && state.toolInvocations == state.invocations.size
    ) { "Device Action State budgets do not match persisted invocation history" }

    for (invocation in state.invocations) {
        check(invocation.logicalActionId == state.logicalActionId && invocation.logicalRunId == state.logicalRunId) {
            "Device Action State invocation belongs to another action/run"
        }
        check(invocation.toolCallId.isNotBlank() && invocation.invocationId.isNotBlank() &&
            invocation.candidateSetHash.isNotBlank() && invocation.candidateId.isNotBlank() &&
            invocation.canonicalArgsSha256.matches(Regex("[0-9a-f]{64}")) && invocation.tool.isNotBlank()
        ) { "Device Action State invocation has incomplete identity" }
        check((invocation.kind == DeviceActionStepKind.RECOVERY) == !invocation.recoveryStepId.isNullOrBlank()) {
            "Device Action State recovery-step identity does not match invocation kind"
        }
        check(!invocation.countsAsObservation || invocation.kind == DeviceActionStepKind.RECOVERY) {
            "Device Action State observation classification is only valid for recovery steps"
        }
        check(invocation.logicalActionAttempt in 0..state.limits.maxLogicalActionAttempts &&
            invocation.recoveryStepCount in 0..state.limits.maxRecoverySteps &&
            invocation.observationCount in 0..state.limits.maxObservations
        ) { "Device Action State invocation has an invalid budget snapshot" }
        if (invocation.kind == DeviceActionStepKind.OBSERVATION &&
            invocation.outcome == DeviceActionOutcome.OBSERVATION_COMPLETED
        ) check(!invocation.observationId.isNullOrBlank()) {
            "completed observation is missing its observation identity"
        }
    }

    state.pendingCandidateSet?.let { pending ->
        check(pending.candidateSetHash.isNotBlank() && pending.preparedStateVersion in 1..state.version) {
            "Device Action State has an invalid pending candidate-set version or identity"
        }
        check(pending.candidates.isNotEmpty() &&
            pending.candidates.map { it.candidateId }.toSet().size == pending.candidates.size
        ) { "Device Action State has an empty or duplicate pending candidate set" }
        check(pending.candidates.all {
            it.candidateId.isNotBlank() && it.tool.isNotBlank() &&
                it.canonicalArgsSha256.matches(Regex("[0-9a-f]{64}"))
        }) { "Device Action State has an invalid candidate binding" }
        check((pending.stepKind == DeviceActionStepKind.RECOVERY) == !pending.recoveryStepId.isNullOrBlank()) {
            "pending candidate recovery-step identity does not match its step kind"
        }
        check(!pending.countsAsObservation || pending.stepKind == DeviceActionStepKind.RECOVERY) {
            "pending candidate observation classification is only valid for recovery steps"
        }
    }

    val started = state.invocations.filter { it.status == DeviceActionInvocationStatus.STARTED }
    if (state.status == DeviceActionStatus.IN_FLIGHT) {
        check(state.activeInvocationId != null && started.size == 1 && started.single().invocationId == state.activeInvocationId) {
            "in-flight Device Action State has no unique active invocation"
        }
    } else {
        check(state.activeInvocationId == null && started.isEmpty()) {
            "non-flight Device Action State retains a started invocation"
        }
    }
    if (state.status == DeviceActionStatus.OUTCOME_UNKNOWN) {
        check(state.outcomeReconciliationRequired) { "unknown Device Action State is missing reconciliation marker" }
    }
    if (state.status == DeviceActionStatus.AWAITING_VERIFICATION) {
        check(state.verificationStatus == DeviceActionVerification.PENDING) {
            "verification-pending Device Action State has no pending verifier marker"
        }
    }
    if (state.status == DeviceActionStatus.SUCCEEDED) {
        check(state.verificationStatus == DeviceActionVerification.VERIFIED) {
            "successful Device Action State lacks verified status"
        }
    }
    if (state.status == DeviceActionStatus.CANCELLED) check(state.cancelled) {
        "cancelled Device Action State lacks its cancellation marker"
    }
    if (state.status == DeviceActionStatus.STALE) check(state.stale) {
        "stale Device Action State lacks its stale marker"
    }
    check(!state.cancelled || state.status == DeviceActionStatus.CANCELLED) {
        "Device Action State cancellation marker conflicts with lifecycle status"
    }
    check(!state.stale || state.status == DeviceActionStatus.STALE) {
        "Device Action State stale marker conflicts with lifecycle status"
    }
    state.invocations.lastOrNull()?.let { latest ->
        check(state.lastCandidateSetHash == latest.candidateSetHash && state.lastCandidateId == latest.candidateId) {
            "Device Action State latest candidate identity differs from invocation history"
        }
    }
}
