package com.aura.companion.sync

import android.content.Context
import androidx.work.*
import com.aura.companion.AuraApplication
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.CancellationException
import java.util.concurrent.TimeUnit

class SyncFallbackWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as AuraApplication).container
        if (!container.settings.current.syncEnabled || !container.settings.current.isConfigured) return Result.success()
        return try {
            val completed = withTimeoutOrNull(25_000) { container.syncClient.syncCycle() }
            if (completed == null) Result.retry() else Result.success()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) { Result.retry() }
    }
    companion object {
        private const val NAME = "aura-background-sync"
        fun schedule(context: Context) {
            val work = PeriodicWorkRequestBuilder<SyncFallbackWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.KEEP, work)
        }
        fun cancel(context: Context) { WorkManager.getInstance(context).cancelUniqueWork(NAME) }
    }
}
