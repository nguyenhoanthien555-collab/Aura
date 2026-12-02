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
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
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
    private var isInitialized = false
    private var isPageLoaded = false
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

        mainHandler.post {
            try {
                val trimmedToken = sessionToken.trim()
                if (webView == null && applicationContext != null) {
                    val wv = WebView(applicationContext!!)
                    setupWebView(wv)
                    webView = wv
                    if (trimmedToken.isNotBlank()) syncCookies(trimmedToken)
                    wv.loadUrl(CHATGPT_URL)
                    isInitialized = true
                } else if (trimmedToken.isNotBlank() && trimmedToken != currentSessionToken) {
                    currentSessionToken = trimmedToken
                    syncCookies(trimmedToken)
                }
                if (webView == null) {
                    Log.e(TAG, "WebView is null during streamConversation")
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

                val jsCode = buildStreamConversationScript(escapedTurnId, escapedPrompt)

                webView?.evaluateJavascript(jsCode, null)
            } catch (e: Exception) {
                Log.e(TAG, "Exception in streamConversation", e)
                deferredResult.complete(Result.failure(e))
            }
        }

        try {
            withTimeout(120_000L) { deferredResult.await() }
        } finally {
            mainHandler.post {
                webView?.evaluateJavascript(
                    "window.__auraIntervals && window.__auraIntervals[$escapedTurnId] && " +
                        "(clearInterval(window.__auraIntervals[$escapedTurnId]), delete window.__auraIntervals[$escapedTurnId]);",
                    null,
                )
                if (activeTurnId == turnId) {
                    activeTurnId = null
                    activeCallbacks = null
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
                        || document.querySelector('div.ProseMirror[contenteditable="true"]')
                        || document.querySelector('[role="textbox"][contenteditable="true"]')
                        || document.querySelector('textarea[name="prompt-textarea"], textarea[placeholder*="ChatGPT"]');
                }

                function findSendButton() {
                    const candidates = document.querySelectorAll(
                        'button[data-testid="send-button"], button[aria-label="Send"], button[aria-label*="Send"], button[aria-label*="Gửi"], button[data-testid*="send"], form button[type="submit"]'
                    );
                    for (const btn of candidates) {
                        if (!btn.disabled && btn.getAttribute('aria-disabled') !== 'true') {
                            return btn;
                        }
                    }
                    return candidates.length > 0 ? candidates[0] : null;
                }

                function findStopButton() {
                    return document.querySelector(
                        'button[data-testid="stop-button"], button[aria-label*="Stop"], button[aria-label*="Dừng"]'
                    );
                }

                function findAssistantNodes() {
                    const byRole = document.querySelectorAll('[data-message-author-role="assistant"]');
                    if (byRole.length > 0) return byRole;
                    const byTurn = document.querySelectorAll('article[data-turn="assistant"] .markdown, [data-testid*="conversation-turn"] .markdown');
                    if (byTurn.length > 0) return byTurn;
                    return document.querySelectorAll('.markdown.prose');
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

                    const priorAssistantCount = findAssistantNodes().length;

                    el.focus();
                    const rawPrompt = $escapedPrompt;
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
                        const sendBtn = findSendButton();
                        if (!sendBtn || sendBtn.disabled) {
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

                        const intervalId = setInterval(() => {
                            const currentAssistants = findAssistantNodes();
                            const target = currentAssistants.length > priorAssistantCount
                                ? currentAssistants[currentAssistants.length - 1]
                                : null;
                            const stopBtn = findStopButton();
                            const sendBtnBack = findSendButton();

                            if (!target) {
                                waitAssistantTicks++;
                                if (waitAssistantTicks > 350) {
                                    clearInterval(intervalId);
                                    delete window.__auraIntervals[$escapedTurnId];
                                    window.AuraBridge.sendError($escapedTurnId, "Timeout waiting for assistant response in DOM");
                                }
                                return;
                            }

                            const curText = (target.innerText || "").trim();
                            if (curText.length > lastLen) {
                                const delta = curText.substring(lastLen);
                                lastLen = curText.length;
                                fullText = curText;
                                idleTicks = 0;
                                window.AuraBridge.sendChunk($escapedTurnId, delta);
                            } else {
                                idleTicks++;
                            }

                            const isDoneGenerating = !stopBtn && lastLen > 0 && (idleTicks >= 25 || (sendBtnBack && idleTicks >= 12));
                            if (isDoneGenerating || idleTicks > 450) {
                                clearInterval(intervalId);
                                delete window.__auraIntervals[$escapedTurnId];
                                window.AuraBridge.sendDone($escapedTurnId, fullText);
                            }
                        }, 80);
                        window.__auraIntervals[$escapedTurnId] = intervalId;
                    }

                    setTimeout(triggerSend, 180);
                }

                checkAndSend();
            } catch (fatalErr) {
                window.AuraBridge.sendError($escapedTurnId, "DOM Bridge Fatal: " + fatalErr.toString());
            }
        })();
    """.trimIndent()
}
