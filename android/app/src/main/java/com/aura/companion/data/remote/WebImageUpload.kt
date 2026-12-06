package com.aura.companion.data.remote

import kotlinx.serialization.json.JsonPrimitive
import java.net.URI

internal object WebImageUpload {
    const val TIMEOUT_MS = 30_000L

    fun isProviderPage(url: String?, origin: String): Boolean {
        val page = url?.let { runCatching { URI(it) }.getOrNull() } ?: return false
        return page.scheme == "https" && page.host == URI(origin).host &&
            page.rawUserInfo == null && (page.port == -1 || page.port == 443)
    }

    fun script(
        image: Pair<String, String>?,
        origin: String,
        providerName: String,
        bridgeName: String,
        turnId: String,
        scopeSelector: String,
    ): String {
        if (image == null) return "const uploadImageThenSend = null;"
        val (base64, mimeType) = image
        return """
            if (window.location.origin !== ${JsonPrimitive(origin)}) {
                window.$bridgeName.sendError($turnId, "WEB_LOGIN:Hãy mở $providerName để kiểm tra phiên đăng nhập trước khi gửi ảnh.");
                return "wrong-origin";
            }

            function uploadImageThenSend(composer, prompt, readComposer, watchReply) {
                const fail = message => window.$bridgeName.sendError($turnId, message);
                const scopeFor = el => el.closest(${JsonPrimitive(scopeSelector)}) || findComposerScope(el);
                const previews = [
                    'img[src^="blob:"]', 'img[src^="data:image/"]', 'file-preview img', 'img[alt="Uploaded image" i]',
                    'button[data-testid*="remove-attachment"]', 'button[data-testid*="remove-file"]',
                    'button[aria-label^="Remove file" i]', 'button[aria-label^="Remove attachment" i]',
                    'button[aria-label^="Remove image" i]', 'button[aria-label^="Xóa tệp" i]', 'button[aria-label^="Xóa ảnh" i]'
                ].join(',');
                const sendSelectors = [
                    'button#composer-submit-button', 'button[data-testid="send-button"]',
                    'button[data-test-id="send-button"]', 'button.send-button', 'button[aria-label="Send"]',
                    'button[aria-label="Send prompt"]', 'button[aria-label="Send message"]',
                    'button[aria-label="Gửi"]', 'button[aria-label="Gửi tin nhắn"]'
                ].join(',');
                const scope = scopeFor(composer);
                if (!scope || scope.querySelector(previews)) {
                    fail("WEB_UPLOAD:Không thể chuẩn bị ảnh trong khung soạn tin của $providerName. Vui lòng thử lại.");
                    return;
                }

                const startUrl = window.location.href;
                let file;
                try {
                    const payload = ${JsonPrimitive(base64)};
                    const dataUrl = /^data:(image\/[\w.+-]+);base64,/i.exec(payload);
                    const mime = (dataUrl ? dataUrl[1] : ${JsonPrimitive(mimeType)}).toLowerCase();
                    const extensions = { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/webp': 'webp' };
                    const ext = extensions[mime];
                    const decoded = window.atob(dataUrl ? payload.slice(dataUrl[0].length) : payload);
                    if (!mime.startsWith('image/') || !ext || !decoded.length) throw new Error('Invalid image');
                    const bytes = Uint8Array.from(decoded, ch => ch.charCodeAt(0));
                    file = new File([bytes], 'yuna-image-' + $turnId.slice(0, 8) + '.' + ext, { type: mime });
                    const transfer = new DataTransfer();
                    transfer.items.add(file);
                    const accepted = ['*/*', 'image/*', mime, '.' + ext];
                    if (mime === 'image/jpeg') accepted.push('.jpeg');
                    const input = Array.from(scope.querySelectorAll('input[type="file"]:not([capture]):not(:disabled)')).find(el =>
                        !el.accept || el.accept.toLowerCase().split(',').some(value => accepted.includes(value.trim()))
                    );
                    if (input) {
                        input.files = transfer.files;
                        input.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
                    } else {
                        composer.dispatchEvent(new ClipboardEvent('paste', {
                            bubbles: true, cancelable: true, composed: true, clipboardData: transfer
                        }));
                    }
                } catch (error) {
                    fail("WEB_UPLOAD:$providerName không thể đính kèm ảnh đã chọn. Vui lòng chọn lại ảnh.");
                    return;
                }

                const deadline = Date.now() + $TIMEOUT_MS;
                const normalize = text => text.replace(/\s+/g, ' ').trim();
                const expected = normalize(prompt);
                let readyChecks = 0;
                function waitForUpload() {
                    const liveComposer = findComposer();
                    const liveScope = liveComposer && scopeFor(liveComposer);
                    if (window.location.href !== startUrl || Date.now() >= deadline) {
                        fail("WEB_UPLOAD_TIMEOUT:$providerName chưa xác nhận ảnh đã tải xong. Vui lòng thử lại hoặc mở $providerName để kiểm tra.");
                        return;
                    }
                    if (liveScope) {
                        const uploadError = Array.from(liveScope.querySelectorAll('[role="alert"], [data-state="error"]'))
                            .some(el => /file|upload|attachment|image|tệp|tải|ảnh/i.test(el.textContent || ''));
                        if (uploadError) {
                            fail("WEB_UPLOAD:$providerName báo lỗi khi tải ảnh. Vui lòng kiểm tra kết nối hoặc thử lại.");
                            return;
                        }
                        const hasPreview = liveScope.querySelector(previews) || liveScope.textContent.includes(file.name) ||
                            Array.from(liveScope.querySelectorAll('[title], [alt], [aria-label]')).some(el =>
                                ['title', 'alt', 'aria-label'].some(attr => (el.getAttribute(attr) || '').includes(file.name))
                            );
                        const uploading = liveScope.getAttribute('aria-busy') === 'true' || Array.from(liveScope.querySelectorAll(
                            '[aria-busy="true"], [role="progressbar"], [data-state="uploading"], mat-progress-spinner, .upload-spinner, .animate-spin'
                        )).some(el => el.getClientRects().length > 0);
                        const sendButton = Array.from(liveScope.querySelectorAll(sendSelectors)).find(isButtonEnabled);
                        const text = normalize(readComposer(liveComposer));
                        const promptPresent = text.length >= expected.length * 0.85 && text.endsWith(expected.slice(-40));
                        readyChecks = hasPreview && !uploading && sendButton && promptPresent ? readyChecks + 1 : 0;
                        if (readyChecks >= 2) {
                            window.$bridgeName.attachmentReady($turnId);
                            sendButton.click();
                            watchReply();
                            return;
                        }
                    } else {
                        readyChecks = 0;
                    }
                    scheduleTurn(waitForUpload, 200);
                }
                scheduleTurn(waitForUpload, 200);
            }
        """.trimIndent()
    }
}
