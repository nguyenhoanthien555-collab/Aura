package com.aura.companion.work

import android.app.Notification
import android.app.NotificationManager
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import com.aura.companion.AuraApplication
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NotificationBridgeTest {
    @Test
    fun workerDisplaysLoopbackNotification() {
        val arguments = InstrumentationRegistry.getArguments()
        val port = arguments.getString("fixturePort")?.toIntOrNull()
        assumeTrue("Requires the dedicated loopback fixture", port != null && port in 1..65535)
        val app = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext as AuraApplication
        val notifications = app.getSystemService(NotificationManager::class.java)
        val settings = app.container.settings
        val previous = settings.current
        val work = WorkManager.getInstance(app)
        val request = OneTimeWorkRequestBuilder<NotificationWorker>().build()
        try {
            settings.setConnection("http://10.0.2.2:$port", "fixture-token")
            settings.setNotifications(true)
            work.enqueue(request).result.get(5, TimeUnit.SECONDS)
            val deadline = SystemClock.elapsedRealtime() + TimeUnit.SECONDS.toMillis(25)
            var state: WorkInfo.State?
            do {
                state = work.getWorkInfoById(request.id).get(5, TimeUnit.SECONDS)?.state
                if (state?.isFinished == true) break
                SystemClock.sleep(100)
            } while (SystemClock.elapsedRealtime() < deadline)
            assertEquals(WorkInfo.State.SUCCEEDED, state)
            val posted = notifications.activeNotifications.filter {
                it.notification.extras.getCharSequence(Notification.EXTRA_TEXT).toString() == "Yuna fixture notification"
            }
            assertEquals(1, posted.size)
            notifications.cancel(posted.single().id)
        } finally {
            work.cancelWorkById(request.id).result.get(5, TimeUnit.SECONDS)
            settings.setConnection(previous.serverUrl, previous.authToken)
            settings.setNotifications(previous.notificationsEnabled)
        }
    }
}
