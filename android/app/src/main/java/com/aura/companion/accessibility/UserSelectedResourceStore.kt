package com.aura.companion.accessibility

import android.content.Context
import android.content.Intent
import android.net.Uri
import com.aura.companion.data.remote.UserSelectedResourceDto
import kotlinx.serialization.json.Json

/** Stores one user-selected SAF handle and only its explicit URI grant metadata. */
internal class UserSelectedResourceStore(context: Context) {
    private val appContext = context.applicationContext
    private val preferences = appContext.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    fun get(): UserSelectedResourceDto? = runCatching {
        val encoded = preferences.getString(KEY_SELECTION, null) ?: return null
        json.decodeFromString(UserSelectedResourceDto.serializer(), encoded)
    }.getOrNull()

    fun save(resource: UserSelectedResourceDto): Boolean {
        val previous = get()
        val encoded = runCatching {
            json.encodeToString(UserSelectedResourceDto.serializer(), resource)
        }.getOrNull()
        if (encoded == null || !preferences.edit().putString(KEY_SELECTION, encoded).commit()) {
            if (previous?.resourceUri != resource.resourceUri) release(resource)
            return false
        }
        previous?.takeIf { it.resourceUri != resource.resourceUri }?.let(::release)
        return true
    }

    private fun release(resource: UserSelectedResourceDto) {
        if (!resource.persistableGrant) return
        val modes = (if (resource.readGranted) Intent.FLAG_GRANT_READ_URI_PERMISSION else 0) or
            (if (resource.writeGranted) Intent.FLAG_GRANT_WRITE_URI_PERMISSION else 0)
        if (modes != 0) {
            runCatching {
                appContext.contentResolver.releasePersistableUriPermission(
                    Uri.parse(resource.resourceUri),
                    modes,
                )
            }
        }
    }

    private companion object {
        const val PREFERENCES = "user_selected_resource"
        const val KEY_SELECTION = "latest_selection"
    }
}
