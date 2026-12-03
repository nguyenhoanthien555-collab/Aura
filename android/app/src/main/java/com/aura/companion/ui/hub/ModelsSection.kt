package com.aura.companion.ui.hub

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import com.aura.companion.ui.theme.AuraIcons
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import com.aura.companion.data.remote.ChatGPTWebViewBridge
import com.aura.companion.data.remote.DirectOpenAiClient
import com.aura.companion.data.remote.GeminiWebViewBridge
import com.aura.companion.data.remote.ProviderDto
import com.aura.companion.ui.components.AnimatedNotice
import com.aura.companion.ui.components.ApiKeyField
import com.aura.companion.ui.components.ChatGptWebLoginDialog
import com.aura.companion.ui.components.ChoiceDialog
import com.aura.companion.ui.components.DirectOpenAiKeyDialog
import com.aura.companion.ui.components.ExpandableSection
import com.aura.companion.ui.components.GeminiWebLoginDialog
import com.aura.companion.ui.components.NoticeCard
import com.aura.companion.ui.components.ProviderCard
import com.aura.companion.ui.components.RowDivider
import com.aura.companion.ui.components.SectionHeader
import com.aura.companion.ui.components.SelectRow
import com.aura.companion.ui.components.SettingsCard
import com.aura.companion.ui.components.SettingsSection
import com.aura.companion.ui.components.SliderRow
import com.aura.companion.ui.components.StatusTone
import com.aura.companion.ui.components.TextEntryDialog
import com.aura.companion.ui.components.ToggleRow
import com.aura.companion.ui.components.providerFacts
import kotlin.math.roundToInt

/**
 * Settings → AI & Models.
 *
 * The screen a dead provider is fixed from. Everything a Render deployment
 * would otherwise need a file edit and a redeploy for - a new key, a
 * different primary, a reordered fallback chain - happens here, over the
 * authenticated API.
 *
 * MODELS ARE NOT INVENTED
 * -----------------------
 * The model list per provider comes from `PROVIDER_CAPABILITIES` on the
 * server, which lists what that provider class is known to work with. For
 * anything else there is a free-text entry that the server validates -
 * rather than a list of model names this app guessed at, which would go
 * stale the week after it shipped.
 */
@Composable
fun ModelsSection(
    state: HubUiState,
    viewModel: HubViewModel,
    onBack: () -> Unit,
) {
    var picking by remember { mutableStateOf<Picker?>(null) }

    var keyFor by remember { mutableStateOf<String?>(null) }

    var editingLane by remember { mutableStateOf<TaskLane?>(null) }

    var editingCustomEndpoint by remember { mutableStateOf(false) }

    var editingCustomModel by remember { mutableStateOf(false) }

    var showWebLoginDialog by remember { mutableStateOf(false) }

    var showGeminiLoginDialog by remember { mutableStateOf(false) }

    var showDirectOpenAiDialog by remember { mutableStateOf(false) }

    val context = androidx.compose.ui.platform.LocalContext.current

    val server = state.server

    val llm = server.config.llm

    // The primary provider, and where its model is stored - both derived
    // once on the state so this screen and the dialogs below cannot
    // disagree about which `llm.*_model` a choice belongs in.
    val primary = state.primaryProvider

    val modelSetting = state.modelSetting

    HubSection(
        title = "AI & Mô hình",
        subtitle = "Chế độ AI, mô hình và tài khoản",
        onBack = onBack,
        onRefresh = viewModel::refresh,
    ) {

        AnimatedNotice(text = state.notice?.text, tone = state.notice.tone())

        if (!server.keysPersistent) {
            NoticeCard(
                text = server.keyStorageNote.ifBlank {
                    "This server has no encryption secret, so API keys saved " +
                        "here will work now but will be lost when it restarts."
                },
                tone = StatusTone.Warning,
            )
            Spacer(Modifier.height(4.dp))
        }

        // ------------------------------------------------------------------
        // Standalone & On-Device Intelligence (Zero Server / Zero API Key)
        // ------------------------------------------------------------------
        val isOnDevice = state.device.isOnDevice
        val isDirectWeb = state.device.isDirectWeb
        val isDirectGeminiWeb = state.device.isDirectGeminiWeb
        val isDirectOpenAi = state.device.isDirectOpenAi
        val hasWebSession = ChatGPTWebViewBridge.hasSessionCookies() || state.device.chatgptSessionToken.isNotBlank()
        val hasGeminiSession = GeminiWebViewBridge.hasSessionCookies()
        val scope = rememberCoroutineScope()
        var modelRefreshTick by remember { mutableIntStateOf(0) }
        var importingModel by remember { mutableStateOf(false) }
        var modelImportMessage by remember { mutableStateOf<String?>(null) }

        val targetModelsDir = context.getExternalFilesDir("models")
            ?: java.io.File(context.filesDir, "models")
        val targetModelFile = java.io.File(targetModelsDir, "Aura-VL-2B-Q8_0.gguf")
        val candidates = remember(modelRefreshTick, targetModelsDir.absolutePath) {
            listOf(
                targetModelFile,
                java.io.File(context.filesDir, "models/Aura-VL-2B-Q8_0.gguf"),
            )
        }
        val resolvedModel = candidates.firstOrNull { it.exists() && it.length() > 0 }
        val modelExists = resolvedModel != null
        val modelSizeMb = if (resolvedModel != null) resolvedModel.length() / (1024 * 1024) else 0L

        val pickModelLauncher = rememberLauncherForActivityResult(
            contract = ActivityResultContracts.OpenDocument()
        ) { uri: Uri? ->
            if (uri == null) return@rememberLauncherForActivityResult
            importingModel = true
            modelImportMessage = "Đang chép tệp mô hình vào vùng lưu trữ riêng của Yuna..."
            scope.launch {
                val result = withContext(Dispatchers.IO) {
                    runCatching {
                        targetModelsDir.mkdirs()
                        val tempFile = java.io.File(targetModelsDir, "Aura-VL-2B-Q8_0.gguf.tmp")
                        context.contentResolver.openInputStream(uri)?.use { input ->
                            tempFile.outputStream().use { output ->
                                input.copyTo(output, bufferSize = 64 * 1024)
                            }
                        } ?: error("Không mở được luồng đọc tệp đã chọn")
                        if (targetModelFile.exists()) targetModelFile.delete()
                        if (!tempFile.renameTo(targetModelFile)) {
                            tempFile.copyTo(targetModelFile, overwrite = true)
                            tempFile.delete()
                        }
                        targetModelFile.length() / (1024 * 1024)
                    }
                }
                importingModel = false
                result.onSuccess { mb ->
                    modelImportMessage = "Đã nạp Aura-VL-2B-Q8_0.gguf ($mb MB) an toàn qua SAF."
                    modelRefreshTick++
                }.onFailure { err ->
                    modelImportMessage = "Nạp tệp thất bại: ${err.message ?: "lỗi không xác định"}"
                }
            }
        }

        var showOtherModes by remember { mutableStateOf(false) }

        SettingsSection(
            title = "Chế độ AI đang dùng",
            subtitle = "Chọn chế độ trước — chỉ cấu hình phần liên quan",
        ) {

            SelectRow(
                title = "Chế độ AI",
                value = when {
                    isDirectOpenAi -> "OpenAI API"
                    isDirectGeminiWeb -> "Gemini Web"
                    isDirectWeb -> "ChatGPT Web"
                    isOnDevice -> "On-Device"
                    else -> "Server Core"
                },
                subtitle = when {
                    isDirectOpenAi -> "Gọi trực tiếp api.openai.com (${state.device.directOpenAiModel}); tự dự phòng ChatGPT Web nếu hết credit (khi không gửi ảnh)"
                    isDirectGeminiWeb -> "Dùng tài khoản Google trên Gemini Web trong trình duyệt tích hợp"
                    isDirectWeb -> "Dùng tài khoản ChatGPT trên trình duyệt tích hợp"
                    isOnDevice -> "Chạy ngoại tuyến bằng llama.cpp và tệp .gguf trên máy"
                    else -> "Kết nối tới máy chủ Yuna (PC / Cloud)"
                },
                icon = AuraIcons.Bolt,
                onClick = { picking = Picker.IntelligenceMode },
            )

            RowDivider()

            when {
                isDirectOpenAi -> {
                    SelectRow(
                        title = "OpenAI API Key",
                        value = DirectOpenAiClient.maskApiKey(state.device.directOpenAiApiKey),
                        subtitle = "Lưu mã hóa trên máy, không gửi tới máy chủ trung gian",
                        icon = AuraIcons.Key,
                        onClick = { showDirectOpenAiDialog = true },
                    )
                    RowDivider()
                    SelectRow(
                        title = "Model OpenAI",
                        value = state.device.directOpenAiModel,
                        subtitle = "Chạm để đổi model (mặc định gpt-5-nano; hỗ trợ gửi ảnh trên dòng gpt-5 / gpt-4o)",
                        icon = AuraIcons.ChatGPT,
                        onClick = { picking = Picker.DirectOpenAiModel },
                    )
                }

                isDirectGeminiWeb -> {
                    SelectRow(
                        title = "Tài khoản Gemini Web",
                        value = if (hasGeminiSession) "Đã có phiên" else "Chưa đăng nhập",
                        subtitle = "Mở trình duyệt tích hợp để đăng nhập Google hoặc kiểm tra phiên hiện tại",
                        icon = AuraIcons.Gemini,
                        onClick = { showGeminiLoginDialog = true },
                    )
                }

                isDirectWeb -> {
                    SelectRow(
                        title = "Tài khoản ChatGPT Web",
                        value = if (hasWebSession) "Đã có phiên" else "Chưa đăng nhập",
                        subtitle = "Mở trình duyệt tích hợp để đăng nhập ChatGPT hoặc làm mới phiên",
                        icon = AuraIcons.ChatGPT,
                        onClick = { showWebLoginDialog = true },
                    )
                }

                isOnDevice -> {
                    SelectRow(
                        title = "Mô hình On-Device (.gguf)",
                        value = when {
                            importingModel -> "Đang chép..."
                            modelExists -> "Đã nạp"
                            else -> "Chọn .gguf"
                        },
                        subtitle = modelImportMessage ?: if (modelExists) {
                            "${resolvedModel?.name} ($modelSizeMb MB) · Chạm để thay tệp qua bộ chọn Android"
                        } else {
                            "Chạm để chọn tệp mô hình .gguf từ máy qua trình chọn tệp Android (SAF)"
                        },
                        icon = AuraIcons.Tune,
                        onClick = {
                            if (!importingModel) {
                                pickModelLauncher.launch(arrayOf("application/octet-stream", "*/*"))
                            }
                        },
                    )
                    RowDivider()
                    ToggleRow(
                        title = "Cho phép Cloud Fallback",
                        subtitle = "Dự phòng sang máy chủ khi cần xử lý tác vụ nặng",
                        checked = state.device.allowCloudFallback,
                        onCheckedChange = { viewModel.setAllowCloudFallback(it) },
                        icon = AuraIcons.Cloud,
                    )
                }

                else -> {
                    SelectRow(
                        title = "Trạng thái Server Core",
                        value = if (state.connected) "Đã kết nối" else "Chưa kết nối",
                        subtitle = "Cấu hình provider, model và chuỗi dự phòng ở các mục bên dưới",
                        icon = AuraIcons.Server,
                        onClick = { viewModel.refresh() },
                    )
                }
            }
        }

        Spacer(Modifier.height(8.dp))

        ExpandableSection(
            title = "Cấu hình các chế độ khác",
            subtitle = "Quản lý sẵn tài khoản Web, API key hoặc tệp .gguf mà không cần đổi chế độ ngay",
            expanded = showOtherModes,
            onExpandedChange = { showOtherModes = it },
        ) {
            if (!isDirectOpenAi) {
                SelectRow(
                    title = "OpenAI API Key & Model",
                    value = DirectOpenAiClient.maskApiKey(state.device.directOpenAiApiKey),
                    subtitle = "Model đã chọn: ${state.device.directOpenAiModel}",
                    icon = AuraIcons.Key,
                    onClick = { showDirectOpenAiDialog = true },
                )
                RowDivider()
            }
            if (!isDirectGeminiWeb) {
                SelectRow(
                    title = "Gemini Web",
                    value = if (hasGeminiSession) "Đã có phiên" else "Mở Web",
                    subtitle = "Đăng nhập Google vào Gemini Web",
                    icon = AuraIcons.Gemini,
                    onClick = { showGeminiLoginDialog = true },
                )
                RowDivider()
            }
            if (!isDirectWeb) {
                SelectRow(
                    title = "ChatGPT Web",
                    value = if (hasWebSession) "Đã có phiên" else "Mở Web",
                    subtitle = "Đăng nhập tài khoản ChatGPT trong WebView",
                    icon = AuraIcons.ChatGPT,
                    onClick = { showWebLoginDialog = true },
                )
                RowDivider()
            }
            if (!isOnDevice) {
                SelectRow(
                    title = "Mô hình On-Device (.gguf)",
                    value = when {
                        importingModel -> "Đang chép..."
                        modelExists -> "Đã nạp ($modelSizeMb MB)"
                        else -> "Chọn .gguf"
                    },
                    subtitle = modelImportMessage ?: "Chọn tệp .gguf qua bộ chọn tệp Android (SAF)",
                    icon = AuraIcons.Tune,
                    onClick = {
                        if (!importingModel) {
                            pickModelLauncher.launch(arrayOf("application/octet-stream", "*/*"))
                        }
                    },
                )
            }
        }

        Spacer(Modifier.height(12.dp))

        // ------------------------------------------------------------------
        // Active Server Core configuration (shown prominently when Server Core is active)
        // ------------------------------------------------------------------
        if (!state.device.isStandalone || state.connected) {

        SettingsSection(title = "Cloud Configuration") {

            SelectRow(
                title = "Provider",
                value = primary?.label ?: llm.provider.ifBlank { "—" },
                icon = AuraIcons.Bolt,
                lockedReason = state.lockedReason("llm.provider"),
                onClick = { picking = Picker.Provider },
            )

            RowDivider()

            SelectRow(
                title = "Model",
                value = if (llm.provider == "chatgpt_web") "GPT-5.6 Luna 🌙" else state.activeModel.ifBlank { "Provider default" },
                subtitle = if (llm.provider == "chatgpt_web") "Mô hình thiên thể OpenAI siêu tốc & lanh lẹ" else primary?.let { "for ${it.label}" },
                icon = AuraIcons.Cloud,
                lockedReason = state.lockedReason(modelSetting),
                onClick = { picking = Picker.Model },
            )

            RowDivider()

            SelectRow(
                title = "Fallback chain",
                value = llm.fallbackProviders
                    .takeIf { it.isNotEmpty() }
                    ?.joinToString(" → ")
                    ?: "None",
                subtitle = "Tried in order when the primary fails",
                icon = AuraIcons.Tune,
                lockedReason = state.lockedReason("llm.fallback_providers"),
                onClick = { picking = Picker.Fallback },
            )
        }

        // ------------------------------------------------------------------
        // Generation
        // ------------------------------------------------------------------

        SettingsSection(
            title = "Generation",
            subtitle = "How Yuna writes its replies",
        ) {

            SliderRow(
                title = "Temperature",
                value = llm.temperature.toFloat(),
                range = 0f..2f,
                steps = 19,
                subtitle = "Lower is more predictable",
                lockedReason = state.lockedReason("llm.temperature"),
                onCommit = { viewModel.setNumber("llm.temperature", round2(it)) },
                format = { "%.1f".format(it) },
            )

            RowDivider()

            SliderRow(
                title = "Reply length",
                value = llm.maxOutputTokens.toFloat(),
                range = 64f..4096f,
                subtitle = "Maximum tokens in one reply",
                lockedReason = state.lockedReason("llm.max_output_tokens"),
                onCommit = {
                    viewModel.setNumber("llm.max_output_tokens", it.roundToInt())
                },
                format = { "${it.roundToInt()} tokens" },
            )

            RowDivider()

            SliderRow(
                title = "Timeout",
                value = llm.timeout.toFloat(),
                range = 5f..300f,
                subtitle = "How long to wait for a provider",
                lockedReason = state.lockedReason("llm.timeout"),
                onCommit = { viewModel.setNumber("llm.timeout", it.roundToInt()) },
                format = { "${it.roundToInt()}s" },
            )
        }

        // ------------------------------------------------------------------
        // Task routing and the custom endpoint (phase 23)
        //
        // The five lanes and the two custom-provider keys have been
        // settable over PATCH since the capability router shipped, with no
        // control anywhere. A lane left blank is not a missing value - it
        // is "use the primary", which is what every install had before
        // lanes existed, so blank is offered as a choice rather than
        // hidden.
        // ------------------------------------------------------------------

        SettingsSection(
            title = "Task routing",
            subtitle = "Which provider handles which kind of question",
        ) {

            TASK_LANES.forEach { lane ->

                SelectRow(
                    title = lane.label,
                    value = lane.read(llm.taskModels).ifBlank {
                        "Same as primary"
                    },
                    subtitle = lane.subtitle,
                    icon = AuraIcons.Tune,
                    lockedReason = state.lockedReason(lane.path),
                    onClick = { editingLane = lane },
                )

                RowDivider()
            }
        }

        SettingsSection(
            title = "Custom endpoint",
            subtitle = "For an OpenAI-compatible gateway",
        ) {

            SelectRow(
                title = "Endpoint URL",
                value = llm.customBaseUrl.ifBlank { "Not set" },
                subtitle = "Must be a complete http(s) address. Needs a restart.",
                icon = AuraIcons.Link,
                lockedReason = state.lockedReason("llm.custom_base_url"),
                onClick = { editingCustomEndpoint = true },
            )

            RowDivider()

            SelectRow(
                title = "Model",
                value = llm.customModel.ifBlank { "Not set" },
                subtitle = "The model name your gateway expects. Needs a restart.",
                icon = AuraIcons.Cloud,
                lockedReason = state.lockedReason("llm.custom_model"),
                onClick = { editingCustomModel = true },
            )
        }

        // ------------------------------------------------------------------
        // Providers
        // ------------------------------------------------------------------

        SectionHeader(
            title = "Providers",
            subtitle = "What each one supports in this build of Yuna",
        )

        if (server.providers.isEmpty()) {
            SettingsCard {
                Text(
                    // An empty list, a failed request and an unreachable
                    // server are three different sentences. Saying "no
                    // providers reported" for a request that came back 500
                    // reports the server's silence as its answer.
                    text = server.providersError?.userMessage
                        ?: if (server.loaded) {
                            "No providers reported."
                        } else {
                            "Connect to Yuna to manage providers."
                        },
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(20.dp),
                )
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {

            server.providers.forEach { provider ->

                val outcome = state.providerAction.results[provider.name]

                ProviderCard(
                    label = provider.label.ifBlank { provider.name },
                    capabilities = provider.capabilityLabels(),
                    facts = providerFacts(
                        provider,
                        server.health.providers[provider.name],
                    ),
                    configured = provider.configured,
                    keyless = provider.keyless,
                    keyMasked = provider.keyMasked,
                    keySource = provider.keySource,
                    isPrimary = provider.name == llm.provider,
                    isFallback = provider.name in llm.fallbackProviders,
                    testing = state.providerAction.testing == provider.name,
                    testResult = outcome?.message,
                    testOk = outcome?.ok == true,
                    onTest = { viewModel.testProvider(provider.name) },
                    onSetPrimary = { viewModel.setPrimaryProvider(provider.name) },
                    onToggleFallback = { viewModel.toggleFallback(provider.name) },
                    onManageKey = { keyFor = provider.name },
                )
            }
        }
        } // end Server Core configuration block

        Spacer(Modifier.height(32.dp))
    }

    // ------------------------------------------------------------------
    // Dialogs
    // ------------------------------------------------------------------

    when (picking) {

        Picker.IntelligenceMode -> ChoiceDialog(
            title = "Chọn chế độ AI",
            options = listOf("direct_gemini_web", "direct_web", "direct_openai", "on_device", "cloud"),
            selected = state.device.intelligenceMode,
            labels = { mode ->
                when (mode) {
                    "direct_gemini_web" -> "Gemini Web trực tiếp (1M Context · 0 Server / 0 Key)"
                    "direct_web" -> "ChatGPT Web trực tiếp (0 Server / 0 Key)"
                    "direct_openai" -> "OpenAI API trực tiếp (0 Server · tự fallback Web)"
                    "on_device" -> "On-Device (Offline · llama.cpp .gguf)"
                    else -> "Server Core (PC / Cloud URL + Token)"
                }
            },
            onPick = { chosen ->
                viewModel.setIntelligenceMode(chosen)
                if (chosen == "direct_gemini_web") {
                    GeminiWebViewBridge.initialize(context)
                    (context as? android.app.Activity)?.let { GeminiWebViewBridge.attachToActivity(it) }
                }
                if (chosen == "direct_web") {
                    ChatGPTWebViewBridge.initialize(context, state.device.chatgptSessionToken)
                    (context as? android.app.Activity)?.let { ChatGPTWebViewBridge.attachToActivity(it) }
                }
                if (chosen == "direct_openai" && state.device.directOpenAiApiKey.isBlank()) {
                    showDirectOpenAiDialog = true
                }
                viewModel.refresh()
                picking = null
            },
            onDismiss = { picking = null },
        )

        Picker.DirectOpenAiModel -> ChoiceDialog(
            title = "Model OpenAI (rẻ nhất trước)",
            options = DirectOpenAiClient.CHEAPEST_MODELS.map { it.id },
            selected = state.device.directOpenAiModel,
            labels = { id ->
                DirectOpenAiClient.CHEAPEST_MODELS.firstOrNull { it.id == id }?.label ?: id
            },
            onPick = { chosen ->
                viewModel.setDirectOpenAiModel(chosen)
                picking = null
            },
            onDismiss = { picking = null },
        )

        Picker.Provider -> ChoiceDialog(
            title = "Primary provider",
            options = server.providers.filter { it.chat }.map { it.name },
            selected = llm.provider,
            labels = { name -> server.providers.labelFor(name) },
            onPick = viewModel::setPrimaryProvider,
            onDismiss = { picking = null },
            emptyMessage = "Connect to Yuna to see its providers.",
        )

        Picker.Model -> {

            val known = state.modelChoices

            if (known.isEmpty()) {
                TextEntryDialog(
                    title = "Model",
                    initial = state.activeModel,
                    label = "Model name",
                    help = "Yuna does not carry a model list for " +
                        "${primary?.label ?: "this provider"}. Enter the model " +
                        "name exactly as the provider spells it.",
                    onCommit = { viewModel.setModel(it, modelSetting) },
                    onDismiss = { picking = null },
                )
            } else {
                ChoiceDialog(
                    title = "Model",
                    options = known,
                    selected = state.activeModel,
                    onPick = { viewModel.setModel(it, modelSetting) },
                    onDismiss = { picking = null },
                )
            }
        }

        Picker.Fallback -> FallbackDialog(
            providers = server.providers.filter {
                it.chat && it.name != llm.provider
            },
            selected = llm.fallbackProviders,
            onToggle = viewModel::toggleFallback,
            onDismiss = { picking = null },
        )

        null -> Unit
    }

    editingLane?.let { lane ->

        TextEntryDialog(
            title = lane.label,
            initial = lane.read(llm.taskModels),
            label = "Provider name",
            help = "The provider that answers ${lane.label.lowercase()} questions" +
                " - for example groq or gemini. Left empty, the primary answers.",
            onCommit = { viewModel.setText(lane.path, it.trim()) },
            onDismiss = { editingLane = null },
        )
    }

    if (editingCustomEndpoint) {
        TextEntryDialog(
            title = "Endpoint URL",
            initial = llm.customBaseUrl,
            label = "https://...",
            help = "The complete base address of an OpenAI-compatible gateway." +
                " The server refuses anything without an explicit scheme - no" +
                " guessing http versus https, so a mistyped URL cannot send" +
                " the key in cleartext. Cleared rather than set on an empty" +
                " commit.",
            onCommit = { viewModel.setText("llm.custom_base_url", it.trim()) },
            onDismiss = { editingCustomEndpoint = false },
        )
    }

    if (editingCustomModel) {
        TextEntryDialog(
            title = "Custom model",
            initial = llm.customModel,
            label = "Model name",
            help = "The model name your gateway expects. Unlike every vendor" +
                " model this one can be cleared, which sends nothing and lets" +
                " the gateway decide.",
            onCommit = { viewModel.setText("llm.custom_model", it.trim()) },
            onDismiss = { editingCustomModel = false },
        )
    }

    keyFor?.let { name ->

        val provider = server.providers.firstOrNull { it.name == name }

        ApiKeyDialog(
            provider = provider,
            saving = state.providerAction.savingKey == name,
            error = state.providerAction.keyError,
            onSave = { key -> viewModel.saveProviderKey(name, key) },
            onDelete = { viewModel.deleteProviderKey(name) },
            onDismiss = { keyFor = null },
        )
    }
    if (showWebLoginDialog) {
        ChatGptWebLoginDialog(
            onDismiss = { showWebLoginDialog = false },
            onCompleted = { extractedCookie ->
                viewModel.saveDirectWebSession(extractedCookie)
                showWebLoginDialog = false
            },
        )
    }
    if (showGeminiLoginDialog) {
        GeminiWebLoginDialog(
            onDismiss = { showGeminiLoginDialog = false },
            onCompleted = {
                viewModel.saveDirectGeminiWebSession()
                showGeminiLoginDialog = false
            },
        )
    }
    if (showDirectOpenAiDialog) {
        DirectOpenAiKeyDialog(
            initialKey = state.device.directOpenAiApiKey,
            initialModel = state.device.directOpenAiModel,
            onDismiss = { showDirectOpenAiDialog = false },
            onSave = { apiKey, model ->
                viewModel.saveDirectOpenAiConfig(apiKey, model)
                showDirectOpenAiDialog = false
            },
        )
    }
}

private enum class Picker { IntelligenceMode, DirectOpenAiModel, Provider, Model, Fallback }

/**
 * One routing lane, as data.
 *
 * [read] is a function rather than a mirrored copy of [TaskModelsDto] so
 * adding a lane on the server means adding one entry here and nowhere else;
 * the five paths must match `core/settings_store.py` exactly or the PATCH
 * is refused with 422 - which the row then shows, rather than silently
 * doing nothing.
 */
private data class TaskLane(
    val path: String,
    val label: String,
    val subtitle: String,
    val read: (com.aura.companion.data.remote.TaskModelsDto) -> String,
)

private val TASK_LANES = listOf(
    TaskLane(
        path = "llm.task_models.reasoning",
        label = "Reasoning",
        subtitle = "Hard multi-step thinking",
        read = { it.reasoning },
    ),
    TaskLane(
        path = "llm.task_models.coding",
        label = "Coding",
        subtitle = "Writing and changing code",
        read = { it.coding },
    ),
    TaskLane(
        path = "llm.task_models.tool_planning",
        label = "Tool planning",
        subtitle = "Deciding which tools to call",
        read = { it.toolPlanning },
    ),
    TaskLane(
        path = "llm.task_models.fast_response",
        label = "Fast responses",
        subtitle = "Short, quick turns",
        read = { it.fastResponse },
    ),
    TaskLane(
        path = "llm.task_models.long_context",
        label = "Long context",
        subtitle = "Very large conversations or documents",
        read = { it.longContext },
    ),
)

/**
 * The fallback chain, as a set of toggles.
 *
 * Not a [ChoiceDialog] because this is a multi-select and the order is
 * meaningful; each tap sends one PATCH, so the chain the server holds and
 * the chain shown here cannot drift apart.
 */
@Composable
private fun FallbackDialog(
    providers: List<ProviderDto>,
    selected: List<String>,
    onToggle: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Fallback providers") },
        text = {
            Column {

                Text(
                    text = "Tried in order when the primary provider fails. " +
                        "A provider with no key cannot answer, so it is worth " +
                        "testing one before relying on it.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                Spacer(Modifier.height(12.dp))

                providers.forEach { provider ->
                ToggleRow(
                        title = provider.label.ifBlank { provider.name },
                        subtitle = if (provider.configured) {
                            null
                        } else {
                            "No API key set"
                        },
                        checked = provider.name in selected,
                        enabled = provider.configured,
                        onCheckedChange = { onToggle(provider.name) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }

                if (providers.isEmpty()) {
                    Text(
                        text = "No other providers available.",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) {
                Text("Done")
            }
        },
    )
}

/** The API key sheet for one provider. */
@Composable
private fun ApiKeyDialog(
    provider: ProviderDto?,
    saving: Boolean,
    error: String?,
    onSave: (String) -> Unit,
    onDelete: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = {
            Icon(
                AuraIcons.Key,
                contentDescription = null,
            )
        },
        title = {
            Text(if (provider?.name == "chatgpt_web") "ChatGPT Web Session Token" else "API key")
        },
        text = {
            Column {

                Text(
                    text = if (provider?.name == "chatgpt_web") {
                        "Dán cookie __Secure-next-auth.session-token từ tài khoản clone ChatGPT Web của bạn. " +
                            "Token được mã hóa an toàn trong Android Keystore và dùng để kết nối trực tiếp qua mạng 4G/Wi-Fi của điện thoại mà không bị Cloudflare chặn."
                    } else {
                        "Sent once, over the same encrypted connection as " +
                            "everything else, and stored encrypted on the Yuna " +
                            "server. It is never sent back to this app."
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                Spacer(Modifier.height(16.dp))

                ApiKeyField(
                    providerLabel = provider?.label ?: provider?.name.orEmpty(),
                    keyMasked = provider?.keyMasked.orEmpty(),
                    keySource = provider?.keySource.orEmpty(),
                    saving = saving,
                    error = error,
                    onSave = onSave,
                    onDelete = onDelete,
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) {
                Text("Close")
            }
        },
    )
}

/**
 * Capability chips, from what the server said its implementation does.
 *
 * A provider with no streaming gets no streaming chip, even where the
 * vendor's API supports it - the badge describes Aura, not the vendor.
 */
private fun ProviderDto.capabilityLabels(): List<String> = buildList {
    if (chat) add("Chat")
    if (streaming) add("Streaming")
    if (tools) add("Tools")
    if (vision) add("Vision")
    if (keyless) add("No key needed")
}

private fun List<ProviderDto>.labelFor(name: String): String =
    firstOrNull { it.name == name }?.label?.takeIf { it.isNotBlank() } ?: name

/** Two decimals, so a slider does not PATCH 0.7000000000000001. */
private fun round2(value: Float): Double =
    (value * 100).roundToInt() / 100.0
