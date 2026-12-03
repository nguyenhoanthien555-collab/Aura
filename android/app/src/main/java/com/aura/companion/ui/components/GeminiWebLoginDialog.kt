package com.aura.companion.ui.components

import android.annotation.SuppressLint
import android.graphics.Rect
import android.os.Message
import android.util.Log
import android.view.ViewGroup
import android.view.ViewTreeObserver
import android.view.WindowManager
import android.webkit.ConsoleMessage
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.compose.ui.zIndex
import com.aura.companion.data.remote.ChatGPTWebViewBridge
import com.aura.companion.data.remote.GeminiWebViewBridge
import com.aura.companion.ui.theme.AuraIcons

private const val GEMINI_APP_URL = "https://gemini.google.com/app"
private const val GOOGLE_LOGIN_GEMINI_URL =
    "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fgemini.google.com%2Fapp"

/**
 * Interactive Chromium WebView sheet allowing the user to sign in to Google
 * Gemini Web (https://gemini.google.com/app) with a sanitized mobile Chrome
 * User-Agent and multi-window OAuth support, sharing cookies with
 * [GeminiWebViewBridge] for large-context (1M token) standalone chat.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun GeminiWebLoginDialog(
    onDismiss: () -> Unit,
    onCompleted: () -> Unit,
) {
    var mainWebView by remember { mutableStateOf<WebView?>(null) }
    var popupWebView by remember { mutableStateOf<WebView?>(null) }
    var currentUrl by remember { mutableStateOf(GEMINI_APP_URL) }
    var canGoBack by remember { mutableStateOf(false) }
    var authHint by remember { mutableStateOf<String?>(null) }

    fun finishSession() {
        CookieManager.getInstance().flush()
        GeminiWebViewBridge.reloadPage()
        onCompleted()
    }

    fun closePopupWindow() {
        popupWebView?.let { popup ->
            runCatching { popup.stopLoading() }
            runCatching { popup.destroy() }
        }
        popupWebView = null
    }

    DisposableEffect(Unit) {
        onDispose {
            closePopupWindow()
            mainWebView?.let { wv ->
                runCatching { wv.stopLoading() }
                runCatching { wv.destroy() }
            }
        }
    }

    BackHandler {
        when {
            popupWebView != null -> {
                val popup = popupWebView
                if (popup?.canGoBack() == true) popup.goBack() else closePopupWindow()
            }
            mainWebView?.canGoBack() == true -> mainWebView?.goBack()
            else -> onDismiss()
        }
    }

    Dialog(
        onDismissRequest = {
            closePopupWindow()
            onDismiss()
        },
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        val localView = LocalView.current
        val density = LocalDensity.current
        var visibleHeightPx by remember { mutableIntStateOf(0) }

        DisposableEffect(localView) {
            val root = localView.rootView
            val updateRect = {
                val rect = Rect()
                root.getWindowVisibleDisplayFrame(rect)
                val h = rect.height()
                if (h > 0 && h != visibleHeightPx) {
                    visibleHeightPx = h
                }
            }
            updateRect()
            val listener = ViewTreeObserver.OnGlobalLayoutListener { updateRect() }
            root.viewTreeObserver.addOnGlobalLayoutListener(listener)
            onDispose {
                root.viewTreeObserver.removeOnGlobalLayoutListener(listener)
            }
        }

        val dialogWindow = (localView.parent as? DialogWindowProvider)?.window
        SideEffect {
            dialogWindow?.let { win ->
                @Suppress("DEPRECATION")
                win.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
            }
        }

        val containerModifier = if (visibleHeightPx > 0) {
            Modifier
                .fillMaxWidth()
                .height(with(density) { visibleHeightPx.toDp() })
        } else {
            Modifier.fillMaxSize()
        }

        Surface(
            modifier = containerModifier,
            color = MaterialTheme.colorScheme.background,
        ) {
            Column(modifier = Modifier.fillMaxSize()) {
                Surface(
                    modifier = Modifier.zIndex(2f),
                    color = MaterialTheme.colorScheme.surface,
                    tonalElevation = 1.dp,
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 4.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        IconButton(
                            onClick = {
                                closePopupWindow()
                                onDismiss()
                            },
                        ) {
                            Icon(AuraIcons.Close, contentDescription = "Đóng")
                        }
                        if (canGoBack || popupWebView != null) {
                            IconButton(
                                onClick = {
                                    if (popupWebView != null) {
                                        if (popupWebView?.canGoBack() == true) popupWebView?.goBack()
                                        else closePopupWindow()
                                    } else {
                                        mainWebView?.goBack()
                                    }
                                },
                            ) {
                                Icon(AuraIcons.ArrowBack, contentDescription = "Quay lại")
                            }
                        }
                        Column(
                            modifier = Modifier
                                .weight(1f)
                                .padding(horizontal = 4.dp),
                        ) {
                            Text(
                                text = if (popupWebView != null) "Đăng nhập Google" else "Gemini Web (1M Context)",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = currentUrl,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        IconButton(
                            onClick = {
                                authHint = null
                                (popupWebView ?: mainWebView)?.reload()
                            },
                        ) {
                            Icon(AuraIcons.Refresh, contentDescription = "Tải lại")
                        }
                        TextButton(onClick = { finishSession() }) {
                            Text(
                                text = "Xong",
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.primary,
                            )
                        }
                    }
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .clipToBounds(),
                ) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { ctx ->
                            val browserUa = ChatGPTWebViewBridge.resolveBrowserUserAgent(ctx)
                            WebView(ctx).apply {
                                layoutParams = ViewGroup.LayoutParams(
                                    ViewGroup.LayoutParams.MATCH_PARENT,
                                    ViewGroup.LayoutParams.MATCH_PARENT,
                                )
                                ChatGPTWebViewBridge.configureChatGptWebSettings(
                                    wv = this,
                                    chromeUserAgent = browserUa,
                                    supportMultipleWindows = true,
                                )
                                webChromeClient = object : WebChromeClient() {
                                    override fun onConsoleMessage(consoleMessage: ConsoleMessage?): Boolean {
                                        Log.d(
                                            "GeminiWebLoginDialog",
                                            "JS [${consoleMessage?.messageLevel()}] ${consoleMessage?.message()}",
                                        )
                                        return true
                                    }

                                    override fun onCreateWindow(
                                        view: WebView?,
                                        isDialog: Boolean,
                                        isUserGesture: Boolean,
                                        resultMsg: Message?,
                                    ): Boolean {
                                        val transport = resultMsg?.obj as? WebView.WebViewTransport ?: return false
                                        val child = WebView(ctx).apply {
                                            layoutParams = ViewGroup.LayoutParams(
                                                ViewGroup.LayoutParams.MATCH_PARENT,
                                                ViewGroup.LayoutParams.MATCH_PARENT,
                                            )
                                            ChatGPTWebViewBridge.configureChatGptWebSettings(
                                                wv = this,
                                                chromeUserAgent = browserUa,
                                                supportMultipleWindows = false,
                                            )
                                            webChromeClient = object : WebChromeClient() {
                                                override fun onCloseWindow(window: WebView?) {
                                                    closePopupWindow()
                                                }
                                            }
                                            webViewClient = createGeminiWebViewClient(
                                                onUrlUpdated = { url, _ -> currentUrl = url },
                                                onHint = { authHint = it },
                                            )
                                        }
                                        closePopupWindow()
                                        popupWebView = child
                                        transport.webView = child
                                        resultMsg.sendToTarget()
                                        return true
                                    }
                                }
                                webViewClient = createGeminiWebViewClient(
                                    onUrlUpdated = { url, back ->
                                        currentUrl = url
                                        canGoBack = back
                                    },
                                    onHint = { authHint = it },
                                )
                                mainWebView = this
                                loadUrl(GEMINI_APP_URL)
                            }
                        },
                    )

                    popupWebView?.let { popup ->
                        AndroidView(
                            modifier = Modifier.fillMaxSize(),
                            factory = { popup },
                        )
                    }
                }

                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Surface(
                    modifier = Modifier.zIndex(2f),
                    color = MaterialTheme.colorScheme.surface,
                    tonalElevation = 1.dp,
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = authHint
                                ?: "Đăng nhập tài khoản Google vào Gemini Web (ngữ cảnh lớn 1M token), vào màn hình chat xong bấm 'Dùng ngay'.",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (authHint != null) {
                                MaterialTheme.colorScheme.error
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant
                            },
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            OutlinedButton(
                                modifier = Modifier.weight(1f),
                                onClick = {
                                    authHint = null
                                    closePopupWindow()
                                    mainWebView?.loadUrl(GOOGLE_LOGIN_GEMINI_URL)
                                },
                            ) {
                                Text("Đăng nhập Google", maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                            Button(
                                modifier = Modifier.weight(1f),
                                onClick = { finishSession() },
                            ) {
                                Text("Dùng ngay", maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun createGeminiWebViewClient(
    onUrlUpdated: (url: String, canGoBack: Boolean) -> Unit,
    onHint: (String?) -> Unit,
): WebViewClient = object : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
        val rawUrl = request?.url?.toString().orEmpty()
        if (rawUrl.isBlank()) return false
        if (rawUrl.startsWith("http://") || rawUrl.startsWith("https://")) {
            return false
        }
        if (rawUrl.startsWith("intent://")) {
            val fallback = extractIntentFallbackUrl(rawUrl)
            if (fallback != null) {
                view?.loadUrl(fallback)
                return true
            }
        }
        return true
    }

    override fun onPageFinished(view: WebView?, url: String?) {
        super.onPageFinished(view, url)
        val u = url ?: GEMINI_APP_URL
        onUrlUpdated(u, view?.canGoBack() == true)
        if (u.contains("gemini.google.com")) {
            view?.evaluateJavascript(ChatGPTWebViewBridge.ENSURE_VIEWPORT_HEIGHT_JS, null)
            onHint(null)
        } else if (u.contains("disallowed_useragent", ignoreCase = true)) {
            onHint("Google từ chối User-Agent WebView — hãy thử bấm tải lại hoặc dùng tài khoản khác.")
        }
        CookieManager.getInstance().flush()
    }

    override fun onReceivedError(
        view: WebView?,
        request: WebResourceRequest?,
        error: WebResourceError?,
    ) {
        super.onReceivedError(view, request, error)
        if (request?.isForMainFrame == true) {
            onHint("Lỗi tải trang (${error?.description ?: "network"}). Kiểm tra Wi-Fi/4G rồi bấm tải lại.")
        }
    }

    override fun onReceivedHttpError(
        view: WebView?,
        request: WebResourceRequest?,
        errorResponse: WebResourceResponse?,
    ) {
        super.onReceivedHttpError(view, request, errorResponse)
        if (request?.isForMainFrame == true && (errorResponse?.statusCode ?: 0) >= 400) {
            onHint("Trang trả về HTTP ${errorResponse?.statusCode}. Hãy bấm 'Đăng nhập Google' hoặc tải lại.")
        }
    }
}
