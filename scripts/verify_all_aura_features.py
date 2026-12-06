import asyncio
import json
import os
import sys
import time
import urllib.request
import urllib.parse
import websockets

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_URL = "http://127.0.0.1:8000"
WS_URL = "ws://127.0.0.1:8000"
AUTH_TOKEN = "E1bioPvZYk3mxPteWYbynCqhmAp9o1glbUapTQ7djkHJ54CJnyeFZO_Sxgw5yZos"
HEADERS = {
    "Authorization": f"Bearer {AUTH_TOKEN}",
    "Content-Type": "application/json"
}

results = []

def record(feature: str, status: str, details: str, duration_ms: float = 0.0):
    symbol = "PASS" if status == "PASS" else "FAIL"
    print(f"[{symbol}] {feature} ({duration_ms:.1f}ms): {details}")
    results.append({
        "feature": feature,
        "status": status,
        "details": details,
        "duration_ms": duration_ms
    })

def http_get(path: str):
    t0 = time.time()
    url = f"{BASE_URL}{path}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
            duration = (time.time() - t0) * 1000
            ct = resp.headers.get("content-type", "")
            if "application/json" in ct:
                return resp.status, json.loads(data.decode("utf-8")), duration
            return resp.status, data, duration
    except urllib.error.HTTPError as e:
        duration = (time.time() - t0) * 1000
        body = e.read().decode("utf-8", errors="replace")
        return e.code, body, duration
    except Exception as e:
        duration = (time.time() - t0) * 1000
        return 0, str(e), duration

def http_post(path: str, payload: dict):
    t0 = time.time()
    url = f"{BASE_URL}{path}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=HEADERS, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            resp_data = resp.read()
            duration = (time.time() - t0) * 1000
            return resp.status, json.loads(resp_data.decode("utf-8")), duration
    except urllib.error.HTTPError as e:
        duration = (time.time() - t0) * 1000
        body = e.read().decode("utf-8", errors="replace")
        return e.code, body, duration
    except Exception as e:
        duration = (time.time() - t0) * 1000
        return 0, str(e), duration

async def test_websocket_chat():
    t0 = time.time()
    ws_uri = f"{WS_URL}/api/chat/stream?token={AUTH_TOKEN}"
    received_chunks = []
    full_text = ""
    try:
        async with websockets.connect(ws_uri, timeout=30) as ws:
            # Server expects: {"message": "..."}
            msg = {"message": "Aura ơi, hãy chào ngắn gọn nhé!"}
            await ws.send(json.dumps(msg))
            
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=25)
                    data = json.loads(raw)
                    msg_type = data.get("type")
                    if msg_type == "chunk":
                        chunk = data.get("chunk", "")
                        received_chunks.append(chunk)
                    elif msg_type == "complete":
                        full_text = data.get("text", "")
                        break
                    elif msg_type == "error":
                        record("WebSocket Chat Stream (/api/chat/stream)", "FAIL", f"Server error: {data.get('error')}", (time.time() - t0) * 1000)
                        return
                except (asyncio.TimeoutError, websockets.exceptions.ConnectionClosedOK, websockets.exceptions.ConnectionClosed):
                    break
        duration = (time.time() - t0) * 1000
        result_text = full_text or "".join(received_chunks)
        if result_text:
            record("WebSocket Chat Stream (/api/chat/stream)", "PASS", f"Streamed {len(received_chunks)} chunks: '{result_text[:70]}...'", duration)
        else:
            record("WebSocket Chat Stream (/api/chat/stream)", "FAIL", "Stream closed without text", duration)
    except Exception as e:
        duration = (time.time() - t0) * 1000
        record("WebSocket Chat Stream (/api/chat/stream)", "FAIL", f"Exception: {e}", duration)

def main():
    print("=" * 70)
    print("AURA COMPREHENSIVE ALL-FEATURE SELF-TEST & VERIFICATION")
    print("Target Server:", BASE_URL)
    print("=" * 70)

    # 1. Server Core Ready
    status, body, dur = http_get("/api/ready")
    if status == 200 and body.get("ready"):
        record("Core Readiness (/api/ready)", "PASS", f"Provider: {body.get('llm_provider')}, Problems: {body.get('problems')}", dur)
    else:
        record("Core Readiness (/api/ready)", "FAIL", f"HTTP {status}: {body}", dur)

    # 2. Server Health
    status, body, dur = http_get("/api/health")
    if status == 200:
        record("Server Health (/api/health)", "PASS", f"Status: {body.get('status', 'ok')}, Uptime: {body.get('uptime_seconds', 0):.1f}s", dur)
    else:
        record("Server Health (/api/health)", "FAIL", f"HTTP {status}: {body}", dur)

    # 3. Settings Store & Config
    status, body, dur = http_get("/api/settings")
    if status == 200 and ("effective" in body or "settings" in body):
        cfg = body.get("effective") or body.get("settings", {})
        llm = cfg.get("llm", {})
        record("Settings Contract (/api/settings)", "PASS", f"LLM Provider: {llm.get('provider')}, Antigravity Model: {llm.get('antigravity_model')}", dur)
    else:
        record("Settings Contract (/api/settings)", "FAIL", f"HTTP {status}: {body}", dur)

    # 4. Providers List & Capabilities
    status, body, dur = http_get("/api/providers")
    if status == 200 and "providers" in body:
        names = [p["name"] for p in body["providers"]]
        primary = body.get("primary")
        record("Providers Registry (/api/providers)", "PASS", f"Primary: {primary}, Registered ({len(names)}): {names[:6]}", dur)
    else:
        record("Providers Registry (/api/providers)", "FAIL", f"HTTP {status}: {body}", dur)

    # 5. Providers Health
    status, body, dur = http_get("/api/providers/health")
    if status == 200:
        record("Providers Health (/api/providers/health)", "PASS", f"Requested: {body.get('requested')}, Active: {body.get('active')}, Ready: {body.get('ready')}", dur)
    else:
        record("Providers Health (/api/providers/health)", "FAIL", f"HTTP {status}: {body}", dur)

    # 6. Synchronous Chat Inference (Antigravity Provider / Gemini 3.8 Flash)
    status, body, dur = http_post("/api/chat", {"message": "Aura ơi, cậu đang hoạt động tốt chứ?"})
    if status == 200 and "reply" in body:
        reply = body["reply"]
        record("Synchronous Chat (/api/chat)", "PASS", f"Reply: '{reply[:75]}...'", dur)
    else:
        record("Synchronous Chat (/api/chat)", "FAIL", f"HTTP {status}: {body}", dur)

    # 7. WebSocket Streaming Chat
    asyncio.run(test_websocket_chat())

    # 8. Memory Overview
    status, body, dur = http_get("/api/memory/overview")
    if status == 200:
        record("Memory Overview (/api/memory/overview)", "PASS", f"Status: {body.get('status', 'ok')}, Profile: {bool(body.get('profile'))}", dur)
    else:
        record("Memory Overview (/api/memory/overview)", "FAIL", f"HTTP {status}: {body}", dur)

    # 9. Memory Facts (Read & Store)
    status, body, dur = http_get("/api/memory/facts")
    if status == 200:
        facts = body.get("facts", {})
        record("Memory Facts Read (/api/memory/facts)", "PASS", f"Stored facts: {len(facts)}", dur)
    else:
        record("Memory Facts Read (/api/memory/facts)", "FAIL", f"HTTP {status}: {body}", dur)

    # Store a fact
    status, body, dur = http_post("/api/memory/facts", {"key": "test_verification_key", "value": "Aura 24/7 Verified"})
    if status in (200, 201):
        record("Memory Facts Store (/api/memory/facts)", "PASS", f"Fact stored: {body}", dur)
    else:
        record("Memory Facts Store (/api/memory/facts)", "FAIL", f"HTTP {status}: {body}", dur)

    # 10. Memory Graph
    status, body, dur = http_get("/api/memory/graph")
    if status == 200:
        nodes = len(body.get("entities", body.get("nodes", [])))
        edges = len(body.get("relations", body.get("edges", [])))
        record("Memory Graph (/api/memory/graph)", "PASS", f"Nodes: {nodes}, Edges: {edges}", dur)
    else:
        record("Memory Graph (/api/memory/graph)", "FAIL", f"HTTP {status}: {body}", dur)

    # 11. Memory Episodes
    status, body, dur = http_get("/api/memory/episodes")
    if status == 200:
        episodes = body.get("episodes", [])
        record("Memory Episodes (/api/memory/episodes)", "PASS", f"Recorded episodes: {len(episodes)}", dur)
    else:
        record("Memory Episodes (/api/memory/episodes)", "FAIL", f"HTTP {status}: {body}", dur)

    # 12. Computer Use Readiness
    status, body, dur = http_get("/api/agent/computer/readiness")
    if status == 200:
        ready = body.get("ready", False)
        record("Computer Use Readiness (/api/agent/computer/readiness)", "PASS", f"Ready: {ready}, Backend: {body.get('backend')}, Screen: {body.get('screen')}", dur)
    else:
        record("Computer Use Readiness (/api/agent/computer/readiness)", "FAIL", f"HTTP {status}: {body}", dur)

    # 13. Computer Use Current Session
    status, body, dur = http_get("/api/agent/computer/sessions/current")
    if status in (200, 404):
        record("Computer Use Current Session (/api/agent/computer/sessions/current)", "PASS", f"Active session query answered (HTTP {status})", dur)
    else:
        record("Computer Use Current Session (/api/agent/computer/sessions/current)", "FAIL", f"HTTP {status}: {body}", dur)

    # 14. Overnight Readiness & Batches
    status, body, dur = http_get("/api/agent/overnight/readiness")
    if status == 200:
        record("Overnight Readiness (/api/agent/overnight/readiness)", "PASS", f"Ready: {body.get('ready')}, Active Batch: {body.get('active_batch_id')}", dur)
    else:
        record("Overnight Readiness (/api/agent/overnight/readiness)", "FAIL", f"HTTP {status}: {body}", dur)

    status, body, dur = http_get("/api/agent/overnight/batches")
    if status == 200:
        batches = body.get("batches", [])
        record("Overnight Batches (/api/agent/overnight/batches)", "PASS", f"Batches recorded: {len(batches)}", dur)
    else:
        record("Overnight Batches (/api/agent/overnight/batches)", "FAIL", f"HTTP {status}: {body}", dur)

    # 15. Mobile Device Polling
    status, body, dur = http_post("/api/device/poll", {"device_id": "test-verifier-01", "capabilities": {"screen": True, "touch": True}})
    if status == 200:
        record("Mobile Device Poll (/api/device/poll)", "PASS", f"Poll answered: action={body.get('action')}", dur)
    else:
        record("Mobile Device Poll (/api/device/poll)", "FAIL", f"HTTP {status}: {body}", dur)

    # 16. Distributed Sync
    status, body, dur = http_get("/api/sync/events/pull?node_id=test-verifier-01&after_sequence=0&limit=10")
    if status == 200:
        events = body.get("events", [])
        record("Distributed Event Sync (/api/sync/events/pull)", "PASS", f"Pulled {len(events)} events", dur)
    else:
        record("Distributed Event Sync (/api/sync/events/pull)", "FAIL", f"HTTP {status}: {body}", dur)

    status, body, dur = http_get("/api/sync/status")
    if status == 200:
        record("Sync Cluster Status (/api/sync/status)", "PASS", f"Nodes: {body.get('connected_nodes', 0)}, Master: {body.get('is_master', False)}", dur)
    else:
        record("Sync Cluster Status (/api/sync/status)", "FAIL", f"HTTP {status}: {body}", dur)

    # 17. System Telemetry & Storage
    status, body, dur = http_get("/api/system/telemetry")
    if status == 200:
        cpu = body.get("host", {}).get("cpu_percent", 0)
        ram = body.get("host", {}).get("ram_used_mb", 0)
        record("System Telemetry (/api/system/telemetry)", "PASS", f"Host CPU: {cpu}%, RAM: {ram}MB", dur)
    else:
        record("System Telemetry (/api/system/telemetry)", "FAIL", f"HTTP {status}: {body}", dur)

    status, body, dur = http_get("/api/system/storage")
    if status == 200:
        record("System Storage (/api/system/storage)", "PASS", f"Storage verified: total={body.get('total_bytes', 0) // (1024*1024)}MB", dur)
    else:
        record("System Storage (/api/system/storage)", "FAIL", f"HTTP {status}: {body}", dur)

    # 18. MCP Tools Registry
    status, body, dur = http_get("/api/mcp/tools")
    if status == 200:
        tools = body.get("tools", [])
        record("MCP Tools Registry (/api/mcp/tools)", "PASS", f"Registered MCP Tools: {len(tools)}", dur)
    else:
        record("MCP Tools Registry (/api/mcp/tools)", "FAIL", f"HTTP {status}: {body}", dur)

    # 19. Voice Edge TTS
    status, body, dur = http_get("/api/voice/tts?text=Aura+chao+cau")
    if status == 200 and isinstance(body, bytes) and len(body) > 0:
        record("Voice Neural Edge TTS (/api/voice/tts)", "PASS", f"Synthesized MPEG audio: {len(body)} bytes", dur)
    else:
        record("Voice Neural Edge TTS (/api/voice/tts)", "FAIL", f"HTTP {status}: {body}", dur)

    # 20. Web Console UI (/console)
    status, body, dur = http_get("/console")
    if status == 200 and (b"Aura Station" in body or b"AURA CORE" in body or b"AURA Core" in body):
        record("Web Console UI (/console)", "PASS", f"Served HTML App-Shell: {len(body)} bytes", dur)
    else:
        record("Web Console UI (/console)", "FAIL", f"HTTP {status}", dur)

    # Summary
    print("\n" + "=" * 70)
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    print(f"RESULTS: {passed}/{len(results)} PASSED ({failed} FAILED)")
    print("=" * 70)
    
    with open("artifacts/all_features_verification_report.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
