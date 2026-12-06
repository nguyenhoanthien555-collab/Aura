package com.aura.companion.data.remote

import android.annotation.SuppressLint
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.serialization.json.JsonPrimitive
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit.SECONDS

@RunWith(AndroidJUnit4::class)
class WebImageUploadInstrumentedTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/6XekYQAAAAASUVORK5CYII=" to "image/png"
    private val prompt = "Mô tả hình ảnh.\nGiữ nguyên câu cuối."
    private val turn = JsonPrimitive("fixture-turn").toString()

    @Test
    fun chatGptSelectsFileAndWaitsForUpload() = fixture(chatGpt = true) { view, callbacks ->
        expectImageSubmission(view, callbacks)
    }

    @Test
    fun chatGptReadsNewReplyWhenTheAssistantNodeCountDoesNotChange() =
        fixture(chatGpt = true, replaceAssistantNode = true) { view, callbacks ->
            expectImageSubmission(view, callbacks)
        }

    @Test
    fun chatGptReadsAnExistingTurnWithoutSubmittingTheComposer() =
        fixture(chatGpt = true, attachImage = false, readExistingReply = true) { view, callbacks ->
            assertEquals("746532", callbacks.result.get(10, SECONDS))
            assertEquals("0", evaluate(view, "window.clicks"))
        }

    @Test
    fun chatGptReadsTheCompletedImageReplyWhenNoAssistantNodeAppears() =
        fixture(chatGpt = true, replyInStream = true) { view, callbacks ->
            assertEquals("204781", callbacks.result.get(10, SECONDS))
            assertEquals(Unit, callbacks.attachmentConfirmed.get(2, SECONDS))
            assertEquals("1", evaluate(view, "window.clicks"))
            assertEquals("0", evaluate(view, "document.querySelector('#replies').childElementCount"))
        }

    @Test
    fun geminiPastesFileAndWaitsForUpload() = fixture(chatGpt = false) { view, callbacks ->
        expectImageSubmission(view, callbacks)
    }

    @Test
    fun textOnlyTurnStillSubmitsThroughBothComposers() {
        for (chatGpt in listOf(true, false)) {
            fixture(chatGpt, attachImage = false) { view, callbacks ->
                assertEquals("Đã nhận tin.", callbacks.result.get(10, SECONDS))
                assertEquals("false", evaluate(view, "window.ready"))
                assertEquals("1", evaluate(view, "window.clicks"))
            }
        }
    }

    @Test
    fun rejectedUploadDoesNotSubmitPrompt() = fixture(chatGpt = true, rejectUpload = true) { view, callbacks ->
        assertTrue(callbacks.result.get(8, SECONDS).contains("báo lỗi khi tải ảnh"))
        assertEquals("0", evaluate(view, "window.clicks"))
    }

    @Test
    fun stoppingDuringUploadPreventsSubmissionEvenAfterTheImageIsReady() = fixture(chatGpt = false) { view, callbacks ->
        callbacks.uploadStarted.get(8, SECONDS)
        evaluate(view, "clearInterval(window.__auraGeminiIntervals[$turn]); delete window.__auraGeminiIntervals[$turn];")
        evaluate(view, "setTimeout(() => Fixture.finishedWaiting(), 1800);")
        callbacks.waited.get(8, SECONDS)
        assertEquals("true", evaluate(view, "window.ready"))
        assertEquals("0", evaluate(view, "window.clicks"))
    }

    private fun expectImageSubmission(view: WebView, callbacks: Callbacks) {
        assertEquals("Đã nhận ảnh.", callbacks.result.get(10, SECONDS))
        assertEquals(Unit, callbacks.attachmentConfirmed.get(2, SECONDS))
        val sent = JSONObject(evaluate(view, "window.submission"))
        assertEquals(1, sent.getInt("clicks"))
        assertTrue(sent.getBoolean("ready"))
        assertEquals(image.second, sent.getString("type"))
        assertEquals("89504e47", sent.getString("signature"))
        assertEquals(prompt.lines(), sent.getString("prompt").lines().filter { it.isNotBlank() })
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun fixture(
        chatGpt: Boolean,
        rejectUpload: Boolean = false,
        attachImage: Boolean = true,
        replaceAssistantNode: Boolean = false,
        readExistingReply: Boolean = false,
        replyInStream: Boolean = false,
        check: (WebView, Callbacks) -> Unit,
    ) {
        val loaded = CompletableFuture<Unit>()
        val callbacks = Callbacks()
        lateinit var view: WebView
        instrumentation.runOnMainSync {
            view = WebView(instrumentation.targetContext)
            view.settings.javaScriptEnabled = true
            view.settings.blockNetworkLoads = true
            val size = View.MeasureSpec.makeMeasureSpec(600, View.MeasureSpec.EXACTLY)
            view.measure(size, size)
            view.layout(0, 0, 600, 600)
            view.addJavascriptInterface(callbacks, if (chatGpt) "AuraBridge" else "AuraGeminiBridge")
            view.addJavascriptInterface(callbacks, "Fixture")
            view.webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView, url: String) {
                    loaded.complete(Unit)
                }
            }
            val baseUrl = if (chatGpt) "https://chatgpt.com/fixture" else "https://gemini.google.com/fixture"
            val html = page(chatGpt, rejectUpload, replaceAssistantNode, readExistingReply, replyInStream)
            view.loadDataWithBaseURL(baseUrl, html, "text/html", "UTF-8", null)
        }
        try {
            loaded.get(12, SECONDS)
            val text = JsonPrimitive(prompt).toString()
            val attachment = image.takeIf { attachImage }
            val script = if (chatGpt) ChatGPTWebViewBridge.buildStreamConversationScript(turn, text, attachment, readExistingReply)
            else GeminiWebViewBridge.buildStreamConversationScript(turn, text, attachment)
            assertEquals("\"ok\"", evaluate(view, script))
            check(view, callbacks)
        } finally {
            instrumentation.runOnMainSync { view.destroy() }
        }
    }

    private fun evaluate(view: WebView, script: String): String {
        val result = CompletableFuture<String>()
        instrumentation.runOnMainSync { view.evaluateJavascript(script) { result.complete(it) } }
        return result.get(5, SECONDS)
    }

    private fun page(chatGpt: Boolean, reject: Boolean, replaceAssistantNode: Boolean, readExistingReply: Boolean, replyInStream: Boolean): String {
        val editor = if (chatGpt) {
            """<textarea id="prompt-textarea"></textarea><input id="file" type="file" accept="image/*" hidden>"""
        } else {
            """<rich-textarea><div class="ql-editor" contenteditable="true"></div></rich-textarea>"""
        }
        val existingReply = when {
            readExistingReply -> """
                <article data-turn="assistant"><div class="markdown">Phản hồi cũ.</div></article>
                <article data-turn="user"><p>${prompt.lines().first()}</p><p>${prompt.lines().last()}</p></article>
                <article data-turn="assistant"><div class="markdown"><p>746532</p></div></article>
            """.trimIndent()
            replaceAssistantNode -> """<article data-turn="assistant"><div class="markdown">Phản hồi cũ.</div></article>"""
            else -> ""
        }
        val responseFixture = if (replyInStream) """
            window.fetch = async () => {
                const events = [
                    {v: {message: {author: {role: 'assistant'}, channel: 'analysis', content: {content_type: 'text', parts: ['Private draft']}}}},
                    {v: {message: {author: {role: 'assistant'}, channel: 'final', content: {content_type: 'text', parts: ['']}}}},
                    {p: '/message/content/parts/0', o: 'append', v: '204'},
                    {v: '781'},
                    {p: '/message/end_turn', o: 'replace', v: true}
                ];
                const body = events.map(event => 'data: ' + JSON.stringify(event) + '\n\n').join('') + 'data: [DONE]\n\n';
                return new Response(body, {headers: {'Content-Type': 'text/event-stream'}});
            };
        """.trimIndent() else ""
        return """
            <!doctype html><meta charset="utf-8">
            <main id="replies">$existingReply</main>
            <input-area-v2 id="thread-bottom-container">
                <form>$editor<button id="composer-submit-button" class="send-button" type="button">Gửi</button></form>
            </input-area-v2>
            <script>
                $responseFixture
                const container = document.querySelector('input-area-v2');
                const editor = document.querySelector('textarea, [contenteditable]');
                let pickedFile = null;
                let signature = '';
                window.clicks = 0;
                window.ready = false;
                async function upload(file) {
                    if (!file) return;
                    pickedFile = file;
                    const bytes = new Uint8Array(await file.arrayBuffer());
                    signature = Array.from(bytes.slice(0, 4), byte => byte.toString(16).padStart(2, '0')).join('');
                    container.setAttribute('aria-busy', 'true');
                    Fixture.startedUpload();
                    if ($reject) {
                        const alert = document.createElement('p');
                        alert.setAttribute('role', 'alert');
                        alert.textContent = 'Image upload rejected';
                        container.appendChild(alert);
                        return;
                    }
                    const preview = document.createElement('img');
                    preview.src = URL.createObjectURL(file);
                    container.appendChild(preview);
                    setTimeout(() => {
                        container.removeAttribute('aria-busy');
                        window.ready = true;
                    }, 900);
                }
                const input = document.querySelector('#file');
                if (input) input.addEventListener('change', () => upload(input.files[0]));
                editor.addEventListener('paste', event => {
                    const file = event.clipboardData.files[0];
                    if (file) {
                        event.preventDefault();
                        upload(file);
                    }
                });
                document.querySelector('#composer-submit-button').addEventListener('click', () => {
                    window.submission = {
                        clicks: ++window.clicks, ready: window.ready,
                        type: pickedFile && pickedFile.type, signature,
                        prompt: editor.value || editor.innerText
                    };
                    if ($replyInStream) {
                        fetch('/backend-api/f/conversation', {method: 'POST'});
                        return;
                    }
                    const reply = document.createElement(input ? 'div' : 'model-response');
                    reply.setAttribute('data-message-author-role', 'assistant');
                    reply.setAttribute('data-message-complete', 'true');
                    reply.classList.add('model-response-text');
                    reply.textContent = pickedFile ? 'Đã nhận ảnh.' : 'Đã nhận tin.';
                    const replies = document.querySelector('#replies');
                    if ($replaceAssistantNode) replies.replaceChildren(reply);
                    else replies.appendChild(reply);
                });
            </script>
        """.trimIndent()
    }

    class Callbacks {
        val result = CompletableFuture<String>()
        val uploadStarted = CompletableFuture<Unit>()
        val attachmentConfirmed = CompletableFuture<Unit>()
        val waited = CompletableFuture<Unit>()

        @JavascriptInterface fun sendChunk(turn: String, text: String) = Unit
        @JavascriptInterface fun attachmentReady(turn: String) { attachmentConfirmed.complete(Unit) }
        @JavascriptInterface fun sendDone(turn: String, text: String) { result.complete(text) }
        @JavascriptInterface fun sendObservedReply(turn: String, text: String) { result.complete(text) }
        @JavascriptInterface fun sendError(turn: String, text: String) { result.complete(text) }
        @JavascriptInterface fun reportMissingReply(turn: String, assistantNodes: Int, newPrompt: Boolean, draftPresent: Boolean) = Unit
        @JavascriptInterface fun startedUpload() { uploadStarted.complete(Unit) }
        @JavascriptInterface fun finishedWaiting() { waited.complete(Unit) }
    }
}
