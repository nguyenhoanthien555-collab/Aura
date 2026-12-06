package com.aura.companion.data.actions

import com.aura.companion.alarm.data.IAlarmStore
import com.aura.companion.alarm.model.AuraAlarm
import com.aura.companion.data.AuraRepository
import com.aura.companion.data.chat.InMemoryConversationStore
import com.aura.companion.data.settings.FakeSettings
import com.aura.companion.ui.chat.ChatViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.Calendar

@OptIn(ExperimentalCoroutinesApi::class)
class VerifiedPhoneActionsTest {

    private class FakeAlarmStore : IAlarmStore {
        private val items = mutableListOf<AuraAlarm>()
        private val _flow = MutableStateFlow<List<AuraAlarm>>(emptyList())
        override val alarms: StateFlow<List<AuraAlarm>> = _flow.asStateFlow()
        override fun getAll(): List<AuraAlarm> = items.toList()
        override fun get(id: String): AuraAlarm? = items.firstOrNull { it.id == id }
        override fun save(alarm: AuraAlarm): AuraAlarm {
            items.removeAll { it.id == alarm.id }
            items.add(alarm)
            _flow.value = items.toList()
            return alarm
        }
        override fun delete(id: String): Boolean {
            val removed = items.removeAll { it.id == id }
            _flow.value = items.toList()
            return removed
        }
        override fun toggle(id: String, enabled: Boolean): AuraAlarm? {
            val idx = items.indexOfFirst { it.id == id }
            if (idx < 0) return null
            val updated = items[idx].copy(isEnabled = enabled)
            items[idx] = updated
            _flow.value = items.toList()
            return updated
        }
        override fun calculateNextTriggerMillis(alarm: AuraAlarm, nowMillis: Long): Long =
            LocalActionPlanner.computeNextTriggerMillis(alarm.hour, alarm.minute, alarm.repeatDays, nowMillis)
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `F5-01 how-to questions never trigger local action proposals`() {
        assertNull(LocalActionPlanner.plan("Hướng dẫn anh cách đặt báo thức 7h sáng"))
        assertNull(LocalActionPlanner.plan("Làm sao để mở ứng dụng YouTube nhanh hơn?"))
        assertNull(LocalActionPlanner.plan("Chỉ cho anh cách nhắn tin SMS"))
    }

    @Test
    fun `A01 multi-app match requires user disambiguation before execution`() {
        val apps = listOf(
            InstalledAppChoice("com.google.android.youtube", "YouTube"),
            InstalledAppChoice("com.google.android.apps.youtube.music", "YouTube Music"),
        )
        val proposal = LocalActionPlanner.plan("Mở YouTube giúp anh", installedApps = apps)
        assertNotNull(proposal)
        // Exact match on "YouTube" wins directly
        assertEquals(ActionTaskStatus.AWAITING_CONFIRMATION, proposal!!.status)
        assertEquals("com.google.android.youtube", proposal.params["package_name"])

        // Partial match on "tube" matches BOTH apps -> NEEDS_INPUT disambiguation
        val ambiguous = LocalActionPlanner.plan("Mở tube giúp anh", installedApps = apps)
        assertNotNull(ambiguous)
        assertEquals(ActionTaskStatus.NEEDS_INPUT, ambiguous!!.status)
        assertEquals(2, ambiguous.ambiguousChoices.size)
    }

    @Test
    fun `A02 alarm parsing handles Vietnamese AM PM midnight and verifies AlarmStore write`() {
        val cal = Calendar.getInstance().apply {
            set(2026, Calendar.DECEMBER, 3, 22, 30, 0)
            set(Calendar.MILLISECOND, 0)
        }
        val proposal = LocalActionPlanner.plan(
            rawInput = "Đặt báo thức 7h30 sáng mai nhắc uống nước",
            nowMillis = cal.timeInMillis,
        )
        assertNotNull(proposal)
        assertEquals("7", proposal!!.params["hour"])
        assertEquals("30", proposal.params["minute"])
        assertTrue(proposal.summary.contains("ngày mai"))

        val fakeStore = FakeAlarmStore()
        var scheduledCount = 0
        val executor = LocalActionExecutor(
            alarmStoreOverride = fakeStore,
            alarmScheduleAction = { scheduledCount++ },
        )
        val result = executor.execute(proposal, proposal.fingerprint)
        assertEquals(ActionTaskStatus.VERIFIED_SUCCESS, result.status)
        assertEquals(1, fakeStore.getAll().size)
        assertEquals(1, scheduledCount)
        assertEquals("07:30", fakeStore.getAll().first().formattedTime)
    }

    @Test
    fun `A03 editing any parameter invalidates old approval fingerprint and blocks stale approval`() {
        val proposal = LocalActionPlanner.plan("Đặt báo thức 6h sáng")!!
        val originalFp = proposal.fingerprint

        val edited = proposal.withUpdatedParams(
            proposal.params + ("hour" to "8") + ("time" to "08:00")
        )
        assertNotEquals(originalFp, edited.fingerprint)

        val fakeStore = FakeAlarmStore()
        val executor = LocalActionExecutor(alarmStoreOverride = fakeStore, alarmScheduleAction = {})

        // Executing edited proposal with OLD fingerprint MUST be rejected (A03)
        val rejected = executor.execute(edited, approvedFingerprint = originalFp)
        assertEquals(ActionTaskStatus.AWAITING_CONFIRMATION, rejected.status)
        assertTrue(fakeStore.getAll().isEmpty())

        // Executing with NEW fingerprint succeeds
        val ok = executor.execute(edited, approvedFingerprint = edited.fingerprint)
        assertEquals(ActionTaskStatus.VERIFIED_SUCCESS, ok.status)
        assertEquals(1, fakeStore.getAll().size)
    }

    @Test
    fun `A04 unknown result fingerprint cannot be replayed automatically`() {
        val proposal = LocalActionPlanner.plan("Đặt báo thức 9h sáng")!!
        val fakeStore = FakeAlarmStore()
        val executor = LocalActionExecutor(alarmStoreOverride = fakeStore, alarmScheduleAction = {})

        val unknown = executor.recordUnknownResult(proposal, "Hết thời gian chờ phản hồi từ hệ thống.")
        assertEquals(ActionTaskStatus.UNKNOWN_RESULT, unknown.status)

        // Attempting to re-execute same fingerprint MUST stay UNKNOWN_RESULT without duplicating alarm
        val replayAttempt = executor.execute(proposal, proposal.fingerprint)
        assertEquals(ActionTaskStatus.UNKNOWN_RESULT, replayAttempt.status)
        assertTrue(fakeStore.getAll().isEmpty())
    }

    @Test
    fun `A06 standard flavor honestly reports Accessibility automation unavailability`() {
        val proposal = LocalActionPlanner.plan(
            rawInput = "Tự cuộn TikTok giúp anh",
            accessibilityAutomationAvailable = false,
        )
        assertNotNull(proposal)
        assertEquals(LocalActionKind.SCREEN_AUTOMATION_UNAVAILABLE, proposal!!.kind)
        assertEquals(ActionTaskStatus.FAILED, proposal.status)
        assertTrue(proposal.summary.contains("Standard"))
    }

    @Test
    fun `ChatViewModel surfaces verified alarm task card and executes only after user approval`() = runBlocking {
        val fakeStore = FakeAlarmStore()
        val executor = LocalActionExecutor(alarmStoreOverride = fakeStore, alarmScheduleAction = {})
        val store = InMemoryConversationStore()
        val settings = FakeSettings(intelligenceMode = "direct_gemini_web")
        val repo = AuraRepository(settings, session = store)
        val vm = ChatViewModel(
            repository = repo,
            settings = settings,
            transcript = store,
            isOnline = { true },
            localActionExecutor = executor,
        )

        vm.onDraftChanged("Đặt báo thức 6h45 sáng mai")
        vm.send()
        Thread.sleep(80)

        val pending = vm.state.value.activeLocalAction
        assertNotNull(pending)
        assertEquals(ActionTaskStatus.AWAITING_CONFIRMATION, pending!!.status)
        assertTrue(fakeStore.getAll().isEmpty()) // NOT executed before confirmation

        vm.approveLocalAction(pending.id, pending.fingerprint)
        assertEquals(ActionTaskStatus.VERIFIED_SUCCESS, vm.state.value.activeLocalAction!!.status)
        assertEquals(1, fakeStore.getAll().size)
        assertTrue(vm.state.value.messages.last().verified == true)
    }
}
