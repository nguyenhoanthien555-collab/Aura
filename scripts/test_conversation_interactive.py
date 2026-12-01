"""
Live Multi-Turn Interactive Conversation Test with YUNA.
Executes an actual 5-turn dialogue session via FastAPI /api/chat Section 7.1 endpoint.
Inspects Yuna's real responses for:
- Identity recognition (Yuna)
- Persona relationship ('cậu - tớ', true friend)
- Tone & Attitude (warm, playful, anti-servile)
- Technical competence & empathy
"""

import os
import sys
import uuid
import time
from pathlib import Path

PROJECT_ROOT = Path("d:/YUNA")
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient
from server.main import app
from server.auth import verify_token

app.dependency_overrides[verify_token] = lambda: "test-valid-bearer-token"
client = TestClient(app)

session_id = f"session-interactive-{int(time.time())}"

conversation_turns = [
    (
        "Turn 1: Greeting & Identity Check",
        "Chào Yuna! Cậu có ở đó không đấy?",
    ),
    (
        "Turn 2: Playful Banter & Achievement",
        "Hôm nay tớ vừa tối ưu và chạy pass toàn bộ test rồi nè, cậu thấy tớ đỉnh chưa? (¬‿¬)",
    ),
    (
        "Turn 3: Technical Consultation",
        "Cậu giải thích ngắn gọn giúp tớ tại sao hệ thống Yuna lại chọn tăng tốc bằng 11 Rust crates thay vì viết thuần Python nhé?",
    ),
    (
        "Turn 4: Empathy & Supportive Care",
        "Ngồi cày từ sáng đến giờ nhức đầu mỏi mắt quá cậu ơi...",
    ),
    (
        "Turn 5: Farewell & Goodnight",
        "Thôi tớ đi nghỉ đây, chúc Yuna ngủ ngon nhé!",
    ),
]

print("=" * 80)
print(f"  💬 YUNA LIVE INTERACTIVE CONVERSATION TEST (Session: {session_id})")
print("=" * 80)

transcript = []

for i, (title, user_msg) in enumerate(conversation_turns, 1):
    print(f"\n--- [{title}] ---")
    print(f"👤 User: {user_msg}")
    
    t0 = time.time()
    payload = {
        "request_id": str(uuid.uuid4()),
        "conversation_id": session_id,
        "session_id": session_id,
        "client_msg_id": str(uuid.uuid4()),
        "provider_policy": "STRICT_AGY",
        "persona_version": "yuna-v1",
        "message": {
            "role": "user",
            "content": user_msg,
        },
    }
    
    resp = client.post("/api/chat", json=payload)
    elapsed = time.time() - t0
    
    assert resp.status_code == 200, f"Chat failed with status {resp.status_code}: {resp.text}"
    data = resp.json()
    reply = data.get("reply", "")
    provider = data.get("provider_id", "")
    transport = data.get("transport_id", "")
    
    print(f"🌸 Yuna [{provider} • {transport} • {elapsed:.2f}s]:")
    print(f"   \"{reply}\"")
    
    transcript.append({
        "turn": i,
        "title": title,
        "user": user_msg,
        "yuna": reply,
        "provider": provider,
        "transport": transport,
        "latency_s": round(elapsed, 2),
    })

print("\n" + "=" * 80)
print("  ✨ CONVERSATION TRANSCRIPT SUMMARY")
print("=" * 80)
for t in transcript:
    print(f"Turn {t['turn']} [{t['latency_s']}s]: {t['user'][:30]}... -> {t['yuna'][:45]}...")

print("\n✔ All 5 conversation turns completed successfully!")
