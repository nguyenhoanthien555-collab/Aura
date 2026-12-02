package com.aura.companion.data.remote

import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.View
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
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonPrimitive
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
    private const val CHATGPT_URL = "https://chatgpt.com/"
    private const val DEFAULT_USER_AGENT =
        "Mozilla/5.0 (Linux; Android 13; CPH2251) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.6613.88 Mobile Safari/537.36"

    private val mainHandler = Handler(Looper.getMainLooper())
    private var webView: WebView? = null
    @Volatile private var isInitialized = false
    @Volatile private var isPageLoaded = false
    private var currentSessionToken: String = ""
    private var applicationContext: Context? = null

    interface StreamCallbacks {
        fun onChunk(chunk: String)
        fun onDone(fullText: String)
        fun onError(error: String)
    }

    private var activeCallbacks: StreamCallbacks? = null
    @Volatile private var activeTurnId: String? = null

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
            isPageLoaded = false
            CookieManager.getInstance().flush()
            webView?.loadUrl(CHATGPT_URL)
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
            WebView.setWebContentsDebuggingEnabled(true)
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
                val level = consoleMessage?.messageLevel() ?: ConsoleMessage.MessageLevel.LOG
                val msg = consoleMessage?.message() ?: ""
                val line = consoleMessage?.lineNumber() ?: 0
                val src = consoleMessage?.sourceId() ?: ""
                Log.d(TAG, "JS [$level] $msg ($src:$line)")
                return true
            }
        }

        wv.webViewClient = object : WebViewClient() {
            override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
                Log.e(TAG, "ChatGPT Web renderer exited (crashed=${detail?.didCrash()})")
                activeCallbacks?.onError("ChatGPT Web renderer exited")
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
                Log.i(TAG, "onPageFinished: $url")
                if (url?.contains("chatgpt.com") == true) {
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
                    Log.w(TAG, "Main frame error: ${error?.description} (${request.url})")
                }
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: WebResourceResponse?
            ) {
                super.onReceivedHttpError(view, request, errorResponse)
                if (request?.isForMainFrame == true) {
                    Log.w(TAG, "Main frame HTTP error: ${errorResponse?.statusCode} (${request.url})")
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
        fun sendError(turnId: String, error: String) {
            if (activeTurnId != turnId) return
            Log.e(TAG, "Bridge received error: $error")
            activeCallbacks?.onError(error)
        }
    }

    /**
     * Executes conversation turn by interacting with ChatGPT Web DOM.
     * Operates natively in Chromium, bypassing Cloudflare Turnstile & Sentinel PoW.
     */
    suspend fun streamConversation(
        prompt: String,
        sessionToken: String,
        model: String = "auto",
        onChunk: (String) -> Unit
    ): Result<String> = withContext(Dispatchers.IO) {
        val deferredResult = CompletableDeferred<Result<String>>()
        val turnId = UUID.randomUUID().toString()
        val escapedTurnId = JsonPrimitive(turnId).toString()
        Log.i(TAG, "streamConversation called (prompt length: ${prompt.length})")

        // Step 1: Ensure WebView exists and reset guest /uc/ threads back to clean homepage
        val prepReady = CompletableDeferred<Boolean>()
        mainHandler.post {
            try {
                val trimmedToken = sessionToken.trim()
                if (webView == null && applicationContext != null) {
                    val wv = WebView(applicationContext!!)
                    setupWebView(wv)
                    webView = wv
                    if (trimmedToken.isNotBlank()) syncCookies(trimmedToken)
                    isPageLoaded = false
                    wv.loadUrl(CHATGPT_URL)
                    isInitialized = true
                } else if (trimmedToken.isNotBlank() && trimmedToken != currentSessionToken) {
                    currentSessionToken = trimmedToken
                    syncCookies(trimmedToken)
                }
                val wv = webView
                if (wv == null) {
                    Log.e(TAG, "WebView is null during streamConversation")
                    deferredResult.complete(Result.failure(IllegalStateException("NEEDS_WEB_LOGIN:Chạm 'Mở ChatGPT Web' để khởi tạo phiên trực tiếp.")))
                    prepReady.complete(false)
                    return@post
                }
                runCatching {
                    wv.onResume()
                    wv.resumeTimers()
                }
                val currentUrl = wv.url.orEmpty()
                if (currentUrl.isBlank() || currentUrl.contains("/uc/") || !currentUrl.contains("chatgpt.com")) {
                    Log.i(TAG, "Resetting bridge WebView to clean homepage (from url=$currentUrl)")
                    isPageLoaded = false
                    wv.loadUrl(CHATGPT_URL)
                }
                prepReady.complete(true)
            } catch (e: Exception) {
                Log.e(TAG, "Exception preparing WebView in streamConversation", e)
                deferredResult.complete(Result.failure(e))
                prepReady.complete(false)
            }
        }

        if (!prepReady.await()) {
            return@withContext deferredResult.await()
        }

        // Step 2: Wait for homepage hydration before injecting JS so mid-navigation reloads never drop the script
        var readyWaits = 0
        while (!isPageLoaded && readyWaits < 60) {
            delay(250L)
            readyWaits++
        }

        // Step 3: Register callbacks and inject DOM streaming script
        mainHandler.post {
            try {
                val targetWebView = webView
                if (targetWebView == null) {
                    deferredResult.complete(Result.failure(IllegalStateException("NEEDS_WEB_LOGIN:Chạm 'Mở ChatGPT Web' để khởi tạo phiên trực tiếp.")))
                    return@post
                }

                activeTurnId = turnId
                activeCallbacks = object : StreamCallbacks {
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

                val jsCode = buildStreamConversationScript(escapedTurnId, escapedPrompt)
                Log.i(TAG, "Dispatching stream JS on url=${targetWebView.url}")
                targetWebView.evaluateJavascript(jsCode) { ret ->
                    Log.i(TAG, "evaluateJavascript returned: $ret")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Exception in streamConversation", e)
                deferredResult.complete(Result.failure(e))
            }
        }

        var succeeded = false
        try {
            val outcome = withTimeoutOrNull(90_000L) { deferredResult.await() }
                ?: Result.failure(IllegalStateException("Hết thời gian chờ phản hồi từ ChatGPT Web. Vui lòng thử lại hoặc mở ChatGPT Web để kiểm tra."))
            succeeded = outcome.isSuccess
            outcome
        } finally {
            mainHandler.post {
                val wv = webView
                wv?.evaluateJavascript(
                    "window.__auraIntervals && window.__auraIntervals[$escapedTurnId] && " +
                        "(clearInterval(window.__auraIntervals[$escapedTurnId]), delete window.__auraIntervals[$escapedTurnId]);",
                    null,
                )
                if (activeTurnId == turnId) {
                    activeTurnId = null
                    activeCallbacks = null
                }
                // Pre-reset guest /uc/ threads (or recover after timeout/error) so the next turn is immediately ready
                val finalUrl = wv?.url.orEmpty()
                if (wv != null && (finalUrl.contains("/uc/") || !succeeded)) {
                    Log.i(TAG, "Pre-resetting WebView for next turn (succeeded=$succeeded, url=$finalUrl)")
                    isPageLoaded = false
                    wv.loadUrl(CHATGPT_URL)
                }
            }
        }
    }

    internal fun buildStreamConversationScript(escapedTurnId: String, escapedPrompt: String): String = """
        (function() {
            try {
                window.__auraIntervals = window.__auraIntervals || {};
                let attempts = 0;

                function findComposer() {
                    return document.querySelector('#prompt-textarea')
                        || document.querySelector('textarea#mobile-composer-prompt')
                        || document.querySelector('div.ProseMirror[contenteditable="true"]')
                        || document.querySelector('[role="textbox"][contenteditable="true"]')
                        || document.querySelector('textarea[name="prompt-textarea"], textarea[id*="composer"], textarea[placeholder*="ChatGPT"], form textarea');
                }

                function isButtonEnabled(btn) {
                    return Boolean(btn) && !btn.disabled && btn.getAttribute('aria-disabled') !== 'true';
                }

                function findSendButton(composerEl) {
                    const scope = (composerEl && (composerEl.closest('form') || composerEl.parentElement?.parentElement)) || null;
                    const prioritySelectors = [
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
                            const btn = scope.querySelector(sel);
                            if (isButtonEnabled(btn)) return btn;
                        }
                        const scopedSubmit = scope.querySelector('button[type="submit"]');
                        if (isButtonEnabled(scopedSubmit)) return scopedSubmit;
                    }
                    // 2. Global explicit send buttons (never arbitrary cookie/modal form submit buttons)
                    for (const sel of prioritySelectors) {
                        const candidates = document.querySelectorAll(sel);
                        for (const btn of candidates) {
                            if (isButtonEnabled(btn)) return btn;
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

                function findSemanticAssistantNodes() {
                    const byRole = document.querySelectorAll('[data-message-author-role="assistant"], [data-message-role="assistant"]');
                    if (byRole.length > 0) return Array.from(byRole);
                    const byTurn = document.querySelectorAll('article[data-turn="assistant"] .markdown, [data-testid*="conversation-turn"] .markdown');
                    if (byTurn.length > 0) return Array.from(byTurn);
                    const byAttr = document.querySelectorAll('[data-turn="assistant"], [data-author="assistant"]');
                    if (byAttr.length > 0) return Array.from(byAttr);
                    const byMarkdown = Array.from(document.querySelectorAll('.markdown.prose, main .markdown'))
                        .filter(n => !isInsideExcludedChrome(n));
                    if (byMarkdown.length > 0) return byMarkdown;
                    return [];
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
                        const txt = (el.textContent || '');
                        if (txt.length >= anchorText.length && txt.length < 12000 && txt.includes(anchorText)) {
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
                                if (sibText.length > 0 && !sibText.includes(anchorText)) {
                                    return sib;
                                }
                            }
                            sib = sib.nextElementSibling;
                        }
                        cur = cur.parentElement;
                    }
                    return null;
                }

                function findAssistantNodes() {
                    return findSemanticAssistantNodes();
                }

                function checkAndSend() {
                    const hasChallenge = Boolean(
                        document.querySelector('#challenge-running, #challenge-stage, [name="cf-turnstile-response"]')
                    );
                    const el = findComposer();
                    if (!el) {
                        attempts++;
                        if (hasChallenge && attempts > 8) {
                            window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:Trang yêu cầu xác minh hoặc đăng nhập. Hãy mở ChatGPT Web để hoàn tất.");
                            return;
                        }
                        if (attempts > 45) {
                            window.AuraBridge.sendError($escapedTurnId, "NEEDS_WEB_LOGIN:Chưa sẵn sàng khung chat ChatGPT Web. Hãy mở ChatGPT Web để đăng nhập.");
                            return;
                        }
                        setTimeout(checkAndSend, 250);
                        return;
                    }

                    // Dismiss informational popups only (never bypass auth or challenges)
                    try {
                        document.querySelectorAll("button[aria-label='Close']").forEach(b => b.click());
                    } catch (e) {}

                    const rawPrompt = $escapedPrompt;
                    const promptLines = rawPrompt.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
                    const promptAnchor = (promptLines.length > 0 ? promptLines[promptLines.length - 1] : rawPrompt.trim()).slice(0, 64);
                    const priorAssistantCount = findAssistantNodes().length;
                    const priorAnchorMatches = findPromptAnchorMatches(promptAnchor).length;

                    el.focus();
                    if (el.tagName === 'TEXTAREA') {
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
                        if (setter) setter.call(el, rawPrompt); else el.value = rawPrompt;
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                    } else {
                        try {
                            document.execCommand('selectAll', false, null);
                            document.execCommand('insertText', false, rawPrompt);
                        } catch (e) {}
                        if (!((el.innerText || '').trim().length > 0)) {
                            const lines = rawPrompt.split('\n');
                            el.innerHTML = lines.map(l => '<p>' + (l.length > 0 ? l.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;') : '<br>') + '</p>').join('');
                            el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: rawPrompt }));
                        }
                    }
                    el.dispatchEvent(new Event('change', { bubbles: true }));

                    let sendWait = 0;
                    function triggerSend() {
                        const sendBtn = findSendButton(el);
                        if (!sendBtn) {
                            sendWait++;
                            if (sendWait <= 15) {
                                setTimeout(triggerSend, 100);
                                return;
                            }
                            // Fallback: dispatch Enter on composer
                            el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
                        } else {
                            sendBtn.click();
                        }

                        let lastLen = 0;
                        let idleTicks = 0;
                        let fullText = "";
                        let waitAssistantTicks = 0;
                        let sawStop = false;

                        const intervalId = setInterval(() => {
                            const currentAssistants = findAssistantNodes();
                            let target = currentAssistants.length > priorAssistantCount
                                ? currentAssistants[currentAssistants.length - 1]
                                : null;
                            if (!target) {
                                target = findPromptAnchoredAssistantNode(promptAnchor, priorAnchorMatches);
                            }
                            const stopBtn = findStopButton();
                            if (stopBtn) sawStop = true;
                            const sendBtnBack = findSendButton(findComposer());

                            if (!target) {
                                waitAssistantTicks++;
                                const maxWaitTicks = sawStop ? 750 : 450;
                                if (waitAssistantTicks > maxWaitTicks) {
                                    clearInterval(intervalId);
                                    delete window.__auraIntervals[$escapedTurnId];
                                    window.AuraBridge.sendError($escapedTurnId, "Timeout waiting for assistant response in DOM");
                                }
                                return;
                            }

                            const curText = extractCleanAssistantText(target);
                            if (curText.length > lastLen) {
                                const delta = curText.substring(lastLen);
                                lastLen = curText.length;
                                fullText = curText;
                                idleTicks = 0;
                                window.AuraBridge.sendChunk($escapedTurnId, delta);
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

                    setTimeout(triggerSend, 180);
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
