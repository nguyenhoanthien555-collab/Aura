package com.aura.companion.data.remote

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class BriefingDto(
    val text: String,
    val date: String,
    @SerialName("generated_at") val generatedAt: String,
    val timezone: String,
    val priorities: List<String> = emptyList(),
)

@Serializable
data class CoreIdentityDto(@SerialName("core_id") val coreId:String)
