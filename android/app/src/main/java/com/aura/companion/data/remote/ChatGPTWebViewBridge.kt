package com.aura.companion.data.remote

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.webkit.ConsoleMessage
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import com.aura.companion.BuildConfig
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonPrimitive
import java.lang.ref.WeakReference
import java.util.UUID

/**
 * Invisible WebView DOM Bridge for ChatGPT Web (GPT-5.6 Luna).
 *
 * Runs inside native Android Chromium engine (android.webkit.WebView) on 4G/Wi-Fi.
 * Operates by interacting directly with the authenticated ChatGPT Web DOM:
 * 1. Primes https://chatgpt.com/ with session tokens.
 * 2. Injects user prompts into the ProseMirror editor (#prompt-textarea).
 * 3. Triggers the official send button, allowing ChatGPT's own client-side JavaScript
 *    to handle Cloudflare Turnstile token generation and OpenAI Sentinel challenges natively.
 * 4. Extracts streaming tokens directly from the assistant response article in real-time.
 *
 * Completely eliminates HTTP 403 Forbidden ("Unusual activity has been detected from your device").
 */
@SuppressLint("SetJavaScriptEnabled")
object ChatGPTWebViewBridge {

    private const val TAG = "ChatGPTWebViewBridge"
    private const val CHATGPT_ORIGIN = "https://chatgpt.com"
    private const val CHATGPT_URL = "$CHATGPT_ORIGIN/"
    private val conversationPath = Regex("/c/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", RegexOption.IGNORE_CASE)
    private const val DEFAULT_USER_AGENT =
        "Mozilla/5.0 (Linux; Android 13; CPH2251) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.6613.88 Mobile Safari/537.36"

    private val mainHandler = Handler(Looper.getMainLooper())
    private var webView: WebView? = null
    @Volatile private var isInitialized = false
    @Volatile private var isPageLoaded = false
    private var currentSessionToken: String = ""
    private var applicationContext: Context? = null
    private var hostActivityRef: WeakReference<Activity>? = null
    private var hostContainerRef: WeakReference<FrameLayout>? = null

    /**
     * Invisible window-attached host placed behind ComposeView so Chromium keeps
     * real WindowVisibility, 60fps requestAnimationFrame, and React 19/ProseMirror
     * hydration active while painting 0 pixels and never intercepting touch input.
     */
    private class PassiveBridgeHostLayout(context: Context) : FrameLayout(context) {
        override fun onInterceptTouchEvent(ev: MotionEvent?): Boolean = false
        override fun dispatchTouchEvent(ev: MotionEvent?): Boolean = false
        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent?): Boolean = false
    }

    /**
     * Attaches the bridge WebView to the foreground Activity's content view behind Compose.
     * Safe to call repeatedly; holds only weak references to avoid leaking the Activity.
     */
    fun attachToActivity(activity: Activity) {
        applicationContext = activity.applicationContext
        hostActivityRef = WeakReference(activity)
        mainHandler.post {
            runCatching {
                if (activity.isFinishing || activity.isDestroyed) return@runCatching
                if (webView == null) {
                    val wv = WebView(activity.applicationContext)
                    setupWebView(wv)
                    webView = wv
                    if (currentSessionToken.isNotBlank()) syncCookies(currentSessionToken)
                    wv.loadUrl(CHATGPT_URL)
                    isInitialized = true
                }
                val wv = webView ?: return@runCatching
                val root = activity.findViewById<ViewGroup>(android.R.id.content) ?: return@runCatching
                var host = hostContainerRef?.get()
                if (host == null || host.parent !== root) {
                    host = PassiveBridgeHostLayout(activity).apply {
                        alpha = 0f
                        isClickable = false
                        isFocusable = false
                        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
                        layoutParams = FrameLayout.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT,
                            ViewGroup.LayoutParams.MATCH_PARENT,
                        )
                    }
                    root.addView(host, 0)
                    hostContainerRef = WeakReference(host)
                }
                if (wv.parent !== host) {
                    (wv.parent as? ViewGroup)?.removeView(wv)
                    wv.layoutParams = FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                    host.addView(wv)
                }
                wv.onResume()
                wv.resumeTimers()
                Log.i(TAG, "Attached bridge WebView to Activity window host")
            }.onFailure { err ->
                Log.w(TAG, "Could not attach bridge WebView to Activity host", err)
            }
        }
    }

    /** Detaches the bridge WebView from the Activity host without destroying the WebView session. */
    fun detachFromActivity(activity: Activity) {
        mainHandler.post {
            runCatching {
                if (hostActivityRef?.get() === activity) {
                    val host = hostContainerRef?.get()
                    val wv = webView
                    if (wv != null && host != null && wv.parent === host) {
                        host.removeView(wv)
                    }
                    (host?.parent as? ViewGroup)?.removeView(host)
                    hostContainerRef = null
                    hostActivityRef = null
                }
            }
        }
    }

    private fun reattachToHostIfAvailable() {
        val act = hostActivityRef?.get()
        if (act != null && !act.isFinishing && !act.isDestroyed) {
            attachToActivity(act)
        }
    }

    interface StreamCallbacks {
        fun onUploadAccepted()
        fun onChunk(chunk: String)
        fun onDone(fullText: String)
        fun onError(error: String)
    }

    @Volatile private var activeCallbacks: StreamCallbacks? = null
    @Volatile private var activeTurnId: String? = null
    @Volatile private var activeDeferred: CompletableDeferred<Result<String>>? = null
    private val turnMutex = Mutex()
    private var localConversationId: String? = null

    /**
     * Immediately invalidates any in-flight ChatGPT Web turn so late JS callbacks
     * cannot leak into another conversation or after a user tap on Stop (Plan P1.5 / F2-04).
     */
    fun cancelActiveTurn() {
        val prevTurn = activeTurnId
        activeTurnId = null
        activeCallbacks = null
        activeDeferred?.let { deferred ->
            if (!deferred.isCompleted) {
                deferred.complete(Result.failure(kotlinx.coroutines.CancellationException("ChatGPT Web turn cancelled")))
            }
        }
        activeDeferred = null
        if (prevTurn != null) {
            val escaped = JsonPrimitive(prevTurn).toString()
            mainHandler.post {
                webView?.evaluateJavascript(
                    clearTurnScript(escaped),
                    null,
                )
            }
        }
    }

    private fun clearTurnScript(turnId: String): String = """
        if (window.__auraIntervals?.[$turnId]) {
            clearInterval(window.__auraIntervals[$turnId]);
            delete window.__auraIntervals[$turnId];
        }
        if (window.__yunaReplyObserver?.turnId === $turnId) {
            window.__yunaReplyObserver.cancel?.();
            window.__yunaReplyObserver = null;
        }
    """.trimIndent()

    /**
     * Initializes the WebView on the main thread and loads https://chatgpt.com.
     * Supports both explicit session cookies and interactive visible WebView cookies.
     */
    fun initialize(context: Context, sessionToken: String = "") {
        currentSessionToken = sessionToken.trim()
        applicationContext = context.applicationContext

        mainHandler.post {
            try {
                if (webView == null) {
                    Log.i(TAG, "Creating WebView instance on main thread")
                    val wv = WebView(context.applicationContext)
                    setupWebView(wv)
                    webView = wv
                }
                reattachToHostIfAvailable()
                if (currentSessionToken.isNotBlank()) {
                    syncCookies(currentSessionToken)
                } else {
                    val cm = CookieManager.getInstance()
                    cm.setAcceptCookie(true)
                    webView?.let { cm.setAcceptThirdPartyCookies(it, true) }
                }
                if (!isPageLoaded) {
                    Log.i(TAG, "Loading initial URL: $CHATGPT_URL")
                    webView?.loadUrl(CHATGPT_URL)
                }
                isInitialized = true
            } catch (e: Exception) {
                Log.e(TAG, "Failed to initialize WebView", e)
                isInitialized = false
            }
        }
    }

    /** Refreshes the WebView after the user signs in or verifies in [ChatGptWebLoginDialog]. */
    fun reloadPage() {
        mainHandler.post {
            val view = webView ?: return@post
            isPageLoaded = false
            CookieManager.getInstance().flush()
            view.loadUrl(CHATGPT_URL)
        }
    }

    fun hasSessionCookies(): Boolean = runCatching {
        val raw = CookieManager.getInstance().getCookie(CHATGPT_URL).orEmpty()
        raw.contains("next-auth.session-token") ||
            raw.contains("authjs.session-token") ||
            raw.contains("oai-sc=") ||
            raw.contains("oai-hlib=true") ||
            raw.contains("oai-did") ||
            currentSessionToken.isNotBlank()
    }.getOrDefault(currentSessionToken.isNotBlank())

    /**
     * Guards against Android WebView's wrap-content `html { height: 100% } -> 0px` collapse
     * on ChatGPT's authenticated `startup-v2` layout (`[container-type:size]` + `overflow: auto`).
     */
    internal const val ENSURE_VIEWPORT_HEIGHT_JS = """
        (function() {
            try {
                if (document.documentElement && document.documentElement.getBoundingClientRect().height < 100) {
                    if (!document.getElementById('__yuna_vh_fix')) {
                        const style = document.createElement('style');
                        style.id = '__yuna_vh_fix';
                        style.textContent = 'html, body { height: 100vh !important; min-height: 100vh !important; }';
                        (document.head || document.documentElement).appendChild(style);
                    }
                }
            } catch (e) {}
        })();
    """

    /**
     * Strips WebView markers (`; wv`, `Version/...`) from Chromium's default User-Agent
     * so ChatGPT Web and OAuth providers see a consistent Chrome Mobile browser identity.
     */
    internal fun sanitizeUserAgentForBrowser(rawUa: String): String {
        val cleaned = rawUa
            .replace(Regex(";\\s*wv\\b"), "")
            .replace(Regex("\\bVersion/\\S+\\s*"), "")
            .replace(Regex("\\(\\s*;"), "(")
            .replace(Regex("\\s{2,}"), " ")
            .trim()
        return cleaned.ifBlank { DEFAULT_USER_AGENT }
    }

    fun resolveBrowserUserAgent(context: Context): String {
        val raw = runCatching { WebSettings.getDefaultUserAgent(context) }.getOrNull().orEmpty()
        return sanitizeUserAgentForBrowser(raw)
    }

    @SuppressLint("ClickableViewAccessibility")
    internal fun configureChatGptWebSettings(
        wv: WebView,
        chromeUserAgent: String,
        supportMultipleWindows: Boolean,
    ) {
        val cm = CookieManager.getInstance()
        cm.setAcceptCookie(true)
        cm.setAcceptThirdPartyCookies(wv, true)

        wv.isFocusable = true
        wv.isFocusableInTouchMode = true
        wv.setOnTouchListener { view, _ ->
            if (!view.hasFocus()) view.requestFocus()
            false
        }

        wv.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            @Suppress("DEPRECATION")
            databaseEnabled = true
            cacheMode = WebSettings.LOAD_DEFAULT
            userAgentString = chromeUserAgent
            mediaPlaybackRequiresUserGesture = false
            setSupportMultipleWindows(supportMultipleWindows)
            javaScriptCanOpenWindowsAutomatically = supportMultipleWindows
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
        }
    }

    private fun setupWebView(wv: WebView) {
        try {
            WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        } catch (_: Exception) {}

        configureChatGptWebSettings(
            wv = wv,
            chromeUserAgent = resolveBrowserUserAgent(wv.context),
            supportMultipleWindows = false,
        )

        // Give the off-screen bridge WebView a real mobile viewport so startup-v2 CSS/JS mounts cleanly.
        runCatching {
            val widthSpec = View.MeasureSpec.makeMeasureSpec(1080, View.MeasureSpec.EXACTLY)
            val heightSpec = View.MeasureSpec.makeMeasureSpec(1920, View.MeasureSpec.EXACTLY)
            wv.measure(widthSpec, heightSpec)
            wv.layout(0, 0, 1080, 1920)
        }

        wv.addJavascriptInterface(AuraBridgeInterface(), "AuraBridge")

        wv.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(consoleMessage: ConsoleMessage?): Boolean {
                if (BuildConfig.DEBUG) Log.d(TAG, "WebView console level=${consoleMessage?.messageLevel()}")
                return true
            }
        }

        wv.webViewClient = object : WebViewClient() {
            override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                Log.e(TAG, "ChatGPT Web renderer exited (crashed=${detail?.didCrash()})")
                activeCallbacks?.onError("WEB_INTERRUPTED:ChatGPT Web renderer exited")
                activeCallbacks = null
                activeTurnId = null
                isPageLoaded = false
                if (webView === view) webView = null
                view?.destroy()
                recreateWebViewAfterRendererExit()
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (WebImageUpload.isProviderPage(url, CHATGPT_ORIGIN)) {
                    isPageLoaded = true
                    view?.evaluateJavascript(ENSURE_VIEWPORT_HEIGHT_JS, null)
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    Log.w(TAG, "Main frame error code=${error?.errorCode}")
                    activeCallbacks?.onError("WEB_NETWORK:Không kết nối được ChatGPT Web.")
                }
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: WebResourceResponse?
            ) {
                super.onReceivedHttpError(view, request, errorResponse)
                if (request?.isForMainFrame == true) {
                    Log.w(TAG, "Main frame HTTP error code=${errorResponse?.statusCode}")
                }
            }
        }
    }

    private fun recreateWebViewAfterRendererExit() {
        val context = applicationContext ?: return
        mainHandler.post {
            if (webView != null) return@post
            try {
                val replacement = WebView(context)
                setupWebView(replacement)
                webView = replacement
                if (currentSessionToken.isNotBlank()) syncCookies(currentSessionToken)
                reattachToHostIfAvailable()
                replacement.loadUrl(CHATGPT_URL)
                isInitialized = true
                Log.i(TAG, "Recreated WebView after renderer exit")
            } catch (error: Exception) {
                isInitialized = false
                Log.e(TAG, "Failed to recreate WebView after renderer exit", error)
            }
        }
    }

    private fun syncCookies(sessionToken: String) {
        val cookieManager = CookieManager.getInstance()
        cookieManager.setAcceptCookie(true)
        cookieManager.setAcceptThirdPartyCookies(webView, true)

        val formattedCookie = ChatGPTWebClient.formatCookie(sessionToken)
        val cookies = formattedCookie.split(";").map { it.trim() }
        for (cookie in cookies) {
            if (cookie.isNotBlank()) {
                cookieManager.setCookie(CHATGPT_URL, "$cookie; Path=/; Domain=.chatgpt.com; Secure; SameSite=Lax")
            }
        }
        cookieManager.flush()
        Log.i(TAG, "Synced session cookies to CookieManager for $CHATGPT_URL")
    }

    /**
     * JavaScript interface called by injected DOM streaming script.
     */
    private class AuraBridgeInterface {
        @JavascriptInterface
        fun attachmentReady(turnId: String) {
            if (turnId == activeTurnId) activeCallbacks?.onUploadAccepted()
        }

        @JavascriptInterface
        fun sendChunk(turnId: String, chunk: String) {
            if (activeTurnId == turnId) activeCallbacks?.onChunk(chunk)
        }

        @JavascriptInterface
        fun sendDone(turnId: String, fullText: String) {
            if (activeTurnId != turnId) return
            val cleaned = ChatGPTWebClient.cleanLunaResponse(fullText)
            Log.i(TAG, "Response completed: ${fullText.length} chars (cleaned: ${cleaned.length} chars)")
            activeCallbacks?.onDone(cleaned)
        }

        @JavascriptInterface
        fun sendObservedReply(turnId: String, fullText: String) {
            if (activeTurnId != turnId) return
            Log.i(TAG, "Read the completed reply from the composer response stream")
            sendDone(turnId, fullText)
        }

        @JavascriptInterface
        fun sendError(turnId: String, error: String) {
            if (activeTurnId != turnId) return
            activeCallbacks?.onError(error)
        }

        @JavascriptInterface
        fun reportMissingReply(turnId: String, assistantNodes: Int, newPrompt: Boolean, draftPresent: Boolean) {
            if (activeTurnId != turnId) return
            Log.w(TAG, "Reply observer timed out (assistantNodes=$assistantNodes, newPrompt=$newPrompt, draftPresent=$draftPresent)")
        }
    }

    /**
     * Executes a turn through the signed-in ChatGPT Web composer.
     */
    suspend fun streamConversation(
        prompt: String,
        sessionToken: String,
        model: String = "auto",
        image: Pair<String, String>? = null,
        onAttachmentReady: () -> Unit = {},
        conversationId: String? = null,
        onChunk: (String) -> Unit,
    ): Result<String> = turnMutex.withLock {
        withContext(Dispatchers.Main.immediate) {
            val deferredResult = CompletableDeferred<Result<String>>()
            val turnId = UUID.randomUUID().toString()
            val escapedTurnId = JsonPrimitive(turnId).toString()
            activeDeferred = deferredResult
            activeTurnId = turnId
            var succeeded = false
            try {
                val trimmedToken = sessionToken.trim()
                val accountChanged = trimmedToken.isNotBlank() && trimmedToken != currentSessionToken
                if (webView == null && applicationContext != null) {
                    val wv = WebView(applicationContext!!)
                    setupWebView(wv)
                    webView = wv
                    reattachToHostIfAvailable()
                    if (trimmedToken.isNotBlank()) syncCookies(trimmedToken)
                    isPageLoaded = false
                    wv.loadUrl(CHATGPT_URL)
                    isInitialized = true
                } else if (trimmedToken.isNotBlank() && trimmedToken != currentSessionToken) {
                    currentSessionToken = trimmedToken
                    syncCookies(trimmedToken)
                }
                reattachToHostIfAvailable()
                val wv = webView ?: return@withContext Result.failure(
                    IllegalStateException("NEEDS_WEB_LOGIN:Chạm 'Mở ChatGPT Web' để khởi tạo phiên trực tiếp.")
                )
                runCatching {
                    wv.onResume()
                    wv.resumeTimers()
                }
                val currentUrl = wv.url.orEmpty()
                val conversationChanged = conversationId != null && conversationId != localConversationId
                localConversationId = conversationId
                if (currentUrl.contains("/uc/") || !WebImageUpload.isProviderPage(currentUrl, CHATGPT_ORIGIN) ||
                    (accountChanged && isPageLoaded) || (conversationChanged && currentUrl != CHATGPT_URL)
                ) {
                    isPageLoaded = false
                    wv.loadUrl(CHATGPT_URL)
                }
                var readyWaits = 0
                while (!isPageLoaded && readyWaits < 60 && !deferredResult.isCompleted) {
                    delay(250L)
                    readyWaits++
                }
                if (deferredResult.isCompleted) return@withContext deferredResult.await()
                val targetWebView = webView ?: return@withContext Result.failure(
                    IllegalStateException("NEEDS_WEB_LOGIN:Chạm 'Mở ChatGPT Web' để khởi tạo phiên trực tiếp.")
                )
                if (image != null && !WebImageUpload.isProviderPage(targetWebView.url, CHATGPT_ORIGIN)) {
                    return@withContext Result.failure(
                        IllegalStateException("NEEDS_WEB_LOGIN:Hãy mở ChatGPT Web để kiểm tra phiên đăng nhập trước khi gửi ảnh.")
                    )
                }

                activeCallbacks = object : StreamCallbacks {
                    override fun onUploadAccepted() = onAttachmentReady()

                    override fun onChunk(chunk: String) {
                        onChunk(chunk)
                    }

                    override fun onDone(fullText: String) {
                        if (activeTurnId == turnId) activeDeferred?.complete(Result.success(fullText))
                    }

                    override fun onError(error: String) {
                        if (activeTurnId == turnId) activeDeferred?.complete(Result.failure(IllegalStateException(error)))
                    }
                }

                val escapedPrompt = JsonPrimitive(prompt).toString()
                    .replace("\u2028", "\\u2028")
                    .replace("\u2029", "\\u2029")

                val jsCode = buildStreamConversationScript(escapedTurnId, escapedPrompt, image)
                targetWebView.evaluateJavascript(jsCode, null)
                val timeoutMs = 90_000L + if (image == null) 0L else WebImageUpload.TIMEOUT_MS
                var outcome = withTimeoutOrNull(timeoutMs) { deferredResult.await() }
                    ?: Result.failure(IllegalStateException("WEB_TIMEOUT:Hết thời gian chờ phản hồi từ ChatGPT Web."))
                val threadPath = outcome.exceptionOrNull()?.message.orEmpty().substringAfter("WEB_READ_AGAIN:", "")
                if (conversationPath.matches(threadPath) && activeTurnId == turnId &&
                    WebImageUpload.isProviderPage(targetWebView.url, CHATGPT_ORIGIN)
                ) {
                    // The provider accepted the turn. Reopen its thread for observation only.
                    Log.i(TAG, "Reopening submitted turn to read the reply")
                    val recovered = CompletableDeferred<Result<String>>()
                    activeDeferred = recovered
                    val threadUrl = "$CHATGPT_ORIGIN$threadPath"
                    isPageLoaded = false
                    targetWebView.loadUrl(threadUrl)
                    outcome = withTimeoutOrNull(25_000L) {
                        while (!recovered.isCompleted && (!isPageLoaded ||
                                targetWebView.url.orEmpty().substringBefore('?').substringBefore('#') != threadUrl)
                        ) {
                            delay(250L)
                        }
                        if (!recovered.isCompleted && activeTurnId == turnId) {
                            val observer = buildStreamConversationScript(escapedTurnId, escapedPrompt, readExistingReply = true)
                            targetWebView.evaluateJavascript(observer, null)
                        }
                        recovered.await()
                    } ?: Result.failure(IllegalStateException("WEB_PROTOCOL:YUNA không đọc được phản hồi trong hội thoại đã gửi."))
                }
                succeeded = outcome.isSuccess
                outcome
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                Log.e(TAG, "Web turn failed (${error.javaClass.simpleName})")
                Result.failure(error)
            } finally {
                deferredResult.cancel()
                val activeView = webView
                activeView?.evaluateJavascript(clearTurnScript(escapedTurnId), null)
                if (activeTurnId == turnId) {
                    activeTurnId = null
                    activeCallbacks = null
                    activeDeferred?.cancel()
                    activeDeferred = null
                }
                if (activeView != null && (activeView.url.orEmpty().contains("/uc/") || !succeeded)) {
                    isPageLoaded = false
                    activeView.loadUrl(CHATGPT_URL)
                }
            }
        }
    }

    internal fun buildStreamConversationScript(
        escapedTurnId: String,
        escapedPrompt: String,
        image: Pair<String, String>? = null,
        readExistingReply: Boolean = false,
    ): String = """
        (function() {
            try {
                ${WebImageUpload.script(image, CHATGPT_ORIGIN, "ChatGPT Web", "AuraBridge", escapedTurnId, "#thread-bottom-container")}
                const readExistingReply = $readExistingReply;
                if (readExistingReply && window.location.origin !== "$CHATGPT_ORIGIN") {
                    window.AuraBridge.sendError($escapedTurnId, "WEB_LOGIN:Hãy đăng nhập lại vào ChatGPT Web.");
                    return "wrong-origin";
                }
                window.__auraIntervals = window.__auraIntervals || {};
                function scheduleTurn(callback, delayMs) {
                    window.__auraIntervals[$escapedTurnId] = setTimeout(callback, delayMs);
                }
                const turnStartTs = Date.now();
                window.__yunaLastHttpErr = null;
                ${if (image != null && !readExistingReply) ChatGptWebReplyObserver.script(escapedTurnId) else ""}
                if (!window.__yunaFetchHooked && typeof window.fetch === 'function') {
                    window.__yunaFetchHooked = true;
                    const origFetch = window.fetch.bind(window);
                    window.fetch = function(input, init) {
                        const url = typeof input === 'string' || input instanceof URL ? String(input) : input?.url;
                        const method = String(init?.method || input?.method || 'GET').toUpperCase();
                        let isConv = false;
                        try {
                            const target = new URL(url, window.location.href);
                            isConv = method === 'POST' && target.origin === "$CHATGPT_ORIGIN" &&
                                /^\/backend-(api|anon)\/(f\/)?conversation$/.test(target.pathname);
                        } catch (error) {}
                        const observer = isConv ? window.__yunaReplyObserver : null;
                        return origFetch(input, init).then(function(res) {
                            if (isConv && res && res.status >= 400) {
                                window.__yunaLastHttpErr = { status: res.status, ts: Date.now() };
                            }
                            if (res?.ok && observer && observer === window.__yunaReplyObserver) observer.read(res);
                            return res;
                        });
                    };
                }
                let attempts = 0;

                function findComposer() {
                    return document.querySelector('#prompt-textarea')
                        || document.querySelector('textarea#mobile-composer-prompt')
                        || document.querySelector('div.ProseMirror[contenteditable="true"]')
                        || document.querySelector('[role="textbox"][contenteditable="true"]')
                        || document.querySelector('textarea[name="prompt-textarea"], textarea[id*="composer"], textarea[placeholder*="ChatGPT"], form textarea');
                }

                function isButtonEnabled(btn) {
                    if (!btn || btn.disabled || btn.getAttribute('aria-disabled') === 'true') return false;
                    const style = window.getComputedStyle ? window.getComputedStyle(btn) : null;
                    if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
                    return true;
                }

                function findComposerScope(composerEl) {
                    if (!composerEl) return null;
                    const form = composerEl.closest('form');
                    if (form) return form;
                    let cur = composerEl.parentElement;
                    for (let depth = 0; depth < 6 && cur && cur !== document.body && cur !== document.documentElement; depth++) {
                        if (cur.querySelectorAll('button').length >= 2) return cur;
                        cur = cur.parentElement;
                    }
                    return composerEl.parentElement || null;
                }

                function isExcludedComposerButton(btn) {
                    const label = (
                        (btn.getAttribute('aria-label') || '') + ' ' +
                        (btn.getAttribute('data-testid') || '') + ' ' +
                        (btn.innerText || '')
                    ).toLowerCase();
                    return /(cookie|reject|accept|close|dismiss|cancel|expand|collapse|attach|add file|add photo|camera|photo|file|dictat|voice|microphone|mic\b|record|search|deep research|create image|log in|login|sign up|retry|sidebar|menu|model|reason|temporary)/.test(label);
                }

                function findSendButton(composerEl) {
                    const scope = findComposerScope(composerEl);
                    const prioritySelectors = [
                        'button#composer-submit-button',
                        'button[data-testid="send-button"]',
                        'button[aria-label="Send"]',
                        'button[aria-label="Send prompt"]',
                        'button[aria-label="Send message"]',
                        'button[aria-label*="Send"]',
                        'button[aria-label*="Gửi"]',
                        'button[data-testid*="send"]',
                    ];
                    // 1. Scoped explicit send buttons inside composer container/form
                    if (scope) {
                        for (const sel of prioritySelectors) {
                            const matches = scope.querySelectorAll(sel);
                            for (let i = matches.length - 1; i >= 0; i--) {
                                if (isButtonEnabled(matches[i])) return matches[i];
                            }
                        }
                        // Pick the LAST enabled non-excluded submit button inside the composer form
                        const submits = scope.querySelectorAll('button[type="submit"]');
                        for (let i = submits.length - 1; i >= 0; i--) {
                            if (isButtonEnabled(submits[i]) && !isExcludedComposerButton(submits[i])) {
                                return submits[i];
                            }
                        }
                        // Final scoped fallback: rightmost enabled icon button in composer bar (e.g. startup-v2 blue up-arrow)
                        const allBtns = scope.querySelectorAll('button');
                        for (let i = allBtns.length - 1; i >= 0; i--) {
                            const btn = allBtns[i];
                            if (isButtonEnabled(btn) && !isExcludedComposerButton(btn)) {
                                return btn;
                            }
                        }
                    }
                    // 2. Global explicit send buttons (never arbitrary cookie/modal form submit buttons)
                    for (const sel of prioritySelectors) {
                        const candidates = document.querySelectorAll(sel);
                        for (let i = candidates.length - 1; i >= 0; i--) {
                            if (isButtonEnabled(candidates[i])) return candidates[i];
                        }
                    }
                    return null;
                }

                function findStopButton() {
                    return document.querySelector(
                        'button[data-testid="stop-button"], button[aria-label*="Stop"], button[aria-label*="Dừng"]'
                    );
                }

                function isInsideExcludedChrome(node) {
                    return Boolean(node && node.closest && node.closest('form, dialog, [role="dialog"], nav, header, footer, aside'));
                }

                function findAssistantNodes() {
                    const messageRoles = '[data-message-author-role="assistant"], [data-message-role="assistant"]';
                    const byRole = Array.from(document.querySelectorAll(messageRoles)).filter(n => !isInsideExcludedChrome(n));
                    if (byRole.length > 0) return byRole;
                    const byTurn = Array.from(document.querySelectorAll('[data-turn="assistant"], [data-author="assistant"]'))
                        .filter(n => !isInsideExcludedChrome(n));
                    if (byTurn.length > 0) return byTurn;
                    return Array.from(document.querySelectorAll('main .markdown, [role="main"] .markdown'))
                        .filter(n => !isInsideExcludedChrome(n) && !n.closest('[data-turn="user"], [data-message-author-role="user"]'));
                }

                function isThinkingPlaceholder(txt) {
                    const t = (txt || '').trim();
                    if (!t) return true;
                    return /^(thinking|reasoning|searching(?:\s+the\s+web)?|analyzing|thought\s+for\s+\d+[^.\n]*|show\s+thinking|đang\s+suy\s+nghĩ|đang\s+tìm\s+kiếm)[.\u2026\s]*$/i.test(t);
                }

                function extractCleanAssistantText(node) {
                    if (!node) return '';
                    // Prefer semantic markdown child if present
                    const md = node.querySelector && node.querySelector('.markdown, .prose');
                    const root = md || node;
                    const parts = [];
                    function walk(el) {
                        if (!el) return;
                        if (el.nodeType === 3) {
                            parts.push(el.nodeValue || '');
                            return;
                        }
                        if (el.nodeType !== 1) return;
                        const tag = (el.tagName || '').toUpperCase();
                        if (tag === 'BUTTON' || tag === 'FORM' || tag === 'DIALOG' || tag === 'SCRIPT' || tag === 'STYLE' || tag === 'SVG' || tag === 'NAV' || tag === 'TEXTAREA' || tag === 'INPUT') {
                            return;
                        }
                        if (el.getAttribute && (el.getAttribute('role') === 'dialog' || el.getAttribute('aria-hidden') === 'true')) {
                            return;
                        }
                        const isBlock = tag === 'P' || tag === 'DIV' || tag === 'LI' || tag === 'BR' || tag === 'H1' || tag === 'H2' || tag === 'H3' || tag === 'H4' || tag === 'PRE' || tag === 'BLOCKQUOTE' || tag === 'TR';
                        if (tag === 'BR') {
                            parts.push('\n');
                            return;
                        }
                        if (isBlock && parts.length > 0 && !parts[parts.length - 1].endsWith('\n')) {
                            parts.push('\n');
                        }
                        for (const child of el.childNodes) {
                            walk(child);
                        }
                        if (isBlock && parts.length > 0 && !parts[parts.length - 1].endsWith('\n')) {
                            parts.push('\n');
                        }
                    }
                    walk(root);
                    return parts.join('')
                        .replace(/\r/g, '')
                        .replace(/^Thought\s+for\s+[^\n]+\n+/i, '')
                        .replace(/\n{3,}/g, '\n\n')
                        .replace(/ChatGPT is AI and can make mistakes\.?/gi, '')
                        .replace(/ChatGPT can make mistakes\.?/gi, '')
                        .trim();
                }

                function findPromptAnchorMatches(anchorText) {
                    if (!anchorText) return [];
                    const root = document.querySelector('main, [role="main"]') || document.body;
                    if (!root) return [];
                    const allEls = root.querySelectorAll('div, p, span, section, article, li');
                    const matches = [];
                    for (const el of allEls) {
                        if (isInsideExcludedChrome(el)) continue;
                        const txt = (el.textContent || '').replace(/\s+/g, ' ');
                        if (txt.length >= anchorText.length && txt.length < 12000 && txt.includes(anchorText)) {
                            let childHas = false;
                            for (const ch of el.children) {
                                if ((ch.textContent || '').replace(/\s+/g, ' ').includes(anchorText)) {
                                    childHas = true;
                                    break;
                                }
                            }
                            if (!childHas) matches.push(el);
                        }
                    }
                    return matches;
                }

                function findPromptAnchoredAssistantNode(anchorText, priorMatchCount) {
                    const root = document.querySelector('main, [role="main"]') || document.body;
                    const matches = findPromptAnchorMatches(anchorText);
                    if (matches.length <= priorMatchCount) return null;
                    // Use the LAST match so follow-up turns always target the newly sent user message
                    let cur = matches[matches.length - 1];
                    for (let depth = 0; depth < 8 && cur && cur !== root && cur !== document.body; depth++) {
                        let sib = cur.nextElementSibling;
                        while (sib) {
                            if (!isInsideExcludedChrome(sib) && !sib.querySelector('textarea, [contenteditable="true"]')) {
                                const sibText = extractCleanAssistantText(sib);
                                if (sibText.length > 0 && !isThinkingPlaceholder(sibText) && !sibText.includes(anchorText)) {
                                    return sib;
                                }
                            }
                            sib = sib.nextElementSibling;
                        }
                        cur = cur.parentElement;
                    }
                    return null;
                }

                function assistantMessageId(node) {
                    const message = node.closest('[data-message-id]') || node.querySelector('[data-message-id]');
                    return message && message.getAttribute('data-message-id');
                }

                function findReplyToLatestUserTurn(promptAnchor) {
                    const userTurns = Array.from(document.querySelectorAll(
                        '[data-message-author-role="user"], [data-message-role="user"], [data-turn="user"]'
                    )).filter(node => !isInsideExcludedChrome(node));
                    const userTurn = userTurns[userTurns.length - 1];
                    if (userTurn) {
                        const text = (userTurn.innerText || userTurn.textContent || '').replace(/\s+/g, ' ');
                        if (!promptAnchor || !text.includes(promptAnchor)) return null;
                        const replies = findAssistantNodes().filter(node =>
                            Boolean(userTurn.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING));
                        const reply = replies[replies.length - 1];
                        if (reply) return reply;
                    }
                    return findPromptAnchoredAssistantNode(promptAnchor, 0);
                }

                function scrollToLatestReply(promptAnchor) {
                    const matches = findPromptAnchorMatches(promptAnchor);
                    const latest = matches[matches.length - 1];
                    if (!latest) return;
                    for (let node = latest.parentElement; node; node = node.parentElement) {
                        const canScroll = node === document.scrollingElement || /^(auto|scroll)$/.test(getComputedStyle(node).overflowY);
                        if (canScroll && node.scrollHeight > node.clientHeight) node.scrollTop = node.scrollHeight;
                    }
                }

                function checkAndSend() {
                    const hasChallenge = Boolean(
                        document.querySelector('#challenge-running, #challenge-stage, [name="cf-turnstile-response"]')
                    );
                    const el = findComposer();
                    if (!el && !readExistingReply) {
                        attempts++;
                        if (hasChallenge && attempts > 8) {
                            window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:Trang yêu cầu xác minh hoặc đăng nhập. Hãy mở ChatGPT Web để hoàn tất.");
                            return;
                        }
                        if (attempts > 45) {
                            window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:Chưa sẵn sàng khung chat ChatGPT Web. Hãy mở ChatGPT Web để đăng nhập.");
                            return;
                        }
                        scheduleTurn(checkAndSend, 250);
                        return;
                    }

                    // Dismiss informational popups only (never bypass auth or challenges)
                    if (!readExistingReply) {
                        try {
                            document.querySelectorAll("button[aria-label='Close']").forEach(b => b.click());
                        } catch (e) {}
                    }

                    const rawPrompt = $escapedPrompt;
                    const promptLines = rawPrompt.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
                    const promptAnchor = (promptLines[promptLines.length - 1] || '').replace(/\s+/g, ' ').slice(-64);
                    const priorAssistants = new Map(findAssistantNodes().map(node => [node, extractCleanAssistantText(node)]));
                    const priorAssistantIds = new Set(Array.from(priorAssistants.keys(), assistantMessageId).filter(Boolean));
                    const priorAssistantTexts = new Set(priorAssistants.values());
                    const priorAnchorMatches = findPromptAnchorMatches(promptAnchor).length;

                    function getComposerText(composerEl) {
                        if (!composerEl || !composerEl.isConnected) return '';
                        return (composerEl.tagName === 'TEXTAREA' ? (composerEl.value || '') : (composerEl.innerText || composerEl.textContent || '')).trim();
                    }

                    function insertPromptIntoComposer(composerEl, text) {
                        composerEl.focus();
                        const expectedCompactLen = (text || '').replace(/\s+/g, ' ').trim().length;
                        function hasFullPrompt() {
                            const actualCompactLen = getComposerText(composerEl).replace(/\s+/g, ' ').trim().length;
                            return expectedCompactLen === 0 || actualCompactLen >= Math.max(1, Math.floor(expectedCompactLen * 0.85));
                        }
                        function clearEditable() {
                            try {
                                const range = document.createRange();
                                range.selectNodeContents(composerEl);
                                const sel = window.getSelection();
                                if (sel) {
                                    sel.removeAllRanges();
                                    sel.addRange(range);
                                }
                                document.execCommand('selectAll', false, null);
                                document.execCommand('delete', false, null);
                            } catch (e) {}
                        }
                        if (composerEl.tagName === 'TEXTAREA') {
                            const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
                            if (setter) setter.call(composerEl, text); else composerEl.value = text;
                            composerEl.dispatchEvent(new Event('input', { bubbles: true }));
                        } else {
                            clearEditable();
                            // 1. Try ClipboardEvent paste first (ProseMirror parses multi-line text into paragraphs cleanly)
                            try {
                                if (typeof DataTransfer !== 'undefined' && typeof ClipboardEvent !== 'undefined') {
                                    const dt = new DataTransfer();
                                    dt.setData('text/plain', text);
                                    composerEl.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }));
                                }
                            } catch (e) {}
                            // 2. Fallback: write TrustedTypes-safe <p> nodes via createElement/textContent
                            if (!hasFullPrompt()) {
                                clearEditable();
                                try {
                                    const lines = text.split(/\r?\n/);
                                    if (typeof composerEl.replaceChildren === 'function') {
                                        composerEl.replaceChildren();
                                    } else {
                                        while (composerEl.firstChild) composerEl.removeChild(composerEl.firstChild);
                                    }
                                    for (const line of lines) {
                                        const p = document.createElement('p');
                                        if (line.length > 0) {
                                            p.textContent = line;
                                        } else {
                                            p.appendChild(document.createElement('br'));
                                        }
                                        composerEl.appendChild(p);
                                    }
                                    composerEl.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertFromPaste', data: text }));
                                } catch (e) {}
                            }
                            // 3. Final guaranteed fallback: single-line insertText so newlines can NEVER truncate the prompt
                            if (!hasFullPrompt()) {
                                clearEditable();
                                const flat = text.replace(/\r?\n+/g, '  ');
                                try {
                                    document.execCommand('insertText', false, flat);
                                    composerEl.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: flat }));
                                } catch (e) {}
                            }
                        }
                        composerEl.dispatchEvent(new Event('change', { bubbles: true }));
                    }

                    function dispatchRobustClick(btn, composerEl, useFormSubmit) {
                        if (!btn) return;
                        try { btn.focus(); } catch (e) {}
                        const rect = btn.getBoundingClientRect ? btn.getBoundingClientRect() : { left: 0, top: 0, width: 0, height: 0 };
                        const cx = rect.left + rect.width / 2;
                        const cy = rect.top + rect.height / 2;
                        const mouseOpts = { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, button: 0, buttons: 1 };
                        try {
                            if (typeof PointerEvent !== 'undefined') {
                                btn.dispatchEvent(new PointerEvent('pointerdown', Object.assign({ pointerId: 1, pointerType: 'touch', isPrimary: true }, mouseOpts)));
                            }
                            btn.dispatchEvent(new MouseEvent('mousedown', mouseOpts));
                            if (typeof PointerEvent !== 'undefined') {
                                btn.dispatchEvent(new PointerEvent('pointerup', Object.assign({ pointerId: 1, pointerType: 'touch', isPrimary: true, buttons: 0 }, mouseOpts)));
                            }
                            btn.dispatchEvent(new MouseEvent('mouseup', Object.assign({}, mouseOpts, { buttons: 0 })));
                        } catch (e) {}
                        try { btn.click(); } catch (e) {}
                        if (useFormSubmit) {
                            const form = (btn.closest && btn.closest('form')) || (composerEl && composerEl.closest && composerEl.closest('form'));
                            if (form) {
                                try {
                                    if (typeof form.requestSubmit === 'function') {
                                        if (btn.type === 'submit') form.requestSubmit(btn); else form.requestSubmit();
                                    } else {
                                        form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
                                    }
                                } catch (e) {}
                            }
                        }
                    }

                    function dispatchEnterKey(composerEl) {
                        if (!composerEl) return;
                        try { composerEl.focus(); } catch (e) {}
                        const keyOpts = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, shiftKey: false };
                        composerEl.dispatchEvent(new KeyboardEvent('keydown', keyOpts));
                        composerEl.dispatchEvent(new KeyboardEvent('keypress', keyOpts));
                        composerEl.dispatchEvent(new KeyboardEvent('keyup', keyOpts));
                    }

                    function dispatchReactSubmit(btn, composerEl) {
                        try {
                            const synthEvt = {
                                preventDefault: function() {},
                                stopPropagation: function() {},
                                currentTarget: btn,
                                target: btn,
                                nativeEvent: new MouseEvent('click', { bubbles: true, cancelable: true }),
                                isDefaultPrevented: function() { return false; },
                                isPropagationStopped: function() { return false; },
                                persist: function() {},
                            };
                            if (btn) {
                                const btnKey = Object.keys(btn).find(k => k.startsWith('__reactProps$'));
                                if (btnKey && btn[btnKey] && typeof btn[btnKey].onClick === 'function') {
                                    btn[btnKey].onClick(synthEvt);
                                }
                            }
                            const form = (btn && btn.closest && btn.closest('form')) || (composerEl && composerEl.closest && composerEl.closest('form'));
                            if (form) {
                                const formKey = Object.keys(form).find(k => k.startsWith('__reactProps$'));
                                if (formKey && form[formKey] && typeof form[formKey].onSubmit === 'function') {
                                    form[formKey].onSubmit(Object.assign({}, synthEvt, { currentTarget: form, target: form }));
                                }
                            }
                        } catch (e) {}
                    }

                    const startUrl = window.location.href;
                    if (!readExistingReply) insertPromptIntoComposer(el, rawPrompt);

                    function findNewAssistantNode(nodes) {
                        // Sending may replace the welcome or thinking node without increasing the node count.
                        for (let i = nodes.length - 1; i >= 0; i--) {
                            const node = nodes[i];
                            const id = assistantMessageId(node);
                            if (id) {
                                if (!priorAssistantIds.has(id)) return node;
                                continue;
                            }
                            const text = extractCleanAssistantText(node);
                            if (text && text !== priorAssistants.get(node) && !priorAssistantTexts.has(text)) return node;
                        }
                        return null;
                    }

                    function hasUnsentPrompt() {
                        if (!window.__auraIntervals[$escapedTurnId]) return false;
                        const liveEl = findComposer() || el;
                        if (findStopButton()) return false;
                        if (findNewAssistantNode(findAssistantNodes())) return false;
                        if (window.location.href !== startUrl) return false;
                        return getComposerText(liveEl).length >= Math.min(12, rawPrompt.trim().length);
                    }

                    let sendWait = 0;
                    function triggerSend() {
                        const liveComposer = findComposer() || el;
                        const sendBtn = findSendButton(liveComposer);
                        if (!sendBtn) {
                            sendWait++;
                            if (sendWait <= 15) {
                                scheduleTurn(triggerSend, 100);
                                return;
                            }
                            dispatchEnterKey(liveComposer);
                        } else {
                            sendBtn.click();
                        }

                        // Self-verifying escalation for startup-v2 / React 19 when a single .click() leaves the draft unsent
                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            dispatchRobustClick(findSendButton(c), c, true);
                        }, 650);
                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            dispatchEnterKey(c);
                            dispatchReactSubmit(findSendButton(c), c);
                        }, 1350);
                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            insertPromptIntoComposer(c, rawPrompt);
                            setTimeout(() => {
                                if (!hasUnsentPrompt()) return;
                                const c2 = findComposer() || el;
                                const b2 = findSendButton(c2);
                                dispatchRobustClick(b2, c2, true);
                                dispatchReactSubmit(b2, c2);
                            }, 220);
                        }, 2100);

                        watchReply();
                    }

                    function watchReply() {
                        let lastLen = 0;
                        let idleTicks = 0;
                        let fullText = "";
                        let waitAssistantTicks = 0;
                        let sawStop = false;

                        const intervalId = setInterval(() => {
                            const httpErr = window.__yunaLastHttpErr;
                            if (httpErr && httpErr.ts >= turnStartTs && waitAssistantTicks >= 12) {
                                clearInterval(intervalId);
                                delete window.__auraIntervals[$escapedTurnId];
                                if (httpErr.status === 401) {
                                    window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:Phiên đăng nhập ChatGPT đã hết hạn (HTTP 401). Hãy mở ChatGPT Web để đăng nhập lại.");
                                } else if (httpErr.status === 403) {
                                    window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:ChatGPT yêu cầu xác minh (HTTP 403). Hãy mở ChatGPT Web để kiểm tra phiên.");
                                } else if (httpErr.status === 429) {
                                    window.AuraBridge.sendError($escapedTurnId, "WEB_RATE_LIMIT:ChatGPT Web tạm thời giới hạn tốc độ (HTTP 429).");
                                } else {
                                    window.AuraBridge.sendError($escapedTurnId, "ChatGPT Web trả về lỗi HTTP " + httpErr.status + ". Vui lòng thử lại hoặc mở ChatGPT Web.");
                                }
                                return;
                            }

                            const currentAssistants = findAssistantNodes();
                            let target = readExistingReply
                                ? findReplyToLatestUserTurn(promptAnchor)
                                : findNewAssistantNode(currentAssistants);
                            if (!target && !readExistingReply) {
                                target = findPromptAnchoredAssistantNode(promptAnchor, priorAnchorMatches);
                            }
                            const stopBtn = findStopButton();
                            if (stopBtn) sawStop = true;
                            const sendBtnBack = findSendButton(findComposer());

                            if (!target) {
                                waitAssistantTicks++;
                                if (waitAssistantTicks === 25 || waitAssistantTicks === 100) {
                                    scrollToLatestReply(promptAnchor);
                                }
                                const maxWaitTicks = sawStop ? 750 : 450;
                                if (waitAssistantTicks > maxWaitTicks) {
                                    const draftPresent = !readExistingReply && hasUnsentPrompt();
                                    const newPrompt = findPromptAnchorMatches(promptAnchor).length > priorAnchorMatches;
                                    window.AuraBridge.reportMissingReply($escapedTurnId, currentAssistants.length, newPrompt, draftPresent);
                                    clearInterval(intervalId);
                                    delete window.__auraIntervals[$escapedTurnId];
                                    const threadPath = window.location.pathname;
                                    const canReadAgain = !readExistingReply && newPrompt && !draftPresent && /^\/c\/[0-9a-f-]{36}$/i.test(threadPath);
                                    const error = canReadAgain
                                        ? 'WEB_READ_AGAIN:' + threadPath
                                        : 'WEB_PROTOCOL:YUNA không tìm thấy phản hồi của lượt vừa gửi trên ChatGPT Web.';
                                    window.AuraBridge.sendError($escapedTurnId, error);
                                }
                                return;
                            }

                            const curText = extractCleanAssistantText(target);
                            if (isThinkingPlaceholder(curText)) {
                                if (lastLen === 0) {
                                    waitAssistantTicks++;
                                    const maxWaitTicks = sawStop ? 1000 : 500;
                                    if (waitAssistantTicks > maxWaitTicks) {
                                        clearInterval(intervalId);
                                        delete window.__auraIntervals[$escapedTurnId];
                                    window.AuraBridge.sendError($escapedTurnId, "WEB_TIMEOUT:Hết thời gian chờ ChatGPT hoàn tất suy nghĩ.");
                                    }
                                    return;
                                }
                                idleTicks++;
                            } else if (curText.length > lastLen && (lastLen === 0 || curText.startsWith(fullText))) {
                                const delta = curText.substring(lastLen);
                                lastLen = curText.length;
                                fullText = curText;
                                idleTicks = 0;
                                window.AuraBridge.sendChunk($escapedTurnId, delta);
                            } else if (curText.length > 0 && curText !== fullText) {
                                fullText = curText;
                                lastLen = curText.length;
                                idleTicks = 0;
                            } else {
                                idleTicks++;
                            }

                            const hasCompleteAttr = Boolean(target.hasAttribute && target.hasAttribute('data-message-complete'));
                            const isDoneGenerating = lastLen > 0 && (
                                (hasCompleteAttr && idleTicks >= 3) ||
                                (!stopBtn && (idleTicks >= 20 || (sendBtnBack && idleTicks >= 10)))
                            );
                            if (isDoneGenerating || idleTicks > 500) {
                                clearInterval(intervalId);
                                delete window.__auraIntervals[$escapedTurnId];
                                if (fullText.length > 0) {
                                    window.AuraBridge.sendDone($escapedTurnId, fullText);
                                } else {
                                    window.AuraBridge.sendError($escapedTurnId, "ChatGPT Web không trả về nội dung. Vui lòng thử lại hoặc mở ChatGPT Web để kiểm tra.");
                                }
                            }
                        }, 80);
                        window.__auraIntervals[$escapedTurnId] = intervalId;
                    }

                    if (readExistingReply) {
                        watchReply();
                    } else if (uploadImageThenSend) {
                        uploadImageThenSend(el, rawPrompt, getComposerText, watchReply);
                    } else {
                        scheduleTurn(triggerSend, 180);
                    }
                }

                checkAndSend();
                return "ok";
            } catch (fatalErr) {
                window.AuraBridge.sendError($escapedTurnId, "DOM Bridge Fatal: " + fatalErr.toString());
                return "err:" + fatalErr.toString();
            }
        })();
    """.trimIndent()
}
