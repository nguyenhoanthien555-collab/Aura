import { useEffect, useRef, useState } from 'react';
import { MessageSquare, Send, X } from 'lucide-react';
import { yunaApi } from '../api/client';

interface ChatMessage {
  id: string;
  role: 'user' | 'yuna';
  text: string;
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
      text: 'Chào anh, hôm nay mình chơi bài gì nhỉ?',
    },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const log = useRef<HTMLDivElement>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) drawer.current?.showModal();
    else drawer.current?.close();
  }, [open]);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages, open]);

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
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Chat request failed');
    } finally {
      setSending(false);
    }
  };

  return (
    <dialog ref={drawer} className="chat-sheet" onCancel={onClose} onClick={onClose} aria-label="Trò chuyện với Yuna">
      <aside className="chat-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="panel-header">
          <div className="panel-title-group">
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <MessageSquare size={16} color="#B79EEB" />
              Trò chuyện với Yuna
            </h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Đóng trò chuyện">
            <X size={16} />
          </button>
        </div>

        <div className="chat-messages" ref={log} role="log">
          {messages.map((msg) => (
            <div key={msg.id} className={`chat-bubble ${msg.role}`}>
              <div>{msg.text}</div>
            </div>
          ))}
          {error && <div className="alert-inline">{error}</div>}
        </div>

        <form className="chat-composer" onSubmit={handleSend}>
          <input
            type="text"
            className="field-input"
            aria-label="Tin nhắn" placeholder="Nhắn với Yuna…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={sending}
          />
          <button type="submit" className="btn-primary" disabled={sending || !input.trim()}>
            <Send size={14} />
            {sending ? '...' : 'Gửi'}
          </button>
        </form>
      </aside>
    </dialog>
  );
}
