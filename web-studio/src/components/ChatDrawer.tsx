import { useState } from 'react';
import { MessageSquare, Send, X } from 'lucide-react';
import { yunaApi } from '../api/client';

interface ChatMessage {
  id: string;
  role: 'user' | 'yuna';
  text: string;
  meta?: string;
}

interface ChatDrawerProps {
  open: boolean;
  token: string;
  onClose: () => void;
}

export function ChatDrawer({ open, token, onClose }: ChatDrawerProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'yuna',
      text: 'Tớ đang ở trong Studio Observatory đây. Cậu muốn thử hỏi gì hoặc kiểm tra phản hồi runtime không?',
      meta: 'yuna-studio · ready',
    },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || sending) return;

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text: trimmed,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setSending(true);
    setError(null);

    try {
      const resp = await yunaApi.sendChat(trimmed, 'web-studio-session', token);
      setMessages((prev) => [
        ...prev,
        {
          id: resp.message_id || `y-${Date.now()}`,
          role: 'yuna',
          text: resp.reply,
          meta: `${resp.provider_id} · ${resp.model_id} · ${(resp.metadata?.elapsed_seconds ?? 0).toFixed(2)}s`,
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Chat request failed');
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-label="Yuna Chat Drawer">
      <aside className="chat-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">POST /api/chat</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <MessageSquare size={16} color="#B79EEB" />
              Yuna Live Chat
            </h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close chat drawer">
            <X size={16} />
          </button>
        </div>

        <div className="chat-messages">
          {messages.map((msg) => (
            <div key={msg.id} className={`chat-bubble ${msg.role}`}>
              <div>{msg.text}</div>
              {msg.meta && (
                <div className="mono" style={{ fontSize: 10.5, color: 'var(--text-muted)', marginTop: 6 }}>
                  {msg.meta}
                </div>
              )}
            </div>
          ))}
          {error && <div className="alert-inline">{error}</div>}
        </div>

        <form className="chat-composer" onSubmit={handleSend}>
          <input
            type="text"
            className="field-input"
            placeholder="Nhắn với Yuna..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={sending}
          />
          <button type="submit" className="btn-primary" disabled={sending || !input.trim()}>
            <Send size={14} />
            {sending ? '...' : 'Send'}
          </button>
        </form>
      </aside>
    </div>
  );
}
