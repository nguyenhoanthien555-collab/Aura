package com.aura.companion.data.remote

/** Reads the reply stream already opened by the provider's composer. */
internal object ChatGptWebReplyObserver {
    fun script(turnId: String): String = """
        (function() {
            const observer = { turnId: $turnId, cancel: null, started: false };
            window.__yunaReplyObserver = observer;

            observer.read = async response => {
                const contentType = (response.headers.get('content-type') || '').toLowerCase();
                if (observer.started || response.redirected || !contentType.startsWith('text/event-stream')) return;
                observer.started = true;
                let reader;
                try {
                    reader = response.clone().body?.getReader();
                } catch (error) {
                    return;
                }
                if (!reader) return;
                observer.cancel = () => { reader.cancel().catch(() => {}); };
                const isActive = () => window.__yunaReplyObserver === observer && Boolean(window.__auraIntervals[$turnId]);
                const decoder = new TextDecoder();
                let pending = '';
                let dataLines = [];
                let byteCount = 0;
                let replyText = '';
                let isPublicReply = false;
                let isAppendingText = false;
                let messageFinished = false;

                function applyEvent(event) {
                    if (!event || typeof event !== 'object') return;
                    const message = event.message || event.v?.message;
                    if (message?.author) {
                        const content = message.content;
                        isPublicReply = message.author.role === 'assistant' && content?.content_type === 'text' &&
                            (!message.channel || message.channel === 'final') && (!message.recipient || message.recipient === 'all');
                        isAppendingText = false;
                        if (isPublicReply) {
                            replyText = (content.parts || []).filter(part => typeof part === 'string').join('\n');
                            messageFinished = message.end_turn === true || message.status === 'finished_successfully';
                        }
                        return;
                    }
                    if (event.o === 'patch' && Array.isArray(event.v)) {
                        event.v.forEach(applyEvent);
                        return;
                    }
                    if (!isPublicReply) return;
                    if (event.p === '/message/end_turn' || event.p === '/message/status') {
                        messageFinished = messageFinished || event.v === true || event.v === 'finished_successfully';
                    }
                    if (typeof event.v !== 'string') return;
                    if (event.p === '/message/content/parts/0') {
                        isAppendingText = event.o === 'append';
                        if (isAppendingText) replyText += event.v;
                        else if (event.o === 'replace' || event.o === 'add') replyText = event.v;
                    } else if (event.p == null && event.o == null && isAppendingText) {
                        replyText += event.v;
                    }
                }

                function processLine(line) {
                    if (line.startsWith('data:')) {
                        dataLines.push(line.slice(5).replace(/^ /, ''));
                        return false;
                    }
                    if (line || !dataLines.length) return false;
                    const payload = dataLines.join('\n');
                    dataLines = [];
                    if (payload === '[DONE]') return true;
                    try { applyEvent(JSON.parse(payload)); } catch (error) {}
                    return false;
                }

                try {
                    let hasEnd = false;
                    while (isActive() && !hasEnd) {
                        const { done, value } = await reader.read();
                        byteCount += value?.byteLength || 0;
                        if (byteCount > 2 * 1024 * 1024) return;
                        pending += done ? decoder.decode() + '\n\n' : decoder.decode(value, { stream: true });
                        const lines = pending.split('\n');
                        pending = lines.pop();
                        for (const line of lines) {
                            hasEnd = processLine(line.replace(/\r$/, ''));
                            if (hasEnd) break;
                        }
                        if (done) break;
                    }
                    if (isActive() && (hasEnd || messageFinished) && replyText.trim()) {
                        clearInterval(window.__auraIntervals[$turnId]);
                        delete window.__auraIntervals[$turnId];
                        window.AuraBridge.sendObservedReply($turnId, replyText);
                    }
                } catch (error) {
                    // The page and its original response continue independently.
                } finally {
                    observer.cancel();
                }
            };
        })();
    """.trimIndent()
}
