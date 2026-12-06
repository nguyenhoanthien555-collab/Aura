package com.aura.companion.ui.hub

import androidx.lifecycle.viewModelScope
import com.aura.companion.data.AuraError
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.AuraResult
import com.aura.companion.data.remote.ApiFactory
import com.aura.companion.data.remote.MindStateDto
import com.aura.companion.data.settings.FakeSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class MindAndAutonomyTest {

    private lateinit var server: MockWebServer
    private val viewModels = mutableListOf<HubViewModel>()
    private val recordedPosts = mutableListOf<Pair<String, String>>()

    private var mindStateRoute: () -> MockResponse = { ok(MIND_STATE_JSON) }
    private var autonomyLevelRoute: () -> MockResponse = {
        ok("""{"autonomy_level":"L3","label":"Trusted workflow (auto-executes allowlisted safe/sensitive tools)"}""")
    }
    private var killSwitchActive = false
    private var killSwitchRoute: (String) -> MockResponse = { body ->
        val reset = body.contains("\"reset\"") || body.contains("\"active\":false")
        killSwitchActive = !reset
        val reason = if (killSwitchActive) "android_manual_stop" else ""
        ok("""{"kill_switch":{"active":$killSwitchActive,"reason":"$reason","generation":2}}""")
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
        killSwitchActive = false
        recordedPosts.clear()

        server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path.orEmpty()
                return when {
                    path.startsWith("/api/brain/mind-state") -> mindStateRoute()
                    path.startsWith("/api/autonomy/level") -> {
                        val body = request.body.readUtf8()
                        recordedPosts += path to body
                        autonomyLevelRoute()
                    }
                    path.startsWith("/api/autonomy/kill") -> {
                        val body = request.body.readUtf8()
                        recordedPosts += path to body
                        killSwitchRoute(body)
                    }
                    path.startsWith("/api/health") -> ok("""{"status":"ok","version":"2.2.0","uptime_seconds":12.0}""")
                    path.startsWith("/api/settings") -> ok("""{"effective":{"llm":{"provider":"custom","gemini_model":"glm-4-9b-0414-abliterated"}},"providers":{"persistent":true,"persistence_note":""},"configurable":["llm.provider"]}""")
                    path.startsWith("/api/providers/health") -> ok("""{"requested":"custom","active":"custom","chain":["custom"],"in_fallback":false,"problems":[],"ready":true}""")
                    path.startsWith("/api/providers") -> ok("""{"providers":[],"primary":"custom","fallback_providers":[],"active_chain":"custom","key_storage":{"persistent":true,"persistence_note":""}}""")
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }
        server.start()
    }

    @After
    fun tearDown() {
        runBlocking {
            viewModels.forEach { vm ->
                val job = vm.viewModelScope.coroutineContext[Job] ?: return@forEach
                withTimeoutOrNull(TIMEOUT_MS) { job.cancelAndJoin() }
            }
        }
        viewModels.clear()
        if (::server.isInitialized) server.shutdown()
        Dispatchers.resetMain()
    }

    @Test
    fun `MindStateDto parses rust mind-state payload including PAD, kill switch, and inner thought`() {
        val dto = ApiFactory.json.decodeFromString(MindStateDto.serializer(), MIND_STATE_JSON)

        assertEquals("L2", dto.autonomyLevel)
        assertFalse(dto.killSwitch.active)
        assertEquals("curious", dto.mood)
        assertEquals(0.42, dto.affect.pad.pleasure, 0.0001)
        assertEquals(0.28, dto.affect.pad.arousal, 0.0001)
        assertEquals(0.15, dto.affect.pad.dominance, 0.0001)
        assertEquals(7L, dto.tickCount)
        assertEquals("Cậu đang debug phần Android sync, để tớ quan sát kỹ nhé.", dto.latestThoughtSummary())
    }

    @Test
    fun `MindStateDto falls back to reason when outcome is killed or skipped`() {
        val killedJson = """
            {
              "autonomy_level": "L1",
              "kill_switch": {"active": true, "reason": "manual_stop", "generation": 1},
              "mood": "neutral",
              "tick_count": 3,
              "last_event": {
                "tick_index": 3,
                "now_ms": 1234,
                "outcome": {"status": "killed", "reason": "manual_stop"}
              }
            }
        """.trimIndent()

        val dto = ApiFactory.json.decodeFromString(MindStateDto.serializer(), killedJson)
        assertTrue(dto.killSwitch.active)
        assertEquals("manual_stop", dto.killSwitch.reason)
        assertEquals("manual_stop", dto.latestThoughtSummary())
    }

    @Test
    fun `AuraRepository round-trips mindState, autonomy level, and kill-switch reset`() = runBlocking {
        val settings = FakeSettings(
            serverUrl = server.url("/").toString().trimEnd('/'),
            authToken = "secret",
        )
        val repo = AuraRepository(settings)

        val mindRes = repo.mindState()
        assertTrue(mindRes is AuraResult.Ok)
        assertEquals("L2", (mindRes as AuraResult.Ok).value.autonomyLevel)

        val levelRes = repo.setAutonomyLevel("L3")
        assertTrue(levelRes is AuraResult.Ok)
        assertEquals("L3", (levelRes as AuraResult.Ok).value.autonomyLevel)

        val killRes = repo.setKillSwitch(active = true, reason = "panic_button")
        assertTrue(killRes is AuraResult.Ok)
        assertTrue((killRes as AuraResult.Ok).value.killSwitch.active)

        val resetRes = repo.setKillSwitch(active = false, reason = "resume_ok")
        assertTrue(resetRes is AuraResult.Ok)
        assertFalse((resetRes as AuraResult.Ok).value.killSwitch.active)

        assertTrue(recordedPosts.any { it.first == "/api/autonomy/level" && it.second.contains("\"level\":\"L3\"") })
        assertTrue(recordedPosts.any { it.first == "/api/autonomy/kill" && it.second.contains("\"active\":true") })
        assertTrue(recordedPosts.any { it.first == "/api/autonomy/kill" && it.second.contains("\"action\":\"reset\"") })
    }

    @Test
    fun `AuraRepository returns NotSupported on 404 from older Python backend`() = runBlocking {
        mindStateRoute = { MockResponse().setResponseCode(404) }
        val settings = FakeSettings(
            serverUrl = server.url("/").toString().trimEnd('/'),
            authToken = "secret",
        )
        val repo = AuraRepository(settings)

        val res = repo.mindState()
        assertTrue(res is AuraResult.Failed)
        assertEquals(AuraError.NotSupported, (res as AuraResult.Failed).error)
    }

    @Test
    fun `HubViewModel loads mind state and handles autonomy dial and kill-switch transitions`() = runBlocking {
        val vm = hub()
        val loaded = await(vm, "mind state loaded") { it.mind.loaded }

        assertTrue(loaded.connected)
        assertTrue(loaded.mind.supported)
        assertEquals("L2", loaded.mind.autonomyLevel)
        assertEquals("curious", loaded.mind.mood)
        assertEquals(0.42, loaded.mind.padPleasure, 0.0001)
        assertEquals(7L, loaded.mind.tickCount)
        assertNotNull(loaded.mind.latestThought)

        vm.setAutonomyLevel("L3")
        val dialed = await(vm, "autonomy updated to L3") { it.mind.autonomyLevel == "L3" && !it.mind.pendingAction }
        assertTrue(dialed.mind.autonomyLabel.contains("Trusted workflow"))

        vm.setKillSwitchActive(true, reason = "android_manual_stop")
        val killed = await(vm, "kill switch activated") { it.mind.killSwitchActive && !it.mind.pendingAction }
        assertEquals(Notice.Kind.Warning, killed.notice?.kind)

        vm.setKillSwitchActive(false, reason = "android_resume")
        val resumed = await(vm, "kill switch reset") { !it.mind.killSwitchActive && !it.mind.pendingAction }
        assertEquals(Notice.Kind.Info, resumed.notice?.kind)
    }

    @Test
    fun `HubViewModel handles 404 mind-state gracefully without breaking legacy Python hub flows`() = runBlocking {
        mindStateRoute = { MockResponse().setResponseCode(404) }

        val vm = hub()
        val state = await(vm, "legacy settings loaded and mind marked unsupported") {
            it.server.loaded && !it.mind.supported
        }

        assertTrue(state.connected)
        assertTrue(state.settingsAvailable)
        assertFalse(state.mind.supported)
        assertFalse(state.mind.loaded)
        assertNull(state.error)
        assertNull(state.notice)
    }

    @Test
    fun `HubViewModel standalone mode keeps mind state inactive`() = runBlocking {
        val settings = FakeSettings(
            intelligenceMode = "direct_web",
            serverUrl = server.url("/").toString().trimEnd('/'),
            authToken = "secret",
        )
        val vm = HubViewModel(settings, AuraRepository(settings)).also { viewModels += it }
        val state = await(vm, "standalone state") { !it.loading }

        assertFalse(state.connected)
        assertFalse(state.mind.loaded)
        assertEquals(0, recordedPosts.size)
    }

    private fun hub(): HubViewModel {
        val settings = FakeSettings(
            serverUrl = server.url("/").toString().trimEnd('/'),
            authToken = "secret",
        )
        return HubViewModel(settings, AuraRepository(settings)).also { viewModels += it }
    }

    private suspend fun await(
        vm: HubViewModel,
        label: String,
        predicate: (HubUiState) -> Boolean,
    ): HubUiState = withTimeout(TIMEOUT_MS) {
        try {
            vm.state.first(predicate)
        } catch (e: Exception) {
            throw AssertionError("Timed out waiting for: $label (last=${vm.state.value})", e)
        }
    }

    private fun ok(body: String) = MockResponse()
        .setResponseCode(200)
        .addHeader("Content-Type", "application/json")
        .setBody(body)

    companion object {
        private const val TIMEOUT_MS = 5_000L

        private const val MIND_STATE_JSON = """
            {
              "autonomy_level": "L2",
              "kill_switch": {
                "active": false,
                "reason": "",
                "generation": 0
              },
              "affect": {
                "pad": {
                  "pleasure": 0.42,
                  "arousal": 0.28,
                  "dominance": 0.15
                },
                "drives": {
                  "boredom": 0.12,
                  "curiosity": 0.65,
                  "social_energy": 0.80,
                  "playfulness": 0.35
                }
              },
              "mood": "curious",
              "tick_count": 7,
              "pending_impulses": 1,
              "in_focus_mode": false,
              "in_voice_call": false,
              "last_event": {
                "tick_index": 7,
                "now_ms": 1733470000000,
                "outcome": {
                  "status": "thought_applied",
                  "thought": {
                    "inner_thought": "Cậu đang debug phần Android sync, để tớ quan sát kỹ nhé.",
                    "intent": "reflect",
                    "spoken_text": null,
                    "pad_delta": {"pleasure": 0.02, "arousal": 0.01, "dominance": 0.0}
                  },
                  "effective_intent": "reflect",
                  "spoken_text": null
                },
                "mood": "curious",
                "autonomy_level": "L2"
              }
            }
        """
    }
}
