package com.aura.companion.notifications

import android.net.Uri
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

/** Requires the explicit emulator-only QA fixture. Never sends an external message. */
class NotificationReplyInstrumentedTest {
    @Test fun realRemoteInputReceivesExactBodyOnceAndAccessRevocationRefuses() {
        val instrumentation=InstrumentationRegistry.getInstrumentation()
        val context=instrumentation.targetContext
        val component="com.aura.companion/.notifications.AuraNotificationListener"
        fun shell(command:String) { instrumentation.uiAutomation.executeShellCommand(command).use {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(it).use { stream -> stream.readBytes() }
        } }
        fun await(condition:()->Boolean) {
            val deadline=System.nanoTime()+20_000_000_000L
            while(!condition() && System.nanoTime()<deadline)Thread.sleep(100)
            assertTrue("Native reply condition did not settle",condition())
        }
        shell("cmd notification allow_listener $component")
        try {
            await { NotificationReplyBridge.listener != null }
            instrumentation.runOnMainSync { NotificationReplyBridge.setContentEnabled(context,true) }
            shell("am start -n com.zing.zalo/com.aura.qa.notification.FixtureActivity")
            await { NotificationReplyBridge.inbox.snapshot().any { it.recipient=="Aura QA Alice" && it.canReply } }
            val message=NotificationReplyBridge.inbox.snapshot().single { it.recipient=="Aura QA Alice" }
            val draft=NotificationReplyBridge.prepare(context,message.id,"Synthetic Aura QA reply")
            val args=buildJsonObject {
                for(key in listOf("draft_id","fingerprint","package_name","recipient","message"))put(key,draft.getValue(key))
            }
            val submitted=NotificationReplyBridge.submit(context,args)
            assertEquals("submitted",submitted.getValue("status").jsonPrimitive.content)
            assertFalse(submitted.getValue("delivery_confirmed").jsonPrimitive.boolean)
            val uri=Uri.parse("content://com.aura.qa.notification")
            await { context.contentResolver.call(uri,"result",null,null)?.getInt("count")==1 }
            assertEquals("Synthetic Aura QA reply",context.contentResolver.call(uri,"result",null,null)?.getString("reply"))
            try { NotificationReplyBridge.submit(context,args);fail("Consumed draft replayed") } catch (_:IllegalArgumentException) {}
            assertEquals(1,context.contentResolver.call(uri,"result",null,null)?.getInt("count"))
            instrumentation.runOnMainSync { NotificationReplyBridge.setContentEnabled(context,false) }
            try { NotificationReplyBridge.observe(context);fail("Revoked content access was accepted") } catch (_:SecurityException) {}
        } finally {
            instrumentation.runOnMainSync { NotificationReplyBridge.setContentEnabled(context,false) }
            shell("cmd notification disallow_listener $component")
        }
    }
}
