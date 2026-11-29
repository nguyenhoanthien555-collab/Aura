package com.aura.companion.sync

import com.aura.companion.data.remote.ApiFactory
import com.aura.companion.data.settings.AuraSettings
import com.aura.companion.data.settings.SettingsProvider
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

@Serializable
data class TrustedCoreProfile(val id:String,val url:String,val token:String) {
    fun valid():Boolean {
        val parsed=url.toHttpUrlOrNull() ?: return false
        return parsed.scheme=="https" && parsed.username.isEmpty() && parsed.password.isEmpty() &&
            parsed.query==null && parsed.fragment==null && token.isNotBlank()
    }
    override fun toString()="TrustedCoreProfile(id=$id, token=***)"
}

interface TrustedCoreStore {
    fun trustedProfiles():List<TrustedCoreProfile>
    fun trustedCoreId():String
    fun activateTrustedProfile(profile:TrustedCoreProfile,expectedCoreId:String):Boolean
}

/** Only explicit TLS profiles are probed. Beacons never enter this selector. */
class TrustedCoreRoaming(private val probe:suspend(TrustedCoreProfile)->String?) {
    suspend fun choose(coreId:String,profiles:List<TrustedCoreProfile>):TrustedCoreProfile? {
        if(coreId.isBlank())return null
        for(profile in profiles.take(2)) {
            if(!profile.valid())continue
            val identity=try { probe(profile) } catch(cancelled:CancellationException){throw cancelled}
                catch(_:Exception){null}
            if(identity==coreId)return profile
        }
        return null
    }
    companion object {
        suspend fun identity(profile:TrustedCoreProfile,base:AuraSettings):String? {
            if(!profile.valid())return null
            val frozen=object:SettingsProvider {
                override val current=base.copy(serverUrl=profile.url,authToken=profile.token)
                override val settings=MutableStateFlow(current)
            }
            return try { withTimeoutOrNull(6_000) {
                val response=ApiFactory.create(frozen,profile.url).coreIdentity()
                if(response.isSuccessful)response.body()?.coreId?.takeIf {it.isNotBlank()} else null
            }} catch(cancelled:CancellationException){throw cancelled}
              catch(_:Exception){null}
        }
    }
}
