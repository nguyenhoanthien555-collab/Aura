package com.aura.companion.data.chat

import com.aura.companion.data.settings.AuraSettings
import java.util.Locale

enum class ImageInputSupport(val canAttach: Boolean) {
    SUPPORTED(true), WEB_SESSION(true), UNSUPPORTED_MODEL(false), UNSUPPORTED_ADAPTER(false),
}

/**
 * Verified per-mode capability snapshot (Plan §4.3 & §18.3 UX-01/UX-04).
 *
 * Every UI affordance (image attachment, memory source, local action, server status)
 * reads this instead of guessing from a provider string or promising unsupported behavior.
 */
data class ModeCapabilities(
    val modeId: String,
    val displayName: String,
    val shortSummary: String,
    val supportsStreaming: Boolean,
    val imageInput: ImageInputSupport,
    val supportsLocalMemory: Boolean,
    val supportsServerMemory: Boolean,
    val supportsLocalActions: Boolean,
    val supportsAccessibilityAutomation: Boolean,
    val requiresServer: Boolean,
    val requiresNetwork: Boolean,
    val dataDestinationLabel: String,
    val dataDestinationDetail: String,
    val historyBudgetMessages: Int,
    val historyBudgetCharsPerMessage: Int,
    val totalContextCharBudget: Int,
    val unsupportedImageReason: String? = null,
    val fallbackDestinationLabel: String? = null,
) {
    val isStandalone: Boolean get() = !requiresServer
    val supportsImageInput: Boolean get() = imageInput.canAttach

    companion object {
        private val VISION_OPENAI_PREFIXES = listOf("gpt-5", "gpt-4o", "gpt-4.1", "o4", "o3")

        fun isVisionCapableOpenAiModel(model: String): Boolean {
            val normalized = model.trim().lowercase(Locale.US)
            if (normalized.isBlank()) return true
            return VISION_OPENAI_PREFIXES.any { normalized.startsWith(it) }
        }

        fun resolve(
            settings: AuraSettings,
            localModelAvailable: Boolean = false,
            accessibilityAutomationBuild: Boolean = false,
        ): ModeCapabilities = when (settings.intelligenceMode) {
            "direct_gemini_web" -> ModeCapabilities(
                modeId = "direct_gemini_web",
                displayName = "Gemini Web",
                shortSummary = "Dùng trực tiếp tài khoản Google trên trình duyệt tích hợp, không cần máy chủ riêng",
                supportsStreaming = true,
                imageInput = ImageInputSupport.WEB_SESSION,
                supportsLocalMemory = true,
                supportsServerMemory = false,
                supportsLocalActions = true,
                supportsAccessibilityAutomation = false,
                requiresServer = false,
                requiresNetwork = true,
                dataDestinationLabel = "Gemini Web (Google)",
                dataDestinationDetail = "https://gemini.google.com/app (qua phiên đăng nhập trong WebView)",
                historyBudgetMessages = 16,
                historyBudgetCharsPerMessage = 1200,
                totalContextCharBudget = 24_000,
            )

            "direct_web" -> ModeCapabilities(
                modeId = "direct_web",
                displayName = "ChatGPT Web",
                shortSummary = "Dùng trực tiếp tài khoản ChatGPT trên trình duyệt tích hợp, không cần máy chủ riêng",
                supportsStreaming = true,
                imageInput = ImageInputSupport.WEB_SESSION,
                supportsLocalMemory = true,
                supportsServerMemory = false,
                supportsLocalActions = true,
                supportsAccessibilityAutomation = false,
                requiresServer = false,
                requiresNetwork = true,
                dataDestinationLabel = "ChatGPT Web (OpenAI)",
                dataDestinationDetail = "https://chatgpt.com/ (qua phiên đăng nhập trong WebView)",
                historyBudgetMessages = 8,
                historyBudgetCharsPerMessage = 480,
                totalContextCharBudget = 6_000,
            )

            "direct_openai" -> {
                val model = settings.directOpenAiModel.ifBlank { "gpt-5-nano" }
                val visionSupported = isVisionCapableOpenAiModel(model)
                ModeCapabilities(
                    modeId = "direct_openai",
                    displayName = "OpenAI API",
                    shortSummary = "Gọi trực tiếp api.openai.com bằng API key cá nhân ($model)",
                    supportsStreaming = true,
                    imageInput = if (visionSupported) ImageInputSupport.SUPPORTED else ImageInputSupport.UNSUPPORTED_MODEL,
                    supportsLocalMemory = true,
                    supportsServerMemory = false,
                    supportsLocalActions = true,
                    supportsAccessibilityAutomation = false,
                    requiresServer = false,
                    requiresNetwork = true,
                    dataDestinationLabel = "OpenAI API ($model)",
                    dataDestinationDetail = "https://api.openai.com/v1/chat/completions (HTTPS trực tiếp)",
                    historyBudgetMessages = 14,
                    historyBudgetCharsPerMessage = 1200,
                    totalContextCharBudget = 20_000,
                    fallbackDestinationLabel = "ChatGPT Web".takeIf { settings.allowChatGptWebFallback },
                    unsupportedImageReason = if (visionSupported) {
                        null
                    } else {
                        "Model '$model' chưa được xác nhận hỗ trợ ảnh. Hãy đổi sang gpt-5-nano, gpt-4o-mini hoặc gpt-4o."
                    },
                )
            }

            "on_device" -> ModeCapabilities(
                modeId = "on_device",
                displayName = "On-Device",
                shortSummary = if (localModelAvailable) {
                    "Chạy ngoại tuyến bằng mô hình local trên điện thoại, dữ liệu không rời khỏi máy"
                } else {
                    "Chạy ngoại tuyến trên điện thoại (cần nạp tệp mô hình .gguf)"
                },
                supportsStreaming = true,
                imageInput = ImageInputSupport.UNSUPPORTED_ADAPTER,
                supportsLocalMemory = true,
                supportsServerMemory = false,
                supportsLocalActions = true,
                supportsAccessibilityAutomation = false,
                requiresServer = false,
                requiresNetwork = false,
                dataDestinationLabel = "Chỉ trên thiết bị này",
                dataDestinationDetail = "Xử lý ngoại tuyến bằng llama.cpp — không gửi tin nhắn ra Internet",
                historyBudgetMessages = 6,
                historyBudgetCharsPerMessage = 400,
                totalContextCharBudget = 3_600,
                unsupportedImageReason = "Mô hình On-Device hiện chỉ hỗ trợ văn bản. Hãy chuyển sang OpenAI API hoặc Server Core để phân tích ảnh — nháp và ảnh vẫn được giữ nguyên.",
            )

            else -> ModeCapabilities(
                modeId = "cloud",
                displayName = "Server Core",
                shortSummary = "Kết nối tới máy chủ Yuna riêng (PC/Cloud) cho trí nhớ đồng bộ, thị giác và công cụ mở rộng",
                supportsStreaming = true,
                imageInput = ImageInputSupport.SUPPORTED,
                supportsLocalMemory = true,
                supportsServerMemory = true,
                supportsLocalActions = true,
                supportsAccessibilityAutomation = accessibilityAutomationBuild,
                requiresServer = true,
                requiresNetwork = true,
                dataDestinationLabel = if (settings.serverUrl.isNotBlank()) "Máy chủ Yuna của bạn" else "Chưa cấu hình máy chủ",
                dataDestinationDetail = settings.serverUrl.ifBlank { "Chưa nhập địa chỉ máy chủ trong mục Kết nối" },
                historyBudgetMessages = 20,
                historyBudgetCharsPerMessage = 1600,
                totalContextCharBudget = 32_000,
                fallbackDestinationLabel = "ChatGPT Web".takeIf {
                    settings.allowChatGptWebFallback && settings.chatgptSessionToken.isNotBlank()
                },
                unsupportedImageReason = null,
            )
        }
    }
}
