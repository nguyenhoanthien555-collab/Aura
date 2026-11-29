package com.aura.companion.accessibility

import kotlinx.serialization.json.Json
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import com.aura.companion.data.remote.DeviceActionStepKind
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Fake-only contract tests for the durable Android Device Action State.
 * Most restart cases reopen the temp file through a new lifecycle/store object;
 * one child-JVM case verifies the persisted contract across an actual process
 * boundary. No Android service, provider, or device tool is invoked here.
 */
class DeviceActionLifecycleTest {

    @get:Rule
    val temporaryFolder = TemporaryFolder()

    private var nextId = 0
    private var now = 1_800_000_000_000L

    private fun store() = FileDeviceActionStateStore(
        temporaryFolder.root.resolve("device-action-state.json")
    )

    private fun lifecycle(store: DeviceActionStateStore = store()) =
        DeviceActionLifecycle(
            store = store,
            idFactory = { "id-${++nextId}" },
            clock = { now },
        )

    private fun start(
        lifecycle: DeviceActionLifecycle,
        limits: DeviceActionLimits = DeviceActionLimits(
            maxLogicalActionAttempts = 2,
            maxRecoverySteps = 2,
            maxObservations = 4,
            maxToolInvocations = 8,
        ),
    ) = lifecycle.startAction(logicalRunId = "run-1", limits = limits)

    private fun args(vararg pairs: Pair<String, String>): JsonObject = buildJsonObject {
        pairs.forEach { (key, value) -> put(key, value) }
    }

    private fun dispatch(
        owner: DeviceActionLifecycle,
        actionId: String,
        kind: DeviceActionStepKind,
        toolCallId: String,
        invocationId: String,
        recoveryStepId: String? = null,
        tool: String = "android.tap",
        candidateId: String = "candidate-$toolCallId",
        canonicalArgs: kotlinx.serialization.json.JsonObject = kotlinx.serialization.json.JsonObject(emptyMap()),
        candidateSet: DeviceActionCandidateSet? = null,
        candidateSetHashOverride: String? = null,
        expectedStateVersionOverride: Long? = null,
    ): DeviceActionDispatch {
        val current = owner.state(actionId) ?: error("missing action state for test dispatch")
        val authoredSet = candidateSet ?: DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate(candidateId, tool, canonicalArgs))
        )
        val mayPrepare = when (current.status) {
            DeviceActionStatus.READY,
            DeviceActionStatus.RECOVERY_ALLOWED -> true
            DeviceActionStatus.OUTCOME_UNKNOWN,
            DeviceActionStatus.AWAITING_VERIFICATION -> kind == DeviceActionStepKind.OBSERVATION
            else -> false
        } && (kind != DeviceActionStepKind.RECOVERY || current.status == DeviceActionStatus.RECOVERY_ALLOWED)
        val binding = if (mayPrepare) owner.registerCandidateSet(
            logicalActionId = actionId,
            expectedStateVersion = current.version,
            stepKind = kind,
            recoveryStepId = recoveryStepId,
            candidateSet = authoredSet,
        ) else null
        return DeviceActionDispatch(
            logicalRunId = current.logicalRunId,
            logicalActionId = actionId,
            kind = kind,
            toolCallId = toolCallId,
            invocationId = invocationId,
            recoveryStepId = recoveryStepId,
            candidateSetHash = candidateSetHashOverride ?: authoredSet.candidateSetHash,
            candidateId = candidateId,
            tool = tool,
            expectedStateVersion = expectedStateVersionOverride ?: binding?.preparedStateVersion ?: current.version,
            canonicalArgs = canonicalArgs,
        )
    }

    /** Synthetic executor: only records a fake side effect after durable admission. */
    private class FakeActionExecutor(private val lifecycle: DeviceActionLifecycle) {
        val executed = mutableListOf<DeviceActionDispatch>()

        fun execute(
            dispatch: DeviceActionDispatch,
            outcome: DeviceActionOutcome,
            observationId: String? = null,
        ): DeviceActionState {
            lifecycle.beginInvocation(dispatch)
            executed += dispatch
            return lifecycle.recordResult(
                DeviceActionResult(
                    logicalRunId = dispatch.logicalRunId,
                    logicalActionId = dispatch.logicalActionId,
                    recoveryStepId = dispatch.recoveryStepId,
                    toolCallId = dispatch.toolCallId,
                    invocationId = dispatch.invocationId,
                    candidateSetHash = dispatch.candidateSetHash,
                    candidateId = dispatch.candidateId,
                    canonicalArgsSha256 = dispatch.toDispatchContext().canonicalArgsSha256,
                    outcome = outcome,
                    observationId = observationId,
                )
            )
        }
    }

    /** Selector has no executor/lifecycle reference and can only return a member of the supplied set. */
    private class FakeCandidateSelector {
        fun select(set: DeviceActionCandidateSet, candidateId: String): DeviceActionCandidate =
            set.candidates.singleOrNull { it.candidateId == candidateId }
                ?: throw IllegalArgumentException("fake selector choice is outside the supplied candidate set")
    }

    @Test
    fun file_store_serializes_concurrent_read_modify_write_transactions() {
        val file = temporaryFolder.root.resolve("concurrent-state.json")
        val seed = DeviceActionLifecycle(FileDeviceActionStateStore(file)).startAction(
            logicalRunId = "run-concurrent",
            limits = DeviceActionLimits(2, 2, 4, 8),
        )
        val workerCount = 8
        val writesPerWorker = 40
        val ready = CountDownLatch(workerCount)
        val startGate = CountDownLatch(1)
        val pool = Executors.newFixedThreadPool(workerCount)
        try {
            val futures = (1..workerCount).map {
                pool.submit {
                    val store = FileDeviceActionStateStore(file)
                    ready.countDown()
                    check(startGate.await(5, TimeUnit.SECONDS))
                    repeat(writesPerWorker) {
                        store.update(seed.logicalActionId) { current ->
                            DeviceActionMutation(current.copy(version = current.version + 1), Unit)
                        }
                    }
                }
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS))
            startGate.countDown()
            futures.forEach { it.get(20, TimeUnit.SECONDS) }
        } finally {
            pool.shutdownNow()
        }

        val persisted = FileDeviceActionStateStore(file).get(seed.logicalActionId)!!
        assertEquals((workerCount * writesPerWorker).toLong(), persisted.version)
        assertEquals(0, persisted.toolInvocations)
    }

    @Test
    fun stale_file_store_writer_conflicts_instead_of_overwriting_newer_state() {
        val file = temporaryFolder.root.resolve("stale-writer-state.json")
        val firstStore = FileDeviceActionStateStore(file)
        val staleStore = FileDeviceActionStateStore(file)
        val action = DeviceActionLifecycle(firstStore).startAction(
            logicalRunId = "run-stale-writer",
            limits = DeviceActionLimits(2, 2, 4, 8),
        )
        val staleVersion = action.version

        firstStore.update(action.logicalActionId, expectedStateVersion = staleVersion) { current ->
            DeviceActionMutation(current.copy(version = current.version + 1, terminalReason = "writer-a"), Unit)
        }
        try {
            staleStore.update(action.logicalActionId, expectedStateVersion = staleVersion) { current ->
                DeviceActionMutation(current.copy(version = current.version + 1, terminalReason = "writer-b"), Unit)
            }
            throw AssertionError("stale writer overwrote the committed state")
        } catch (expected: StaleDeviceActionStateException) {
            assertTrue(expected.message.orEmpty().contains("expected version"))
        }

        val finalState = FileDeviceActionStateStore(file).get(action.logicalActionId)!!
        assertEquals(staleVersion + 1, finalState.version)
        assertEquals("writer-a", finalState.terminalReason)
    }

    @Test
    fun candidate_set_and_canonical_arguments_must_match_before_admission() {
        val owner = lifecycle()
        val action = start(owner)
        val canonicalArgs = args("text" to "Settings", "mode" to "exact")
        val set = DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate("tap_settings", "android.tap", canonicalArgs))
        )
        val reorderedSet = DeviceActionCandidateSet.create(
            listOf(
                DeviceActionCandidate(
                    "tap_settings", "android.tap", args("mode" to "exact", "text" to "Settings")
                )
            )
        )
        assertEquals(set.candidateSetHash, reorderedSet.candidateSetHash)
        val admitted = dispatch(
            owner, action.logicalActionId, DeviceActionStepKind.ACTION,
            "call-tap", "inv-tap", candidateId = "tap_settings", canonicalArgs = canonicalArgs,
            candidateSet = set,
        )
        val started = owner.beginInvocation(admitted)
        assertEquals(set.candidateSetHash, started.invocations.single().candidateSetHash)
        assertTrue(started.invocations.single().canonicalArgsSha256.matches(Regex("[0-9a-f]{64}")))

        val changedArgsAction = start(owner)
        val changedArgs = args("text" to "Notifications")
        val expectedSet = DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate("tap_settings_2", "android.tap", canonicalArgs))
        )
        val changedArgsDecision = dispatch(
            owner, changedArgsAction.logicalActionId, DeviceActionStepKind.ACTION,
            "call-tap-2", "inv-tap-2", candidateId = "tap_settings_2", canonicalArgs = canonicalArgs,
            candidateSet = expectedSet,
        )
        assertDenied("CANDIDATE_ARGUMENTS_MISMATCH") {
            owner.beginInvocation(changedArgsDecision.copy(canonicalArgs = changedArgs))
        }
        assertEquals(0, owner.state(changedArgsAction.logicalActionId)!!.toolInvocations)
    }

    @Test
    fun candidate_set_change_or_removed_candidate_rejects_before_any_invocation() {
        val owner = lifecycle()
        val action = start(owner)
        val authored = DeviceActionCandidateSet.create(
            listOf(
                DeviceActionCandidate("tap_settings", "android.tap", args("text" to "Settings")),
                DeviceActionCandidate("abort", "aura.abort", JsonObject(emptyMap())),
            )
        )
        val staleDecision = dispatch(
            owner, action.logicalActionId, DeviceActionStepKind.ACTION,
            "call-stale-set", "inv-stale-set", candidateId = "tap_settings",
            canonicalArgs = args("text" to "Settings"), candidateSet = authored,
        )
        val changedHash = DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate("tap_settings", "android.tap", args("text" to "Settings")))
        ).candidateSetHash
        assertDenied("STALE_CANDIDATE_DECISION") {
            owner.beginInvocation(staleDecision.copy(candidateSetHash = changedHash))
        }

        val removedCandidateAction = start(owner)
        val remaining = DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate("abort", "aura.abort", JsonObject(emptyMap())))
        )
        val removedCandidate = dispatch(
            owner, removedCandidateAction.logicalActionId, DeviceActionStepKind.ACTION,
            "call-removed", "inv-removed", candidateId = "tap_settings",
            canonicalArgs = args("text" to "Settings"), candidateSet = remaining,
        )
        assertDenied("CANDIDATE_NOT_IN_REGISTERED_SET") { owner.beginInvocation(removedCandidate) }
        assertEquals(0, owner.state(action.logicalActionId)!!.toolInvocations)
        assertEquals(0, owner.state(removedCandidateAction.logicalActionId)!!.toolInvocations)
    }

    @Test
    fun stale_candidate_version_is_rejected_after_a_newer_decision_is_registered() {
        val owner = lifecycle()
        val action = start(owner)
        val stale = dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION,
            "call-old-decision", "inv-old-decision")
        val stateAfterOldSet = owner.state(action.logicalActionId)!!
        owner.registerCandidateSet(
            logicalActionId = action.logicalActionId,
            expectedStateVersion = stateAfterOldSet.version,
            stepKind = DeviceActionStepKind.ACTION,
            candidateSet = DeviceActionCandidateSet.create(
                listOf(DeviceActionCandidate("candidate-new", "android.tap", JsonObject(emptyMap())))
            ),
        )

        assertStale { owner.beginInvocation(stale) }
        assertEquals(0, owner.state(action.logicalActionId)!!.toolInvocations)
    }

    @Test
    fun one_action_identity_spans_target_attempt_refresh_search_and_retry() {
        val owner = lifecycle()
        val initial = start(owner)

        owner.beginInvocation(dispatch(owner, initial.logicalActionId, DeviceActionStepKind.ACTION,
            "call-tap-1", "inv-tap-1"))
        val firstFailure = owner.recordResult(
            result(owner, initial.logicalActionId, null, "call-tap-1", "inv-tap-1",
                DeviceActionOutcome.RETRYABLE_FAILURE)
        )
        assertEquals(1, firstFailure.logicalActionAttempts)
        assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, firstFailure.status)

        owner.beginInvocation(dispatch(owner, initial.logicalActionId, DeviceActionStepKind.RECOVERY,
            "call-refresh", "inv-refresh", recoveryStepId = "recovery-1", tool = "android.refresh_ui"))
        owner.recordResult(
            result(owner, initial.logicalActionId, "recovery-1", "call-refresh", "inv-refresh",
                DeviceActionOutcome.EXECUTION_SUCCEEDED)
        )

        owner.beginInvocation(dispatch(owner, initial.logicalActionId, DeviceActionStepKind.RECOVERY,
            "call-search", "inv-search", recoveryStepId = "recovery-2", tool = "android.search_ui"))
        owner.recordResult(
            result(owner, initial.logicalActionId, "recovery-2", "call-search", "inv-search",
                DeviceActionOutcome.EXECUTION_SUCCEEDED)
        )

        owner.beginInvocation(dispatch(owner, initial.logicalActionId, DeviceActionStepKind.ACTION,
            "call-tap-2", "inv-tap-2"))
        val secondAttempt = owner.state(initial.logicalActionId)!!

        assertEquals(initial.logicalActionId, secondAttempt.logicalActionId)
        assertEquals(2, secondAttempt.logicalActionAttempts)
        assertEquals(2, secondAttempt.recoverySteps)
        assertEquals(4, secondAttempt.toolInvocations)
        assertNotEquals("call-tap-2", secondAttempt.logicalActionId)
        assertNotEquals("inv-tap-2", secondAttempt.logicalActionId)
    }

    @Test
    fun recovery_selection_is_denied_at_its_budget_without_resetting_the_action() {
        val owner = lifecycle()
        val action = start(owner, DeviceActionLimits(2, 1, 2, 6))
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1", DeviceActionOutcome.RETRYABLE_FAILURE))

        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.RECOVERY,
            "call-r1", "inv-r1", "recovery-1", "android.refresh_ui"))
        owner.recordResult(result(owner, action.logicalActionId, "recovery-1", "call-r1", "inv-r1",
            DeviceActionOutcome.RETRYABLE_FAILURE))

        val beforeDeniedSelection = owner.state(action.logicalActionId)!!
        assertDenied("RECOVERY_BUDGET_EXHAUSTED") {
            owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.RECOVERY,
                "call-r2", "inv-r2", "recovery-2", "android.search_ui"))
        }
        assertEquals(beforeDeniedSelection.logicalActionId, owner.state(action.logicalActionId)!!.logicalActionId)
        assertEquals(1, owner.state(action.logicalActionId)!!.recoverySteps)

        // The recovery budget and action-attempt budget are distinct.
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"))
        assertEquals(2, owner.state(action.logicalActionId)!!.logicalActionAttempts)
    }

    @Test
    fun recovery_step_cannot_be_dispatched_before_the_action_enters_recovery() {
        val owner = lifecycle()
        val action = start(owner)

        assertDenied("ACTION_NOT_DISPATCHABLE") {
            owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.RECOVERY,
                "call-r1", "inv-r1", "recovery-1", "android.refresh_ui"))
        }
        assertEquals(DeviceActionStatus.READY, owner.state(action.logicalActionId)!!.status)
        assertEquals(0, owner.state(action.logicalActionId)!!.recoverySteps)
    }

    @Test
    fun attempt_one_recovery_attempt_two_then_stop_is_persisted_as_one_action() {
        val owner = lifecycle()
        val fakeExecutor = FakeActionExecutor(owner)
        val action = start(owner, DeviceActionLimits(2, 1, 2, 5))
        fakeExecutor.execute(
            dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"),
            DeviceActionOutcome.RETRYABLE_FAILURE,
        )
        fakeExecutor.execute(
            dispatch(owner, action.logicalActionId, DeviceActionStepKind.RECOVERY,
                "call-r1", "inv-r1", "recovery-1", "android.refresh_ui"),
            DeviceActionOutcome.EXECUTION_SUCCEEDED,
        )
        val stopped = fakeExecutor.execute(
            dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"),
            DeviceActionOutcome.RETRYABLE_FAILURE,
        )

        assertEquals(action.logicalActionId, stopped.logicalActionId)
        assertEquals(2, stopped.logicalActionAttempts)
        assertEquals(1, stopped.recoverySteps)
        assertEquals(DeviceActionStatus.BUDGET_EXHAUSTED, stopped.status)
        assertEquals(3, fakeExecutor.executed.size)
        assertTrue(fakeExecutor.executed.all { it.logicalActionId == action.logicalActionId })

        val resumed = lifecycle()
        resumed.onProcessRestart()
        assertEquals(DeviceActionStatus.BUDGET_EXHAUSTED, resumed.state(action.logicalActionId)!!.status)
        assertDenied("ACTION_TERMINAL") {
            resumed.beginInvocation(dispatch(resumed, action.logicalActionId, DeviceActionStepKind.ACTION, "call-3", "inv-3"))
        }
    }

    @Test
    fun restart_before_execution_preserves_the_ready_action_and_its_budget() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        val restored = afterRestart.state(action.logicalActionId)!!

        assertEquals(action.logicalActionId, restored.logicalActionId)
        assertEquals(DeviceActionStatus.READY, restored.status)
        assertEquals(0, restored.logicalActionAttempts)
        assertEquals(0, restored.recoverySteps)
        afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        assertEquals(1, afterRestart.state(action.logicalActionId)!!.logicalActionAttempts)
    }

    @Test
    fun registered_candidate_decision_and_version_survive_restart_before_execution() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        val decision = dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION,
            "call-before-restart", "inv-before-restart", candidateId = "tap_settings",
            tool = "android.tap", canonicalArgs = args("text" to "Settings"))
        val preparedVersion = decision.expectedStateVersion

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        val restored = afterRestart.state(action.logicalActionId)!!
        assertEquals(action.logicalActionId, restored.logicalActionId)
        assertEquals(preparedVersion, restored.version)
        assertEquals(decision.candidateSetHash, restored.pendingCandidateSet!!.candidateSetHash)
        assertEquals(0, restored.logicalActionAttempts)
        assertEquals(0, restored.recoverySteps)

        val admitted = afterRestart.beginInvocation(decision)
        assertEquals(1, admitted.logicalActionAttempts)
        assertEquals(1, admitted.toolInvocations)
    }

    @Test
    fun dispatch_context_carries_state_version_and_canonical_argument_digest() {
        val owner = lifecycle()
        val action = start(owner)
        val canonicalArgs = args("text" to "Settings")
        val dispatch = dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION,
            "call-context", "inv-context", canonicalArgs = canonicalArgs)
        val context = dispatch.toDispatchContext()
        val json = Json { encodeDefaults = true }.encodeToString(context)
        val restored = Json.decodeFromString(
            com.aura.companion.data.remote.DeviceActionDispatchContext.serializer(), json
        )

        assertEquals(action.logicalActionId, restored.logicalActionId)
        assertEquals(action.logicalRunId, restored.logicalRunId)
        assertEquals(dispatch.expectedStateVersion, restored.expectedStateVersion)
        assertEquals(dispatch.candidateSetHash, restored.candidateSetHash)
        assertEquals(dispatch.candidateId, restored.candidateId)
        assertTrue(restored.canonicalArgsSha256.matches(Regex("[0-9a-f]{64}")))
    }

    @Test
    fun restart_after_mutating_invocation_before_result_marks_outcome_unknown_and_blocks_replay() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()

        val restored = afterRestart.state(action.logicalActionId)!!
        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, restored.status)
        assertEquals(1, restored.logicalActionAttempts)
        assertEquals(1, restored.toolInvocations)
        assertDenied("INVOCATION_ALREADY_RECORDED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        }
        assertDenied("OUTCOME_RECONCILIATION_REQUIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"))
        }
    }

    @Test
    fun persisted_in_flight_action_is_recovered_as_unknown_by_a_separate_jvm() {
        val stateFile = temporaryFolder.root.resolve("process-boundary-state.json")
        val beforeRestart = DeviceActionLifecycle(FileDeviceActionStateStore(stateFile))
        val action = beforeRestart.startAction(
            logicalRunId = "process-boundary-run",
            limits = DeviceActionLimits(2, 2, 4, 8),
        )
        beforeRestart.beginInvocation(dispatch(beforeRestart, action.logicalActionId,
            DeviceActionStepKind.ACTION, "process-boundary-call", "process-boundary-invocation"))

        val classpathEntries = listOf(
            DeviceActionLifecycleProcessProbe::class.java,
            DeviceActionLifecycle::class.java,
            DeviceActionLifecycleTest::class.java,
            Json::class.java,
            kotlinx.serialization.KSerializer::class.java,
            kotlin.Unit::class.java,
        ).mapNotNull { type -> type.protectionDomain.codeSource?.location?.toURI()?.let(::File)?.path }
        val javaExecutable = File(System.getProperty("java.home"), "bin/java.exe")
            .takeIf(File::exists)
            ?: File(System.getProperty("java.home"), "bin/java")
        val process = ProcessBuilder(
            javaExecutable.absolutePath,
            "-cp",
            classpathEntries.distinct().joinToString(File.pathSeparator),
            DeviceActionLifecycleProcessProbe::class.java.name,
            stateFile.absolutePath,
        ).redirectErrorStream(true).start()

        if (!process.waitFor(10, TimeUnit.SECONDS)) {
            process.destroyForcibly()
            throw AssertionError("child JVM did not finish the restart recovery probe")
        }
        val output = process.inputStream.bufferedReader().use { it.readText() }.trim()

        assertEquals("child JVM output: $output", 0, process.exitValue())
        assertEquals("OUTCOME_UNKNOWN|1|1|OUTCOME_UNKNOWN", output)
    }

    @Test
    fun unknown_mutation_requires_an_observation_and_verifier_before_recovery_can_continue() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe", "inv-observe", tool = "android.get_ui_tree"))
        val stillUnknown = afterRestart.recordResult(result(afterRestart, action.logicalActionId, null, "call-observe", "inv-observe",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-after-restart"))
        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, stillUnknown.status)
        assertTrue(stillUnknown.outcomeReconciliationRequired)
        assertDenied("OUTCOME_RECONCILIATION_REQUIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"))
        }

        val reconciled = afterRestart.recordVerification(
            action.logicalActionId, "inv-1", DeviceActionVerification.NOT_VERIFIED, "obs-after-restart"
        )
        assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, reconciled.status)
        assertFalse(reconciled.outcomeReconciliationRequired)
        assertTrue(afterRestart.recoverySelectionAllowed(action.logicalActionId))
        try {
            afterRestart.recordResult(result(afterRestart, action.logicalActionId, null, "call-1", "inv-1",
                DeviceActionOutcome.EXECUTION_SUCCEEDED))
            throw AssertionError("a late report overwrote an already reconciled lifecycle")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("already exists"))
        }
    }

    @Test
    fun observation_and_external_verifier_can_reconcile_unknown_mutation_as_success() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId,
            DeviceActionStepKind.ACTION, "call-send", "inv-send", tool = "android.send_message"))
        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, afterRestart.state(action.logicalActionId)!!.status)

        afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId,
            DeviceActionStepKind.OBSERVATION, "call-observe-send", "inv-observe-send",
            tool = "android.get_ui_tree"))
        afterRestart.recordResult(result(afterRestart, action.logicalActionId, null, "call-observe-send",
            "inv-observe-send", DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-send-found"))
        val verified = afterRestart.recordVerification(
            action.logicalActionId, "inv-send", DeviceActionVerification.VERIFIED, "obs-send-found"
        )

        assertEquals(DeviceActionStatus.SUCCEEDED, verified.status)
        assertEquals(DeviceActionOutcome.EXECUTION_SUCCEEDED, verified.invocations.first().outcome)
        assertEquals(DeviceActionVerification.VERIFIED, verified.verificationStatus)
        assertEquals("obs-send-found", verified.invocations.first().observationId)
        assertDenied("ACTION_TERMINAL") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId,
                DeviceActionStepKind.ACTION, "call-send-again", "inv-send-again", tool = "android.send_message"))
        }
    }

    @Test
    fun ambiguous_observation_keeps_unknown_action_fail_closed_without_mutation_replay() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId,
            DeviceActionStepKind.ACTION, "call-send", "inv-send", tool = "android.send_message"))
        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId,
            DeviceActionStepKind.OBSERVATION, "call-observe-ambiguous", "inv-observe-ambiguous",
            tool = "android.get_ui_tree"))
        afterRestart.recordResult(result(afterRestart, action.logicalActionId, null,
            "call-observe-ambiguous", "inv-observe-ambiguous",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-ambiguous"))
        val unresolved = afterRestart.recordVerification(
            action.logicalActionId, "inv-send", DeviceActionVerification.UNKNOWN, "obs-ambiguous"
        )

        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, unresolved.status)
        assertTrue(unresolved.outcomeReconciliationRequired)
        assertEquals(DeviceActionOutcome.OUTCOME_UNKNOWN, unresolved.invocations.first().outcome)
        assertDenied("OUTCOME_RECONCILIATION_REQUIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId,
                DeviceActionStepKind.ACTION, "call-send-replay", "inv-send-replay", tool = "android.send_message"))
        }
        assertDenied("OUTCOME_RECONCILIATION_REQUIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId,
                DeviceActionStepKind.RECOVERY, "call-recovery", "inv-recovery", "recovery-1",
                tool = "android.refresh_ui"))
        }
    }

    @Test
    fun fake_agentjev_recovery_trajectory_keeps_one_action_and_executes_only_through_fake_executor() {
        val owner = DeviceActionLifecycle(
            store = store(),
            idFactory = { "action_001" },
            clock = { now },
        )
        val action = owner.startAction(
            logicalRunId = "run-recovery",
            limits = DeviceActionLimits(2, 2, 3, 8),
        )
        val selector = FakeCandidateSelector()
        val executor = FakeActionExecutor(owner)

        fun candidateSet(vararg candidates: DeviceActionCandidate) =
            DeviceActionCandidateSet.create(candidates.toList())

        fun dispatchSelected(
            set: DeviceActionCandidateSet,
            candidateId: String,
            kind: DeviceActionStepKind,
            callId: String,
            invocationId: String,
            recoveryStepId: String? = null,
        ): DeviceActionDispatch {
            val state = owner.state(action.logicalActionId)!!
            val binding = owner.registerCandidateSet(
                logicalActionId = action.logicalActionId,
                expectedStateVersion = state.version,
                stepKind = kind,
                recoveryStepId = recoveryStepId,
                candidateSet = set,
            )
            val selected = selector.select(set, candidateId)
            val beforeExecution = executor.executed.size
            assertEquals(beforeExecution, executor.executed.size)
            return DeviceActionDispatch(
                logicalRunId = action.logicalRunId,
                logicalActionId = action.logicalActionId,
                kind = kind,
                toolCallId = callId,
                invocationId = invocationId,
                recoveryStepId = recoveryStepId,
                candidateSetHash = binding.candidateSetHash,
                candidateId = selected.candidateId,
                tool = selected.tool,
                expectedStateVersion = binding.preparedStateVersion,
                canonicalArgs = selected.canonicalArgs,
            )
        }

        val tapArgs = args("text" to "Settings")
        val initialSet = candidateSet(
            DeviceActionCandidate("tap_settings", "android.tap", tapArgs),
            DeviceActionCandidate("abort", "aura.abort", JsonObject(emptyMap())),
        )
        val firstTap = dispatchSelected(initialSet, "tap_settings", DeviceActionStepKind.ACTION,
            "call-tap-1", "inv-tap-1")
        assertTrue(executor.executed.isEmpty()) // selecting a candidate did not execute it
        val firstResult = executor.execute(firstTap, DeviceActionOutcome.NODE_NOT_FOUND)
        assertEquals("action_001", firstResult.logicalActionId)
        assertEquals(1, firstResult.logicalActionAttempts)
        assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, firstResult.status)

        val recoverySet = candidateSet(
            DeviceActionCandidate("refresh_ui", "android.refresh_ui", JsonObject(emptyMap())),
            DeviceActionCandidate("search_ui", "android.search_ui", args("query" to "Settings")),
            DeviceActionCandidate("abort", "aura.abort", JsonObject(emptyMap())),
        )
        val refresh = dispatchSelected(recoverySet, "refresh_ui", DeviceActionStepKind.RECOVERY,
            "call-refresh", "inv-refresh", "recovery-1")
        assertEquals(1, owner.state("action_001")!!.logicalActionAttempts)
        assertEquals(0, owner.state("action_001")!!.recoverySteps)
        val afterRefresh = executor.execute(refresh, DeviceActionOutcome.EXECUTION_SUCCEEDED)
        assertEquals("action_001", afterRefresh.logicalActionId)
        assertEquals("recovery-1", afterRefresh.invocations.last().recoveryStepId)
        assertEquals(1, afterRefresh.recoverySteps)

        val search = dispatchSelected(recoverySet, "search_ui", DeviceActionStepKind.RECOVERY,
            "call-search", "inv-search", "recovery-2")
        val afterSearch = executor.execute(search, DeviceActionOutcome.EXECUTION_SUCCEEDED)
        assertEquals("action_001", afterSearch.logicalActionId)
        assertEquals("recovery-2", afterSearch.invocations.last().recoveryStepId)
        assertEquals(2, afterSearch.recoverySteps)
        assertEquals(1, afterSearch.logicalActionAttempts)

        val retryTap = dispatchSelected(initialSet, "tap_settings", DeviceActionStepKind.ACTION,
            "call-tap-2", "inv-tap-2")
        val awaitingVerification = executor.execute(retryTap, DeviceActionOutcome.EXECUTION_SUCCEEDED)
        assertEquals("action_001", awaitingVerification.logicalActionId)
        assertEquals(2, awaitingVerification.logicalActionAttempts)
        assertEquals(2, awaitingVerification.recoverySteps)

        val observationSet = candidateSet(
            DeviceActionCandidate("observe_settings", "android.get_ui_tree", JsonObject(emptyMap()))
        )
        val observation = dispatchSelected(observationSet, "observe_settings", DeviceActionStepKind.OBSERVATION,
            "call-observe-final", "inv-observe-final")
        executor.execute(observation, DeviceActionOutcome.OBSERVATION_COMPLETED, "obs-settings-visible")
        val verified = owner.recordVerification(
            "action_001", "inv-tap-2", DeviceActionVerification.VERIFIED, "obs-settings-visible"
        )

        assertEquals(DeviceActionStatus.SUCCEEDED, verified.status)
        assertEquals("action_001", verified.logicalActionId)
        assertEquals(2, verified.logicalActionAttempts)
        assertEquals(2, verified.recoverySteps)
        assertEquals(5, verified.toolInvocations)
        assertEquals(listOf(null, "recovery-1", "recovery-2", null, null),
            verified.invocations.map { it.recoveryStepId })
        assertEquals(DeviceActionVerification.VERIFIED, verified.verificationStatus)
        assertTrue(verified.status in setOf(
            DeviceActionStatus.SUCCEEDED,
            DeviceActionStatus.FAILED,
            DeviceActionStatus.CANCELLED,
            DeviceActionStatus.EXPIRED,
            DeviceActionStatus.BUDGET_EXHAUSTED,
            DeviceActionStatus.STALE,
        ))
    }

    @Test
    fun observation_result_without_an_observation_identity_is_rejected() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe", "inv-observe", tool = "android.get_ui_tree"))

        try {
            owner.recordResult(result(owner, action.logicalActionId, null, "call-observe", "inv-observe",
                DeviceActionOutcome.OBSERVATION_COMPLETED))
            throw AssertionError("an observation result without an observation ID was accepted")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("observation result identity"))
        }
        assertEquals(DeviceActionStatus.IN_FLIGHT, owner.state(action.logicalActionId)!!.status)
    }

    @Test
    fun unknown_verification_can_be_resolved_by_a_later_observation_verdict() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.EXECUTION_SUCCEEDED))

        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe-unknown", "inv-observe-unknown", tool = "android.get_ui_tree"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-observe-unknown", "inv-observe-unknown",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-unknown"))
        val firstVerdict = owner.recordVerification(
            action.logicalActionId, "inv-1", DeviceActionVerification.UNKNOWN, "obs-unknown"
        )
        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, firstVerdict.status)

        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe", "inv-observe", tool = "android.get_ui_tree"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-observe", "inv-observe",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-final"))
        val finalVerdict = owner.recordVerification(
            action.logicalActionId, "inv-1", DeviceActionVerification.VERIFIED, "obs-final"
        )
        assertEquals(DeviceActionStatus.SUCCEEDED, finalVerdict.status)
        assertEquals(DeviceActionVerification.VERIFIED, finalVerdict.verificationStatus)
    }

    @Test
    fun verifier_must_reference_observation_recorded_for_the_same_action() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.EXECUTION_SUCCEEDED))

        try {
            owner.recordVerification(action.logicalActionId, "inv-1", DeviceActionVerification.VERIFIED,
                "forged-observation")
            throw AssertionError("verification accepted an unrecorded observation identity")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("observation identity"))
        }
        assertEquals(DeviceActionStatus.AWAITING_VERIFICATION, owner.state(action.logicalActionId)!!.status)

        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe-old", "inv-observe-old", tool = "android.get_ui_tree"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-observe-old", "inv-observe-old",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-old"))
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe-new", "inv-observe-new", tool = "android.get_ui_tree"))
        owner.recordResult(result(owner, action.logicalActionId, null, "call-observe-new", "inv-observe-new",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-verified"))
        try {
            owner.recordVerification(action.logicalActionId, "inv-1", DeviceActionVerification.VERIFIED, "obs-old")
            throw AssertionError("verification accepted stale observation evidence")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("latest recorded evidence"))
        }
        val verified = owner.recordVerification(
            action.logicalActionId, "inv-1", DeviceActionVerification.VERIFIED, "obs-verified"
        )

        assertEquals(DeviceActionStatus.SUCCEEDED, verified.status)
        assertEquals("obs-verified", verified.lastVerificationObservationId)
    }

    @Test
    fun restart_after_result_before_verification_preserves_pending_verification() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        firstProcess.recordResult(result(firstProcess, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.EXECUTION_SUCCEEDED, observationId = "obs-1"))

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        val restored = afterRestart.state(action.logicalActionId)!!
        assertEquals(DeviceActionStatus.AWAITING_VERIFICATION, restored.status)
        assertEquals(DeviceActionVerification.PENDING, restored.verificationStatus)
        assertDenied("VERIFICATION_REQUIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"))
        }

        val verified = afterRestart.recordVerification(
            action.logicalActionId, "inv-1", DeviceActionVerification.VERIFIED, "obs-1"
        )
        assertEquals(DeviceActionStatus.SUCCEEDED, verified.status)
        assertEquals(DeviceActionVerification.VERIFIED, verified.verificationStatus)
    }

    @Test
    fun restart_during_recovery_keeps_the_same_action_and_does_not_replay_recovery() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        firstProcess.recordResult(result(firstProcess, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.RETRYABLE_FAILURE))
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.RECOVERY,
            "call-r1", "inv-r1", "recovery-1", "android.refresh_ui"))

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        val restored = afterRestart.state(action.logicalActionId)!!

        assertEquals(action.logicalActionId, restored.logicalActionId)
        assertEquals(1, restored.recoverySteps)
        assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, restored.status)
        assertDenied("INVOCATION_ALREADY_RECORDED") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.RECOVERY,
                "call-r1", "inv-r1", "recovery-1", "android.refresh_ui"))
        }
    }

    @Test
    fun exhausted_action_budget_is_terminal_and_survives_restart() {
        val firstProcess = lifecycle()
        val action = start(firstProcess, DeviceActionLimits(1, 0, 1, 2))
        firstProcess.beginInvocation(dispatch(firstProcess, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        val exhausted = firstProcess.recordResult(result(firstProcess, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.RETRYABLE_FAILURE))
        assertEquals(DeviceActionStatus.BUDGET_EXHAUSTED, exhausted.status)

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        assertEquals(DeviceActionStatus.BUDGET_EXHAUSTED, afterRestart.state(action.logicalActionId)!!.status)
        assertDenied("ACTION_TERMINAL") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-2", "inv-2"))
        }
    }

    @Test
    fun unrelated_or_stale_result_cannot_consume_another_actions_budget() {
        val owner = lifecycle()
        val actionA = start(owner)
        val actionB = start(owner)
        owner.beginInvocation(dispatch(owner, actionA.logicalActionId, DeviceActionStepKind.ACTION, "call-a", "inv-a"))

        try {
            owner.recordResult(result(owner, actionB.logicalActionId, null, "call-a", "inv-a",
                DeviceActionOutcome.RETRYABLE_FAILURE))
            throw AssertionError("an unrelated result was accepted")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("action identity"))
        }

        assertEquals(0, owner.state(actionB.logicalActionId)!!.logicalActionAttempts)
        assertEquals(DeviceActionStatus.IN_FLIGHT, owner.state(actionA.logicalActionId)!!.status)
    }

    @Test
    fun stale_candidate_identity_and_duplicate_result_do_not_change_the_budget_twice() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))

        try {
            owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
                DeviceActionOutcome.RETRYABLE_FAILURE, candidateSetHashOverride = "stale-set"))
            throw AssertionError("a result for a stale candidate set was accepted")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("candidate identity"))
        }
        assertEquals(1, owner.state(action.logicalActionId)!!.logicalActionAttempts)
        assertEquals(DeviceActionStatus.IN_FLIGHT, owner.state(action.logicalActionId)!!.status)

        val accepted = owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.RETRYABLE_FAILURE))
        val duplicate = owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.RETRYABLE_FAILURE))
        assertEquals(accepted.version, duplicate.version)
        assertEquals(1, duplicate.logicalActionAttempts)
    }

    @Test
    fun result_with_changed_canonical_arguments_is_rejected() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        val before = owner.state(action.logicalActionId)!!

        assertStaleResult {
            owner.recordResult(
                result(owner, action.logicalActionId, null, "call-1", "inv-1", DeviceActionOutcome.EXECUTION_SUCCEEDED)
                    .copy(canonicalArgsSha256 = "0".repeat(64))
            )
        }
        assertEquals(before, owner.state(action.logicalActionId))
    }

    @Test
    fun observation_and_provider_retries_do_not_consume_action_or_recovery_attempts() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        var fakeProviderRetries = 0
        repeat(2) { fakeProviderRetries++ }
        owner.recordResult(result(owner, action.logicalActionId, null, "call-1", "inv-1",
            DeviceActionOutcome.RETRYABLE_FAILURE))

        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.OBSERVATION,
            "call-observe", "inv-observe", tool = "android.get_ui_tree"))
        val afterObservation = owner.recordResult(result(owner, action.logicalActionId, null, "call-observe", "inv-observe",
            DeviceActionOutcome.OBSERVATION_COMPLETED, observationId = "obs-1"))

        assertEquals(1, afterObservation.logicalActionAttempts)
        assertEquals(0, afterObservation.recoverySteps)
        assertEquals(1, afterObservation.observationCount)
        assertEquals(2, afterObservation.toolInvocations)
        assertEquals(2, fakeProviderRetries)

        // A fake executor may perform two transport retries inside inv-1;
        // the lifecycle sees one tool invocation and remains unaware of that
        // lower-level retry identity/counter.
        assertEquals(2, afterObservation.invocations.size)
        assertEquals(1, afterObservation.invocations.first().logicalActionAttempt)
    }

    @Test
    fun a_lifecycle_snapshot_round_trips_inside_the_tool_result_contract() {
        val owner = lifecycle()
        val action = start(owner)
        owner.beginInvocation(dispatch(owner, action.logicalActionId, DeviceActionStepKind.ACTION, "call-1", "inv-1"))
        val snapshot = owner.state(action.logicalActionId)!!.toSnapshot()
        val report = ToolResultReport(
            toolCallId = "call-1",
            tool = "android.tap",
            ok = false,
            actionLifecycle = snapshot,
        )

        val wire = Json { encodeDefaults = true; ignoreUnknownKeys = true }
        val encoded = wire.encodeToString(ToolResultReport.serializer(), report)
        val decoded = wire.decodeFromString(ToolResultReport.serializer(), encoded)

        assertEquals(snapshot.logicalActionId, decoded.actionLifecycle?.logicalActionId)
        assertEquals(snapshot.recoveryBudgetRemaining, decoded.actionLifecycle?.recoveryBudgetRemaining)
        assertEquals(snapshot.candidateSetHash, decoded.actionLifecycle?.candidateSetHash)
        assertEquals(snapshot.candidateId, decoded.actionLifecycle?.candidateId)
        assertEquals(snapshot.canonicalArgsSha256, decoded.actionLifecycle?.canonicalArgsSha256)
        assertEquals(snapshot.stateVersion, decoded.actionLifecycle?.stateVersion)
        assertEquals("call-1", decoded.toolCallId)
        assertNull(decoded.observationId)
    }

    @Test
    fun cancellation_and_deadline_are_durable_terminal_constraints() {
        val owner = lifecycle()
        val action = start(owner)
        val cancelled = owner.cancel(action.logicalActionId, "owner cancelled")
        assertTrue(cancelled.cancelled)

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        assertEquals(DeviceActionStatus.CANCELLED, afterRestart.state(action.logicalActionId)!!.status)
        assertDenied("ACTION_TERMINAL") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-c", "inv-c"))
        }

        val cancelledInFlightAction = start(afterRestart)
        afterRestart.beginInvocation(dispatch(afterRestart, cancelledInFlightAction.logicalActionId,
            DeviceActionStepKind.ACTION, "call-in-flight", "inv-in-flight"))
        val cancelledInFlight = afterRestart.cancel(cancelledInFlightAction.logicalActionId, "owner cancelled in flight")
        assertEquals(DeviceActionStatus.CANCELLED, cancelledInFlight.status)
        assertTrue(cancelledInFlight.outcomeReconciliationRequired)
        assertEquals(DeviceActionInvocationStatus.OUTCOME_UNKNOWN,
            cancelledInFlight.invocations.last().status)

        val afterCancellationRestart = lifecycle()
        afterCancellationRestart.onProcessRestart()
        assertEquals(DeviceActionStatus.CANCELLED,
            afterCancellationRestart.state(cancelledInFlightAction.logicalActionId)!!.status)
        assertTrue(afterCancellationRestart.state(cancelledInFlightAction.logicalActionId)!!
            .outcomeReconciliationRequired)
        assertDenied("ACTION_TERMINAL") {
            afterCancellationRestart.beginInvocation(dispatch(afterCancellationRestart, cancelledInFlightAction.logicalActionId,
                DeviceActionStepKind.ACTION, "call-after-cancel", "inv-after-cancel"))
        }

        val expiring = start(afterRestart, DeviceActionLimits(2, 2, 2, 5, deadlineEpochMs = now + 1))
        now += 2
        assertDenied("ACTION_DEADLINE_EXPIRED") {
            afterRestart.beginInvocation(dispatch(afterRestart, expiring.logicalActionId, DeviceActionStepKind.ACTION, "call-e", "inv-e"))
        }
        assertEquals(DeviceActionStatus.EXPIRED, afterRestart.state(expiring.logicalActionId)!!.status)
    }

    @Test
    fun corrupt_persisted_action_state_fails_closed_instead_of_resetting_budget() {
        val file = temporaryFolder.root.resolve("corrupt-action-state.json")
        file.writeText("{not valid action state")

        try {
            FileDeviceActionStateStore(file).all()
            throw AssertionError("corrupt persistent state was treated as an empty store")
        } catch (expected: IllegalStateException) {
            assertTrue(expected.message.orEmpty().contains("refusing to reset"))
        }
    }

    @Test
    fun incompatible_persisted_state_schema_fails_closed_instead_of_creating_an_empty_store() {
        val file = temporaryFolder.root.resolve("incompatible-action-state.json")
        file.writeText("""{"schemaVersion":1,"actions":[]}""")

        try {
            FileDeviceActionStateStore(file).all()
            throw AssertionError("an incompatible lifecycle schema was treated as an empty store")
        } catch (expected: IllegalStateException) {
            assertTrue(expected.message.orEmpty().contains("refusing to reset"))
        }
    }

    @Test
    fun missing_snapshot_after_prior_persistence_fails_closed_instead_of_resetting_budget() {
        val file = temporaryFolder.root.resolve("missing-action-state.json")
        val owner = lifecycle(FileDeviceActionStateStore(file))
        start(owner)
        assertTrue(file.exists())
        assertTrue(file.delete())

        try {
            FileDeviceActionStateStore(file).all()
            throw AssertionError("a missing previously initialized store was treated as empty")
        } catch (expected: IllegalStateException) {
            assertTrue(expected.message.orEmpty().contains("refusing to reset lifecycle budgets"))
        }
    }

    @Test
    fun valid_json_with_a_budget_counter_mismatch_fails_closed_on_restart() {
        val file = temporaryFolder.root.resolve("tampered-action-state.json")
        val owner = lifecycle(FileDeviceActionStateStore(file))
        start(owner)

        val stored = file.readText()
        val tampered = stored.replace("\"logical_action_attempts\":0", "\"logical_action_attempts\":1")
        assertNotEquals(stored, tampered)
        file.writeText(tampered)

        try {
            FileDeviceActionStateStore(file).all()
            throw AssertionError("a budget counter inconsistent with invocation history was accepted")
        } catch (expected: IllegalStateException) {
            assertTrue(expected.message.orEmpty().contains("refusing to reset"))
        }
    }

    @Test
    fun decision_layer_abstention_can_terminate_the_action_without_a_dispatch() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        val stopped = firstProcess.abort(action.logicalActionId, "AgentJev abstained")
        assertEquals(DeviceActionStatus.FAILED, stopped.status)
        assertEquals("AgentJev abstained", stopped.terminalReason)

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()
        assertEquals(DeviceActionStatus.FAILED, afterRestart.state(action.logicalActionId)!!.status)
        assertDenied("ACTION_TERMINAL") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION, "call-a", "inv-a"))
        }
    }

    @Test
    fun stale_action_state_remains_terminal_after_process_restart() {
        val firstProcess = lifecycle()
        val action = start(firstProcess)
        val stale = firstProcess.markStale(action.logicalActionId, "candidate context expired")

        val afterRestart = lifecycle()
        afterRestart.onProcessRestart()

        assertEquals(DeviceActionStatus.STALE, afterRestart.state(action.logicalActionId)!!.status)
        assertTrue(afterRestart.state(action.logicalActionId)!!.stale)
        assertEquals(stale.terminalReason, afterRestart.state(action.logicalActionId)!!.terminalReason)
        assertDenied("ACTION_TERMINAL") {
            afterRestart.beginInvocation(dispatch(afterRestart, action.logicalActionId, DeviceActionStepKind.ACTION,
                "call-after-stale", "inv-after-stale"))
        }
    }

    @Test
    fun recovery_observation_consumes_recovery_and_observation_budgets_without_resetting_action_attempt() {
        val owner = lifecycle()
        val action = start(owner)
        val tapArgs = args("text" to "Settings")
        val tap = dispatch(
            owner,
            action.logicalActionId,
            DeviceActionStepKind.ACTION,
            "call-tap",
            "inv-tap",
            tool = "android.tap",
            candidateId = "tap_settings",
            canonicalArgs = tapArgs,
        )
        owner.beginInvocation(tap)
        owner.recordResult(result(
            owner,
            action.logicalActionId,
            null,
            "call-tap",
            "inv-tap",
            DeviceActionOutcome.NODE_NOT_FOUND,
        ))

        val beforeRecovery = owner.state(action.logicalActionId)!!
        val recoveryCandidate = DeviceActionCandidate(
            "refresh_ui",
            "android.get_ui_tree",
            JsonObject(emptyMap()),
        )
        val recoverySet = DeviceActionCandidateSet.create(listOf(recoveryCandidate))
        val binding = owner.registerCandidateSet(
            logicalActionId = action.logicalActionId,
            expectedStateVersion = beforeRecovery.version,
            stepKind = DeviceActionStepKind.RECOVERY,
            recoveryStepId = "recovery-1",
            countsAsObservation = true,
            candidateSet = recoverySet,
        )
        val recovery = DeviceActionDispatch(
            logicalRunId = action.logicalRunId,
            logicalActionId = action.logicalActionId,
            kind = DeviceActionStepKind.RECOVERY,
            toolCallId = "call-refresh",
            invocationId = "inv-refresh",
            recoveryStepId = "recovery-1",
            candidateSetHash = binding.candidateSetHash,
            candidateId = recoveryCandidate.candidateId,
            tool = recoveryCandidate.tool,
            expectedStateVersion = binding.preparedStateVersion,
            canonicalArgs = recoveryCandidate.canonicalArgs,
            countsAsObservation = true,
        )
        owner.beginInvocation(recovery)
        val afterRecovery = owner.recordResult(result(
            owner,
            action.logicalActionId,
            "recovery-1",
            "call-refresh",
            "inv-refresh",
            DeviceActionOutcome.EXECUTION_SUCCEEDED,
            observationId = "obs-refresh-1",
        ))

        assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, afterRecovery.status)
        assertEquals(action.logicalActionId, afterRecovery.logicalActionId)
        assertEquals(1, afterRecovery.logicalActionAttempts)
        assertEquals(1, afterRecovery.recoverySteps)
        assertEquals(1, afterRecovery.observationCount)
        assertTrue(afterRecovery.invocations.last().countsAsObservation)
    }

    private fun result(
        owner: DeviceActionLifecycle,
        actionId: String,
        recoveryStepId: String?,
        toolCallId: String,
        invocationId: String,
        outcome: DeviceActionOutcome,
        observationId: String? = null,
        candidateSetHashOverride: String? = null,
        candidateIdOverride: String? = null,
        canonicalArgsHashOverride: String? = null,
    ): DeviceActionResult {
        val state = owner.state(actionId)
        val invocation = state?.invocations?.firstOrNull { it.invocationId == invocationId }
        return DeviceActionResult(
        logicalRunId = state?.logicalRunId ?: "run-1",
        logicalActionId = actionId,
        recoveryStepId = recoveryStepId,
        toolCallId = toolCallId,
        invocationId = invocationId,
        candidateSetHash = candidateSetHashOverride ?: invocation?.candidateSetHash ?: "missing-set",
        candidateId = candidateIdOverride ?: invocation?.candidateId ?: "missing-candidate",
        canonicalArgsSha256 = canonicalArgsHashOverride ?: invocation?.canonicalArgsSha256 ?: "missing-args",
        outcome = outcome,
        observationId = observationId,
    )
    }

    private fun assertDenied(reason: String, operation: () -> Unit) {
        try {
            operation()
            throw AssertionError("expected action dispatch to be denied: $reason")
        } catch (expected: DeviceActionRejectedException) {
            assertEquals(reason, expected.reason)
        }
    }

    private fun assertStale(operation: () -> Unit) {
        try {
            operation()
            throw AssertionError("expected stale Device Action State to reject the operation")
        } catch (expected: StaleDeviceActionStateException) {
            assertTrue(expected.message.orEmpty().contains("stale Device Action State"))
        }
    }

    private fun assertStaleResult(operation: () -> Unit) {
        try {
            operation()
            throw AssertionError("expected stale Device Action result to be rejected")
        } catch (expected: StaleDeviceActionResultException) {
            assertTrue(expected.message.orEmpty().contains("candidate identity"))
        }
    }
}

/** Entry point used only by the child-JVM process-boundary contract test. */
object DeviceActionLifecycleProcessProbe {
    @JvmStatic
    fun main(args: Array<String>) {
        require(args.size == 1)
        val lifecycle = DeviceActionLifecycle(FileDeviceActionStateStore(File(args.single())))
        val restored = lifecycle.onProcessRestart().single()
        println("${restored.status}|${restored.logicalActionAttempts}|${restored.toolInvocations}|${restored.invocations.single().status}")
    }
}
