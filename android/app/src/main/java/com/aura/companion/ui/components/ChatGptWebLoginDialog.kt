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
import com.aura.companion.ui.theme.AuraIcons
import java.net.URLDecoder
import java.nio.charset.StandardCharsets

private const val CHATGPT_HOME_URL = "https://chatgpt.com/"

/**
 * Interactive Chromium WebView sheet allowing the user to sign in to chatgpt.com
 * (including multi-window OAuth popups, sanitized mobile Chrome User-Agent, and
 * Cloudflare/email OTP flows) so Direct Web mode shares authenticated session cookies
 * without an external server or API key.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ChatGptWebLoginDialog(
    onDismiss: () -> Unit,
    onCompleted: (extractedSessionCookie: String?) -> Unit,
) {
    var mainWebView by remember { mutableStateOf<WebView?>(null) }
    var popupWebView by remember { mutableStateOf<WebView?>(null) }
    var currentUrl by remember { mutableStateOf(CHATGPT_HOME_URL) }
    var canGoBack by remember { mutableStateOf(false) }
    var authHint by remember { mutableStateOf<String?>(null) }

    fun finishAndExtractSession() {
        val cm = CookieManager.getInstance()
        cm.flush()
        val rawCookies = runCatching { cm.getCookie(CHATGPT_HOME_URL) }.getOrNull().orEmpty()
        val extracted = extractSessionCookie(rawCookies)
        ChatGPTWebViewBridge.reloadPage()
        onCompleted(extracted)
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
                if (popup?.canGoBack() == true) {
                    popup.goBack()
                } else {
                    closePopupWindow()
                }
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
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
        ),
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
                                        if (popupWebView?.canGoBack() == true) {
                                            popupWebView?.goBack()
                                        } else {
                                            closePopupWindow()
                                        }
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
                                text = if (popupWebView != null) "Xác thực đăng nhập" else "Đăng nhập ChatGPT",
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
                        TextButton(onClick = { finishAndExtractSession() }) {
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
                                            "ChatGptWebLoginDialog",
                                            "JS [${consoleMessage?.messageLevel()}] ${consoleMessage?.message()} (${consoleMessage?.sourceId()}:${consoleMessage?.lineNumber()})",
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
                                            webViewClient = createAuthWebViewClient(
                                                onUrlUpdated = { url, _ ->
                                                    currentUrl = url
                                                    checkOAuthBlockHint(url, null)?.let { authHint = it }
                                                },
                                                onHint = { authHint = it },
                                            )
                                        }
                                        closePopupWindow()
                                        popupWebView = child
                                        transport.webView = child
                                        resultMsg.sendToTarget()
                                        return true
                                    }

                                    override fun onCloseWindow(window: WebView?) {
                                        closePopupWindow()
                                    }
                                }
                                webViewClient = createAuthWebViewClient(
                                    onUrlUpdated = { url, backAvailable ->
                                        currentUrl = url
                                        canGoBack = backAvailable
                                        checkOAuthBlockHint(url, null)?.let { authHint = it }
                                        if (url.startsWith(CHATGPT_HOME_URL) && !url.contains("/auth")) {
                                            authHint = null
                                        }
                                    },
                                    onHint = { authHint = it },
                                )
                                loadUrl(CHATGPT_HOME_URL)
                                mainWebView = this
                            }
                        },
                    )

                    popupWebView?.let { activePopup ->
                        AndroidView(
                            modifier = Modifier.fillMaxSize(),
                            factory = { activePopup },
                            update = { view ->
                                view.requestFocus()
                            },
                        )
                    }
                }

                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                Surface(
                    modifier = Modifier.zIndex(2f),
                    color = MaterialTheme.colorScheme.surface,
                    tonalElevation = 2.dp,
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        authHint?.let { hint ->
                            Surface(
                                color = MaterialTheme.colorScheme.errorContainer,
                                shape = MaterialTheme.shapes.small,
                            ) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 10.dp, vertical = 8.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        text = hint,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onErrorContainer,
                                        modifier = Modifier.weight(1f),
                                    )
                                    if (canGoBack || popupWebView != null) {
                                        TextButton(
                                            onClick = {
                                                authHint = null
                                                if (popupWebView != null) {
                                                    closePopupWindow()
                                                } else {
                                                    mainWebView?.goBack()
                                                }
                                            },
                                        ) {
                                            Text("Quay lại")
                                        }
                                    }
                                }
                            }
                        }
                        Text(
                            text = "Nếu nút Log in trên web bị đơ, bấm 'Mở trang login', nhập Email + OTP rồi bấm Dùng ngay.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            val isOnAuthPage = currentUrl.contains("auth.openai.com") ||
                                currentUrl.contains("auth0.") ||
                                currentUrl.contains("accounts.google.")
                            if (!isOnAuthPage && popupWebView == null) {
                                OutlinedButton(
                                    onClick = {
                                        authHint = null
                                        mainWebView?.evaluateJavascript(buildDirectOpenAiLoginScript(), null)
                                    },
                                ) {
                                    Text("Mở trang login")
                                }
                            }
                            Button(onClick = { finishAndExtractSession() }) {
                                Text("Dùng ngay")
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun createAuthWebViewClient(
    onUrlUpdated: (url: String, canGoBack: Boolean) -> Unit,
    onHint: (String?) -> Unit,
): WebViewClient = object : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
        val rawUrl = request?.url?.toString() ?: return false
        val scheme = request.url.scheme?.lowercase().orEmpty()
        if (scheme == "http" || scheme == "https") {
            return false
        }
        if (scheme == "intent") {
            val fallback = extractIntentFallbackUrl(rawUrl)
            if (fallback != null) {
                view?.loadUrl(fallback)
            }
            return true
        }
        return scheme !in setOf("about", "blob", "data")
    }

    override fun onPageFinished(view: WebView?, url: String?) {
        if (!url.isNullOrBlank()) {
            onUrlUpdated(url, view?.canGoBack() == true)
            if (url.contains("chatgpt.com")) {
                view?.evaluateJavascript(ChatGPTWebViewBridge.ENSURE_VIEWPORT_HEIGHT_JS, null)
            }
        }
        CookieManager.getInstance().flush()
    }

    override fun onReceivedHttpError(
        view: WebView?,
        request: WebResourceRequest?,
        errorResponse: WebResourceResponse?,
    ) {
        if (request?.isForMainFrame == true) {
            val url = request.url?.toString().orEmpty()
            val status = errorResponse?.statusCode ?: 0
            checkOAuthBlockHint(url, status)?.let(onHint)
        }
    }

    override fun onReceivedError(
        view: WebView?,
        request: WebResourceRequest?,
        error: WebResourceError?,
    ) {
        if (request?.isForMainFrame == true) {
            val desc = error?.description?.toString().orEmpty()
            if (desc.isNotBlank()) {
                onHint("Không tải được trang ($desc). Kiểm tra mạng hoặc thử nhập Email + OTP.")
            }
        }
    }
}

private fun checkOAuthBlockHint(url: String, httpStatus: Int?): String? {
    val lower = url.lowercase()
    return when {
        lower.contains("disallowed_useragent") || (lower.contains("accounts.google.") && httpStatus == 403) ->
            "Google đang chặn đăng nhập trong WebView (disallowed_useragent). Hãy nhấn Quay lại và đăng nhập bằng Email + mã OTP của ChatGPT."
        httpStatus != null && httpStatus == 403 && lower.contains("openai") ->
            "OpenAI trả về 403 khi tải trang. Hãy bấm Tải lại hoặc chờ xác minh hoàn tất."
        else -> null
    }
}

internal fun buildDirectOpenAiLoginScript(): String = """
    (async function() {
        try {
            const csrfRes = await fetch('/api/auth/csrf', { credentials: 'same-origin' });
            const csrfData = await csrfRes.json();
            const csrfToken = csrfData && csrfData.csrfToken;
            if (!csrfToken) {
                window.location.href = '/auth/login';
                return;
            }
            const body = new URLSearchParams({
                csrfToken: csrfToken,
                callbackUrl: 'https://chatgpt.com/',
                json: 'true'
            });
            const signRes = await fetch('/api/auth/signin/openai', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: body.toString()
            });
            const signData = await signRes.json();
            if (signData && signData.url) {
                window.location.assign(signData.url);
            } else {
                window.location.href = '/auth/login';
            }
        } catch (e) {
            window.location.href = '/auth/login';
        }
    })();
""".trimIndent()

internal fun extractIntentFallbackUrl(intentUri: String): String? {
    if (!intentUri.startsWith("intent://", ignoreCase = true)) return null
    val marker = "S.browser_fallback_url="
    val start = intentUri.indexOf(marker)
    if (start < 0) return null
    val valueStart = start + marker.length
    val end = intentUri.indexOf(';', startIndex = valueStart).takeIf { it >= 0 } ?: intentUri.length
    val encoded = intentUri.substring(valueStart, end)
    val decoded = runCatching { URLDecoder.decode(encoded, StandardCharsets.UTF_8.name()) }.getOrNull() ?: return null
    val lower = decoded.lowercase()
    return decoded.takeIf { lower.startsWith("https://") || lower.startsWith("http://") }
}

internal fun extractSessionCookie(cookieHeader: String): String? {
    if (cookieHeader.isBlank()) return null
    val sessionPairs = cookieHeader.split(';')
        .map { it.trim() }
        .filter { pair ->
            pair.startsWith("__Secure-next-auth.session-token") ||
                pair.startsWith("__Secure-authjs.session-token")
        }
    return sessionPairs.takeIf { it.isNotEmpty() }?.joinToString("; ")
}
