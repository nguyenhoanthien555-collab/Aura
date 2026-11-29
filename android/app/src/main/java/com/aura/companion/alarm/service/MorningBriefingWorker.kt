package com.aura.companion.alarm.service

import android.content.Context
import androidx.work.*
import com.aura.companion.AuraApplication
import com.aura.companion.alarm.data.CachedMorningBriefing
import com.aura.companion.alarm.data.MorningBriefingCache
import com.aura.companion.data.AuraResult
import com.aura.companion.data.remote.ApiFactory
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.coroutines.resume

class MorningBriefingWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context,params) {
    override suspend fun doWork(): Result {
        val alarmId=inputData.getString("alarm_id") ?: return Result.failure()
        val trigger=inputData.getLong("trigger",0)
        if(trigger<System.currentTimeMillis()-60_000) return Result.success()
        val container=(applicationContext as AuraApplication).container
        val settings=container.settings.current
        if(!settings.isConfigured) return Result.success()
        try {
            val result=container.repository.morningBriefing()
            if(result !is AuraResult.Ok) return Result.retry()
            val briefing=result.value
            val expected=java.time.Instant.ofEpochMilli(trigger).atZone(java.time.ZoneId.of(briefing.timezone)).toLocalDate().toString()
            if(briefing.date!=expected) return Result.success()
            val body=buildJsonObject { put("text",briefing.text) }.toString().toRequestBody("application/json".toMediaType())
            val request=Request.Builder().url(settings.serverUrl.trimEnd('/')+"/api/voice/tts").post(body).build()
            val call=ApiFactory.client(container.settings).newCall(request)
            val bytes=suspendCancellableCoroutine<ByteArray?> { continuation ->
                continuation.invokeOnCancellation {call.cancel()}
                call.enqueue(object:Callback {
                    override fun onFailure(call:Call,e:IOException) { if(continuation.isActive)continuation.resume(null) }
                    override fun onResponse(call:Call,response:Response) {
                        val data=runCatching { response.use {
                            if(!it.isSuccessful) return@use null
                            val stream=it.body?.byteStream() ?: return@use null
                            val output=java.io.ByteArrayOutputStream()
                            val buffer=ByteArray(8192)
                            while(output.size()<=2*1024*1024) {
                                val count=stream.read(buffer)
                                if(count<0)break
                                output.write(buffer,0,count)
                            }
                            val payload=output.toByteArray()
                            payload.takeIf { data -> data.isNotEmpty() && data.size<=2*1024*1024 }
                        }}.getOrNull()
                        if(continuation.isActive)continuation.resume(data)
                    }
                })
            } ?: return Result.retry()
            if(container.settings.current.serverUrl!=settings.serverUrl) return Result.success()
            MorningBriefingCache(applicationContext.cacheDir,alarmId).write(
                CachedMorningBriefing(briefing.text,settings.serverUrl,trigger+2*60*60*1000),bytes)
            return Result.success()
        } catch(cancelled:CancellationException) {throw cancelled}
        catch(_:Exception) {return Result.retry()}
    }
    companion object {
        fun schedule(context:Context,alarmId:String,trigger:Long) {
            val work=OneTimeWorkRequestBuilder<MorningBriefingWorker>()
                .setInitialDelay((trigger-System.currentTimeMillis()-5*60*1000).coerceAtLeast(0),TimeUnit.MILLISECONDS)
                .setInputData(workDataOf("alarm_id" to alarmId,"trigger" to trigger))
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build()
            WorkManager.getInstance(context).enqueueUniqueWork("aura-briefing-$alarmId",ExistingWorkPolicy.REPLACE,work)
        }
        fun cancel(context:Context,alarmId:String) {WorkManager.getInstance(context).cancelUniqueWork("aura-briefing-$alarmId")}
    }
}
