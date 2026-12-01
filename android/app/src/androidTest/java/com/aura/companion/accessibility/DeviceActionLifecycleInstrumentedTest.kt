package com.aura.companion.accessibility

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.app.UiAutomation
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.util.Log
import android.view.ViewGroup
import android.view.accessibility.AccessibilityManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.aura.companion.AuraApplication
import com.aura.companion.data.remote.DeviceActionCandidateDto
import com.aura.companion.data.remote.DeviceActionStepKind
import com.aura.companion.data.remote.DeviceInvocationDto
import com.aura.companion.data.remote.DevicePollRequestDto
import com.aura.companion.data.remote.DevicePollResponseDto
import com.aura.companion.data.remote.DeviceResultAckDto
import com.aura.companion.data.remote.DeviceResultReportDto
import com.aura.companion.data.remote.DeviceResultSubmissionDto
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import java.util.concurrent.BlockingQueue
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

private val GATE_A_PROTOCOL_JSON = Json {
    encodeDefaults = true
    ignoreUnknownKeys = true
}

/**
 * Android-runtime proof for the production poller, dispatcher, and lifecycle.
 * The only fake world is the Activity in the instrumentation APK: a tap can
 * only increment its local counter. No AuraAccessibilityService is mocked.
 */
@RunWith(AndroidJUnit4::class)
class DeviceActionLifecycleInstrumentedTest {

    @Test
    fun realPollerDispatcherAndLifecycleKeepOneActionThroughRecovery() = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )

        val app = instrumentation.targetContext.applicationContext as AuraApplication
        val container = app.container
        val accessibilityManager = instrumentation.targetContext
            .getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        assertFalse(
            "Gate A runner must disable device polling before the test installs its local endpoint",
            container.settings.current.deviceIntegrationEnabled,
        )
        assertEquals(
            "Gate A runner must isolate external networking before Application startup",
            "enabled",
            InstrumentationRegistry.getArguments().getString("gateA.networkIsolation"),
        )

        var fixtureLaunched = false
        val server = MockWebServer()
        val releaseThroughInvocation = AtomicInteger(-1)
        val nextInvocationIndex = AtomicInteger(0)
        val originalAuraSettings = container.settings.current
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        try {
            val lifecycle = container.deviceActionLifecycle
            val logicalRunId = "run-${UUID.randomUUID()}"
            val logicalActionId = "action-${UUID.randomUUID()}"
            val recoveryStepId = "recovery-${UUID.randomUUID()}"
            val candidateIds = listOf(
                "cand_initial_${UUID.randomUUID()}",
                "cand_recovery_${UUID.randomUUID()}",
                "cand_rejected_${UUID.randomUUID()}",
                "cand_stale_${UUID.randomUUID()}",
                "cand_retry_${UUID.randomUUID()}",
                "cand_terminal_${UUID.randomUUID()}",
            )
            val generatedCallIds = mutableListOf<String>()
            val generatedInvocationIds = mutableListOf<String>()
            val generatedArgsDigests = mutableListOf<String>()
            val reports: BlockingQueue<DeviceResultReportDto> = LinkedBlockingQueue()
            val protocolError = AtomicReference<Throwable?>(null)
            val pollCount = AtomicInteger()

            fun invocation(
                kind: DeviceActionStepKind,
                candidateId: String,
                tool: String,
                candidateArgs: JsonObject,
                actualArgs: JsonObject = candidateArgs,
                recoveryId: String? = null,
                countsAsObservation: Boolean = false,
                expectedStateVersionOverride: Long? = null,
            ): DeviceInvocationDto {
                val stateVersion = lifecycle.state(logicalActionId)?.version ?: 0L
                val candidate = DeviceActionCandidate(candidateId, tool, candidateArgs)
                val candidateSet = DeviceActionCandidateSet.create(listOf(candidate))
                val toolCallId = "call-${UUID.randomUUID()}"
                val invocationId = "inv-${UUID.randomUUID()}"
                generatedCallIds += toolCallId
                generatedInvocationIds += invocationId

                val dispatch = DeviceActionDispatch(
                    logicalRunId = logicalRunId,
                    logicalActionId = logicalActionId,
                    kind = kind,
                    toolCallId = toolCallId,
                    invocationId = invocationId,
                    recoveryStepId = recoveryId,
                    candidateSetHash = candidateSet.candidateSetHash,
                    candidateId = candidateId,
                    tool = tool,
                    expectedStateVersion = expectedStateVersionOverride ?: stateVersion,
                    canonicalArgs = candidateArgs,
                    countsAsObservation = countsAsObservation,
                )
                val actionContext = dispatch.toDispatchContext().copy(
                    candidates = candidateSet.candidates.map {
                        DeviceActionCandidateDto(
                            candidateId = it.candidateId,
                            tool = it.tool,
                            canonicalArgs = it.canonicalArgs,
                        )
                    },
                )
                generatedArgsDigests += actionContext.canonicalArgsSha256
                return DeviceInvocationDto(
                    invocationId = invocationId,
                    runId = logicalRunId,
                    toolCallId = toolCallId,
                    tool = tool,
                    arguments = actualArgs,
                    actionContext = actionContext,
                )
            }

            val initial = invocation(
                kind = DeviceActionStepKind.ACTION,
                candidateId = candidateIds[0],
                tool = "android.tap",
                candidateArgs = textArgs("no such AURA target"),
            )

            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse {
                    return try {
                        when (request.requestUrl?.encodedPath) {
                            "/api/device/poll" -> {
                                val index = nextInvocationIndex.get()
                                val next = if (index > releaseThroughInvocation.get()) {
                                    null
                                } else {
                                    nextInvocationIndex.incrementAndGet()
                                    pollCount.incrementAndGet()
                                    when (index) {
                                    0 -> initial
                                    1 -> {
                                        val state = lifecycle.state(logicalActionId)
                                            ?: error("initial dispatch did not create lifecycle state")
                                        check(state.status == DeviceActionStatus.RECOVERY_ALLOWED) {
                                            "recovery dispatch reached transport before lifecycle allowed it"
                                        }
                                        invocation(
                                            kind = DeviceActionStepKind.RECOVERY,
                                            candidateId = candidateIds[1],
                                            tool = "android.get_ui_tree",
                                            candidateArgs = JsonObject(emptyMap()),
                                            recoveryId = recoveryStepId,
                                            countsAsObservation = true,
                                        )
                                    }
                                    2 -> {
                                        val state = lifecycle.state(logicalActionId)
                                            ?: error("recovery lost the logical action")
                                        check(state.status == DeviceActionStatus.RECOVERY_ALLOWED)
                                        check(state.recoverySteps == 1)
                                        invocation(
                                            kind = DeviceActionStepKind.ACTION,
                                            candidateId = candidateIds[2],
                                            tool = "android.tap",
                                            candidateArgs = textArgs(GateAFixtureActivity.TARGET_TEXT),
                                            actualArgs = textArgs("changed after candidate preparation"),
                                        )
                                    }
                                    3 -> {
                                        val state = lifecycle.state(logicalActionId)
                                            ?: error("stale candidate decision lost the logical action")
                                        invocation(
                                            kind = DeviceActionStepKind.ACTION,
                                            candidateId = candidateIds[3],
                                            tool = "android.tap",
                                            candidateArgs = textArgs(GateAFixtureActivity.TARGET_TEXT),
                                            expectedStateVersionOverride = state.version - 1,
                                        )
                                    }
                                    4 -> {
                                        val state = lifecycle.state(logicalActionId)
                                            ?: error("stale decision removed the logical action")
                                        check(state.status == DeviceActionStatus.RECOVERY_ALLOWED)
                                        check(state.logicalActionAttempts == 1)
                                        invocation(
                                            kind = DeviceActionStepKind.ACTION,
                                            candidateId = candidateIds[4],
                                            tool = "android.tap",
                                            candidateArgs = textArgs(GateAFixtureActivity.TARGET_TEXT),
                                        )
                                    }
                                    5 -> {
                                        val state = lifecycle.state(logicalActionId)
                                            ?: error("verified action state is missing")
                                        check(state.status == DeviceActionStatus.SUCCEEDED)
                                        invocation(
                                            kind = DeviceActionStepKind.ACTION,
                                            candidateId = candidateIds[5],
                                            tool = "android.tap",
                                            candidateArgs = textArgs(GateAFixtureActivity.TARGET_TEXT),
                                        )
                                    }
                                    else -> null
                                    }
                                }
                                val response = DevicePollResponseDto(next?.let(::listOf).orEmpty())
                                jsonResponse(GATE_A_PROTOCOL_JSON.encodeToString(response))
                            }

                            "/api/device/results" -> {
                                val body = request.body.readUtf8()
                                val submission = GATE_A_PROTOCOL_JSON.decodeFromString<DeviceResultSubmissionDto>(body)
                                submission.reports.forEach { reports.put(it) }
                                jsonResponse(
                                    GATE_A_PROTOCOL_JSON.encodeToString(
                                        DeviceResultAckDto(accepted = submission.reports.size),
                                    ),
                                )
                            }

                            else -> MockResponse().setResponseCode(404)
                        }
                    } catch (error: Throwable) {
                        protocolError.compareAndSet(null, error)
                        MockResponse().setResponseCode(500).setBody("instrumentation fixture error")
                    }
                }
            }
            server.start()
            container.settings.setConnection(server.url("/").toString(), "gate-a-local-test-token")
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(
                context = instrumentation.targetContext,
                accessibilityManager = accessibilityManager,
            ).also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, instrumentation.targetContext, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)
            Log.i(GATE_A_TEST_TAG, "Android enabled Aura AccessibilityService id=${settingsSnapshot.serviceId}")

            val fixtureIntent = Intent().setClassName(
                instrumentation.context.packageName,
                GateAFixtureActivity::class.java.name,
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            instrumentation.context.startActivity(fixtureIntent)
            fixtureLaunched = true
            awaitFixtureReady(uiAutomation)
            assertTrue("fixture starts with its test-only counter at zero", fixtureTextVisible(uiAutomation, "clicks=0"))
            val received = mutableListOf<DeviceResultReportDto>()
            suspend fun releaseAndReceive(index: Int): DeviceResultReportDto {
                releaseThroughInvocation.set(index)
                val report = withTimeout(12_000L) {
                    while (true) {
                        reports.poll(100, TimeUnit.MILLISECONDS)?.let { return@withTimeout it }
                        delay(25L)
                    }
                    @Suppress("UNREACHABLE_CODE")
                    error("timed out waiting for Android result ${index + 1}")
                }
                received += report
                return report
            }

            val first = releaseAndReceive(0)

            protocolError.get()?.let { throw AssertionError("local invocation protocol failed", it) }
            assertEquals(1, pollCount.get())
            assertNotEquals(logicalActionId, generatedCallIds.first())
            assertNotEquals(logicalActionId, generatedInvocationIds.first())

            assertFalse(first.ok)
            assertEquals("NODE_NOT_FOUND", first.error?.get("code")?.jsonPrimitive?.content)
            assertEquals(logicalActionId, first.actionLifecycle?.logicalActionId)
            assertEquals(DeviceActionStatus.RECOVERY_ALLOWED.name, first.actionLifecycle?.status)
            assertEquals(generatedCallIds[0], first.actionLifecycle?.toolCallId)
            assertEquals(generatedInvocationIds[0], first.actionLifecycle?.invocationId)
            assertEquals(candidateIds[0], first.actionLifecycle?.candidateId)
            assertEquals(
                generatedArgsDigests[0],
                first.actionLifecycle?.canonicalArgsSha256,
            )
            assertTrue("NODE_NOT_FOUND must not click the fixture", fixtureTextVisible(uiAutomation, "clicks=0"))

            val recovery = releaseAndReceive(1)
            assertTrue(recovery.ok)
            assertEquals(logicalActionId, recovery.actionLifecycle?.logicalActionId)
            assertEquals(recoveryStepId, recovery.actionLifecycle?.recoveryStepId)
            assertEquals(generatedCallIds[1], recovery.actionLifecycle?.toolCallId)
            assertEquals(generatedInvocationIds[1], recovery.actionLifecycle?.invocationId)
            assertNotEquals(first.actionLifecycle?.recoveryStepId, recovery.actionLifecycle?.recoveryStepId)
            assertEquals(candidateIds[1], recovery.actionLifecycle?.candidateId)
            assertEquals(1, recovery.actionLifecycle?.recoverySteps)
            assertEquals(1, recovery.actionLifecycle?.recoveryBudgetRemaining)
            assertEquals(DeviceActionStatus.RECOVERY_ALLOWED.name, recovery.actionLifecycle?.status)

            val rejectedDrift = releaseAndReceive(2)
            assertFalse(rejectedDrift.ok)
            assertEquals("CANDIDATE_ARGUMENTS_MISMATCH", rejectedDrift.error?.get("code")?.jsonPrimitive?.content)
            assertEquals(logicalActionId, rejectedDrift.actionLifecycle?.logicalActionId)
            assertEquals(1, rejectedDrift.actionLifecycle?.logicalActionAttempts)
            assertTrue(
                "rejected argument drift must not click the fixture; visible text=${fixtureVisibleTexts(uiAutomation)}",
                fixtureTextVisible(uiAutomation, "clicks=0"),
            )

            val staleVersion = releaseAndReceive(3)
            assertFalse(staleVersion.ok)
            assertEquals("STALE_ACTION_STATE", staleVersion.error?.get("code")?.jsonPrimitive?.content)
            assertEquals(logicalActionId, staleVersion.actionLifecycle?.logicalActionId)
            assertTrue(
                "stale lifecycle state must not click the fixture; visible text=${fixtureVisibleTexts(uiAutomation)}",
                fixtureTextVisible(uiAutomation, "clicks=0"),
            )

            val completed = releaseAndReceive(4)
            assertTrue(completed.ok)
            assertEquals(true, completed.postcondition?.get("verified")?.jsonPrimitive?.booleanOrNull)
            assertEquals(logicalActionId, completed.actionLifecycle?.logicalActionId)
            assertEquals(DeviceActionStatus.SUCCEEDED.name, completed.actionLifecycle?.status)
            assertEquals(generatedCallIds[4], completed.actionLifecycle?.toolCallId)
            assertEquals(generatedInvocationIds[4], completed.actionLifecycle?.invocationId)
            assertEquals(candidateIds[4], completed.actionLifecycle?.candidateId)
            assertEquals(2, completed.actionLifecycle?.logicalActionAttempts)
            assertEquals(1, completed.actionLifecycle?.recoverySteps)
            assertEquals(
                generatedArgsDigests[4],
                completed.actionLifecycle?.canonicalArgsSha256,
            )
            assertTrue("verified fixture action must change its visible counter", fixtureTextVisible(uiAutomation, "clicks=1"))

            val terminalReplay = releaseAndReceive(5)
            assertFalse(terminalReplay.ok)
            assertEquals("ACTION_TERMINAL", terminalReplay.error?.get("code")?.jsonPrimitive?.content)
            assertEquals(DeviceActionStatus.SUCCEEDED.name, terminalReplay.actionLifecycle?.status)
            assertTrue("terminal replay must not click the fixture again", fixtureTextVisible(uiAutomation, "clicks=1"))
            assertEquals(generatedInvocationIds, received.map { it.invocationId })
            assertEquals(6, pollCount.get())
            assertEquals(6, generatedCallIds.size)
            assertEquals(6, generatedInvocationIds.size)
            assertEquals(6, generatedArgsDigests.size)
            assertEquals(generatedCallIds.size, generatedCallIds.toSet().size)
            assertEquals(generatedInvocationIds.size, generatedInvocationIds.toSet().size)

            val finalState = lifecycle.state(logicalActionId)!!
            assertEquals(3, finalState.toolInvocations)
            assertEquals(2, finalState.logicalActionAttempts)
            assertEquals(1, finalState.recoverySteps)
            assertEquals(1, finalState.observationCount)
            assertEquals(candidateIds[4], finalState.lastCandidateId)
            assertEquals(completed.actionLifecycle?.canonicalArgsSha256,
                finalState.invocations.last().canonicalArgsSha256)
            assertTrue(finalState.toSnapshot().terminal)
        } finally {
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalAuraSettings.serverUrl, originalAuraSettings.authToken)
            container.settings.setSyncEnabled(originalAuraSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalAuraSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let { restoreAccessibilitySettings(it, uiAutomation, accessibilityManager) }
            runCatching { server.shutdown() }
            if (fixtureLaunched) uiAutomation.performGlobalAction(
                android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
            )
        }
    }

    @Test
    fun realPollerAndDispatcherReturnPackageManagerInventoryWithoutMutationLifecycle() = runBlocking<Unit> {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        assertEquals(
            "Gate A runner must isolate external networking before Application startup",
            "enabled",
            InstrumentationRegistry.getArguments().getString("gateA.networkIsolation"),
        )

        val context = instrumentation.targetContext
        val app = context.applicationContext as AuraApplication
        val container = app.container
        val accessibilityManager = context
            .getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )
        val foregroundEvents = java.util.Collections.synchronizedList(mutableListOf<String>())
        uiAutomation.setOnAccessibilityEventListener { event ->
            if (event.eventType == android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
                val detail = "uptime=${android.os.SystemClock.uptimeMillis()} eventTime=${event.eventTime} " +
                    "package=${event.packageName} class=${event.className}"
                foregroundEvents.add(detail)
                Log.i(GATE_A_TEST_TAG, "UiAutomation window event $detail")
            }
        }
        val originalAuraSettings = container.settings.current
        assertFalse(
            "instrumentation must start with the production poller disabled",
            originalAuraSettings.deviceIntegrationEnabled,
        )

        val server = MockWebServer()
        val pollCount = AtomicInteger()
        val firstPollRequest = AtomicReference<DevicePollRequestDto?>(null)
        val receivedReports: BlockingQueue<DeviceResultReportDto> = LinkedBlockingQueue()
        val protocolError = AtomicReference<Throwable?>(null)
        val inventoryInvocation = DeviceInvocationDto(
            invocationId = "inventory-${UUID.randomUUID()}",
            runId = "inventory-run-${UUID.randomUUID()}",
            toolCallId = "inventory-call-${UUID.randomUUID()}",
            tool = "android.list_apps",
            arguments = JsonObject(emptyMap()),
            actionContext = null,
        )
        val stateInvocations = listOf(
            "android.get_network_state",
            "android.get_wifi_state",
            "android.get_bluetooth_state",
            "android.get_audio_state",
        ).map { tool ->
            DeviceInvocationDto(
                invocationId = "$tool-${UUID.randomUUID()}",
                runId = "inventory-run-${UUID.randomUUID()}",
                toolCallId = "$tool-call-${UUID.randomUUID()}",
                tool = tool,
                arguments = JsonObject(emptyMap()),
                actionContext = null,
            )
        }
        val queuedInvocations = listOf(inventoryInvocation) + stateInvocations
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        suspend fun awaitReport(invocationId: String): DeviceResultReportDto = withTimeout(30_000L) {
            while (true) {
                receivedReports.poll(100, TimeUnit.MILLISECONDS)
                    ?.takeIf { it.invocationId == invocationId }
                    ?.let { return@withTimeout it }
                delay(25L)
            }
            @Suppress("UNREACHABLE_CODE")
            error("real poller did not return invocation $invocationId")
        }

        try {
            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse = try {
                    when (request.requestUrl?.encodedPath) {
                        "/api/device/poll" -> {
                            val pollRequest = GATE_A_PROTOCOL_JSON.decodeFromString<DevicePollRequestDto>(
                                request.body.readUtf8(),
                            )
                            firstPollRequest.compareAndSet(null, pollRequest)
                            val invocations = if (pollCount.getAndIncrement() == 0) {
                                queuedInvocations
                            } else {
                                emptyList()
                            }
                            jsonResponse(GATE_A_PROTOCOL_JSON.encodeToString(DevicePollResponseDto(invocations)))
                        }
                        "/api/device/results" -> {
                            val submission = GATE_A_PROTOCOL_JSON.decodeFromString<DeviceResultSubmissionDto>(
                                request.body.readUtf8(),
                            )
                            submission.reports.forEach(receivedReports::offer)
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DeviceResultAckDto(accepted = submission.reports.size),
                                ),
                            )
                        }
                        else -> MockResponse().setResponseCode(404)
                    }
                } catch (error: Throwable) {
                    protocolError.compareAndSet(null, error)
                    MockResponse().setResponseCode(500).setBody("inventory test transport failure")
                }
            }
            server.start()
            container.settings.setConnection(server.url("/").toString(), "gate-a-inventory-local-token")
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(context, accessibilityManager)
                .also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, context, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)
            Log.i(GATE_A_TEST_TAG, "Bound real Aura service for android.list_apps id=${settingsSnapshot.serviceId}")

            val report = awaitReport(inventoryInvocation.invocationId)

            protocolError.get()?.let { throw AssertionError("inventory transport protocol failed", it) }
            assertTrue("real PackageManager inventory must succeed", report.ok)
            assertEquals(inventoryInvocation.invocationId, report.invocationId)
            assertNotNull("PackageManager observation is required", report.observation)
            assertNotNull("observation identity must be returned", report.observationId)
            assertEquals(report.observationId, report.observation?.get("observation_id")?.jsonPrimitive?.content)
            assertEquals(AppInventory.KIND, report.observation?.get("kind")?.jsonPrimitive?.content)
            assertEquals("android_device", report.observation?.get("source")?.jsonPrimitive?.content)
            assertEquals(
                AppInventory.SOURCE,
                report.result?.get("source")?.jsonPrimitive?.content,
            )
            assertEquals(
                AppInventory.VISIBILITY_SCOPE,
                report.result?.get("package_visibility_scope")?.jsonPrimitive?.content,
            )
            assertTrue(
                "the running Aura application must be present in its real inventory",
                report.result?.get("packages")?.jsonArray.orEmpty().any { item ->
                    item.jsonObject["package"]?.jsonPrimitive?.content == context.packageName
                },
            )
            assertNull("read-only inventory must not fabricate a mutation postcondition", report.postcondition)
            assertNull("read-only inventory must not create a logical action", report.actionLifecycle)
            assertTrue("the production poller must have polled the local transport", pollCount.get() >= 1)
            val reportedContext = firstPollRequest.get()?.deviceContext
            assertNotNull("the production poller must report typed Android runtime context", reportedContext)
            assertEquals(Build.VERSION.SDK_INT, reportedContext?.apiLevel)
            assertEquals(true, reportedContext?.accessibilityServiceConnected)
            assertEquals(
                true,
                reportedContext?.permissions?.get(Manifest.permission.ACCESS_NETWORK_STATE),
            )
            assertEquals(true, reportedContext?.services?.get("connectivity"))
            val observedConnectivity = reportedContext?.runtimeStates?.get("android.network.connected")
            assertTrue(observedConnectivity == "CONNECTED" || observedConnectivity == "DISCONNECTED")
            assertTrue(Manifest.permission.READ_CALENDAR in reportedContext?.permissions.orEmpty())
            assertEquals(
                "NOT_IMPLEMENTED",
                firstPollRequest.get()?.capabilities?.get("android.notification_observe")?.readiness?.state,
            )
            val stateReports = stateInvocations.associate { stateInvocation ->
                stateInvocation.tool to awaitReport(stateInvocation.invocationId)
            }
            protocolError.get()?.let { throw AssertionError("device-state transport protocol failed", it) }
            for (tool in listOf("android.get_network_state", "android.get_wifi_state", "android.get_audio_state")) {
                val stateReport = stateReports.getValue(tool)
                assertTrue("$tool must observe the real Android API", stateReport.ok)
                assertEquals(tool.removePrefix("android."), stateReport.observation?.get("kind")?.jsonPrimitive?.content)
                assertNotNull(stateReport.observationId)
                assertNull("read-only state observation has no mutation postcondition", stateReport.postcondition)
                assertNull("read-only state observation has no action lifecycle", stateReport.actionLifecycle)
            }
            val bluetoothReport = stateReports.getValue("android.get_bluetooth_state")
            val bluetoothReadiness = firstPollRequest.get()
                ?.capabilities?.get("android.bluetooth_state")?.state
            if (bluetoothReadiness == "AVAILABLE") {
                assertTrue("available Bluetooth must produce an observation", bluetoothReport.ok)
                assertNotNull(bluetoothReport.observation)
            } else {
                assertFalse("unavailable Bluetooth must fail closed", bluetoothReport.ok)
                assertNotNull(bluetoothReport.error)
            }
            assertNull("Bluetooth read never mutates lifecycle state", bluetoothReport.actionLifecycle)
            Log.i(GATE_A_TEST_TAG, "Real poller/dispatcher returned PackageManager inventory count=${report.result?.get("count")}")
        } finally {
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalAuraSettings.serverUrl, originalAuraSettings.authToken)
            container.settings.setSyncEnabled(originalAuraSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalAuraSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let {
                restoreAccessibilitySettings(it, uiAutomation, accessibilityManager)
            }
            runCatching { server.shutdown() }
        }
    }

    @Test
    fun realPollerOpensSafPickerAndCancellationPreservesExistingSelection() = runBlocking<Unit> {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        assertEquals(
            "Gate A runner must isolate external networking before Application startup",
            "enabled",
            InstrumentationRegistry.getArguments().getString("gateA.networkIsolation"),
        )

        val context = instrumentation.targetContext
        val container = (context.applicationContext as AuraApplication).container
        val accessibilityManager =
            context.getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )
        val originalSettings = container.settings.current
        assertFalse("instrumentation must start with the production poller disabled", originalSettings.deviceIntegrationEnabled)

        val server = MockWebServer()
        val pendingInvocations: BlockingQueue<DeviceInvocationDto> = LinkedBlockingQueue()
        val receivedReports: BlockingQueue<DeviceResultReportDto> = LinkedBlockingQueue()
        val protocolError = AtomicReference<Throwable?>(null)
        val pollCount = AtomicInteger()
        val runId = "saf-run-${UUID.randomUUID()}"
        val before = DeviceInvocationDto(
            invocationId = "saf-before-${UUID.randomUUID()}",
            runId = runId,
            toolCallId = "saf-before-call-${UUID.randomUUID()}",
            tool = "android.resource.get_selected",
            arguments = JsonObject(emptyMap()),
            actionContext = null,
        )
        val actionId = "saf-action-${UUID.randomUUID()}"
        val selectCallId = "saf-select-call-${UUID.randomUUID()}"
        val selectInvocationId = "saf-select-${UUID.randomUUID()}"
        val candidateId = "saf-candidate-${UUID.randomUUID()}"
        val selectDispatch = run {
            val lifecycle = container.deviceActionLifecycle
            lifecycle.startAction(
                logicalRunId = runId,
                logicalActionId = actionId,
                limits = DeviceActionLimits(
                    maxLogicalActionAttempts = 1,
                    maxRecoverySteps = 0,
                    maxObservations = 2,
                    maxToolInvocations = 3,
                ),
            )
            admit(
                lifecycle = lifecycle,
                runId = runId,
                actionId = actionId,
                kind = DeviceActionStepKind.ACTION,
                toolCallId = selectCallId,
                invocationId = selectInvocationId,
                candidateId = candidateId,
                tool = "android.resource.select",
                args = JsonObject(emptyMap()),
            )
        }
        val selectArgs = JsonObject(emptyMap())
        val select = DeviceInvocationDto(
            invocationId = selectInvocationId,
            runId = runId,
            toolCallId = selectCallId,
            tool = "android.resource.select",
            arguments = selectArgs,
            actionContext = selectDispatch.toDispatchContext().copy(
                candidates = listOf(
                    DeviceActionCandidateDto(
                        candidateId = candidateId,
                        tool = "android.resource.select",
                        canonicalArgs = selectArgs,
                    ),
                ),
            ),
        )
        val after = before.copy(
            invocationId = "saf-after-${UUID.randomUUID()}",
            toolCallId = "saf-after-call-${UUID.randomUUID()}",
        )
        pendingInvocations.offer(before)
        pendingInvocations.offer(select)
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        suspend fun awaitReport(invocationId: String): DeviceResultReportDto = withTimeout(30_000L) {
            while (true) {
                receivedReports.poll(100, TimeUnit.MILLISECONDS)
                    ?.takeIf { it.invocationId == invocationId }
                    ?.let { return@withTimeout it }
                delay(25L)
            }
            @Suppress("UNREACHABLE_CODE")
            error("real poller did not return invocation $invocationId")
        }

        try {
            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse = try {
                    when (request.requestUrl?.encodedPath) {
                        "/api/device/poll" -> {
                            pollCount.incrementAndGet()
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DevicePollResponseDto(listOfNotNull(pendingInvocations.poll())),
                                ),
                            )
                        }
                        "/api/device/results" -> {
                            val submission = GATE_A_PROTOCOL_JSON.decodeFromString<DeviceResultSubmissionDto>(
                                request.body.readUtf8(),
                            )
                            submission.reports.forEach(receivedReports::offer)
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DeviceResultAckDto(accepted = submission.reports.size),
                                ),
                            )
                        }
                        else -> MockResponse().setResponseCode(404)
                    }
                } catch (error: Throwable) {
                    protocolError.compareAndSet(null, error)
                    MockResponse().setResponseCode(500).setBody("SAF local transport failure")
                }
            }
            server.start()
            container.settings.setConnection(server.url("/").toString(), "phase-6-saf-local-token")
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(context, accessibilityManager)
                .also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, context, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)

            val existingSelection = awaitReport(before.invocationId)
            val selectionRequest = awaitReport(select.invocationId)
            protocolError.get()?.let { throw AssertionError("SAF transport failed", it) }
            assertTrue("the real Android system picker request should start", selectionRequest.ok)
            assertEquals(
                "USER_ACTION_REQUIRED",
                selectionRequest.result?.get("status")?.jsonPrimitive?.content,
            )
            assertEquals(
                false,
                selectionRequest.result?.get("resource_selected")?.jsonPrimitive?.booleanOrNull,
            )
            assertEquals(false, selectionRequest.result?.get("write_access_requested")?.jsonPrimitive?.booleanOrNull)
            assertNotNull("opening the picker is observed", selectionRequest.observation)
            assertNull("opening a picker is not evidence that a resource was selected", selectionRequest.postcondition)
            assertEquals(actionId, selectionRequest.actionLifecycle?.logicalActionId)
            assertEquals("AWAITING_VERIFICATION", selectionRequest.actionLifecycle?.status)

            assertTrue(
                "the test must dismiss the system document picker without selecting a resource",
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
                ),
            )
            delay(500L)
            pendingInvocations.offer(after)
            val afterCancellation = awaitReport(after.invocationId)
            protocolError.get()?.let { throw AssertionError("post-cancel SAF observation failed", it) }
            assertTrue("the selected-resource read must remain available after picker cancellation", afterCancellation.ok)
            assertEquals(
                existingSelection.result?.get("resource"),
                afterCancellation.result?.get("resource"),
            )
            assertEquals(
                existingSelection.result?.get("status")?.jsonPrimitive?.content,
                afterCancellation.result?.get("status")?.jsonPrimitive?.content,
            )
            assertNull(afterCancellation.postcondition)
            assertNull(afterCancellation.actionLifecycle)
            assertTrue("the real poller must have served selection and read requests", pollCount.get() >= 3)
        } finally {
            runCatching {
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
                )
            }
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalSettings.serverUrl, originalSettings.authToken)
            container.settings.setSyncEnabled(originalSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let {
                restoreAccessibilitySettings(it, uiAutomation, accessibilityManager)
            }
            runCatching { server.shutdown() }
        }
    }

    @Test
    fun realPollerWaitsForWifiSystemUiAndReobservesWithoutClaimingCompletion() = runBlocking<Unit> {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        assertEquals(
            "Gate A runner must isolate external networking before Application startup",
            "enabled",
            InstrumentationRegistry.getArguments().getString("gateA.networkIsolation"),
        )

        val context = instrumentation.targetContext
        val container = (context.applicationContext as AuraApplication).container
        val accessibilityManager =
            context.getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )
        val originalSettings = container.settings.current
        assertFalse("instrumentation must start with the production poller disabled", originalSettings.deviceIntegrationEnabled)
        val wifiManager = requireNotNull(context.getSystemService(android.net.wifi.WifiManager::class.java)) {
            "API 35 emulator must expose WifiManager"
        }
        val originalWifiEnabled = wifiManager.isWifiEnabled

        val server = MockWebServer()
        val pendingInvocations: BlockingQueue<DeviceInvocationDto> = LinkedBlockingQueue()
        val receivedReports: BlockingQueue<DeviceResultReportDto> = LinkedBlockingQueue()
        val protocolError = AtomicReference<Throwable?>(null)
        val pollCount = AtomicInteger()
        val runId = "wifi-handoff-run-${UUID.randomUUID()}"
        val actionId = "wifi-handoff-action-${UUID.randomUUID()}"
        val lifecycle = container.deviceActionLifecycle
        lifecycle.startAction(
            logicalRunId = runId,
            logicalActionId = actionId,
            limits = DeviceActionLimits(
                maxLogicalActionAttempts = 1,
                maxRecoverySteps = 0,
                maxObservations = 2,
                maxToolInvocations = 3,
            ),
        )

        val requestCallId = "wifi-request-call-${UUID.randomUUID()}"
        val requestInvocationId = "wifi-request-${UUID.randomUUID()}"
        val requestCandidateId = "wifi-request-candidate-${UUID.randomUUID()}"
        val requestDispatch = admit(
            lifecycle = lifecycle,
            runId = runId,
            actionId = actionId,
            kind = DeviceActionStepKind.ACTION,
            toolCallId = requestCallId,
            invocationId = requestInvocationId,
            candidateId = requestCandidateId,
            tool = "android.wifi.request_enable",
            args = JsonObject(emptyMap()),
        )
        val requestInvocation = DeviceInvocationDto(
            invocationId = requestInvocationId,
            runId = runId,
            toolCallId = requestCallId,
            tool = "android.wifi.request_enable",
            arguments = JsonObject(emptyMap()),
            actionContext = requestDispatch.toDispatchContext().copy(
                candidates = listOf(
                    DeviceActionCandidateDto(
                        candidateId = requestCandidateId,
                        tool = "android.wifi.request_enable",
                        canonicalArgs = JsonObject(emptyMap()),
                    ),
                ),
            ),
        )
        pendingInvocations.offer(requestInvocation)
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        suspend fun awaitReport(invocationId: String): DeviceResultReportDto = withTimeout(30_000L) {
            while (true) {
                receivedReports.poll(100, TimeUnit.MILLISECONDS)
                    ?.takeIf { it.invocationId == invocationId }
                    ?.let { return@withTimeout it }
                delay(25L)
            }
            @Suppress("UNREACHABLE_CODE")
            error("real poller did not return invocation $invocationId")
        }

        suspend fun setWifiEnabled(enabled: Boolean) {
            if (wifiManager.isWifiEnabled != enabled) {
                val command = if (enabled) "svc wifi enable" else "svc wifi disable"
                val descriptor = uiAutomation.executeShellCommand(command)
                android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
                    .bufferedReader().use { it.readText() }
            }
            withTimeout(15_000L) {
                while (wifiManager.isWifiEnabled != enabled) delay(100L)
            }
        }

        try {
            // Create the disabled state needed to exercise the real handoff. This
            // setup is emulator-local and the exact original state is restored below.
            setWifiEnabled(false)

            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse = try {
                    when (request.requestUrl?.encodedPath) {
                        "/api/device/poll" -> {
                            pollCount.incrementAndGet()
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DevicePollResponseDto(listOfNotNull(pendingInvocations.poll())),
                                ),
                            )
                        }
                        "/api/device/results" -> {
                            val submission = GATE_A_PROTOCOL_JSON.decodeFromString<DeviceResultSubmissionDto>(
                                request.body.readUtf8(),
                            )
                            submission.reports.forEach(receivedReports::offer)
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DeviceResultAckDto(accepted = submission.reports.size),
                                ),
                            )
                        }
                        else -> MockResponse().setResponseCode(404)
                    }
                } catch (error: Throwable) {
                    protocolError.compareAndSet(null, error)
                    MockResponse().setResponseCode(500).setBody("Wi-Fi handoff local transport failure")
                }
            }
            server.start()
            container.settings.setConnection(server.url("/").toString(), "phase-6-wifi-handoff-local-token")
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(context, accessibilityManager)
                .also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, context, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)

            val handoff = awaitReport(requestInvocation.invocationId)
            protocolError.get()?.let { throw AssertionError("Wi-Fi handoff transport failed", it) }
            assertTrue("the real dispatcher must request the Android Wi-Fi panel", handoff.ok)
            assertEquals(
                "USER_ACTION_REQUIRED",
                handoff.result?.get("status")?.jsonPrimitive?.content,
            )
            assertEquals(true, handoff.result?.get("user_action_required")?.jsonPrimitive?.booleanOrNull)
            assertNotNull("opening the system panel is observed", handoff.observation)
            assertNull("opening Settings does not prove Wi-Fi changed", handoff.postcondition)
            assertEquals(actionId, handoff.actionLifecycle?.logicalActionId)
            assertEquals("AWAITING_VERIFICATION", handoff.actionLifecycle?.status)

            val activePackage = withTimeout(10_000L) {
                while (true) {
                    val name = uiAutomation.rootInActiveWindow?.packageName?.toString()
                    if (name?.startsWith("com.android.settings") == true) return@withTimeout name
                    delay(50L)
                }
                @Suppress("UNREACHABLE_CODE")
                error("Android Wi-Fi Settings panel was not opened")
            }
            Log.i(GATE_A_TEST_TAG, "Real Wi-Fi system panel opened in $activePackage; waiting for user-mediated return")

            assertTrue(
                "the test returns from Settings without toggling Wi-Fi",
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
                ),
            )
            withTimeout(10_000L) {
                while (uiAutomation.rootInActiveWindow?.packageName?.toString()?.startsWith("com.android.settings") == true) {
                    delay(50L)
                }
            }
            assertFalse("no user choice was made in the system panel", wifiManager.isWifiEnabled)

            val observationInvocationId = "wifi-observation-${UUID.randomUUID()}"
            val observationArgs = JsonObject(emptyMap())
            pendingInvocations.offer(
                DeviceInvocationDto(
                    invocationId = observationInvocationId,
                    runId = runId,
                    toolCallId = "wifi-observation-call-${UUID.randomUUID()}",
                    tool = "android.get_wifi_state",
                    arguments = observationArgs,
                    actionContext = null,
                ),
            )

            val observation = awaitReport(observationInvocationId)
            protocolError.get()?.let { throw AssertionError("post-handoff observation transport failed", it) }
            assertTrue("the real Android API must return a fresh Wi-Fi observation", observation.ok)
            assertEquals(false, observation.result?.get("enabled")?.jsonPrimitive?.booleanOrNull)
            assertEquals("OFF", observation.result?.get("state")?.jsonPrimitive?.content)
            assertEquals("get_wifi_state", observation.observation?.get("kind")?.jsonPrimitive?.content)
            assertNotNull(observation.observationId)
            assertNull("read-only state observation does not fabricate action lifecycle state", observation.actionLifecycle)
            assertEquals(DeviceActionStatus.AWAITING_VERIFICATION, lifecycle.state(actionId)?.status)
            assertEquals(DeviceActionVerification.PENDING, lifecycle.state(actionId)?.verificationStatus)
            assertNull("observation is evidence, not a verifier verdict", observation.postcondition)
            assertFalse("a settings handoff and read do not establish the requested goal", observation.actionLifecycle?.terminal == true)
            assertTrue("the real poller must serve both the request and later observation", pollCount.get() >= 2)
        } finally {
            runCatching {
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
                )
            }
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalSettings.serverUrl, originalSettings.authToken)
            container.settings.setSyncEnabled(originalSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let {
                restoreAccessibilitySettings(it, uiAutomation, accessibilityManager)
            }
            runCatching { setWifiEnabled(originalWifiEnabled) }
            runCatching { server.shutdown() }
        }
    }

    @Test
    fun realPollerResolvesAppAndLifecycleLaunchesOnlyTheResolvedPackage() = runBlocking<Unit> {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        assertEquals(
            "Gate A runner must isolate external networking before Application startup",
            "enabled",
            InstrumentationRegistry.getArguments().getString("gateA.networkIsolation"),
        )

        val context = instrumentation.targetContext
        val app = context.applicationContext as AuraApplication
        val container = app.container
        val accessibilityManager = context
            .getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )
        val foregroundEvents = java.util.Collections.synchronizedList(mutableListOf<String>())
        uiAutomation.setOnAccessibilityEventListener { event ->
            if (event.eventType == android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
                val detail = "uptime=${android.os.SystemClock.uptimeMillis()} eventTime=${event.eventTime} " +
                    "package=${event.packageName} class=${event.className}"
                foregroundEvents.add(detail)
                Log.i(GATE_A_TEST_TAG, "UiAutomation window event $detail")
            }
        }
        val originalAuraSettings = container.settings.current
        assertFalse("the production poller must start disabled", originalAuraSettings.deviceIntegrationEnabled)

        val pendingInvocations: BlockingQueue<DeviceInvocationDto> = LinkedBlockingQueue()
        val receivedReports: BlockingQueue<DeviceResultReportDto> = LinkedBlockingQueue()
        val protocolError = AtomicReference<Throwable?>(null)
        val pollCount = AtomicInteger()
        val server = MockWebServer()
        val runId = "app-interaction-run-${UUID.randomUUID()}"
        val resolveInvocation = DeviceInvocationDto(
            invocationId = "app-resolve-${UUID.randomUUID()}",
            runId = runId,
            toolCallId = "app-resolve-call-${UUID.randomUUID()}",
            tool = "android.app_resolve",
            arguments = buildJsonObject { put("reference", context.packageName) },
            actionContext = null,
        )
        pendingInvocations.offer(resolveInvocation)
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        suspend fun awaitReport(invocationId: String): DeviceResultReportDto = withTimeout(30_000L) {
            while (true) {
                receivedReports.poll(100, TimeUnit.MILLISECONDS)
                    ?.takeIf { it.invocationId == invocationId }
                    ?.let { return@withTimeout it }
                delay(25L)
            }
            @Suppress("UNREACHABLE_CODE")
            error("real poller did not return invocation $invocationId")
        }

        try {
            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse = try {
                    when (request.requestUrl?.encodedPath) {
                        "/api/device/poll" -> {
                            pollCount.incrementAndGet()
                            val invocation = pendingInvocations.poll()
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DevicePollResponseDto(listOfNotNull(invocation)),
                                ),
                            )
                        }
                        "/api/device/results" -> {
                            val submission = GATE_A_PROTOCOL_JSON.decodeFromString<DeviceResultSubmissionDto>(
                                request.body.readUtf8(),
                            )
                            submission.reports.forEach(receivedReports::offer)
                            jsonResponse(
                                GATE_A_PROTOCOL_JSON.encodeToString(
                                    DeviceResultAckDto(accepted = submission.reports.size),
                                ),
                            )
                        }
                        else -> MockResponse().setResponseCode(404)
                    }
                } catch (error: Throwable) {
                    protocolError.compareAndSet(null, error)
                    MockResponse().setResponseCode(500).setBody("app interaction local transport failure")
                }
            }
            server.start()
            container.settings.setConnection(server.url("/").toString(), "gate-a-app-local-token")
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(context, accessibilityManager)
                .also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, context, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)
            val enabledServiceIds = accessibilityManager
                .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .map { it.id }
            assertTrue(
                "Android did not report Aura's exact service ID enabled: ${enabledServiceIds.joinToString()}",
                settingsSnapshot.serviceId in enabledServiceIds,
            )
            assertNotNull("system enabled Aura but onServiceConnected did not publish the real instance",
                AuraAccessibilityService.getInstance())
            Log.i(
                GATE_A_TEST_TAG,
                "Bound real Aura service id=${settingsSnapshot.serviceId} enabled=${enabledServiceIds.joinToString()}",
            )

            val resolved = awaitReport(resolveInvocation.invocationId)
            protocolError.get()?.let { throw AssertionError("app resolve transport failed", it) }
            assertTrue("PackageManager-backed app resolution must succeed", resolved.ok)
            assertEquals("RESOLVED", resolved.result?.get("resolution_status")?.jsonPrimitive?.content)
            val resolvedPackage = resolved.result?.get("matches")?.jsonArray
                ?.single()?.jsonObject?.get("package")?.jsonPrimitive?.content
            assertEquals("the package identity must come from the real installed inventory", context.packageName, resolvedPackage)
            assertEquals("app_resolution", resolved.observation?.get("kind")?.jsonPrimitive?.content)
            assertNull("read-only resolution must not fabricate mutation evidence", resolved.postcondition)
            assertNull("read-only resolution must not create an action lifecycle", resolved.actionLifecycle)

            val infoInvocation = DeviceInvocationDto(
                invocationId = "app-info-${UUID.randomUUID()}",
                runId = runId,
                toolCallId = "app-info-call-${UUID.randomUUID()}",
                tool = "android.app_info",
                arguments = buildJsonObject { put("reference", context.packageName) },
                actionContext = null,
            )
            pendingInvocations.offer(infoInvocation)
            val info = awaitReport(infoInvocation.invocationId)
            protocolError.get()?.let { throw AssertionError("app info transport failed", it) }
            assertTrue("PackageManager-backed app info must succeed", info.ok)
            assertEquals("app_info", info.observation?.get("kind")?.jsonPrimitive?.content)
            assertEquals(
                resolvedPackage,
                info.result?.get("matches")?.jsonArray?.single()?.jsonObject
                    ?.get("package")?.jsonPrimitive?.content,
            )
            assertNull("read-only app info must not create an action lifecycle", info.actionLifecycle)

            // Move away from Aura first. This makes the subsequent success
            // evidence prove a real PackageManager launch, rather than the
            // launcher's already-foreground fast path.
            assertTrue(
                "the test must be able to move to the launcher before app launch",
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME,
                ),
            )
            val preLaunchPackage = withTimeout(10_000L) {
                while (true) {
                    val root = uiAutomation.rootInActiveWindow
                    val packageName = root?.packageName?.toString()
                    root?.recycle()
                    if (!packageName.isNullOrBlank() && packageName != context.packageName) {
                        return@withTimeout packageName
                    }
                    delay(50L)
                }
                @Suppress("UNREACHABLE_CODE")
                error("Android did not expose a non-Aura foreground window after Home")
            }
            assertNotEquals("the test target must not already be foreground before launch", resolvedPackage, preLaunchPackage)

            val lifecycle = container.deviceActionLifecycle
            val actionId = "app-launch-action-${UUID.randomUUID()}"
            lifecycle.startAction(
                logicalRunId = runId,
                logicalActionId = actionId,
                limits = DeviceActionLimits(
                    maxLogicalActionAttempts = 2,
                    maxRecoverySteps = 1,
                    maxObservations = 3,
                    maxToolInvocations = 4,
                ),
            )
            val candidateId = "launch-resolved-${UUID.randomUUID()}"
            val launchCallId = "launch-resolved-call-${UUID.randomUUID()}"
            val launchInvocationId = "launch-resolved-${UUID.randomUUID()}"
            val launchArgs = buildJsonObject { put("package", requireNotNull(resolvedPackage)) }
            val dispatch = admit(
                lifecycle = lifecycle,
                runId = runId,
                actionId = actionId,
                kind = DeviceActionStepKind.ACTION,
                toolCallId = launchCallId,
                invocationId = launchInvocationId,
                candidateId = candidateId,
                tool = "android.launch_app",
                args = launchArgs,
            )
            val launchContext = dispatch.toDispatchContext().copy(
                candidates = listOf(
                    DeviceActionCandidateDto(
                        candidateId = candidateId,
                        tool = "android.launch_app",
                        canonicalArgs = launchArgs,
                    ),
                ),
            )
            val launchInvocation = DeviceInvocationDto(
                invocationId = launchInvocationId,
                runId = runId,
                toolCallId = launchCallId,
                tool = "android.launch_app",
                arguments = launchArgs,
                actionContext = launchContext,
            )
            val launchRequestedAtUptime = android.os.SystemClock.uptimeMillis()
            val launchRequestedAtEpoch = System.currentTimeMillis() / 1000.0
            pendingInvocations.offer(launchInvocation)

            val launched = awaitReport(launchInvocation.invocationId)
            protocolError.get()?.let { throw AssertionError("app launch transport failed", it) }
            val uiRoot = uiAutomation.rootInActiveWindow
            val uiRootPackage = uiRoot?.packageName?.toString()
            val uiRootClass = uiRoot?.className?.toString()
            uiRoot?.recycle()
            val serviceRoot = AuraAccessibilityService.getInstance()?.rootInActiveWindow
            val serviceRootPackage = serviceRoot?.packageName?.toString()
            val serviceRootClass = serviceRoot?.className?.toString()
            serviceRoot?.recycle()
            val foregroundDiagnostics = "started=$launchRequestedAtUptime, uiRoot=$uiRootPackage/$uiRootClass, " +
                "serviceRoot=$serviceRootPackage/$serviceRootClass, " +
                "service=${AuraAccessibilityService.getInstance() != null}, " +
                "enabled=$enabledServiceIds, events=${foregroundEvents.takeLast(20)}, " +
                "result=${launched.result}, observation=${launched.observation}, " +
                "postcondition=${launched.postcondition}, lifecycle=${launched.actionLifecycle}"
            Log.i(GATE_A_TEST_TAG, "Foreground diagnostic $foregroundDiagnostics")
            assertTrue("the existing Android launch action must verify; $foregroundDiagnostics", launched.ok)
            assertEquals(resolvedPackage, launched.result?.get("package")?.jsonPrimitive?.content)
            assertEquals(true, launched.postcondition?.get("verified")?.jsonPrimitive?.booleanOrNull)
            assertEquals(
                "foreground verification must name the package that was launched",
                resolvedPackage,
                launched.postcondition?.get("package")?.jsonPrimitive?.content,
            )
            val launchObservationId = requireNotNull(launched.observationId) {
                "verified app launch must carry the exact observation identity"
            }
            val launchObservation = requireNotNull(launched.observation) {
                "verified app launch must carry its foreground observation payload"
            }
            assertEquals(
                launchObservationId,
                launchObservation["observation_id"]?.jsonPrimitive?.content,
            )
            assertEquals("post_action", launchObservation["kind"]?.jsonPrimitive?.content)
            assertEquals("android_device", launchObservation["source"]?.jsonPrimitive?.content)
            val observationCapturedAt = requireNotNull(
                launchObservation["observed_at"]?.jsonPrimitive?.content?.toDoubleOrNull(),
            ) { "foreground observation must carry its capture timestamp" }
            assertTrue(
                "foreground observation must be captured after launch was requested",
                observationCapturedAt >= launchRequestedAtEpoch,
            )
            assertTrue(
                "foreground observation timestamp must be current",
                observationCapturedAt <= System.currentTimeMillis() / 1000.0 + 2.0,
            )
            assertEquals(
                resolvedPackage,
                launchObservation["data"]?.jsonObject?.get("package")?.jsonPrimitive?.content,
            )
            assertEquals(actionId, launched.actionLifecycle?.logicalActionId)
            assertEquals(launchCallId, launched.actionLifecycle?.toolCallId)
            assertEquals(launchInvocationId, launched.actionLifecycle?.invocationId)
            assertEquals("SUCCEEDED", launched.actionLifecycle?.status)
            val verifiedState = requireNotNull(lifecycle.state(actionId))
            assertEquals(DeviceActionStatus.SUCCEEDED, verifiedState.status)
            val verifiedInvocation = verifiedState.invocations.single { it.invocationId == launchInvocationId }
            assertEquals(launchCallId, verifiedInvocation.toolCallId)
            assertEquals(launchObservationId, verifiedInvocation.observationId)
            assertNull(verifiedInvocation.recoveryStepId)
            assertTrue("both app resolve and launch must have traversed the real poller", pollCount.get() >= 2)

            val invalidActionId = "invalid-app-launch-action-${UUID.randomUUID()}"
            lifecycle.startAction(
                logicalRunId = runId,
                logicalActionId = invalidActionId,
                limits = DeviceActionLimits(
                    maxLogicalActionAttempts = 1,
                    maxRecoverySteps = 0,
                    maxObservations = 1,
                    maxToolInvocations = 1,
                ),
            )
            val invalidCandidateId = "invalid-launch-${UUID.randomUUID()}"
            val invalidCallId = "invalid-launch-call-${UUID.randomUUID()}"
            val invalidInvocationId = "invalid-launch-${UUID.randomUUID()}"
            val invalidArgs = buildJsonObject { put("package", "org.aura.gate_a.missing_app") }
            val invalidDispatch = admit(
                lifecycle = lifecycle,
                runId = runId,
                actionId = invalidActionId,
                kind = DeviceActionStepKind.ACTION,
                toolCallId = invalidCallId,
                invocationId = invalidInvocationId,
                candidateId = invalidCandidateId,
                tool = "android.launch_app",
                args = invalidArgs,
            )
            val invalidInvocation = DeviceInvocationDto(
                invocationId = invalidInvocationId,
                runId = runId,
                toolCallId = invalidCallId,
                tool = "android.launch_app",
                arguments = invalidArgs,
                actionContext = invalidDispatch.toDispatchContext().copy(
                    candidates = listOf(
                        DeviceActionCandidateDto(
                            candidateId = invalidCandidateId,
                            tool = "android.launch_app",
                            canonicalArgs = invalidArgs,
                        ),
                    ),
                ),
            )
            pendingInvocations.offer(invalidInvocation)
            val rejectedLaunch = awaitReport(invalidInvocationId)
            protocolError.get()?.let { throw AssertionError("invalid app launch transport failed", it) }
            assertFalse("an unknown package must never be reported as a successful launch", rejectedLaunch.ok)
            assertEquals(
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) "APP_NOT_FOUND"
                else "APP_NOT_FOUND_IN_VISIBLE_INVENTORY",
                rejectedLaunch.error?.get("code")?.jsonPrimitive?.content,
            )
            assertNull("a rejected package must not receive launch verification evidence", rejectedLaunch.postcondition)
            assertEquals(invalidActionId, rejectedLaunch.actionLifecycle?.logicalActionId)
            assertEquals("OUTCOME_UNKNOWN", rejectedLaunch.actionLifecycle?.status)
            assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, lifecycle.state(invalidActionId)?.status)
            Log.i(GATE_A_TEST_TAG, "Real poller resolved and lifecycle-launched package=$resolvedPackage")
        } finally {
            uiAutomation.setOnAccessibilityEventListener(null)
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalAuraSettings.serverUrl, originalAuraSettings.authToken)
            container.settings.setSyncEnabled(originalAuraSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalAuraSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let {
                restoreAccessibilitySettings(it, uiAutomation, accessibilityManager)
            }
            uiAutomation.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME)
            runCatching { server.shutdown() }
        }
    }

    @Test
    fun localAndroidRequestUsesRealPollerAndAccessibilityObservation() = runBlocking<Unit> {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assumeTrue("This test is emulator-only", isEmulator())
        val arguments = InstrumentationRegistry.getArguments()
        val foregroundMode = arguments.getString("phase6.foregroundMode") ?: "launch"
        require(foregroundMode == "launch" || foregroundMode == "unchanged") {
            "unsupported Phase 6 foreground mode: $foregroundMode"
        }
        val launchIsExpected = foregroundMode == "launch"
        val baseUrl = arguments.getString("phase6.baseUrl")
            ?: error("Phase 6 structured E2E server URL is required")
        require(baseUrl.startsWith("http://127.0.0.1:")) {
            "Phase 6 structured E2E must use the local loopback transport"
        }
        // Do not pass the short-lived bearer through `am instrument`: Android
        // logs its argument Bundle. The test-only host endpoint returns it over
        // the isolated adb-reverse loopback connection instead.
        val bearer = withContext(Dispatchers.IO) {
            localTestBearer(baseUrl, "/__phase6/test-token")
        }

        val uiAutomation = instrumentation.getUiAutomation(
            UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES,
        )
        val context = instrumentation.targetContext
        val app = context.applicationContext as AuraApplication
        val container = app.container
        val accessibilityManager = context
            .getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val originalAuraSettings = container.settings.current
        var accessibilitySettings: AccessibilitySettingsSnapshot? = null

        try {
            // The local server URL and bearer exist only for this run. Restore
            // the user's original connection and accessibility settings even
            // if transport, dispatch, or foreground verification fails.
            container.settings.setConnection(baseUrl, bearer)
            container.settings.setSyncEnabled(false)
            container.settings.setDeviceIntegration(true)

            val settingsSnapshot = captureAccessibilitySettings(
                context = context,
                accessibilityManager = accessibilityManager,
            ).also { accessibilitySettings = it }
            enableAuraAccessibilityService(settingsSnapshot, context, uiAutomation)
            awaitAccessibilityService(accessibilityManager, settingsSnapshot.serviceId)

            if (launchIsExpected) {
                assertTrue(
                    "the test must move away from Aura before the cross-process launch",
                    uiAutomation.performGlobalAction(
                        android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME,
                    ),
                )
            }
            val initialForegroundPackage = withTimeout(10_000L) {
                while (true) {
                    val root = uiAutomation.rootInActiveWindow
                    val packageName = root?.packageName?.toString()
                    root?.recycle()
                    if (!packageName.isNullOrBlank() &&
                        (!launchIsExpected || packageName != context.packageName)
                    ) {
                        return@withTimeout packageName
                    }
                    delay(50L)
                }
                @Suppress("UNREACHABLE_CODE")
                error("Android did not expose a non-Aura window before the host invocation")
            }
            Log.i(GATE_A_TEST_TAG, "Phase 6 E2E initial foreground package=$initialForegroundPackage")

            val readyStatus = withContext(Dispatchers.IO) {
                localTestStatus(baseUrl, "/__phase6/android-ready", bearer)
            }
            assertEquals("host must receive the real bound-service readiness signal", 204, readyStatus)

            withTimeout(120_000L) {
                while (true) {
                    val status = withContext(Dispatchers.IO) {
                        localTestStatus(baseUrl, "/__phase6/e2e-finished", bearer)
                    }
                    if (status == 204) return@withTimeout
                    assertEquals("Python has not completed the Android invocation yet", 202, status)
                    delay(200L)
                }
                @Suppress("UNREACHABLE_CODE")
                error("host did not finish the structured Android invocation")
            }

            val enabledIds = accessibilityManager
                .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .map { it.id }
            assertTrue(
                "the actual Android system must keep Aura bound for dispatch and verification",
                settingsSnapshot.serviceId in enabledIds,
            )
            val activeRoot = uiAutomation.rootInActiveWindow
            val activeRootPackage = activeRoot?.packageName?.toString()
            activeRoot?.recycle()
            val expectedForegroundPackage = if (launchIsExpected) {
                context.packageName
            } else {
                initialForegroundPackage
            }
            assertEquals(
                "the actual foreground window did not match the selected verification mode",
                expectedForegroundPackage,
                activeRootPackage,
            )
            val serviceForeground = AuraAccessibilityService.currentForegroundApp()
            assertEquals(expectedForegroundPackage, serviceForeground?.packageName)
            Log.i(
                GATE_A_TEST_TAG,
                "Android gateway E2E completed; mode=$foregroundMode initial=$initialForegroundPackage " +
                    "activeRoot=$activeRootPackage serviceForeground=${serviceForeground?.packageName}",
            )
        } finally {
            container.settings.setDeviceIntegration(false)
            container.settings.setSyncEnabled(false)
            container.settings.setConnection(originalAuraSettings.serverUrl, originalAuraSettings.authToken)
            container.settings.setSyncEnabled(originalAuraSettings.syncEnabled)
            container.settings.setDeviceIntegration(originalAuraSettings.deviceIntegrationEnabled)
            accessibilitySettings?.let {
                restoreAccessibilitySettings(it, uiAutomation, accessibilityManager)
            }
            if (launchIsExpected) {
                uiAutomation.performGlobalAction(
                    android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK,
                )
            }
        }
    }

    @Test
    fun appPrivateLifecycleKeepsUnknownOutcomeFailClosedAndHonorsBudget() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val unknownStoreFile = File(
            context.filesDir,
            "androidTest/device-action-unknown-${UUID.randomUUID()}.json",
        )
        val budgetStoreFile = File(
            context.filesDir,
            "androidTest/device-action-budget-${UUID.randomUUID()}.json",
        )
        unknownStoreFile.parentFile?.mkdirs()
        budgetStoreFile.parentFile?.mkdirs()

        try {
            val firstProcessLifecycle = DeviceActionLifecycle(FileDeviceActionStateStore(unknownStoreFile))
            val runId = "run-${UUID.randomUUID()}"
            val actionId = "action-${UUID.randomUUID()}"
            firstProcessLifecycle.startAction(
                logicalRunId = runId,
                logicalActionId = actionId,
                limits = DeviceActionLimits(2, 2, 3, 8),
            )
            val original = admit(
                firstProcessLifecycle,
                runId,
                actionId,
                DeviceActionStepKind.ACTION,
                "call-${UUID.randomUUID()}",
                "inv-${UUID.randomUUID()}",
                candidateId = "tap-${UUID.randomUUID()}",
                tool = "android.tap",
                args = textArgs("interrupted target"),
            )
            firstProcessLifecycle.beginInvocation(original)

            // A new lifecycle and store instance models a fresh Android process reopening app-private state.
            val unknownLifecycle = DeviceActionLifecycle(FileDeviceActionStateStore(unknownStoreFile))
            unknownLifecycle.onProcessRestart()
            val unknown = unknownLifecycle.state(actionId)!!
            assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, unknown.status)
            assertTrue(unknown.outcomeReconciliationRequired)
            assertEquals(actionId, unknown.logicalActionId)
            assertEquals(runId, unknown.logicalRunId)
            assertEquals(original.invocationId, unknown.invocations.single().invocationId)
            assertEquals(1, unknown.logicalActionAttempts)
            assertEquals(1, unknown.toolInvocations)

            val observation = admit(
                unknownLifecycle,
                runId,
                actionId,
                DeviceActionStepKind.OBSERVATION,
                "call-${UUID.randomUUID()}",
                "inv-${UUID.randomUUID()}",
                candidateId = "observe-${UUID.randomUUID()}",
                tool = "android.get_ui_tree",
                args = JsonObject(emptyMap()),
            )
            unknownLifecycle.beginInvocation(observation)
            unknownLifecycle.recordResult(resultFor(observation, DeviceActionOutcome.OBSERVATION_COMPLETED, "obs-${UUID.randomUUID()}"))
            val observationId = unknownLifecycle.state(actionId)!!.invocations.last().observationId!!
            val ambiguous = unknownLifecycle.recordVerification(
                actionId,
                original.invocationId,
                DeviceActionVerification.UNKNOWN,
                observationId,
            )
            assertEquals(DeviceActionStatus.OUTCOME_UNKNOWN, ambiguous.status)
            assertTrue(ambiguous.outcomeReconciliationRequired)
            assertEquals(1, ambiguous.logicalActionAttempts)
            assertEquals(2, ambiguous.toolInvocations)
            assertLifecycleReject("unknown mutation must not replay") {
                unknownLifecycle.beginInvocation(original)
            }

            val budgetLifecycle = DeviceActionLifecycle(FileDeviceActionStateStore(budgetStoreFile))
            val budgetRunId = "run-${UUID.randomUUID()}"
            val budgetActionId = "action-${UUID.randomUUID()}"
            budgetLifecycle.startAction(
                logicalRunId = budgetRunId,
                logicalActionId = budgetActionId,
                limits = DeviceActionLimits(2, 1, 2, 4),
            )
            val first = admit(
                budgetLifecycle,
                budgetRunId,
                budgetActionId,
                DeviceActionStepKind.ACTION,
                "call-${UUID.randomUUID()}",
                "inv-${UUID.randomUUID()}",
                candidateId = "tap-${UUID.randomUUID()}",
                tool = "android.tap",
                args = textArgs("budget target"),
            )
            budgetLifecycle.beginInvocation(first)
            val recoveryAllowed = budgetLifecycle.recordResult(
                resultFor(first, DeviceActionOutcome.NODE_NOT_FOUND),
            )
            assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, recoveryAllowed.status)

            val recovery = admit(
                budgetLifecycle,
                budgetRunId,
                budgetActionId,
                DeviceActionStepKind.RECOVERY,
                "call-${UUID.randomUUID()}",
                "inv-${UUID.randomUUID()}",
                recoveryStepId = "recovery-${UUID.randomUUID()}",
                candidateId = "refresh-${UUID.randomUUID()}",
                tool = "android.get_ui_tree",
                args = JsonObject(emptyMap()),
            )
            budgetLifecycle.beginInvocation(recovery)
            val afterRecovery = budgetLifecycle.recordResult(
                resultFor(recovery, DeviceActionOutcome.EXECUTION_SUCCEEDED),
            )
            assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, afterRecovery.status)
            assertEquals(1, afterRecovery.recoverySteps)
            assertEquals(0, afterRecovery.limits.maxRecoverySteps - afterRecovery.recoverySteps)

            val resumedBudgetLifecycle = DeviceActionLifecycle(FileDeviceActionStateStore(budgetStoreFile))
            resumedBudgetLifecycle.onProcessRestart()
            val resumed = resumedBudgetLifecycle.state(budgetActionId)!!
            assertEquals(budgetActionId, resumed.logicalActionId)
            assertEquals(budgetRunId, resumed.logicalRunId)
            assertEquals(DeviceActionStatus.RECOVERY_ALLOWED, resumed.status)
            assertEquals(recovery.recoveryStepId, resumed.invocations.last().recoveryStepId)
            assertEquals(1, resumed.logicalActionAttempts)
            assertEquals(1, resumed.recoverySteps)
            assertEquals(2, resumed.toolInvocations)
            assertEquals(0, resumed.limits.maxRecoverySteps - resumed.recoverySteps)

            val retry = admit(
                resumedBudgetLifecycle,
                budgetRunId,
                budgetActionId,
                DeviceActionStepKind.ACTION,
                "call-${UUID.randomUUID()}",
                "inv-${UUID.randomUUID()}",
                candidateId = "tap-retry-${UUID.randomUUID()}",
                tool = "android.tap",
                args = textArgs("budget target"),
            )
            resumedBudgetLifecycle.beginInvocation(retry)
            val exhausted = resumedBudgetLifecycle.recordResult(
                resultFor(retry, DeviceActionOutcome.NODE_NOT_FOUND),
            )
            assertEquals(DeviceActionStatus.BUDGET_EXHAUSTED, exhausted.status)
            assertFalse(resumedBudgetLifecycle.recoverySelectionAllowed(budgetActionId))
            assertLifecycleReject("exhausted action must reject recovery") {
                admit(
                    resumedBudgetLifecycle,
                    budgetRunId,
                    budgetActionId,
                    DeviceActionStepKind.RECOVERY,
                    "call-${UUID.randomUUID()}",
                    "inv-${UUID.randomUUID()}",
                    recoveryStepId = "recovery-${UUID.randomUUID()}",
                    candidateId = "refresh-${UUID.randomUUID()}",
                    tool = "android.get_ui_tree",
                    args = JsonObject(emptyMap()),
                )
            }
            assertEquals(3, resumedBudgetLifecycle.state(budgetActionId)!!.toolInvocations)
            assertTrue(resumedBudgetLifecycle.state(budgetActionId)!!.toSnapshot().terminal)
        } finally {
            deleteStoreFiles(unknownStoreFile)
            deleteStoreFiles(budgetStoreFile)
        }
    }

    private data class AccessibilitySettingsSnapshot(
        val originalEnabledServices: String?,
        val originalAccessibilityEnabled: Int,
        val serviceId: String,
        val serviceWasEnabled: Boolean,
    )

    private fun captureAccessibilitySettings(
        context: Context,
        accessibilityManager: AccessibilityManager,
    ): AccessibilitySettingsSnapshot {
        val installed = accessibilityManager.installedAccessibilityServiceList
        val serviceInfo = installed.singleOrNull { info ->
            val declaredService = info.resolveInfo.serviceInfo
            declaredService.packageName == context.packageName &&
                declaredService.name == AuraAccessibilityService::class.java.name
        }
        assertNotNull(
            "AuraAccessibilityService was not discovered by Android. Installed IDs: " +
                installed.joinToString { it.id },
            serviceInfo,
        )
        val serviceId = requireNotNull(serviceInfo).id
        assertTrue("Android returned a blank Aura accessibility service ID", serviceId.isNotBlank())

        val resolver = context.contentResolver
        val originalServices = Settings.Secure.getString(
            resolver,
            Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
        )
        val originalEnabled = Settings.Secure.getInt(
            resolver,
            Settings.Secure.ACCESSIBILITY_ENABLED,
            0,
        )
        val wasEnabled = originalEnabled == 1 && serviceId in splitServiceIds(originalServices)
        Log.i(
            GATE_A_TEST_TAG,
            "Discovered Aura service id=$serviceId; accessibilityEnabled=$originalEnabled; " +
                "enabledServices=$originalServices; managerEnabled=${accessibilityManager.isEnabled}",
        )
        return AccessibilitySettingsSnapshot(originalServices, originalEnabled, serviceId, wasEnabled)
    }

    private fun enableAuraAccessibilityService(
        snapshot: AccessibilitySettingsSnapshot,
        context: Context,
        uiAutomation: UiAutomation,
    ) {
        val ids = splitServiceIds(snapshot.originalEnabledServices).toMutableList()
        if (snapshot.serviceId !in ids) ids += snapshot.serviceId
        uiAutomation.adoptShellPermissionIdentity(Manifest.permission.WRITE_SECURE_SETTINGS)
        try {
            assertTrue(
                "Could not enable Aura in ENABLED_ACCESSIBILITY_SERVICES",
                Settings.Secure.putString(
                    context.contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                    ids.joinToString(":"),
                ),
            )
            assertTrue(
                "Could not enable Android accessibility",
                Settings.Secure.putInt(
                    context.contentResolver,
                    Settings.Secure.ACCESSIBILITY_ENABLED,
                    1,
                ),
            )
        } finally {
            uiAutomation.dropShellPermissionIdentity()
        }
    }

    private suspend fun awaitAccessibilityService(
        accessibilityManager: AccessibilityManager,
        serviceId: String,
    ) {
        val connectedBySystem = withTimeoutOrNull(15_000L) {
            while (true) {
                val enabledIds = accessibilityManager
                    .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                    .map { it.id }
                val realServiceConnected = AuraAccessibilityService.getInstance() != null
                if (accessibilityManager.isEnabled && serviceId in enabledIds && realServiceConnected) {
                    return@withTimeoutOrNull true
                }
                delay(50L)
            }
            @Suppress("UNREACHABLE_CODE")
            false
        }
        assertTrue(
            "Android did not enable and connect Aura service id=$serviceId. " +
                "secureEnabled=${Settings.Secure.getInt(
                    InstrumentationRegistry.getInstrumentation().targetContext.contentResolver,
                    Settings.Secure.ACCESSIBILITY_ENABLED,
                    0,
                )}; secureServices=${Settings.Secure.getString(
                    InstrumentationRegistry.getInstrumentation().targetContext.contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                )}; managerEnabled=${accessibilityManager.isEnabled}; " +
                "managerServices=${accessibilityManager.getEnabledAccessibilityServiceList(
                    AccessibilityServiceInfo.FEEDBACK_ALL_MASK,
                ).joinToString { it.id }}; realServiceConnected=${AuraAccessibilityService.getInstance() != null}; " +
                "${accessibilityDumpsys()} ",
            connectedBySystem == true,
        )
    }

    private suspend fun awaitFixtureReady(uiAutomation: UiAutomation) = withTimeout(10_000L) {
        while (true) {
            if (fixtureTextVisible(uiAutomation, GateAFixtureActivity.TARGET_TEXT)) return@withTimeout
            delay(50L)
        }
        @Suppress("UNREACHABLE_CODE")
        error("Gate A fixture Activity did not become the active accessible window")
    }

    private fun localTestStatus(baseUrl: String, path: String, bearer: String): Int {
        val connection = (URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 3_000
            readTimeout = 3_000
            setRequestProperty("Authorization", "Bearer $bearer")
        }
        return try {
            connection.responseCode
        } finally {
            connection.disconnect()
        }
    }

    private fun localTestBearer(
        baseUrl: String,
        endpoint: String = "/__phase3/test-token",
    ): String {
        val connection = (URL(baseUrl.trimEnd('/') + endpoint)
            .openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 3_000
            readTimeout = 3_000
        }
        return try {
            assertEquals("local harness must provide its ephemeral test bearer", 200, connection.responseCode)
            connection.inputStream.bufferedReader().use { it.readText() }
                .also { assertTrue("local harness returned an empty test bearer", it.isNotBlank()) }
        } finally {
            connection.disconnect()
        }
    }

    private fun fixtureTextVisible(uiAutomation: UiAutomation, text: String): Boolean =
        fixtureVisibleTexts(uiAutomation).any { it.contains(text, ignoreCase = true) }

    private fun fixtureVisibleTexts(uiAutomation: UiAutomation): List<String> {
        val root = uiAutomation.rootInActiveWindow ?: return emptyList()
        val texts = mutableListOf<String>()
        fun visit(node: android.view.accessibility.AccessibilityNodeInfo) {
            node.text?.toString()?.takeIf { it.isNotBlank() }?.let(texts::add)
            node.contentDescription?.toString()?.takeIf { it.isNotBlank() }?.let(texts::add)
            for (index in 0 until node.childCount) {
                node.getChild(index)?.let { child ->
                    visit(child)
                    child.recycle()
                }
            }
        }
        visit(root)
        root.recycle()
        return texts.distinct()
    }

    private suspend fun restoreAccessibilitySettings(
        snapshot: AccessibilitySettingsSnapshot,
        uiAutomation: UiAutomation,
        accessibilityManager: AccessibilityManager,
    ) {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        uiAutomation.adoptShellPermissionIdentity(Manifest.permission.WRITE_SECURE_SETTINGS)
        try {
            assertTrue(
                "Could not restore ENABLED_ACCESSIBILITY_SERVICES",
                Settings.Secure.putString(
                    context.contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                    snapshot.originalEnabledServices,
                ),
            )
            assertTrue(
                "Could not restore ACCESSIBILITY_ENABLED",
                Settings.Secure.putInt(
                    context.contentResolver,
                    Settings.Secure.ACCESSIBILITY_ENABLED,
                    snapshot.originalAccessibilityEnabled,
                ),
            )
        } finally {
            uiAutomation.dropShellPermissionIdentity()
        }

        val restored = withTimeoutOrNull(15_000L) {
            while (true) {
                val secureServices = Settings.Secure.getString(
                    context.contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                )
                val enabledIds = accessibilityManager
                    .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                    .map { it.id }
                val targetEnabled = snapshot.serviceId in enabledIds
                val settingsMatch = secureServices == snapshot.originalEnabledServices &&
                    Settings.Secure.getInt(
                        context.contentResolver,
                        Settings.Secure.ACCESSIBILITY_ENABLED,
                        0,
                    ) == snapshot.originalAccessibilityEnabled
                if (settingsMatch && targetEnabled == snapshot.serviceWasEnabled) return@withTimeoutOrNull true
                delay(50L)
            }
            @Suppress("UNREACHABLE_CODE")
            false
        }
        assertTrue(
            "Android accessibility settings did not return to their original state. " +
                "secureServices=${Settings.Secure.getString(
                    context.contentResolver,
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                )}; secureEnabled=${Settings.Secure.getInt(
                    context.contentResolver,
                    Settings.Secure.ACCESSIBILITY_ENABLED,
                    0,
                )}; managerServices=${accessibilityManager.getEnabledAccessibilityServiceList(
                    AccessibilityServiceInfo.FEEDBACK_ALL_MASK,
                ).joinToString { it.id }}",
            restored == true,
        )
        Log.i(GATE_A_TEST_TAG, "Restored Android accessibility settings; Aura previously enabled=${snapshot.serviceWasEnabled}")
    }

    private fun accessibilityDumpsys(): String {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val descriptor = automation.executeShellCommand("dumpsys accessibility")
        return android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor).bufferedReader().use { stream ->
            stream.readLines()
                .filter { it.contains("Bound services") || it.contains("Binding services") || it.contains("AuraAccessibilityService") }
                .take(12)
                .joinToString(" | ")
        }
    }

    private fun splitServiceIds(value: String?): List<String> =
        value.orEmpty().split(':').filter { it.isNotBlank() }

    private companion object {
        const val GATE_A_TEST_TAG = "AuraGateA"
    }

    private fun isEmulator(): Boolean =
        Build.FINGERPRINT.startsWith("generic") ||
            Build.FINGERPRINT.contains("emulator", ignoreCase = true) ||
            Build.MODEL.contains("sdk_gphone", ignoreCase = true) ||
            Build.MODEL.contains("Emulator", ignoreCase = true)

    private fun jsonResponse(body: String): MockResponse = MockResponse()
        .setHeader("Content-Type", "application/json")
        .setBody(body)

    private fun textArgs(text: String) = buildJsonObject { put("text", text) }

    private fun admit(
        lifecycle: DeviceActionLifecycle,
        runId: String,
        actionId: String,
        kind: DeviceActionStepKind,
        toolCallId: String,
        invocationId: String,
        candidateId: String,
        tool: String,
        args: JsonObject,
        recoveryStepId: String? = null,
    ): DeviceActionDispatch {
        val state = lifecycle.state(actionId) ?: error("logical action is missing")
        val candidateSet = DeviceActionCandidateSet.create(
            listOf(DeviceActionCandidate(candidateId, tool, args)),
        )
        val binding = lifecycle.registerCandidateSet(
            logicalActionId = actionId,
            expectedStateVersion = state.version,
            stepKind = kind,
            recoveryStepId = recoveryStepId,
            candidateSet = candidateSet,
        )
        return DeviceActionDispatch(
            logicalRunId = runId,
            logicalActionId = actionId,
            kind = kind,
            toolCallId = toolCallId,
            invocationId = invocationId,
            recoveryStepId = recoveryStepId,
            candidateSetHash = candidateSet.candidateSetHash,
            candidateId = candidateId,
            tool = tool,
            expectedStateVersion = binding.preparedStateVersion,
            canonicalArgs = args,
        )
    }

    private fun resultFor(
        dispatch: DeviceActionDispatch,
        outcome: DeviceActionOutcome,
        observationId: String? = null,
    ) = com.aura.companion.accessibility.DeviceActionResult(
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

    private fun assertLifecycleReject(message: String, block: () -> Unit) {
        try {
            block()
            throw AssertionError(message)
        } catch (_: DeviceActionRejectedException) {
            // Expected fail-closed denial.
        } catch (_: StaleDeviceActionStateException) {
            // Expected compare-and-set / unknown-outcome denial.
        }
    }

    private fun deleteStoreFiles(file: File) {
        file.delete()
        File(file.path + ".lock").delete()
        File(file.path + ".initialized").delete()
    }
}

/** Test-only UI: ACTION_CLICK changes only this fixture's counter. */
class GateAFixtureActivity : Activity() {
    @Volatile
    var clickCount: Int = 0
        private set

    private lateinit var counter: TextView

    override fun onCreate(savedInstanceState: android.os.Bundle?) {
        super.onCreate(savedInstanceState)
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }
        counter = TextView(this).apply { text = "clicks=0" }
        val target = Button(this).apply {
            text = TARGET_TEXT
            setOnClickListener {
                clickCount += 1
                counter.text = "clicks=$clickCount"
            }
        }
        column.addView(counter)
        if (intent.getBooleanExtra(EXTRA_TARGET_VISIBLE, true)) {
            column.addView(target)
        }
        setContentView(column)
    }

    companion object {
        const val TARGET_TEXT = "AURA Gate A target"
        const val EXTRA_TARGET_VISIBLE = "gateA.targetVisible"
    }
}
