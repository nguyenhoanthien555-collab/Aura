package com.aura.companion.data.remote

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/**
 * Wire types for the Control Hub.
 *
 * These mirror `server/routes/settings.py`. They live in their own file
 * rather than in [Dto] because they are a different conversation: [Dto]
 * carries messages, this carries configuration.
 *
 * WHY EVERY FIELD HAS A DEFAULT
 * -----------------------------
 * The server merges `DEFAULT_CONFIG`, `config.yaml` and the Control Hub
 * overlay, and some keys exist in none of them until somebody sets one -
 * `llm.timeout` is read by `brain/router.py` but is not in
 * `DEFAULT_CONFIG`, so a stock server never sends it. A non-null field
 * without a default would make the whole settings screen fail to parse
 * because one optional number was absent. Defaults here mean a missing
 * key renders as "not set" instead of as a crash.
 *
 * `ignoreUnknownKeys` is on in [ApiFactory], so the rest of the config
 * tree - avatar, plugins, logging, personality - arrives and is dropped.
 * That is deliberate: this app renders the settings it can actually
 * change, and the allow-list on the server is the shorter list.
 *
 * NO KEY EVER APPEARS HERE
 * ------------------------
 * [ProviderDto.keyMasked] is a mask (`••••••••ABCD`) the server computed;
 * there is no field anywhere in this file that could hold a real API key
 * arriving from the server, because no endpoint returns one.
 * [ApiKeyRequestDto] is write-only and travels in one direction.
 */

// ----------------------------------------------------------------------
// GET /api/settings
// ----------------------------------------------------------------------

@Serializable
data class SettingsResponseDto(
    val effective: EffectiveConfigDto = EffectiveConfigDto(),
    val providers: KeyStateDto = KeyStateDto(),
    /**
     * The dotted paths this server build accepts.
     *
     * Rendered rather than assumed: a phone that is newer than the server
     * must not offer a control the server will reject with a 422. A path
     * missing from here is shown as unsupported instead.
     */
    val configurable: List<String> = emptyList(),
)

@Serializable
data class KeyStateDto(
    /** Whether stored keys survive a restart. False means no server secret. */
    val persistent: Boolean = false,
    @SerialName("persistence_note") val persistenceNote: String = "",
)

@Serializable
data class EffectiveConfigDto(
    val app: AppConfigDto = AppConfigDto(),
    val llm: LlmConfigDto = LlmConfigDto(),
    val memory: MemoryConfigDto = MemoryConfigDto(),
    val proactive: ProactiveConfigDto = ProactiveConfigDto(),
    val vision: VisionConfigDto = VisionConfigDto(),
    val voice: VoiceConfigDto = VoiceConfigDto(),
    val tools: ToolsConfigDto = ToolsConfigDto(),
    val server: ServerConfigDto = ServerConfigDto(),
    /**
     * What time Aura thinks it is. `temporal.timezone` is settable over
     * PATCH (a container running in UTC is exactly the deployment that
     * cannot edit config.yaml), and until this block existed the phone
     * could read the effective value in the raw document but not render
     * or change it.
     */
    val temporal: TemporalConfigDto = TemporalConfigDto(),
)

@Serializable
data class TemporalConfigDto(
    val timezone: String = "",
)

@Serializable
data class AppConfigDto(
    val name: String = "Aura",
    val version: String = "",
)

/**
 * The LLM block.
 *
 * WHY THERE ARE ELEVEN MODEL FIELDS
 * ---------------------------------
 * `geminiModel` is Gemini's (`llm.gemini_model`). Every other provider
 * reads its own key, because
 * the names are not interchangeable - `gemini-3.6-flash` means nothing to
 * Anthropic - and switching provider must not silently take the previous
 * provider's model name with it. `brain/router.py` decides which key it
 * reads; the phone does not guess, it uses the `model_setting` each
 * provider reports in [ProviderDto].
 *
 * These are declared for completeness (the About and Diagnostics screens
 * read them), but no screen indexes this class by provider name. That
 * mapping lives on the server, in one place.
 */
@Serializable
data class LlmConfigDto(
    val provider: String = "",
    /** Gemini's model (`llm.gemini_model`) - not a generic "current model". */
    @SerialName("gemini_model") val geminiModel: String = "",
    @SerialName("fallback_providers") val fallbackProviders: List<String> = emptyList(),
    /** OpenRouter's model, and the chain's shared fallback name. */
    @SerialName("fallback_model") val fallbackModel: String = "",
    @SerialName("groq_model") val groqModel: String = "",
    @SerialName("mistral_model") val mistralModel: String = "",
    @SerialName("openai_model") val openaiModel: String = "",
    @SerialName("anthropic_model") val anthropicModel: String = "",
    @SerialName("cerebras_model") val cerebrasModel: String = "",
    @SerialName("xai_model") val xaiModel: String = "",
    @SerialName("deepseek_model") val deepseekModel: String = "",
    @SerialName("qwen_model") val qwenModel: String = "",
    @SerialName("antigravity_model") val antigravityModel: String = "",
    /**
     * The owner's own endpoint, and the model on it.
     *
     * Both blank on a stock server, and blank is meaningful: `custom` is
     * the one provider with no vendor URL, so until these are filled in
     * the server skips it rather than guessing an address. The hub asks
     * for them; it cannot offer a list, because there is nothing to list.
     */
    @SerialName("custom_base_url") val customBaseUrl: String = "",
    @SerialName("custom_model") val customModel: String = "",
    val temperature: Double = 0.7,
    @SerialName("max_output_tokens") val maxOutputTokens: Int = 768,
    /** Absent from `DEFAULT_CONFIG`; the router's own fallback is 45s. */
    val timeout: Double = 45.0,
    @SerialName("task_models") val taskModels: TaskModelsDto = TaskModelsDto(),
)

/**
 * Which provider answers which kind of question.
 *
 * Empty means "whatever [LlmConfigDto.provider] says", which is both the
 * default and what every install had before lanes existed. A lane is
 * additive: it never rewrites `provider`, so reading a blank here is not a
 * missing value, it is the owner having expressed no preference.
 *
 * Only the five task classes the server actually routes on are declared.
 * `vision`, `embedding` and `fallback` exist as task classes on the server
 * but nothing dispatches to them yet, and a control for a lane that
 * changes nothing is worse than no control.
 */
@Serializable
data class TaskModelsDto(
    val reasoning: String = "",
    val coding: String = "",
    @SerialName("tool_planning") val toolPlanning: String = "",
    @SerialName("fast_response") val fastResponse: String = "",
    @SerialName("long_context") val longContext: String = "",
)

@Serializable
data class MemorySemanticDto(
    val enabled: Boolean = true,
    val provider: String = "hashing",
)

@Serializable
data class MemoryConfigDto(
    val recall: Boolean = true,
    val profile: Boolean = true,
    val pipeline: Boolean = true,
    @SerialName("history_limit") val historyLimit: Int = 20,
    @SerialName("retrieval_scope") val retrievalScope: Int = 500,
    val semantic: MemorySemanticDto = MemorySemanticDto(),
)

@Serializable
data class ProactiveConfigDto(
    val enabled: Boolean = true,
    @SerialName("cooldown_seconds") val cooldownSeconds: Double = 7200.0,
    @SerialName("max_per_day") val maxPerDay: Int = 4,
    /** `[[22, 8]]` - windows that may wrap midnight. */
    @SerialName("quiet_hours") val quietHours: List<List<Int>> = emptyList(),
    @SerialName("duplicate_window_seconds") val duplicateWindowSeconds: Double = 21600.0,
    @SerialName("similarity_threshold") val similarityThreshold: Double = 0.6,
)

/**
 * What the server will admit about its own screen awareness.
 *
 * [captureScreen] and [minInterval] were in the effective document from
 * the start and settable nowhere until phase 19; they are declared here
 * because the server now lists them as configurable, and a phone that
 * cannot read a value it is allowed to change would be showing the owner
 * a control with no current state.
 *
 * [sendScreenToCloud] is the one field on this class where the default
 * matters. `false` is not a placeholder: a server too old to send the
 * field is a server that cannot send the desktop's pixels anywhere, so
 * reading the absence as "off" is the truth rather than a guess - and
 * reading it as "on" would tell the owner their screen was leaving a
 * machine where that code does not exist.
 *
 * `monitor`, `host`, `timeout` and `debug_frame` are absent on purpose,
 * matching the server's own `ALLOWED`: they are facts about the machine
 * Aura runs on, and retargeting the vision host from a phone would aim
 * the owner's screen at an endpoint nobody typed on that machine.
 */
@Serializable
data class VisionConfigDto(
    val enabled: Boolean = false,
    @SerialName("capture_screen") val captureScreen: Boolean = false,
    @SerialName("send_screen_to_cloud") val sendScreenToCloud: Boolean = false,
    @SerialName("min_interval") val minInterval: Double = 2.0,
    @SerialName("cloud_model") val cloudModel: String = "",
)

@Serializable
data class VoiceConfigDto(
    val tts: VoiceChannelDto = VoiceChannelDto(),
    val stt: VoiceChannelDto = VoiceChannelDto(),
)

/**
 * One voice channel.
 *
 * `voice` and `volume` are TTS-only in the server's config, but the two
 * channels share this class because `stt` simply never sends them and the
 * defaults render as "not set". Two near-identical classes to express that
 * would be worse. `rate` and `pitch` are absent on purpose: the mood pacing
 * system owns them at runtime, so they are not settable and showing them
 * would invite an edit that reverts itself.
 */
@Serializable
data class VoiceChannelDto(
    val enabled: Boolean = false,
    val provider: String = "",
    val voice: String = "",
    /** 0-100. The server converts it to the `"+80%"` form edge-tts wants. */
    val volume: Int = 100,
    /** False synthesises without playing. Decided when the engine is built. */
    val playback: Boolean = true,
)

/**
 * The tool policy, as the server is running it.
 *
 * [allowed], [allowedPaths], [applications] and [commands] are reported but
 * are *not* in the server's allow-list, so the hub renders them read-only.
 * They decide which tools exist and which filesystem roots, executables and
 * programs they may run - granting a capability rather than configuring one
 * - and a bearer token is deliberately not enough for that.
 *
 * [commands] most of all. It is a set of argv lists the owner has declared
 * for `run_command` to run, so a settable one would let anything holding the
 * token declare `["cmd", "/c", "{x}"]` and then fill in `{x}`. It is
 * reported so the owner can see on their phone what their PC has been
 * authorised to run, which is worth seeing precisely because it cannot be
 * changed from there.
 */
@Serializable
data class ToolsConfigDto(
    val enabled: Boolean = true,
    val allowed: List<String> = emptyList(),
    /** Risk levels that skip the confirmation prompt: safe/sensitive/dangerous. */
    @SerialName("auto_approve") val autoApprove: List<String> = emptyList(),
    val timeout: Double = 30.0,
    @SerialName("allowed_paths") val allowedPaths: List<String> = emptyList(),
    /**
     * Directories `write_file`, `append_to_file`, `create_directory` and
     * `delete_file` may change. A separate grant from [allowedPaths] on the
     * server, and separate here too: reading a folder and being allowed to
     * overwrite it are different permissions, and showing them as one list
     * would tell the owner something untrue about their own machine.
     */
    @SerialName("writable_paths") val writablePaths: List<String> = emptyList(),
    /** Name → executable. Values are paths on the host, never secrets. */
    val applications: Map<String, String> = emptyMap(),
    /**
     * Name → declaration, for `run_command`. Left as raw JSON because
     * the server accepts two shapes - a bare argv list, or a mapping with
     * `argv`, `description`, `parameters`, `cwd` and `timeout` - and this
     * screen only ever displays it. Parsing it into a sealed type here
     * would be a second implementation of a schema the PC already owns,
     * and it would fail closed on a shape a newer server added.
     */
    val commands: Map<String, JsonElement> = emptyMap(),
)

@Serializable
data class ServerConfigDto(
    val screen: ScreenConfigDto = ScreenConfigDto(),
    val companion: CompanionConfigDto = CompanionConfigDto(),
)

@Serializable
data class ScreenConfigDto(
    val enabled: Boolean = true,
    @SerialName("min_interval") val minInterval: Double = 8.0,
)

@Serializable
data class CompanionConfigDto(
    val enabled: Boolean = true,
    /**
     * The six tuning knobs phase 14 made settable and phase 23 made
     * visible. All defaulted, so a server older than any one of them
     * still parses - the row renders the default rather than failing the
     * whole settings screen.
     *
     * The bounds shown here are the server's own (`core/settings_store.py`):
     * a five-minute cooldown floor, at most twelve messages an hour,
     * similarity never below 0.1. Nothing on this screen can turn the
     * anti-spam gate off, because nothing on the server can either.
     */
    @SerialName("relevance_threshold") val relevanceThreshold: Double = 0.7,
    @SerialName("cooldown_seconds") val cooldownSeconds: Double = 300.0,
    @SerialName("max_per_hour") val maxPerHour: Int = 6,
    /** `[[22, 8]]` - windows that may wrap midnight. */
    @SerialName("quiet_hours") val quietHours: List<List<Int>> = emptyList(),
    @SerialName("suppress_after_chat_seconds") val suppressAfterChatSeconds: Double = 120.0,
    @SerialName("duplicate_window_seconds") val duplicateWindowSeconds: Double = 1800.0,
)

// ----------------------------------------------------------------------
// PATCH /api/settings
// ----------------------------------------------------------------------

/**
 * A partial settings update.
 *
 * `settings` is a [JsonObject] rather than a typed class because the
 * server's contract is "send only what changed": a typed body with
 * nullable fields would serialise every unset field as `null` (the shared
 * `Json` has `encodeDefaults = true`), and the server's validators reject
 * `null` for a provider name or a temperature. One toggle would fail on
 * behalf of thirty others.
 *
 * The dynamic shape is confined to this one field. Callers reach it
 * through the typed helpers on `AuraRepository`, never by building JSON
 * at a call site.
 */
@Serializable
data class SettingsPatchDto(
    val settings: JsonObject,
)

@Serializable
data class SettingsPatchResponseDto(
    /** Paths that are in effect now. */
    val applied: List<String> = emptyList(),
    /** Paths saved on the server but needing a restart to take effect. */
    @SerialName("restart_required") val restartRequired: List<String> = emptyList(),
    val persistent: Boolean = true,
    @SerialName("needs_restart") val needsRestart: Boolean = false,
    val effective: EffectiveConfigDto = EffectiveConfigDto(),
)

@Serializable
data class SettingsResetRequestDto(
    /** Empty means "everything". */
    val paths: List<String>? = null,
)

@Serializable
data class SettingsResetResponseDto(
    val reset: List<String> = emptyList(),
    @SerialName("needs_restart") val needsRestart: Boolean = false,
    val message: String = "",
)

// ----------------------------------------------------------------------
// Providers
// ----------------------------------------------------------------------

@Serializable
data class ProvidersResponseDto(
    val providers: List<ProviderDto> = emptyList(),
    val primary: String = "",
    @SerialName("fallback_providers") val fallbackProviders: List<String> = emptyList(),
    /** What was actually built, e.g. `gemini->groq`. */
    @SerialName("active_chain") val activeChain: String = "",
    @SerialName("key_storage") val keyStorage: KeyStateDto = KeyStateDto(),
)

/**
 * One provider, as this server build implements it.
 *
 * The capability flags are read off the provider classes, not off the
 * vendors' documentation - Groq's API streams, but `GroqProvider` has no
 * `stream()`, so [streaming] is false. The UI renders these rather than
 * assuming, which is the difference between a badge that is true and a
 * badge that is marketing.
 */
@Serializable
data class ProviderDto(
    val name: String,
    val label: String = "",
    val chat: Boolean = false,
    val streaming: Boolean = false,
    val tools: Boolean = false,
    val vision: Boolean = false,
    /** True for providers that need no API key at all (ollama, mock). */
    val keyless: Boolean = false,
    val models: List<String> = emptyList(),
    val configured: Boolean = false,
    /** `••••••••ABCD`, or empty when nothing is stored. */
    @SerialName("key_masked") val keyMasked: String = "",
    /** `"store"`, `"environment"`, or empty. */
    @SerialName("key_source") val keySource: String = "",
    @SerialName("is_primary") val isPrimary: Boolean = false,
    @SerialName("is_fallback") val isFallback: Boolean = false,

    /**
     * The model this provider would actually be built with, read through
     * the setting the router reads - so the picker shows the effective
     * value, not a class default the phone guessed at.
     */
    val model: String = "",
    /**
     * The settings path holding [model], e.g. `llm.anthropic_model`.
     *
     * This is why the model picker works for every provider without the
     * app carrying a copy of the provider→setting table. Empty on a server
     * older than the field, and on `mock`, which has no model; callers
     * fall back to `llm.gemini_model` through `modelSettingOr`.
     */
    @SerialName("model_setting") val modelSetting: String = "",
    /**
     * The endpoint this provider posts to *by default*.
     *
     * Never the effective value. A base-URL override can carry a token in
     * its query string on some gateways, and this renders on a phone, so
     * the server reports the default plus [apiBaseOverridden] instead.
     */
    @SerialName("api_base") val apiBase: String = "",
    /** True when [baseUrlEnv] is set on the host, so the real endpoint differs. */
    @SerialName("api_base_overridden") val apiBaseOverridden: Boolean = false,
    /** The variable that overrides [apiBase], e.g. `OPENAI_BASE_URL`. */
    @SerialName("base_url_env") val baseUrlEnv: String = "",
    /**
     * The variable the key is read from, e.g. `GEMINI_API_KEY`.
     *
     * A variable *name*, never its value - the router already names it
     * when it explains a skipped provider. It is what lets the key screen
     * say where a host-provided key came from.
     */
    @SerialName("api_key_env") val apiKeyEnv: String = "",
) {

    /**
     * Where a model chosen for this provider must be written.
     *
     * Falls back to `llm.gemini_model` so a server that predates
     * `model_setting` behaves exactly as it did before this field existed,
     * rather than having its model picker do nothing.
     */
    fun modelSettingOr(fallback: String = "llm.gemini_model"): String =
        modelSetting.ifBlank { fallback }
}

@Serializable
data class ProviderHealthDto(
    val requested: String = "",
    val active: String = "",
    val chain: List<String> = emptyList(),
    /** True when Aura is answering from a substitute, not the chosen provider. */
    @SerialName("in_fallback") val inFallback: Boolean = false,
    val problems: List<String> = emptyList(),
    val ready: Boolean = false,
    /**
     * Per-provider state, keyed by provider name.
     *
     * Defaulted to empty rather than required, because a server older than
     * this field still answers this route usefully - the chain-level fields
     * above are what the recovery UI needs, and an empty map renders as
     * "not reported" instead of failing the whole parse.
     */
    val providers: Map<String, ProviderStateDto> = emptyMap(),
)

/**
 * One provider's state, as reported without calling it.
 *
 * `healthy` means "this is the provider currently serving", not "it
 * answered a probe a moment ago" - see `_per_provider_health` in
 * `server/routes/settings.py` for why this route deliberately does not
 * spend a token per provider. [state] carries the distinction the UI
 * actually renders:
 *
 *   active        serving right now
 *   standby       in the chain behind the active one, never asked
 *   failed        the chain moved past it, so it was asked and did not answer
 *   idle          configured but not in the chain
 *   unconfigured  no key
 *   error         its state could not be read; [problem] is a category
 */
@Serializable
data class ProviderStateDto(
    val configured: Boolean = false,
    val healthy: Boolean = false,
    val state: String = "",
    @SerialName("in_chain") val inChain: Boolean = false,
    val problem: String = "",
)

@Serializable
data class ProviderTestRequestDto(
    val provider: String,
    val model: String? = null,
)

@Serializable
data class ProviderTestResponseDto(
    val provider: String = "",
    val ok: Boolean = false,
    val model: String = "",
    @SerialName("latency_ms") val latencyMs: Int = 0,
    /** A category - "not configured", "unreachable" - never a raw error. */
    val error: String = "",
    /** An exception *class name* at most. Never a message, never a key. */
    val detail: String = "",
)

// ----------------------------------------------------------------------
// API keys
// ----------------------------------------------------------------------

/** Write-only. Nothing in this app ever receives one of these back. */
@Serializable
data class ApiKeyRequestDto(
    val key: String,
)

@Serializable
data class ApiKeyResponseDto(
    val provider: String = "",
    val saved: Boolean = false,
    val deleted: Boolean = false,
    /** False when the server has no secret and the key dies at restart. */
    val persistent: Boolean = true,
    @SerialName("key_masked") val keyMasked: String = "",
    val warning: String = "",
)
