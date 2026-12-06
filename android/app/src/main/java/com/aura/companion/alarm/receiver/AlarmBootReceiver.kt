package com.aura.companion.alarm.receiver

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.aura.companion.alarm.data.AlarmStore
import com.aura.companion.alarm.service.AlarmScheduler

/**
 * Dedicated exported receiver strictly for restoring scheduled Yuna alarms after reboot.
 * Keeps [AuraAlarmReceiver] non-exported (`android:exported="false"`).
 */
class AlarmBootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        Log.i(TAG, "Device reboot completed; restoring all active Yuna alarms...")
        val store = AlarmStore(context)
        val scheduler = AlarmScheduler(context, store)
        scheduler.rescheduleAll()
    }

    companion object {
        private const val TAG = "AlarmBootReceiver"
    }
}
