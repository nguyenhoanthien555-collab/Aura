package com.aura.companion.data.settings

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Where the server URL and the bearer token live.
 *
 * The token is a credential, so it goes in EncryptedSharedPreferences -
 * backed by a key in the Android Keystore, which means it is not readable
 * from a backup, from another app, or from an adb pull on an unrooted
 * device.
 *
 * Neither value is ever compiled into the APK. A user types them once at
 * first run, which is also what lets the same APK point at a laptop today
 * and a cloud URL tomorrow without a rebuild.
 *
 * Nothing here is ever logged. `toString` is overridden away from the
 * default for exactly that reason.
 */
class SettingsStore(context: Context) : DeviceSettings, com.aura.companion.sync.TrustedCoreStore {

    private val prefs: SharedPreferences = create(context)

    init {
        migrate()
    }

    private val _settings = MutableStateFlow(read())
    override val settings: StateFlow<AuraSettings> = _settings.asStateFlow()

    override val current: AuraSettings get() = _settings.value

    private fun create(context: Context): SharedPreferences {
        return try {
            createEncryptedPreferences(context)
        } catch (firstError: Exception) {
            Log.w(TAG, "Encrypted settings could not be opened; resetting the encrypted store", firstError)
            runCatching { context.deleteSharedPreferences(FILE) }
            try {
                java.security.KeyStore.getInstance("AndroidKeyStore").apply {
                    load(null)
                    deleteEntry(MasterKey.DEFAULT_MASTER_KEY_ALIAS)
                }
            } catch (resetError: Exception) {
                firstError.addSuppressed(resetError)
            }
            createEncryptedPreferences(context)
        }
    }

    private fun createEncryptedPreferences(context: Context): SharedPreferences {
        val key = MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()

        return EncryptedSharedPreferences.create(
            context,
            FILE,
            key,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    private fun migrate() {
        val currentVersion = prefs.getInt(KEY_VERSION, 0)
        if (currentVersion < CURRENT_VERSION) {
            val editor = prefs.edit()
            if (currentVersion < CREDENTIAL_RESET_VERSION) {
                // Credentials embedded in older builds must not survive an upgrade.
                // The owner re-enters rotated credentials through Connection settings.
                editor.remove(KEY_TOKEN)
                editor.remove(KEY_CHATGPT_SESSION_TOKEN)
                editor.remove(KEY_TOKEN_SEED)
            }
            if (!prefs.contains(KEY_SCREEN)) {
                editor.putBoolean(KEY_SCREEN, true)
            }
            if (!prefs.contains(KEY_UPLOAD)) {
                editor.putBoolean(KEY_UPLOAD, true)
            }
            if (!prefs.contains(KEY_SYNC)) {
                editor.putBoolean(KEY_SYNC, true)
            }
            if (!prefs.contains(KEY_DEVICE_INTEGRATION)) {
                editor.putBoolean(KEY_DEVICE_INTEGRATION, true)
            }
            if (!prefs.contains(KEY_NOTIFICATIONS)) {
                editor.putBoolean(KEY_NOTIFICATIONS, true)
            }
            if (!prefs.contains(KEY_DYNAMIC)) {
                // Aura's own indigo-violet identity by default rather than the
                // wallpaper's colours: on Android 12+ dynamic colour otherwise
                // wins and the hand-picked scheme is never seen.
                editor.putBoolean(KEY_DYNAMIC, false)
            }
            // One-time reveal: installs from before the redesign defaulted
            // dynamic colour ON, which hid the rebuilt theme. Flip it off once
            // so the new look shows; the user may turn it back on afterward and
            // that choice sticks, because this runs only until the flag is set.
            if (!prefs.contains(KEY_DYNAMIC_REVEAL)) {
                editor.putBoolean(KEY_DYNAMIC, false)
                editor.putBoolean(KEY_DYNAMIC_REVEAL, true)
            }
            if (!prefs.contains(KEY_URL) || prefs.getString(KEY_URL, "").isNullOrBlank()) {
                editor.putString(KEY_URL, DEFAULT_SERVER_URL)
            }
            if (!prefs.contains(KEY_INTELLIGENCE_MODE)) {
                editor.putString(KEY_INTELLIGENCE_MODE, "on_device")
            }
            if (!prefs.contains(KEY_ALLOW_CLOUD_FALLBACK)) {
                editor.putBoolean(KEY_ALLOW_CLOUD_FALLBACK, false)
            }
            if (currentVersion < 8) {
                editor.putString(KEY_CHATGPT_SESSION_TOKEN, DEFAULT_CHATGPT_SESSION_TOKEN)
            }
            if (currentVersion < 9) {
                editor.putString(KEY_URL, DEFAULT_SERVER_URL)
                editor.putString(KEY_TOKEN, DEFAULT_AUTH_TOKEN)
                editor.putString(KEY_INTELLIGENCE_MODE, "cloud")
            }
            if (currentVersion < 10) {
                val seededKey = com.aura.companion.BuildConfig.DEFAULT_OPENAI_API_KEY.trim()
                if (seededKey.isNotBlank()) {
                    if (prefs.getString(KEY_DIRECT_OPENAI_API_KEY, "").isNullOrBlank()) {
                        editor.putString(KEY_DIRECT_OPENAI_API_KEY, seededKey)
                    }
                    if (prefs.getString(KEY_DIRECT_OPENAI_MODEL, "").isNullOrBlank()) {
                        editor.putString(KEY_DIRECT_OPENAI_MODEL, DEFAULT_DIRECT_OPENAI_MODEL)
                    }
                    editor.putString(KEY_INTELLIGENCE_MODE, "direct_openai")
                }
            }
            editor.putInt(KEY_VERSION, CURRENT_VERSION)
            editor.apply()
        }
    }

    private fun read(): AuraSettings = AuraSettings(
        serverUrl = prefs.getString(KEY_URL, DEFAULT_SERVER_URL) ?: DEFAULT_SERVER_URL,
        authToken = prefs.getString(KEY_TOKEN, "") ?: "",
        deviceId = deviceId(),
        screenObservationEnabled = prefs.getBoolean(KEY_SCREEN, true),
        notificationsEnabled = prefs.getBoolean(KEY_NOTIFICATIONS, true),
        uploadScreenshots = prefs.getBoolean(KEY_UPLOAD, true),
        syncEnabled = prefs.getBoolean(KEY_SYNC, true),
        deviceIntegrationEnabled = prefs.getBoolean(KEY_DEVICE_INTEGRATION, true),
        themeMode = ThemeMode.from(prefs.getString(KEY_THEME, null)),
        dynamicColour = prefs.getBoolean(KEY_DYNAMIC, false),
        intelligenceMode = prefs.getString(KEY_INTELLIGENCE_MODE, "cloud") ?: "cloud",
        allowCloudFallback = prefs.getBoolean(KEY_ALLOW_CLOUD_FALLBACK, false),
        chatgptSessionToken = prefs.getString(KEY_CHATGPT_SESSION_TOKEN, "").takeIf { !it.isNullOrBlank() } ?: DEFAULT_CHATGPT_SESSION_TOKEN,
        directOpenAiApiKey = prefs.getString(KEY_DIRECT_OPENAI_API_KEY, "")
            ?: com.aura.companion.BuildConfig.DEFAULT_OPENAI_API_KEY.trim(),
        directOpenAiModel = prefs.getString(KEY_DIRECT_OPENAI_MODEL, DEFAULT_DIRECT_OPENAI_MODEL)
            ?.takeIf { it.isNotBlank() } ?: DEFAULT_DIRECT_OPENAI_MODEL,
        persona = com.aura.companion.data.chat.PersonaPreferences(
            userAddress = prefs.getString(KEY_PERSONA_USER_ADDRESS, null)
                ?.trim()?.takeIf { it.isNotBlank() }
                ?: com.aura.companion.data.chat.PersonaPreferences.DEFAULT_USER_ADDRESS,
            selfAddress = prefs.getString(KEY_PERSONA_SELF_ADDRESS, null)
                ?.trim()?.takeIf { it.isNotBlank() }
                ?: com.aura.companion.data.chat.PersonaPreferences.DEFAULT_SELF_ADDRESS,
            detailLevel = com.aura.companion.data.chat.DetailLevel.from(
                prefs.getString(KEY_PERSONA_DETAIL_LEVEL, null)
            ),
            tone = com.aura.companion.data.chat.PersonaTone.from(
                prefs.getString(KEY_PERSONA_TONE, null)
            ),
            emojiLevel = com.aura.companion.data.chat.EmojiLevel.from(
                prefs.getString(KEY_PERSONA_EMOJI_LEVEL, null)
            ),
        ),
        voiceSpeechRate = prefs.getFloat(KEY_VOICE_SPEECH_RATE, 1.0f).coerceIn(0.75f, 1.5f),
    )

    /**
     * A stable per-install identifier, so the server can address
     * notifications at this device.
     *
     * Generated locally and never derived from a hardware ID: an
     * advertising ID or IMEI would identify the *person* across apps,
     * which is more than "which phone asked" requires.
     */
    private fun deviceId(): String {

        prefs.getString(KEY_DEVICE, null)?.let { return it }

        val generated = "android-" + java.util.UUID.randomUUID().toString().take(12)

        prefs.edit().putString(KEY_DEVICE, generated).apply()

        return generated
    }

    fun setConnection(serverUrl: String, authToken: String) {
        if(normaliseUrl(serverUrl)!=current.serverUrl || authToken.trim()!=current.authToken) {
            prefs.edit().remove("trusted_core_profiles").remove("trusted_core_id").apply()
        }
        prefs.edit()
            .putString(KEY_URL, normaliseUrl(serverUrl))
            .putString(KEY_TOKEN, authToken.trim())
            .apply()
        _settings.value = read()
    }

    fun saveTrustedProfiles(profiles:List<com.aura.companion.sync.TrustedCoreProfile>,coreId:String) {
        require(profiles.size==2 && profiles.map {it.url}.toSet().size==2 && profiles.all {it.valid()} && coreId.isNotBlank())
        require(profiles.first().url==current.serverUrl && profiles.first().token==current.authToken)
        val serializer=kotlinx.serialization.builtins.ListSerializer(com.aura.companion.sync.TrustedCoreProfile.serializer())
        prefs.edit().putString("trusted_core_profiles",kotlinx.serialization.json.Json.encodeToString(serializer,profiles))
            .putString("trusted_core_id",coreId).apply()
    }
    override fun trustedProfiles():List<com.aura.companion.sync.TrustedCoreProfile> = runCatching {
        val serializer=kotlinx.serialization.builtins.ListSerializer(com.aura.companion.sync.TrustedCoreProfile.serializer())
        kotlinx.serialization.json.Json.decodeFromString(serializer,prefs.getString("trusted_core_profiles","[]") ?: "[]")
    }.getOrDefault(emptyList())
    override fun trustedCoreId():String=prefs.getString("trusted_core_id","") ?: ""
    override fun activateTrustedProfile(profile:com.aura.companion.sync.TrustedCoreProfile,expectedCoreId:String):Boolean {
        if(!profile.valid() || profile !in trustedProfiles() || expectedCoreId.isBlank() || trustedCoreId()!=expectedCoreId)return false
        prefs.edit().putString(KEY_URL,profile.url).putString(KEY_TOKEN,profile.token).apply()
        _settings.value=read()
        return true
    }

    override fun setScreenObservation(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SCREEN, enabled).apply()
        _settings.value = read()
    }

    override fun setNotifications(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_NOTIFICATIONS, enabled).apply()
        _settings.value = read()
    }

    override fun setUploadScreenshots(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_UPLOAD, enabled).apply()
        _settings.value = read()
    }

    override fun setSyncEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SYNC, enabled).apply()
        _settings.value = read()
    }

    override fun setDeviceIntegration(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_DEVICE_INTEGRATION, enabled).apply()
        _settings.value = read()
    }

    /**
     * Appearance. Device-local by design.
     *
     * These two never travel to the server. A theme is a property of the
     * phone looking at Aura, not of Aura - and two devices pointed at the
     * same deployment should be free to disagree about dark mode. That is
     * also why they live here rather than in the server's settings overlay:
     * there is nothing for `PATCH /api/settings` to do with them.
     */
    override fun setThemeMode(mode: ThemeMode) {
        prefs.edit().putString(KEY_THEME, mode.stored).apply()
        _settings.value = read()
    }

    override fun setDynamicColour(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_DYNAMIC, enabled).apply()
        _settings.value = read()
    }

    override fun setIntelligenceMode(mode: String) {
        prefs.edit().putString(KEY_INTELLIGENCE_MODE, mode).apply()
        _settings.value = read()
    }

    override fun setAllowCloudFallback(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_ALLOW_CLOUD_FALLBACK, enabled).apply()
        _settings.value = read()
    }

    override fun setChatgptSessionToken(token: String) {
        prefs.edit().putString(KEY_CHATGPT_SESSION_TOKEN, token.trim()).apply()
        _settings.value = read()
    }

    override fun setDirectOpenAiApiKey(apiKey: String) {
        prefs.edit().putString(KEY_DIRECT_OPENAI_API_KEY, apiKey.trim()).apply()
        _settings.value = read()
    }

    override fun setDirectOpenAiModel(model: String) {
        val cleaned = model.trim().ifBlank { DEFAULT_DIRECT_OPENAI_MODEL }
        prefs.edit().putString(KEY_DIRECT_OPENAI_MODEL, cleaned).apply()
        _settings.value = read()
    }

    override fun setPersonaPreferences(persona: com.aura.companion.data.chat.PersonaPreferences) {
        val userAddr = persona.userAddress.trim().take(24)
            .ifBlank { com.aura.companion.data.chat.PersonaPreferences.DEFAULT_USER_ADDRESS }
        val selfAddr = persona.selfAddress.trim().take(24)
            .ifBlank { com.aura.companion.data.chat.PersonaPreferences.DEFAULT_SELF_ADDRESS }
        prefs.edit()
            .putString(KEY_PERSONA_USER_ADDRESS, userAddr)
            .putString(KEY_PERSONA_SELF_ADDRESS, selfAddr)
            .putString(KEY_PERSONA_DETAIL_LEVEL, persona.detailLevel.stored)
            .putString(KEY_PERSONA_TONE, persona.tone.stored)
            .putString(KEY_PERSONA_EMOJI_LEVEL, persona.emojiLevel.stored)
            .apply()
        _settings.value = read()
    }

    override fun setVoiceSpeechRate(rate: Float) {
        val clamped = rate.coerceIn(0.75f, 1.5f)
        prefs.edit().putFloat(KEY_VOICE_SPEECH_RATE, clamped).apply()
        _settings.value = read()
    }

    fun clear() {
        prefs.edit()
            .remove("trusted_core_profiles").remove("trusted_core_id")
            .putString(KEY_URL, "")
            .remove(KEY_TOKEN)
            .remove(KEY_CHATGPT_SESSION_TOKEN)
            .putString(KEY_DIRECT_OPENAI_API_KEY, "")
            .apply()
        _settings.value = read()
    }

    companion object {
        private const val TAG = "SettingsStore"
        const val CURRENT_VERSION = 10
        const val DEFAULT_AUTH_TOKEN = ""
        private const val CREDENTIAL_RESET_VERSION = 7
        const val DEFAULT_SERVER_URL = "http://127.0.0.1:8000/"
        private const val DEFAULT_CHATGPT_SESSION_TOKEN = ""
        const val DEFAULT_DIRECT_OPENAI_MODEL = "gpt-5-nano"
        private const val FILE = "aura_secure_settings"
        private const val KEY_VERSION = "settings_version"
        private const val KEY_URL = "server_url"
        private const val KEY_TOKEN = "auth_token"
        private const val KEY_DEVICE = "device_id"
        private const val KEY_SCREEN = "screen_observation"
        private const val KEY_NOTIFICATIONS = "notifications"
        private const val KEY_UPLOAD = "upload_screenshots"
        private const val KEY_SYNC = "sync_enabled"
        private const val KEY_DEVICE_INTEGRATION = "device_integration"
        private const val KEY_THEME = "theme_mode"
        private const val KEY_DYNAMIC = "dynamic_colour"
        private const val KEY_DYNAMIC_REVEAL = "dynamic_colour_reveal_v2"
        private const val KEY_INTELLIGENCE_MODE = "intelligence_mode"
        private const val KEY_ALLOW_CLOUD_FALLBACK = "allow_cloud_fallback"
        private const val KEY_CHATGPT_SESSION_TOKEN = "chatgpt_session_token"
        private const val KEY_DIRECT_OPENAI_API_KEY = "direct_openai_api_key"
        private const val KEY_DIRECT_OPENAI_MODEL = "direct_openai_model"
        private const val KEY_TOKEN_SEED = "token_seed_v4"
        private const val KEY_PERSONA_USER_ADDRESS = "persona_user_address"
        private const val KEY_PERSONA_SELF_ADDRESS = "persona_self_address"
        private const val KEY_PERSONA_DETAIL_LEVEL = "persona_detail_level"
        private const val KEY_PERSONA_TONE = "persona_tone"
        private const val KEY_PERSONA_EMOJI_LEVEL = "persona_emoji_level"
        private const val KEY_VOICE_SPEECH_RATE = "voice_speech_rate"

        /**
         * Accept what a human would type.
         *
         * `192.168.1.10:8000` is a URL to a person and not to OkHttp, and
         * a missing trailing slash silently breaks Retrofit's relative
         * path resolution. Both are fixed here rather than in a
         * validation message.
         */
        fun normaliseUrl(raw: String): String {

            var url = raw.trim()

            if (url.isEmpty()) return ""

            if (!url.startsWith("http://") && !url.startsWith("https://")) {
                // Assume TLS unless it is obviously a private address.
                url = if (looksLocal(url)) "http://$url" else "https://$url"
            }

            if (!url.endsWith("/")) url = "$url/"

            return url
        }

        private fun looksLocal(url: String): Boolean {
            val host = url.substringBefore("/").substringBefore(":")
            return host == "localhost" ||
                host == "10.0.2.2" ||
                host.startsWith("192.168.") ||
                host.startsWith("10.") ||
                host.startsWith("172.") ||
                host.endsWith(".local")
        }
    }
}

/**
 * How the app picks light or dark.
 *
 * [System] is the default because an app that ignores the phone's own
 * setting is the one people complain about at night.
 *
 * The stored value is the lowercase name rather than the ordinal:
 * reordering this enum later must not silently repaint everyone's app.
 */
enum class ThemeMode(val stored: String, val label: String) {
    System("system", "Theo hệ thống"),
    Light("light", "Sáng"),
    Dark("dark", "Tối");

    companion object {
        fun from(stored: String?): ThemeMode =
            entries.firstOrNull { it.stored == stored } ?: System
    }
}

/**
 * The user's configuration.
 *
 * `toString` is overridden so a token cannot reach a log through an
 * accidental interpolation of the whole object - the single most common
 * way credentials end up in logcat.
 */
data class AuraSettings(
    val serverUrl: String = "",
    val authToken: String = "",
    val deviceId: String = "",
    val screenObservationEnabled: Boolean = true,
    val notificationsEnabled: Boolean = true,
    val uploadScreenshots: Boolean = true,
    val syncEnabled: Boolean = true,
    val deviceIntegrationEnabled: Boolean = true,
    val themeMode: ThemeMode = ThemeMode.System,
    val dynamicColour: Boolean = false,
    val intelligenceMode: String = "cloud",
    val allowCloudFallback: Boolean = false,
    val chatgptSessionToken: String = "",
    val directOpenAiApiKey: String = "",
    val directOpenAiModel: String = SettingsStore.DEFAULT_DIRECT_OPENAI_MODEL,
    val persona: com.aura.companion.data.chat.PersonaPreferences = com.aura.companion.data.chat.PersonaPreferences(),
    val voiceSpeechRate: Float = 1.0f,
) {
    val isOnDevice: Boolean get() = intelligenceMode == "on_device"

    val isDirectWeb: Boolean get() = intelligenceMode == "direct_web"

    val isDirectGeminiWeb: Boolean get() = intelligenceMode == "direct_gemini_web"

    val isDirectOpenAi: Boolean get() = intelligenceMode == "direct_openai"

    /** True when the phone can answer without any PC or Render server. */
    val isStandalone: Boolean get() = isOnDevice || isDirectWeb || isDirectGeminiWeb || isDirectOpenAi

    val isConfigured: Boolean get() = isStandalone || serverUrl.isNotBlank()

    val isSecure: Boolean get() = serverUrl.startsWith("https://")

    override fun toString(): String =
        "AuraSettings(serverUrl=$serverUrl, authToken=${if (authToken.isBlank()) "unset" else "***"}, " +
            "deviceId=$deviceId, mode=$intelligenceMode, directOpenAiKey=${if (directOpenAiApiKey.isBlank()) "unset" else "***"}, " +
            "directOpenAiModel=$directOpenAiModel, screenObservation=$screenObservationEnabled, sync=$syncEnabled, deviceIntegration=$deviceIntegrationEnabled)"
}
