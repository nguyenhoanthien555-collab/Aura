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
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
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
 * Invisible window-attached WebView DOM Bridge for Gemini Web (https://gemini.google.com/app).
 *
 * Uses Android's native Chromium engine sharing Google session cookies with
 * [com.aura.companion.ui.components.GeminiWebLoginDialog] so Yuna can converse
 * over Gemini's large context window (~1M tokens) with zero external server and
 * zero API key.
 */
@SuppressLint("SetJavaScriptEnabled")
object GeminiWebViewBridge {

    private const val TAG = "GeminiWebViewBridge"
    private const val GEMINI_ORIGIN = "https://gemini.google.com"
    private const val GEMINI_URL = "$GEMINI_ORIGIN/app"

    private val mainHandler = Handler(Looper.getMainLooper())
    private var webView: WebView? = null
    @Volatile private var isInitialized = false
    @Volatile private var isPageLoaded = false
    private var applicationContext: Context? = null
    private var hostActivityRef: WeakReference<Activity>? = null
    private var hostContainerRef: WeakReference<FrameLayout>? = null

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
     * Immediately invalidates any in-flight Gemini Web turn so late JS callbacks
     * cannot corrupt another conversation or resume after cancellation (Plan P1.5 / F2-04).
     */
    fun cancelActiveTurn() {
        val prevTurn = activeTurnId
        activeTurnId = null
        activeCallbacks = null
        activeDeferred?.let { deferred ->
            if (!deferred.isCompleted) {
                deferred.complete(Result.failure(kotlinx.coroutines.CancellationException("Gemini Web turn cancelled")))
            }
        }
        activeDeferred = null
        if (prevTurn != null) {
            val escaped = JsonPrimitive(prevTurn).toString()
            mainHandler.post {
                webView?.evaluateJavascript(
                    "window.__auraGeminiIntervals && window.__auraGeminiIntervals[$escaped] && " +
                        "(clearInterval(window.__auraGeminiIntervals[$escaped]), delete window.__auraGeminiIntervals[$escaped]);",
                    null,
                )
            }
        }
    }

    private class PassiveGeminiHostLayout(context: Context) : FrameLayout(context) {
        override fun onInterceptTouchEvent(ev: MotionEvent?): Boolean = false
        override fun dispatchTouchEvent(ev: MotionEvent?): Boolean = false
        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent?): Boolean = false
    }

    fun initialize(context: Context) {
        applicationContext = context.applicationContext
        mainHandler.post {
            try {
                if (webView == null) {
                    Log.i(TAG, "Creating Gemini WebView instance on main thread")
                    val wv = WebView(context.applicationContext)
                    setupWebView(wv)
                    webView = wv
                }
                reattachToHostIfAvailable()
                val cm = CookieManager.getInstance()
                cm.setAcceptCookie(true)
                webView?.let { cm.setAcceptThirdPartyCookies(it, true) }
                if (!isPageLoaded) {
                    Log.i(TAG, "Loading initial URL: $GEMINI_URL")
                    webView?.loadUrl(GEMINI_URL)
                }
                isInitialized = true
            } catch (e: Exception) {
                Log.e(TAG, "Failed to initialize Gemini WebView", e)
                isInitialized = false
            }
        }
    }

    /**
     * Attaches the bridge WebView behind ComposeView so Angular/Zone.js keeps
     * real WindowVisibility and 60fps requestAnimationFrame without painting
     * pixels or intercepting touches.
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
                    wv.loadUrl(GEMINI_URL)
                    isInitialized = true
                }
                val wv = webView ?: return@runCatching
                val root = activity.findViewById<ViewGroup>(android.R.id.content) ?: return@runCatching
                var host = hostContainerRef?.get()
                if (host == null || host.parent !== root) {
                    host = PassiveGeminiHostLayout(activity).apply {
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
                Log.i(TAG, "Attached Gemini bridge WebView to Activity window host")
            }.onFailure { err ->
                Log.w(TAG, "Could not attach Gemini bridge WebView to Activity host", err)
            }
        }
    }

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

    /** Refreshes the Gemini WebView after the user signs in via [GeminiWebLoginDialog]. */
    fun reloadPage() {
        mainHandler.post {
            val view = webView ?: return@post
            isPageLoaded = false
            CookieManager.getInstance().flush()
            view.loadUrl(GEMINI_URL)
        }
    }

    /** Starts a clean Gemini conversation thread when the user taps "Đoạn chat mới". */
    fun resetThread() {
        reloadPage()
    }

    fun hasSessionCookies(): Boolean = runCatching {
        val raw = CookieManager.getInstance().getCookie(GEMINI_URL).orEmpty()
        raw.contains("__Secure-1PSID=") ||
            raw.contains("__Secure-3PSID=") ||
            raw.contains("SAPISID=") ||
            raw.contains("SID=")
    }.getOrDefault(false)

    private fun setupWebView(wv: WebView) {
        try {
            WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        } catch (_: Exception) {}

        ChatGPTWebViewBridge.configureChatGptWebSettings(
            wv = wv,
            chromeUserAgent = ChatGPTWebViewBridge.resolveBrowserUserAgent(wv.context),
            supportMultipleWindows = false,
        )

        runCatching {
            val widthSpec = View.MeasureSpec.makeMeasureSpec(1080, View.MeasureSpec.EXACTLY)
            val heightSpec = View.MeasureSpec.makeMeasureSpec(1920, View.MeasureSpec.EXACTLY)
            wv.measure(widthSpec, heightSpec)
            wv.layout(0, 0, 1080, 1920)
        }

        wv.addJavascriptInterface(GeminiBridgeInterface(), "AuraGeminiBridge")

        wv.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(consoleMessage: ConsoleMessage?): Boolean {
                if (BuildConfig.DEBUG) Log.d(TAG, "WebView console level=${consoleMessage?.messageLevel()}")
                return true
            }
        }

        wv.webViewClient = object : WebViewClient() {
            override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                Log.e(TAG, "Gemini Web renderer exited (crashed=${detail?.didCrash()})")
                activeCallbacks?.onError("WEB_INTERRUPTED:Gemini Web renderer exited")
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
                if (url?.contains("gemini.google.com") == true) {
                    isPageLoaded = true
                    view?.evaluateJavascript(ChatGPTWebViewBridge.ENSURE_VIEWPORT_HEIGHT_JS, null)
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?,
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    Log.w(TAG, "Main frame error code=${error?.errorCode}")
                    activeCallbacks?.onError("WEB_NETWORK:Không kết nối được Gemini Web.")
                }
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: WebResourceResponse?,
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
                reattachToHostIfAvailable()
                replacement.loadUrl(GEMINI_URL)
                isInitialized = true
                Log.i(TAG, "Recreated Gemini WebView after renderer exit")
            } catch (error: Exception) {
                isInitialized = false
                Log.e(TAG, "Failed to recreate Gemini WebView after renderer exit", error)
            }
        }
    }

    private class GeminiBridgeInterface {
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
            val cleaned = cleanGeminiResponse(fullText)
            Log.i(TAG, "Gemini response completed: ${fullText.length} chars (cleaned: ${cleaned.length} chars)")
            activeCallbacks?.onDone(cleaned)
        }

        @JavascriptInterface
        fun sendError(turnId: String, error: String) {
            if (activeTurnId != turnId) return
            activeCallbacks?.onError(error)
        }
    }

    internal fun cleanGeminiResponse(raw: String): String {
        return raw
            .replace("\r", "")
            .replace(Regex("(?im)^\\s*(Show thinking|Hiển thị quá trình tư duy|Hide thinking|Ẩn quá trình tư duy)\\s*$"), "")
            .replace(Regex("(?im)Gemini can make mistakes[^\\n]*"), "")
            .replace(Regex("(?im)Gemini có thể đưa ra thông tin không chính xác[^\\n]*"), "")
            .replace(Regex("\\n{3,}"), "\n\n")
            .trim()
    }

    suspend fun streamConversation(
        prompt: String,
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
                if (webView == null && applicationContext != null) {
                    val wv = WebView(applicationContext!!)
                    setupWebView(wv)
                    webView = wv
                    reattachToHostIfAvailable()
                    isPageLoaded = false
                    wv.loadUrl(GEMINI_URL)
                    isInitialized = true
                }
                reattachToHostIfAvailable()
                val wv = webView ?: return@withContext Result.failure(
                    IllegalStateException("NEEDS_GEMINI_LOGIN:Chạm 'Mở Gemini Web' để đăng nhập Google.")
                )
                runCatching {
                    wv.onResume()
                    wv.resumeTimers()
                }
                val currentUrl = wv.url.orEmpty()
                val conversationChanged = conversationId != null && conversationId != localConversationId
                localConversationId = conversationId
                if (!WebImageUpload.isProviderPage(currentUrl, GEMINI_ORIGIN) || (conversationChanged && currentUrl != GEMINI_URL)) {
                    isPageLoaded = false
                    wv.loadUrl(GEMINI_URL)
                }
                var readyWaits = 0
                while (!isPageLoaded && readyWaits < 60 && !deferredResult.isCompleted) {
                    delay(250L)
                    readyWaits++
                }
                if (deferredResult.isCompleted) return@withContext deferredResult.await()
                val targetWebView = webView ?: return@withContext Result.failure(
                    IllegalStateException("NEEDS_GEMINI_LOGIN:Chạm 'Mở Gemini Web' để khởi tạo phiên.")
                )
                if (image != null && !WebImageUpload.isProviderPage(targetWebView.url, GEMINI_ORIGIN)) {
                    return@withContext Result.failure(
                        IllegalStateException("NEEDS_GEMINI_LOGIN:Hãy mở Gemini Web để kiểm tra phiên đăng nhập trước khi gửi ảnh.")
                    )
                }

                activeCallbacks = object : StreamCallbacks {
                    override fun onUploadAccepted() = onAttachmentReady()

                    override fun onChunk(chunk: String) {
                        onChunk(chunk)
                    }

                    override fun onDone(fullText: String) {
                        if (!deferredResult.isCompleted) {
                            deferredResult.complete(Result.success(fullText))
                        }
                    }

                    override fun onError(error: String) {
                        if (!deferredResult.isCompleted) {
                            deferredResult.complete(Result.failure(IllegalStateException(error)))
                        }
                    }
                }

                val escapedPrompt = JsonPrimitive(prompt).toString()
                    .replace("\u2028", "\\u2028")
                    .replace("\u2029", "\\u2029")

                val jsCode = buildStreamConversationScript(escapedTurnId, escapedPrompt, image)
                targetWebView.evaluateJavascript(jsCode, null)
                val timeoutMs = 95_000L + if (image == null) 0L else WebImageUpload.TIMEOUT_MS
                val outcome = withTimeoutOrNull(timeoutMs) { deferredResult.await() }
                    ?: Result.failure(IllegalStateException("WEB_TIMEOUT:Hết thời gian chờ phản hồi từ Gemini Web."))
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
                activeView?.evaluateJavascript(
                    "window.__auraGeminiIntervals && window.__auraGeminiIntervals[$escapedTurnId] && " +
                        "(clearInterval(window.__auraGeminiIntervals[$escapedTurnId]), delete window.__auraGeminiIntervals[$escapedTurnId]);",
                    null,
                )
                if (activeTurnId == turnId) {
                    activeTurnId = null
                    activeCallbacks = null
                    activeDeferred = null
                }
                if (activeView != null && (!succeeded || !WebImageUpload.isProviderPage(activeView.url, GEMINI_ORIGIN))) {
                    isPageLoaded = false
                    activeView.loadUrl(GEMINI_URL)
                }
            }
        }
    }

    internal fun buildStreamConversationScript(
        escapedTurnId: String,
        escapedPrompt: String,
        image: Pair<String, String>? = null,
    ): String = """
        (function() {
            try {
                ${WebImageUpload.script(image, GEMINI_ORIGIN, "Gemini Web", "AuraGeminiBridge", escapedTurnId, "input-area-v2")}
                window.__auraGeminiIntervals = window.__auraGeminiIntervals || {};
                function scheduleTurn(callback, delayMs) {
                    window.__auraGeminiIntervals[$escapedTurnId] = setTimeout(callback, delayMs);
                }
                const turnStartTs = Date.now();
                window.__yunaGeminiHttpErr = null;
                if (!window.__yunaGeminiFetchHooked && typeof window.fetch === 'function') {
                    window.__yunaGeminiFetchHooked = true;
                    const origFetch = window.fetch.bind(window);
                    window.fetch = function(input, init) {
                        const url = typeof input === 'string' ? input : (input && input.url ? input.url : '');
                        const isGen = /BardChatUi\/data\/assistant\.lamda\.BardFrontendService\/StreamGenerate|\/StreamGenerate/.test(url);
                        return origFetch(input, init).then(function(res) {
                            if (isGen && res && res.status >= 400) {
                                window.__yunaGeminiHttpErr = { status: res.status, ts: Date.now() };
                            }
                            return res;
                        });
                    };
                }
                let attempts = 0;

                function findComposer() {
                    return document.querySelector('rich-textarea div.ql-editor[contenteditable="true"]')
                        || document.querySelector('div.ql-editor[contenteditable="true"]')
                        || document.querySelector('rich-textarea [role="textbox"][contenteditable="true"]')
                        || document.querySelector('[role="textbox"][aria-label*="Enter a prompt"], [role="textbox"][aria-label*="Ask Gemini"], [role="textbox"][aria-label*="Nhập câu lệnh"], [role="textbox"][aria-label*="Hỏi Gemini"]')
                        || document.querySelector('[role="textbox"][contenteditable="true"]')
                        || document.querySelector('textarea[placeholder*="Gemini"], textarea[aria-label*="Gemini"], form textarea');
                }

                function isButtonEnabled(btn) {
                    if (!btn || btn.disabled || btn.getAttribute('aria-disabled') === 'true') return false;
                    const style = window.getComputedStyle ? window.getComputedStyle(btn) : null;
                    if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
                    return true;
                }

                function findComposerScope(composerEl) {
                    if (!composerEl) return null;
                    const known = composerEl.closest('input-area-v2, input-container, .input-area-container, form');
                    if (known) return known;
                    let cur = composerEl.parentElement;
                    for (let depth = 0; depth < 7 && cur && cur !== document.body && cur !== document.documentElement; depth++) {
                        if (cur.querySelectorAll('button').length >= 2) return cur;
                        cur = cur.parentElement;
                    }
                    return composerEl.parentElement || null;
                }

                function isExcludedGeminiButton(btn) {
                    const label = (
                        (btn.getAttribute('aria-label') || '') + ' ' +
                        (btn.getAttribute('data-test-id') || '') + ' ' +
                        (btn.innerText || '')
                    ).toLowerCase();
                    return /(upload|add file|add photo|image|camera|gallery|microphone|mic\b|voice|live|tools|canvas|deep research|video|close|dismiss|cancel|menu|sidebar|sign in|đăng nhập|tải tệp|thêm|micro|giọng nói|công cụ)/.test(label);
                }

                function findSendButton(composerEl) {
                    const scope = findComposerScope(composerEl);
                    const prioritySelectors = [
                        'button.send-button',
                        'button[data-test-id="send-button"]',
                        'button[aria-label="Send message"]',
                        'button[aria-label="Send"]',
                        'button[aria-label="Gửi tin nhắn"]',
                        'button[aria-label="Gửi"]',
                        'button[aria-label*="Send"]',
                        'button[aria-label*="Gửi"]',
                        '.send-button-container button',
                    ];
                    if (scope) {
                        for (const sel of prioritySelectors) {
                            const matches = scope.querySelectorAll(sel);
                            for (let i = matches.length - 1; i >= 0; i--) {
                                if (isButtonEnabled(matches[i])) return matches[i];
                            }
                        }
                        const allBtns = scope.querySelectorAll('button');
                        for (let i = allBtns.length - 1; i >= 0; i--) {
                            if (isButtonEnabled(allBtns[i]) && !isExcludedGeminiButton(allBtns[i])) {
                                return allBtns[i];
                            }
                        }
                    }
                    for (const sel of prioritySelectors) {
                        const candidates = document.querySelectorAll(sel);
                        for (let i = candidates.length - 1; i >= 0; i--) {
                            if (isButtonEnabled(candidates[i])) return candidates[i];
                        }
                    }
                    return null;
                }

                function findStopButton() {
                    const direct = document.querySelector(
                        'button.stop-button, button[data-test-id="stop-button"], button[aria-label*="Stop"], button[aria-label*="Dừng"]'
                    );
                    if (direct && isButtonEnabled(direct)) return direct;
                    const stopIcon = document.querySelector('mat-icon[fonticon="stop"], .stop-icon');
                    return stopIcon ? stopIcon.closest('button') : null;
                }

                function isInsideExcludedChrome(node) {
                    return Boolean(node && node.closest && node.closest('form, dialog, [role="dialog"], nav, header, footer, aside, input-area-v2, rich-textarea, message-actions, tts-control, feedback-buttons'));
                }

                function findSemanticAssistantNodes() {
                    const selectors = [
                        'model-response message-content .markdown',
                        'model-response .model-response-text',
                        'message-content .markdown',
                        'model-response',
                        '[data-test-id*="model-response"], [data-response-id]',
                    ];
                    for (const sel of selectors) {
                        const nodes = Array.from(document.querySelectorAll(sel))
                            .filter(n => !isInsideExcludedChrome(n));
                        if (nodes.length > 0) return nodes;
                    }
                    return [];
                }

                function isThinkingPlaceholder(txt) {
                    const t = (txt || '').trim();
                    if (!t) return true;
                    return /^(thinking|show\s+thinking|reasoning|searching|đang\s+suy\s+nghĩ|hiện\s+quá\s+trình\s+suy\s+nghĩ)[.\u2026\s]*$/i.test(t);
                }

                function extractCleanAssistantText(node) {
                    if (!node) return '';
                    const md = node.querySelector && node.querySelector('.markdown, .model-response-text, message-content');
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
                        if (
                            tag === 'BUTTON' || tag === 'FORM' || tag === 'DIALOG' ||
                            tag === 'SCRIPT' || tag === 'STYLE' || tag === 'SVG' ||
                            tag === 'NAV' || tag === 'TEXTAREA' || tag === 'INPUT' ||
                            tag === 'MAT-ICON' || tag === 'MESSAGE-ACTIONS' ||
                            tag === 'TTS-CONTROL' || tag === 'FEEDBACK-BUTTONS' ||
                            tag === 'MODEL-THOUGHTS'
                        ) {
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
                        .replace(/\n{3,}/g, '\n\n')
                        .replace(/Gemini can make mistakes[^\n]*/gi, '')
                        .replace(/Gemini có thể đưa ra thông tin không chính xác[^\n]*/gi, '')
                        .trim();
                }

                function findPromptAnchorMatches(anchorText) {
                    if (!anchorText) return [];
                    const root = document.querySelector('main, [role="main"], chat-window') || document.body;
                    if (!root) return [];
                    const allEls = root.querySelectorAll('user-query, .query-text, div, p, span, section, li');
                    const matches = [];
                    for (const el of allEls) {
                        if (isInsideExcludedChrome(el)) continue;
                        const txt = (el.textContent || '');
                        if (txt.length >= anchorText.length && txt.length < 24000 && txt.includes(anchorText)) {
                            let childHas = false;
                            for (const ch of el.children) {
                                if ((ch.textContent || '').includes(anchorText)) {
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
                    const root = document.querySelector('main, [role="main"], chat-window') || document.body;
                    const matches = findPromptAnchorMatches(anchorText);
                    if (matches.length <= priorMatchCount) return null;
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
                        // 1. Try ClipboardEvent paste first (Quill preserves multi-line plain text cleanly)
                        try {
                            if (typeof DataTransfer !== 'undefined' && typeof ClipboardEvent !== 'undefined') {
                                const dt = new DataTransfer();
                                dt.setData('text/plain', text);
                                composerEl.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }));
                            }
                        } catch (e) {}
                        // 2. Fallback: write TrustedTypes-safe <p> nodes via createElement/textContent (gemini.google.com blocks innerHTML)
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
                                if (composerEl.classList) composerEl.classList.remove('ql-blank');
                                composerEl.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertFromPaste', data: text }));
                            } catch (e) {}
                        }
                        // 3. Final guaranteed fallback: single-line insertText so newlines can NEVER truncate the prompt
                        if (!hasFullPrompt()) {
                            clearEditable();
                            const flat = text.replace(/\r?\n+/g, '  ');
                            try {
                                document.execCommand('insertText', false, flat);
                                if (composerEl.classList) composerEl.classList.remove('ql-blank');
                                composerEl.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: flat }));
                            } catch (e) {}
                        }
                    }
                    composerEl.dispatchEvent(new Event('change', { bubbles: true }));
                }

                function dispatchRobustClick(btn) {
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
                }

                function dispatchEnterKey(composerEl) {
                    if (!composerEl) return;
                    try { composerEl.focus(); } catch (e) {}
                    const keyOpts = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, shiftKey: false };
                    composerEl.dispatchEvent(new KeyboardEvent('keydown', keyOpts));
                    composerEl.dispatchEvent(new KeyboardEvent('keypress', keyOpts));
                    composerEl.dispatchEvent(new KeyboardEvent('keyup', keyOpts));
                }

                function checkAndSend() {
                    const onAccounts = window.location.hostname.indexOf('accounts.google.') >= 0;
                    const el = findComposer();
                    if (!el) {
                        attempts++;
                        if (onAccounts && attempts > 4) {
                            window.AuraGeminiBridge.sendError($escapedTurnId, "NEEDS_GEMINI_LOGIN:Bạn chưa đăng nhập tài khoản Google trên Gemini Web. Chạm 'Mở Gemini Web' để đăng nhập.");
                            return;
                        }
                        if (attempts > 45) {
                            window.AuraGeminiBridge.sendError($escapedTurnId, "NEEDS_GEMINI_LOGIN:Chưa sẵn sàng khung chat Gemini Web. Chạm 'Mở Gemini Web' để đăng nhập Google.");
                            return;
                        }
                        scheduleTurn(checkAndSend, 250);
                        return;
                    }

                    const rawPrompt = $escapedPrompt;
                    const promptLines = rawPrompt.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
                    const promptAnchor = (promptLines.length > 0 ? promptLines[promptLines.length - 1] : rawPrompt.trim()).slice(0, 64);
                    const priorAssistantCount = findSemanticAssistantNodes().length;
                    const priorAnchorMatches = findPromptAnchorMatches(promptAnchor).length;
                    const startUrl = window.location.href;

                    insertPromptIntoComposer(el, rawPrompt);

                    function hasUnsentPrompt() {
                        if (!window.__auraGeminiIntervals[$escapedTurnId]) return false;
                        const liveEl = findComposer() || el;
                        if (findStopButton()) return false;
                        if (findSemanticAssistantNodes().length > priorAssistantCount) return false;
                        return getComposerText(liveEl).length >= Math.min(12, rawPrompt.trim().length);
                    }

                    function summarizeScopeButtons(composerEl) {
                        const scope = findComposerScope(composerEl) || document;
                        return Array.from(scope.querySelectorAll('button')).slice(-8).map(b =>
                            (b.getAttribute('data-test-id') || b.getAttribute('aria-label') || b.className.toString().slice(0, 16) || (b.innerText || '').trim() || 'btn').slice(0, 20) +
                            (b.disabled ? ':dis' : '')
                        ).join(',');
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

                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            dispatchRobustClick(findSendButton(c));
                        }, 650);
                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            dispatchEnterKey(c);
                        }, 1350);
                        setTimeout(() => {
                            if (!hasUnsentPrompt()) return;
                            const c = findComposer() || el;
                            insertPromptIntoComposer(c, rawPrompt);
                            setTimeout(() => {
                                if (!hasUnsentPrompt()) return;
                                dispatchRobustClick(findSendButton(findComposer() || el));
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
                            const httpErr = window.__yunaGeminiHttpErr;
                            if (httpErr && httpErr.ts >= turnStartTs && waitAssistantTicks >= 12) {
                                clearInterval(intervalId);
                                delete window.__auraGeminiIntervals[$escapedTurnId];
                                if (httpErr.status === 401 || httpErr.status === 403) {
                                    window.AuraGeminiBridge.sendError($escapedTurnId, "NEEDS_GEMINI_LOGIN:Phiên Google Gemini cần đăng nhập lại (HTTP " + httpErr.status + "). Chạm 'Mở Gemini Web'.");
                                } else if (httpErr.status === 429) {
                                    window.AuraGeminiBridge.sendError($escapedTurnId, "WEB_RATE_LIMIT:Gemini Web tạm thời giới hạn tốc độ (HTTP 429).");
                                } else {
                                    window.AuraGeminiBridge.sendError($escapedTurnId, "Gemini Web trả về lỗi HTTP " + httpErr.status + ". Vui lòng thử lại hoặc mở Gemini Web.");
                                }
                                return;
                            }

                            const currentAssistants = findSemanticAssistantNodes();
                            let target = currentAssistants.length > priorAssistantCount
                                ? currentAssistants[currentAssistants.length - 1]
                                : null;
                            if (!target) {
                                target = findPromptAnchoredAssistantNode(promptAnchor, priorAnchorMatches);
                            }
                            const stopBtn = findStopButton();
                            if (stopBtn) sawStop = true;

                            if (!target) {
                                waitAssistantTicks++;
                                const maxWaitTicks = sawStop ? 750 : 450;
                                if (waitAssistantTicks > maxWaitTicks) {
                                    clearInterval(intervalId);
                                    delete window.__auraGeminiIntervals[$escapedTurnId];
                                    const stillUnsent = hasUnsentPrompt();
                                    const diag = stillUnsent
                                        ? "Gemini Web chưa gửi được tin nhắn (btns=" + summarizeScopeButtons(findComposer() || el) + "). Mở Gemini Web để kiểm tra."
                                        : "Hết thời gian chờ phản hồi từ Gemini Web. Mở Gemini Web để kiểm tra phiên đăng nhập.";
                                    window.AuraGeminiBridge.sendError($escapedTurnId, diag);
                                }
                                return;
                            }

                            const curText = extractCleanAssistantText(target);
                            if (isThinkingPlaceholder(curText)) {
                                if (lastLen === 0) {
                                    waitAssistantTicks++;
                                    const maxWaitTicks = sawStop ? 950 : 500;
                                    if (waitAssistantTicks > maxWaitTicks) {
                                        clearInterval(intervalId);
                                        delete window.__auraGeminiIntervals[$escapedTurnId];
                                        window.AuraGeminiBridge.sendError($escapedTurnId, "WEB_TIMEOUT:Hết thời gian chờ Gemini Web trả lời.");
                                    }
                                    return;
                                }
                                idleTicks++;
                            } else if (curText.length > lastLen && (lastLen === 0 || curText.startsWith(fullText))) {
                                const delta = curText.substring(lastLen);
                                lastLen = curText.length;
                                fullText = curText;
                                idleTicks = 0;
                                window.AuraGeminiBridge.sendChunk($escapedTurnId, delta);
                            } else if (curText.length > 0 && curText !== fullText) {
                                fullText = curText;
                                lastLen = curText.length;
                                idleTicks = 0;
                            } else {
                                idleTicks++;
                            }

                            const isDoneGenerating = !stopBtn && lastLen > 0 && idleTicks >= 22;
                            if (isDoneGenerating || idleTicks > 500) {
                                clearInterval(intervalId);
                                delete window.__auraGeminiIntervals[$escapedTurnId];
                                if (fullText.length > 0) {
                                    window.AuraGeminiBridge.sendDone($escapedTurnId, fullText);
                                } else {
                                    window.AuraGeminiBridge.sendError($escapedTurnId, "Gemini Web không trả về nội dung. Mở Gemini Web để kiểm tra.");
                                }
                            }
                        }, 80);
                        window.__auraGeminiIntervals[$escapedTurnId] = intervalId;
                    }

                    if (uploadImageThenSend) {
                        uploadImageThenSend(el, rawPrompt, getComposerText, watchReply);
                    } else {
                        scheduleTurn(triggerSend, 180);
                    }
                }

                checkAndSend();
                return "ok";
            } catch (fatalErr) {
                window.AuraGeminiBridge.sendError($escapedTurnId, "Gemini DOM Bridge Fatal: " + fatalErr.toString());
                return "err:" + fatalErr.toString();
            }
        })();
    """.trimIndent()
}
