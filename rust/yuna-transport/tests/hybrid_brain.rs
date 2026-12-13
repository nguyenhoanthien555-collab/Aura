use std::{
    fs,
    path::{Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
    time::Duration,
};

use axum::{
    Router,
    body::Body,
    http::{Method, Request, StatusCode, header},
};
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::sync::Mutex;
use tower::ServiceExt;
use yuna_acp::AgyBridgeConfig;
use yuna_agent::{
    autonomy_dial::AutonomyLevel,
    tool_router::{ActionIntent, ToolRouter},
};
use yuna_memory::manager::MemoryManager;
use yuna_transport::{
    AppConfig, Transport,
    acp_provider::AgyAcpProvider,
    conversation_manager::ConversationManager,
    fixture::FixtureProvider,
    local_inference::{
        BoxFuture, LocalLlmConfig, LocalLlmError, LocalLlmHandle, LocalLlmSpawner, LocalLlmState,
        OnDemandLocalLlm,
    },
    resource_manager::{HardwareSnapshot, MockHardwareProbe, ResourceManager},
};
use yuna_voice::voice_engine::{VoiceEngine, VoiceEngineState};
use yuna_world::{
    game_engine::{
        event_summarizer::GameEventSummarizer,
        osu_input::{OsuKeyController, Win32KeyBackend},
        osu_state::{OsuGameplayState, OsuScene, OsuWindowState},
    },
    warudo_bridge::WarudoBridge,
};

const MOCK_ACP_PY: &str = r#"import json
import os
import sys
import threading

STATE_PATH = sys.argv[1]
WRITE_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
CANCEL_EVENTS = {}


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"counter": 0, "sessions": {}, "prompts": [], "events": []}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, STATE_PATH)


def record_event(event, detail=None):
    with STATE_LOCK:
        st = load_state()
        st["events"].append({"event": event, "detail": detail})
        save_state(st)


def send_json(obj):
    line = json.dumps(obj, ensure_ascii=False)
    with WRITE_LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def send_response(req_id, result=None, error=None):
    if error is not None:
        send_json({"jsonrpc": "2.0", "id": req_id, "error": error})
    else:
        send_json({"jsonrpc": "2.0", "id": req_id, "result": result})


def emit_chunk(sid, text):
    send_json({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": sid,
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": text},
            },
        },
    })


def handle_prompt(req_id, params):
    sid = params.get("sessionId", "")
    blocks = params.get("prompt", [])
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    with STATE_LOCK:
        st = load_state()
        st["prompts"].append({"session_id": sid, "text": text, "block_count": len(blocks)})
        save_state(st)

    if "__SLOW__" in text:
        ev = CANCEL_EVENTS.setdefault(sid, threading.Event())
        ev.clear()
        emit_chunk(sid, "Đang nói dở ")
        cancelled = ev.wait(timeout=5.0)
        if cancelled:
            send_response(req_id, {
                "stopReason": "cancelled",
                "usage": {"inputTokens": 5, "outputTokens": 2, "cachedReadTokens": 0, "totalTokens": 7},
            })
            return
        emit_chunk(sid, "xong rồi nè!")
        send_response(req_id, {
            "stopReason": "end_turn",
            "usage": {"inputTokens": 5, "outputTokens": 4, "cachedReadTokens": 0, "totalTokens": 9},
        })
        return

    if "__ACTION__" in text:
        emit_chunk(sid, "Chào anh nha! ")
        emit_chunk(
            sid,
            '[YUNA_ACTION]{"type":"warudo.expression","args":{"preset":"happy","intensity":0.85}}[/YUNA_ACTION] '
            '[YUNA_ACTION]{"type":"memory.remember","args":{"summary":"Anh thích matcha đá xay","tags":["drink"],"importance":0.9}}[/YUNA_ACTION] '
            '[YUNA_ACTION]{"type":"osu.arm","args":{"armed":true}}[/YUNA_ACTION]'
        )
        send_response(req_id, {
            "stopReason": "end_turn",
            "usage": {"inputTokens": 20, "outputTokens": 12, "cachedReadTokens": 4, "totalTokens": 32},
        })
        return

    emit_chunk(sid, f"Em nghe nè ({sid}): ")
    emit_chunk(sid, "mình tiếp tục nha!")
    send_response(req_id, {
        "stopReason": "end_turn",
        "usage": {"inputTokens": 12, "outputTokens": 8, "cachedReadTokens": 2, "totalTokens": 20},
    })


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            send_response(req_id, {
                "protocolVersion": 1,
                "agentCapabilities": {
                    "loadSession": True,
                    "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
                    "sessionCapabilities": {"resume": {}, "close": {}, "load": {}, "list": {}},
                },
                "agentInfo": {"name": "MockACP", "version": "1.0.0"},
                "authMethods": [],
            })
        elif method == "session/new":
            with STATE_LOCK:
                st = load_state()
                st["counter"] += 1
                sid = f"acp-sess-{st['counter']}"
                st["sessions"][sid] = {"cwd": params.get("cwd", ""), "model": None}
                save_state(st)
            record_event("session/new", sid)
            send_response(req_id, {"sessionId": sid})
        elif method == "session/resume":
            sid = params.get("sessionId", "")
            with STATE_LOCK:
                st = load_state()
                exists = sid in st["sessions"]
            if exists:
                record_event("session/resume", sid)
                send_response(req_id, {"sessionId": sid})
            else:
                send_response(req_id, error={"code": -32004, "message": "not found"})
        elif method == "session/load":
            sid = params.get("sessionId", "")
            record_event("session/load", sid)
            send_response(req_id, {"sessionId": sid})
        elif method == "session/list":
            with STATE_LOCK:
                st = load_state()
                sessions = [
                    {"sessionId": sid, "cwd": meta.get("cwd"), "title": sid}
                    for sid, meta in st["sessions"].items()
                ]
            send_response(req_id, {"sessions": sessions, "nextCursor": None})
        elif method == "session/set_model":
            sid = params.get("sessionId", "")
            model_id = params.get("modelId", "")
            with STATE_LOCK:
                st = load_state()
                if sid in st["sessions"]:
                    st["sessions"][sid]["model"] = model_id
                    save_state(st)
            record_event("session/set_model", model_id)
            send_response(req_id, {})
        elif method == "session/close":
            record_event("session/close", params.get("sessionId"))
            send_response(req_id, {})
        elif method == "session/cancel":
            sid = params.get("sessionId", "")
            record_event("session/cancel", sid)
            ev = CANCEL_EVENTS.get(sid)
            if ev is not None:
                ev.set()
        elif method == "session/prompt":
            t = threading.Thread(target=handle_prompt, args=(req_id, params), daemon=True)
            t.start()
        else:
            if req_id is not None:
                send_response(req_id, error={"code": -32601, "message": f"unknown {method}"})


if __name__ == "__main__":
    main()
"#;

fn find_python() -> PathBuf {
    let venv_py = Path::new(r"D:\YUNA\.venv\Scripts\python.exe");
    if venv_py.is_file() {
        return venv_py.to_path_buf();
    }
    PathBuf::from("python")
}

fn build_mock_acp_config(dir: &Path, state_file: &Path, workspace_dir: &Path) -> AgyBridgeConfig {
    let script_path = dir.join("mock_acp.py");
    if !script_path.exists() {
        fs::write(&script_path, MOCK_ACP_PY).expect("write mock_acp.py");
    }
    let mut cfg = AgyBridgeConfig::custom_command(
        find_python(),
        vec![
            "-u".to_owned(),
            script_path.to_string_lossy().into_owned(),
            state_file.to_string_lossy().into_owned(),
        ],
        workspace_dir,
    );
    cfg.model_id = Some("gemini-4-hydrogen-low".to_owned());
    cfg.request_timeout = Duration::from_secs(10);
    cfg.prompt_timeout = Duration::from_secs(15);
    cfg
}

async fn send_json(
    app: &Router,
    method: Method,
    uri: &str,
    token: Option<&str>,
    body: Option<Value>,
) -> (StatusCode, Value) {
    let mut builder = Request::builder().method(method).uri(uri);
    if let Some(tok) = token {
        builder = builder.header(header::AUTHORIZATION, format!("Bearer {tok}"));
    }
    let req = if let Some(json_body) = body {
        builder
            .header(header::CONTENT_TYPE, "application/json")
            .body(Body::from(json_body.to_string()))
            .expect("request")
    } else {
        builder.body(Body::empty()).expect("request")
    };
    let resp = app.clone().oneshot(req).await.expect("response");
    let status = resp.status();
    let bytes = http_body_util::BodyExt::collect(resp.into_body())
        .await
        .expect("body")
        .to_bytes();
    let parsed = serde_json::from_slice(&bytes).unwrap_or_else(|_| {
        json!({ "raw": String::from_utf8_lossy(&bytes).to_string() })
    });
    (status, parsed)
}

async fn build_hybrid_transport(
    dir: &Path,
    state_file: &Path,
    db_path: &Path,
    workspace_dir: &Path,
) -> (
    Transport,
    Arc<AgyAcpProvider>,
    Arc<ConversationManager>,
    Arc<MemoryManager>,
) {
    let acp_cfg = build_mock_acp_config(dir, state_file, workspace_dir);
    let acp_provider = Arc::new(
        AgyAcpProvider::open(acp_cfg, db_path)
            .await
            .expect("open AgyAcpProvider"),
    );

    let memory = Arc::new(MemoryManager::open(db_path).await.expect("open MemoryManager"));
    let mut transport = Transport::new(
        AppConfig {
            auth_token: Some("hybrid-secret".to_owned()),
            turn_timeout: Duration::from_secs(15),
            ..AppConfig::default()
        },
        acp_provider.clone(),
    );

    let tool_router = ConversationManager::default_tool_router(
        AutonomyLevel::L2,
        Some(transport.mind().kill_switch()),
    );
    let warudo = Arc::new(Mutex::new(WarudoBridge::offline()));
    let summarizer = Arc::new(Mutex::new(GameEventSummarizer::default()));
    let osu_ctrl = Arc::new(Mutex::new(OsuKeyController::new(Win32KeyBackend::new())));
    let voice = Arc::new(Mutex::new(VoiceEngine::default()));

    let cm = Arc::new(
        ConversationManager::new(
            Arc::clone(&memory),
            tool_router,
            warudo,
            summarizer,
            osu_ctrl,
            voice,
        )
        .with_acp_provider(Arc::clone(&acp_provider))
        .with_osu_service(Arc::clone(transport.osu_service())),
    );

    transport = transport
        .with_acp_provider(Arc::clone(&acp_provider))
        .with_conversation_manager(Arc::clone(&cm));

    (transport, acp_provider, cm, memory)
}

#[tokio::test]
async fn acp_streaming_persistence_resume_memory_and_reset_continuity() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    // 1. Start transport #1, run chat turn with [YUNA_ACTION] tags, verify spoken text & memory.
    let (transport1, acp1, _cm1, mem1) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app1 = transport1.router();

    // Unauthenticated ACP status must fail closed.
    let (status, _) = send_json(&app1, Method::GET, "/api/acp/status", None, None).await;
    assert_eq!(status, StatusCode::UNAUTHORIZED);

    let (status, chat_resp) = send_json(
        &app1,
        Method::POST,
        "/api/chat",
        Some("hybrid-secret"),
        Some(json!({ "session_id": "chat-1", "message": "Chào Yuna __ACTION__" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(chat_resp["provider_id"], "antigravity-acp");
    assert_eq!(chat_resp["reply"], "Chào anh nha!");

    // Warudo expression updated & action tags stripped cleanly.
    let (status, warudo_resp) =
        send_json(&app1, Method::GET, "/api/warudo/status", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(warudo_resp["expression"], "happy");

    // Audit log recorded allowed warudo/memory + refused osu.arm.
    let (status, audit_resp) =
        send_json(&app1, Method::GET, "/api/tools/audit", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    let audit_entries = audit_resp["entries"].as_array().expect("audit entries");
    assert_eq!(audit_entries.len(), 3);
    assert_eq!(audit_entries[0]["action_type"], "warudo.expression");
    assert_eq!(audit_entries[0]["decision"], "allowed");
    assert_eq!(audit_entries[1]["action_type"], "memory.remember");
    assert_eq!(audit_entries[1]["decision"], "allowed");
    assert_eq!(audit_entries[2]["action_type"], "osu.arm");
    assert_eq!(audit_entries[2]["decision"], "confirmation_required");

    // Verify ACP status metrics & active session.
    let (status, acp_status) =
        send_json(&app1, Method::GET, "/api/acp/status", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(acp_status["enabled"], true);
    assert_eq!(acp_status["connected"], true);
    assert_eq!(acp_status["active_session_id"], "acp-sess-1");
    assert_eq!(acp_status["turns_total"], 1);
    assert_eq!(acp_status["input_tokens"], 20);
    assert_eq!(acp_status["output_tokens"], 12);
    assert_eq!(acp_status["cached_read_tokens"], 4);

    // Save a session summary and verify SecretSanitizer rejects secrets.
    let (status, _) = send_json(
        &app1,
        Method::POST,
        "/api/memory/summary",
        Some("hybrid-secret"),
        Some(json!({
            "session_id": "chat-1",
            "summary": "sk-proj-secret-token-1234567890"
        })),
    )
    .await;
    assert_eq!(status, StatusCode::UNPROCESSABLE_ENTITY);

    let (status, sum_resp) = send_json(
        &app1,
        Method::POST,
        "/api/memory/summary",
        Some("hybrid-secret"),
        Some(json!({
            "session_id": "chat-1",
            "summary": "Anh vừa nhắc thích matcha đá xay và chuẩn bị chơi osu!.",
            "turn_range": "1-2"
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(sum_resp["ok"], true);

    // Hybrid stats reflect turns, episodes, and summary.
    let (status, stats_resp) = send_json(
        &app1,
        Method::GET,
        "/api/memory/hybrid-stats",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(stats_resp["stats"]["conversation_turns"], 2);
    assert_eq!(stats_resp["stats"]["episodes"], 1);
    assert_eq!(stats_resp["stats"]["session_summaries"], 1);

    // Shutdown transport #1 cleanly (simulating restart).
    acp1.shutdown().await.expect("shutdown acp1");
    mem1.close().await;
    drop(app1);
    drop(transport1);

    // 2. Restart transport #2 on same SQLite DB: resume persisted ACP session (`acp-sess-1`).
    let (transport2, acp2, _cm2, mem2) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app2 = transport2.router();

    let (status, resume_resp) = send_json(
        &app2,
        Method::POST,
        "/api/acp/session/resume",
        Some("hybrid-secret"),
        Some(json!({})),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(resume_resp["session_id"], "acp-sess-1");

    // Change model and list Yuna sessions.
    let (status, _) = send_json(
        &app2,
        Method::POST,
        "/api/acp/model",
        Some("hybrid-secret"),
        Some(json!({ "model_id": "gemini-4-hydrogen-high" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, sess_list) =
        send_json(&app2, Method::GET, "/api/acp/sessions", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(sess_list["sessions"].as_array().unwrap().len(), 1);

    // Reset ACP session -> creates `acp-sess-2`, then chat on a brand new chat session:
    // `[MEMORY CONTEXT]` with `[LAST SESSION SUMMARY]` and episode must survive ACP reset!
    let (status, reset_resp) = send_json(
        &app2,
        Method::POST,
        "/api/acp/session/reset",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(reset_resp["session_id"], "acp-sess-2");

    let (status, chat2) = send_json(
        &app2,
        Method::POST,
        "/api/chat",
        Some("hybrid-secret"),
        Some(json!({ "session_id": "chat-2", "message": "Nhớ anh thích uống gì không matcha?" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(
        chat2["reply"]
            .as_str()
            .unwrap()
            .contains("acp-sess-2"),
        "reply should come from new ACP session: {chat2}"
    );

    let state_json: Value =
        serde_json::from_str(&fs::read_to_string(&state_file).unwrap()).unwrap();
    let last_prompt = state_json["prompts"]
        .as_array()
        .unwrap()
        .last()
        .unwrap()["text"]
        .as_str()
        .unwrap();
    assert!(last_prompt.contains("[MEMORY CONTEXT]"), "got: {last_prompt}");
    assert!(
        last_prompt.contains("[LAST SESSION SUMMARY"),
        "got: {last_prompt}"
    );
    assert!(last_prompt.contains("matcha đá xay"), "got: {last_prompt}");

    acp2.shutdown().await.expect("shutdown acp2");
    mem2.close().await;
}

#[tokio::test]
async fn tool_router_kill_switch_and_osu_safety_guards_work() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, _acp, _cm, mem) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // 1. GameEventSummarizer turns raw gameplay snapshots into rate-limited brain summaries.
    let playing_start = OsuGameplayState {
        scene: OsuScene::Playing,
        window: OsuWindowState::default(),
        beatmap_title: "Komiya Mao - (can you) understand me?".to_owned(),
        combo: 12,
        max_combo: 12,
        misses: 0,
        score: 12_000,
        accuracy: 99.5,
        captured_at_ms: 1_000,
    };
    let (status, ev1) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/event",
        Some("hybrid-secret"),
        Some(json!({ "state": playing_start, "now_ms": 1_000 })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(
        ev1["summary"]
            .as_str()
            .unwrap()
            .contains("Map started: \"Komiya Mao - (can you) understand me?\"")
    );

    let playing_milestone = OsuGameplayState {
        combo: 55,
        max_combo: 55,
        score: 85_000,
        accuracy: 98.4,
        captured_at_ms: 6_000,
        ..playing_start.clone()
    };
    let (status, ev2) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/event",
        Some("hybrid-secret"),
        Some(json!({ "state": playing_milestone, "now_ms": 6_000 })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(ev2["summary"].as_str().unwrap().contains("50x combo"));

    // 2. OsuKeyController starts disarmed and refuses arming without explicit ApprovalGrant.
    let (status, osu_stat) =
        send_json(&app, Method::GET, "/api/game/osu/status", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(osu_stat["armed"], false);

    let (status, arm_denied) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/arm",
        Some("hybrid-secret"),
        Some(json!({
            "armed": true,
            "window": {
                "hwnd": 1001,
                "pid": 4242,
                "viewport": [0, 0, 1280, 720],
                "focused": true,
                "valid": true
            }
        })),
    )
    .await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(arm_denied["armed"], false);
    assert_eq!(arm_denied["decision"], "confirmation_required");

    // Dangerous `osu.tap` via /api/tools/route also refused without ApprovalGrant.
    let (status, tap_denied) = send_json(
        &app,
        Method::POST,
        "/api/tools/route",
        Some("hybrid-secret"),
        Some(json!({ "action_type": "osu.tap", "args": { "key": "Z" } })),
    )
    .await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(tap_denied["executed"], false);

    // 3. KillSwitch immediately denies even safe Warudo expressions.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/kill",
        Some("hybrid-secret"),
        Some(json!({ "active": true, "reason": "panic test" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, warudo_blocked) = send_json(
        &app,
        Method::POST,
        "/api/warudo/expression",
        Some("hybrid-secret"),
        Some(json!({ "preset": "happy", "intensity": 0.9 })),
    )
    .await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(warudo_blocked["ok"], false);
    assert_eq!(warudo_blocked["outcome"]["routed"]["code"], "kill_switch_active");

    mem.close().await;
}

#[tokio::test]
async fn voice_barge_in_cancels_active_acp_turn_and_updates_voice_state() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, cm, mem) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // Put VoiceEngine in active Thinking/Speaking turn & start a slow ACP chat turn.
    {
        let mut ve = cm.voice_engine().lock().await;
        ve.begin_thinking(77);
        assert_eq!(ve.state(), VoiceEngineState::Thinking);
    }

    let app_for_chat = app.clone();
    let chat_handle = tokio::spawn(async move {
        send_json(
            &app_for_chat,
            Method::POST,
            "/api/chat",
            Some("hybrid-secret"),
            Some(json!({ "session_id": "barge-1", "message": "__SLOW__" })),
        )
        .await
    });

    // Wait until ACP session becomes active and receives the slow prompt.
    let mut active = false;
    for _ in 0..80 {
        if acp.active_session_id().await.is_some()
            && fs::read_to_string(&state_file)
                .unwrap_or_default()
                .contains("__SLOW__")
        {
            active = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    assert!(active, "ACP slow turn never became active");
    tokio::time::sleep(Duration::from_millis(80)).await;

    // Fire barge-in!
    let (status, barge_resp) =
        send_json(&app, Method::POST, "/api/voice/barge-in", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(barge_resp["ok"], true);
    assert_eq!(barge_resp["cancelled_acp"], true);
    assert_eq!(barge_resp["voice_state"], "interrupted");
    assert_eq!(barge_resp["generation"], 2);

    // Wait for the in-flight chat turn to unwind cleanly after ACP cancellation.
    let (chat_status, chat_body) = chat_handle.await.expect("chat join");
    assert_eq!(chat_status, StatusCode::OK);
    assert!(chat_body["reply"].as_str().unwrap().contains("Đang nói dở"));

    let (status, voice_status) = send_json(
        &app,
        Method::GET,
        "/api/voice/engine/status",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(voice_status["state"], "interrupted");
    assert_eq!(voice_status["generation"], 2);

    let (status, acp_status) =
        send_json(&app, Method::GET, "/api/acp/status", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(acp_status["turns_cancelled"], 1);

    let state_json: Value =
        serde_json::from_str(&fs::read_to_string(&state_file).unwrap()).unwrap();
    let has_cancel_event = state_json["events"]
        .as_array()
        .unwrap()
        .iter()
        .any(|ev| ev["event"] == "session/cancel");
    assert!(has_cancel_event, "expected session/cancel in mock ACP events");

    acp.shutdown().await.expect("shutdown acp");
    mem.close().await;
}

struct MockLocalHandle {
    alive: Arc<std::sync::atomic::AtomicBool>,
    terminations: Arc<AtomicUsize>,
    probe: Arc<MockHardwareProbe>,
    restore_vram_mb: u64,
}

impl LocalLlmHandle for MockLocalHandle {
    fn is_alive(&mut self) -> BoxFuture<'_, bool> {
        let alive = self.alive.load(Ordering::Acquire);
        Box::pin(async move { alive })
    }

    fn terminate(&mut self) -> BoxFuture<'_, Result<(), LocalLlmError>> {
        Box::pin(async move {
            self.alive.store(false, Ordering::Release);
            self.terminations.fetch_add(1, Ordering::SeqCst);
            self.probe.set_free_vram_mb(Some(self.restore_vram_mb));
            Ok(())
        })
    }
}

struct MockLocalSpawner {
    spawns: Arc<AtomicUsize>,
    terminations: Arc<AtomicUsize>,
    probe: Arc<MockHardwareProbe>,
}

impl LocalLlmSpawner for MockLocalSpawner {
    fn spawn_and_wait_ready(
        &self,
        _config: &LocalLlmConfig,
    ) -> BoxFuture<'_, Result<Box<dyn LocalLlmHandle>, LocalLlmError>> {
        let spawns = Arc::clone(&self.spawns);
        let terminations = Arc::clone(&self.terminations);
        let probe = Arc::clone(&self.probe);
        Box::pin(async move {
            spawns.fetch_add(1, Ordering::SeqCst);
            // Simulate VRAM consumption once loaded.
            probe.set_free_vram_mb(Some(1_400));
            Ok(Box::new(MockLocalHandle {
                alive: Arc::new(std::sync::atomic::AtomicBool::new(true)),
                terminations,
                probe,
                restore_vram_mb: 6_350,
            }) as Box<dyn LocalLlmHandle>)
        })
    }
}

#[tokio::test]
async fn on_demand_local_llm_lifecycle_budget_lease_idle_and_vram_verification() {
    let probe = Arc::new(MockHardwareProbe::new(HardwareSnapshot {
        free_ram_mb: 4_096,
        total_ram_mb: 16_384,
        free_vram_mb: Some(2_000), // Too low initially (< 4500 MiB)
        total_vram_mb: Some(8_188),
    }));
    let spawns = Arc::new(AtomicUsize::new(0));
    let terminations = Arc::new(AtomicUsize::new(0));
    let spawner = Arc::new(MockLocalSpawner {
        spawns: Arc::clone(&spawns),
        terminations: Arc::clone(&terminations),
        probe: Arc::clone(&probe),
    });
    let llm = Arc::new(OnDemandLocalLlm::new(
        LocalLlmConfig {
            idle_timeout_secs: 60,
            min_ram_mb: 1_024,
            min_vram_mb: 4_500,
            vram_release_tolerance_mb: 256,
            ..LocalLlmConfig::default()
        },
        ResourceManager::new(probe.clone()),
        spawner,
    ));

    let transport = Transport::new(
        AppConfig {
            auth_token: Some("llm-secret".to_owned()),
            ..AppConfig::default()
        },
        Arc::new(FixtureProvider),
    )
    .with_local_llm(Arc::clone(&llm));
    let app = transport.router();

    // 1. Strictly unloaded at startup (0 spawns).
    let (status, st0) =
        send_json(&app, Method::GET, "/api/local-llm/status", Some("llm-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(st0["state"], "unloaded");
    assert_eq!(st0["active_inferences"], 0);
    assert_eq!(spawns.load(Ordering::SeqCst), 0);

    // 2. Insufficient VRAM budget rejects load cleanly without spawning.
    let (status, load_fail) =
        send_json(&app, Method::POST, "/api/local-llm/load", Some("llm-secret"), None).await;
    assert_eq!(status, StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(load_fail["ok"], false);
    assert_eq!(load_fail["status"]["state"], "error");
    assert_eq!(spawns.load(Ordering::SeqCst), 0);

    // 3. Restore VRAM budget and acquire an active lease.
    probe.set_free_vram_mb(Some(6_400));
    let lease = llm.acquire_lease().await.expect("acquire lease");
    assert_eq!(spawns.load(Ordering::SeqCst), 1);

    let (status, st_ready) =
        send_json(&app, Method::GET, "/api/local-llm/status", Some("llm-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(st_ready["state"], "ready");
    assert_eq!(st_ready["active_inferences"], 1);
    assert_eq!(st_ready["free_vram_mb"], 1_400);

    // Active lease blocks both idle unload and force unload.
    assert!(!llm.unload_if_idle().await.expect("unload_if_idle"));
    let (status, unload_conflict) =
        send_json(&app, Method::POST, "/api/local-llm/unload", Some("llm-secret"), None).await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert_eq!(unload_conflict["active_inferences"], 1);
    assert_eq!(terminations.load(Ordering::SeqCst), 0);

    // 4. Drop lease, simulate idle timeout expiry, and verify unload + VRAM release check.
    drop(lease);
    assert_eq!(llm.active_inferences(), 0);
    assert!(!llm.unload_if_idle().await.expect("not idle yet"));

    llm.set_last_used_for_test(1);
    assert!(llm.unload_if_idle().await.expect("idle unload succeeds"));
    assert_eq!(terminations.load(Ordering::SeqCst), 1);

    let (status, st_final) =
        send_json(&app, Method::GET, "/api/local-llm/status", Some("llm-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(st_final["state"], "unloaded");
    assert_eq!(st_final["active_inferences"], 0);
    assert_eq!(st_final["vram_released_verified"], true);
    assert_eq!(st_final["free_vram_mb"], 6_350);

    // Unused ActionIntent import check kept clean via ToolRouter helper assertion.
    let router = ToolRouter::default_yuna(None);
    let _ = ActionIntent {
        action_type: "osu.status".to_owned(),
        args: json!({}),
    };
    assert_eq!(router.audit_len(), 0);
    assert_eq!(LocalLlmState::Unloaded, LocalLlmState::Unloaded);
}

#[tokio::test]
async fn osu_headless_beatmap_simulation_fault_abort_and_stop_lifecycle() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // 1. Unauthenticated access must fail closed.
    for (method, path, payload) in [
        (Method::POST, "/api/game/osu/beatmap/load", Some(json!({ "source": "demo" }))),
        (Method::POST, "/api/game/osu/simulate", Some(json!({ "inject_fault": "none" }))),
        (Method::POST, "/api/game/osu/stop", None),
    ] {
        let (st, _) = send_json(&app, method, path, None, payload).await;
        assert_eq!(st, StatusCode::UNAUTHORIZED);
    }

    // 2. Load built-in demo beatmap cleanly.
    let (status, load_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/beatmap/load",
        Some("hybrid-secret"),
        Some(json!({ "source": "demo" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(load_resp["ok"], true);
    assert_eq!(load_resp["beatmap"]["total_objects"], 18);
    assert_eq!(load_resp["beatmap"]["circles"], 15);
    assert_eq!(load_resp["beatmap"]["sliders"], 2);
    assert_eq!(load_resp["beatmap"]["spinners"], 1);

    // 3. Run full deterministic headless simulation (zero real OS input).
    let (status, sim_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/simulate",
        Some("hybrid-secret"),
        Some(json!({ "inject_fault": "none", "record_to_memory": true })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(sim_resp["ok"], true);
    let report = &sim_resp["report"];
    assert_eq!(report["completed"], true);
    assert_eq!(report["misses"], 0);
    assert!(report["accuracy_pct"].as_f64().unwrap_or(0.0) >= 99.0);
    assert_eq!(report["max_combo"], 18);
    assert_eq!(report["safety_audit"]["zero_real_os_input"], true);
    assert_eq!(report["safety_audit"]["keys_released_on_exit"], true);
    assert_eq!(report["safety_audit"]["cursor_within_viewport"], true);
    assert!(report["brain_prompts"].as_array().is_some_and(|p| !p.is_empty()));

    // Episode recorded in SQLite episodic memory when requested.
    let (status, stats_resp) = send_json(
        &app,
        Method::GET,
        "/api/memory/hybrid-stats",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(
        stats_resp["stats"]["episodes"].as_u64().unwrap_or(0) >= 1,
        "expected >= 1 episodic memory from record_to_memory simulation"
    );

    // 4. Inject unfocus fault -> aborts immediately and releases all keys.
    let (status, fault_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/simulate",
        Some("hybrid-secret"),
        Some(json!({ "inject_fault": "unfocus", "fault_at_ms": 2000 })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(fault_resp["report"]["completed"], false);
    assert!(fault_resp["report"]["aborted_reason"].as_str().is_some());
    assert_eq!(fault_resp["report"]["safety_audit"]["keys_released_on_exit"], true);

    // 5. Status reports loaded beatmap + last simulation + recent brain events, while still disarmed.
    let (status, osu_status) =
        send_json(&app, Method::GET, "/api/game/osu/status", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(osu_status["armed"], false);
    assert_eq!(osu_status["mode"], "headless_ready");
    assert_eq!(osu_status["loaded_beatmap"]["title"], "Rhythm Calibration");
    assert!(osu_status["last_simulation"].is_object());

    // 6. Stop sets mode to stopped and keeps input disarmed.
    let (status, stop_resp) =
        send_json(&app, Method::POST, "/api/game/osu/stop", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(stop_resp["ok"], true);
    assert_eq!(stop_resp["armed"], false);
    assert_eq!(stop_resp["mode"], "stopped");

    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}

#[tokio::test]
async fn osu_song_search_viewer_chat_queue_and_one_click_headless_play() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // 1. Local search finds built-in Sakura Stream Warmup cleanly (no external network).
    let (status, search_resp) = send_json(
        &app,
        Method::GET,
        "/api/game/osu/songs/search?q=sakura&online=false",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let results = search_resp["results"].as_array().expect("search results");
    assert!(!results.is_empty());
    assert_eq!(results[0]["title"], "Sakura Stream Warmup");

    // 2. Scan a local directory containing a custom .osu beatmap.
    let custom_dir = dir.path().join("custom_songs");
    fs::create_dir_all(&custom_dir).expect("custom songs dir");
    let custom_map = yuna_world::game_engine::osu_beatmap::SAMPLE_DEMO_OSU_V14
        .replace("Title:Rhythm Calibration", "Title:Viewer Test Remix");
    fs::write(custom_dir.join("viewer_remix.osu"), custom_map).expect("write .osu");

    let (status, scan_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/library/scan",
        Some("hybrid-secret"),
        Some(json!({ "dir": custom_dir.to_string_lossy() })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(scan_resp["newly_added"].as_u64().unwrap_or(0) >= 1);
    assert!(scan_resp["indexed_total"].as_u64().unwrap_or(0) >= 5);

    let (status, custom_search) = send_json(
        &app,
        Method::GET,
        "/api/game/osu/songs/search?q=Viewer%20Test%20Remix&online=false",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(custom_search["results"][0]["title"], "Viewer Test Remix");

    // 3. TikTok viewer chat with `!req sakura` automatically adds to osu! queue.
    let (status, chat_resp) = send_json(
        &app,
        Method::POST,
        "/api/stream/chat/ingest",
        Some("hybrid-secret"),
        Some(json!({
            "id": "chat-osu-req-1",
            "user": "viewer_an",
            "name": "viewer_an",
            "text": "!req sakura",
            "kind": "comment"
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(chat_resp["song_request"]["requester"], "viewer_an");
    assert_eq!(
        chat_resp["song_request"]["matched"]["title"],
        "Sakura Stream Warmup"
    );

    // 4. Yuna auto-picks a DIFFERENT song without duplicating Sakura.
    let (status, pick_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/auto-pick",
        Some("hybrid-secret"),
        Some(json!({ "mood_hint": "energetic" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_ne!(
        pick_resp["item"]["matched"]["title"],
        "Sakura Stream Warmup"
    );

    let (status, q_resp) =
        send_json(&app, Method::GET, "/api/game/osu/queue", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(q_resp["pending"], 2);

    // 5. Activate Headless game mode easily & play next item in queue.
    let (status, act_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/activate",
        Some("hybrid-secret"),
        Some(json!({
            "active": true,
            "mode": "headless",
            "viewer_requests_enabled": true,
            "auto_pick_enabled": true
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(act_resp["status"]["active"], true);
    assert_eq!(act_resp["status"]["play_mode"], "headless");

    let (status, play_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/play",
        Some("hybrid-secret"),
        Some(json!({ "next_in_queue": true, "mode": "headless" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(play_resp["played_entry"]["title"], "Sakura Stream Warmup");
    assert_eq!(play_resp["report"]["completed"], true);
    assert!(play_resp["report"]["accuracy_pct"].as_f64().unwrap_or(0.0) >= 99.0);
    assert_eq!(play_resp["report"]["safety_audit"]["zero_real_os_input"], true);

    // Verify queue advanced: 1 pending remaining (the auto-picked song).
    let (status, q_after) =
        send_json(&app, Method::GET, "/api/game/osu/queue", Some("hybrid-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(q_after["pending"], 1);

    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}

#[tokio::test]
async fn osu_mirror_search_download_osz_extract_and_headless_play() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    // 1. Build a real ZIP `.osz` archive in TempDir via Windows/Unix `tar`.
    let src_dir = dir.path().join("osz_src");
    fs::create_dir_all(&src_dir).expect("src_dir");
    let idol_osu = yuna_world::game_engine::osu_beatmap::SAMPLE_DEMO_OSU_V14
        .replace("Title:Rhythm Calibration", "Title:Idol")
        .replace("Artist:Yuna Demo", "Artist:YOASOBI")
        .replace("Version:Headless Test", "Version:Oshi No Ko");
    fs::write(src_dir.join("yoasobi_idol.osu"), idol_osu).expect("write idol.osu");
    let mock_osz = dir.path().join("777001.osz");
    let tar_bin = if cfg!(windows) { "tar.exe" } else { "tar" };
    let tar_out = std::process::Command::new(tar_bin)
        .args([
            "--format=zip",
            "-c",
            "-f",
            &mock_osz.to_string_lossy(),
            "-C",
            &src_dir.to_string_lossy(),
            "yoasobi_idol.osu",
        ])
        .output()
        .expect("run tar to create mock .osz");
    assert!(
        tar_out.status.success(),
        "tar create .osz failed: {}",
        String::from_utf8_lossy(&tar_out.stderr)
    );
    let osz_bytes = fs::read(&mock_osz).expect("read mock .osz bytes");

    // 2. Start an isolated local mock mirror on 127.0.0.1:0 (zero real internet).
    let osz_bytes_clone = osz_bytes.clone();
    let mirror_app = Router::new()
        .route(
            "/api/v2/search",
            axum::routing::get(|| async {
                axum::Json(json!([
                    {
                        "id": 777001,
                        "artist": "YOASOBI",
                        "title": "Idol",
                        "creator": "MockMapper",
                        "beatmaps": [
                            {
                                "mode_int": 0,
                                "version": "Oshi No Ko",
                                "cs": 4.0,
                                "ar": 9.0,
                                "accuracy": 7.0,
                                "drain": 5.0,
                                "total_length": 180,
                                "difficulty_rating": 4.8
                            }
                        ]
                    }
                ]))
            }),
        )
        .route(
            "/d/777001",
            axum::routing::get(move || {
                let payload = osz_bytes_clone.clone();
                async move {
                    (
                        [(header::CONTENT_TYPE, "application/x-osu-beatmap-archive")],
                        payload,
                    )
                }
            }),
        );
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0")
        .await
        .expect("bind local mock mirror");
    let mirror_addr = listener.local_addr().expect("mirror addr");
    let mirror_task = tokio::spawn(async move {
        let _ = axum::serve(listener, mirror_app).await;
    });
    let mirror_url = format!("http://{mirror_addr}");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let osu_data_dir = dir.path().join("osu_data");
    transport
        .osu_service()
        .configure_for_test(mirror_url, osu_data_dir.clone())
        .await;
    let app = transport.router();

    // 3. Online search via local mock mirror returns YOASOBI - Idol.
    let (status, search_resp) = send_json(
        &app,
        Method::GET,
        "/api/game/osu/songs/search?q=Idol&online=true",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let results = search_resp["results"].as_array().expect("results");
    assert!(!results.is_empty());
    assert_eq!(results[0]["title"], "Idol");
    assert_eq!(results[0]["source"], "online_mirror");
    assert_eq!(results[0]["beatmapset_id"], 777001);

    // 4. Download .osz, extract cleanly, index locally, and dry-run in-game import in Headless mode.
    let (status, dl_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/beatmap/download",
        Some("hybrid-secret"),
        Some(json!({
            "beatmapset_id": 777001,
            "import_to_game": true
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK, "download failed: {dl_resp}");
    assert_eq!(dl_resp["beatmapset_id"], 777001);
    assert!(Path::new(dl_resp["osz_path"].as_str().expect("osz_path")).is_file());
    let extracted = dl_resp["extracted_maps"].as_array().expect("extracted_maps");
    assert_eq!(extracted.len(), 1);
    assert_eq!(extracted[0]["title"], "Idol");
    assert_eq!(extracted[0]["source"], "local_file");
    assert_eq!(dl_resp["in_game_import"]["status"], "headless_dry_run");
    assert_eq!(dl_resp["in_game_import"]["deep_link"], "osu://s/777001");

    // 5. Open-in-game endpoint also refuses to spawn osu!.exe during headless mode.
    let (status, open_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/open-in-game",
        Some("hybrid-secret"),
        Some(json!({ "beatmapset_id": 777001, "overlay": true })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(open_resp["in_game_import"]["status"], "headless_dry_run");
    assert_eq!(open_resp["in_game_import"]["imported"], false);

    // 6. Extracted beatmap plays immediately in Headless runner with 100.0% accuracy.
    let idol_id = extracted[0]["id"].as_str().expect("extracted song id");
    let (status, play_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/play",
        Some("hybrid-secret"),
        Some(json!({ "song_id": idol_id, "mode": "headless", "humanize": false })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(play_resp["played_entry"]["title"], "Idol");
    assert_eq!(play_resp["report"]["completed"], true);
    assert!(play_resp["report"]["accuracy_pct"].as_f64().unwrap_or(0.0) >= 99.0);
    assert_eq!(play_resp["report"]["safety_audit"]["zero_real_os_input"], true);

    mirror_task.abort();
    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}

#[tokio::test]
async fn osu_mood_and_queue_duration_filter_governs_long_songs() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // 1. Short song (<= 5:00) passes even when Yuna is sleepy.
    let (status, mood_resp) = send_json(
        &app,
        Method::POST,
        "/api/brain/mood",
        Some("hybrid-secret"),
        Some(json!({ "mood": "sleepy" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(mood_resp["mood"], "sleepy");

    let (status, short_req) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/request",
        Some("hybrid-secret"),
        Some(json!({ "requester": "viewer_short", "query": "sakura", "from_chat": false })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(short_req["declined"], false);
    assert_eq!(short_req["decision"]["verdict"], "accepted");
    assert_eq!(short_req["item"]["status"], "queued");

    // 2. Marathon 6:30 song while sleepy is politely declined without entering queue.
    let (status, chat_declined) = send_json(
        &app,
        Method::POST,
        "/api/stream/chat/ingest",
        Some("hybrid-secret"),
        Some(json!({
            "id": "chat-osu-filter-1",
            "user": "viewer_sleepy",
            "name": "viewer_sleepy",
            "text": "!request odyssey",
            "kind": "comment"
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(chat_declined["song_request_declined"], true);
    assert!(chat_declined["song_request"].is_null());
    assert_eq!(chat_declined["song_filter_decision"]["verdict"], "declined");
    assert_eq!(chat_declined["song_filter_decision"]["reason_code"], "declined_by_mood");

    // 3. Neutral mood pauses 6:30 song in PendingReview; host approves it into Queued.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/brain/mood",
        Some("hybrid-secret"),
        Some(json!({ "mood": "neutral" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, hesitating) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/request",
        Some("hybrid-secret"),
        Some(json!({ "requester": "viewer_neutral", "query": "odyssey" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(hesitating["declined"], false);
    assert_eq!(hesitating["decision"]["verdict"], "needs_review");
    assert_eq!(hesitating["item"]["status"], "pending_review");
    let review_id = hesitating["item"]["id"]
        .as_str()
        .expect("pending_review id")
        .to_owned();

    let (status, approve_resp) = send_json(
        &app,
        Method::POST,
        &format!("/api/game/osu/queue/{review_id}/approve"),
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(approve_resp["ok"], true);
    assert_eq!(approve_resp["item"]["status"], "queued");

    let (status, _) = send_json(
        &app,
        Method::DELETE,
        &format!("/api/game/osu/queue/{review_id}"),
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    // 4. Focused mood accepts 6:30 song immediately when queue still has < 3 pending items.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/brain/mood",
        Some("hybrid-secret"),
        Some(json!({ "mood": "focused" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, focused_accept) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/request",
        Some("hybrid-secret"),
        Some(json!({ "requester": "viewer_focused", "query": "odyssey" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(focused_accept["declined"], false);
    assert_eq!(focused_accept["decision"]["verdict"], "accepted_after_consideration");
    assert_eq!(focused_accept["item"]["status"], "queued");
    let focused_id = focused_accept["item"]["id"]
        .as_str()
        .expect("focused id")
        .to_owned();

    // Replace odyssey with two short songs so queue reaches 3 distinct pending tracks.
    let _ = send_json(
        &app,
        Method::DELETE,
        &format!("/api/game/osu/queue/{focused_id}"),
        Some("hybrid-secret"),
        None,
    )
    .await;
    for q in ["midnight", "calibration"] {
        let (st, res) = send_json(
            &app,
            Method::POST,
            "/api/game/osu/queue/request",
            Some("hybrid-secret"),
            Some(json!({ "requester": "viewer_filler", "query": q })),
        )
        .await;
        assert_eq!(st, StatusCode::OK);
        assert_eq!(res["declined"], false);
    }

    // 5. Queue backlog check comes FIRST: at 3 pending items, even focused mood declines 6:30!
    let (status, busy_declined) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/request",
        Some("hybrid-secret"),
        Some(json!({ "requester": "viewer_busy", "query": "odyssey" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(busy_declined["declined"], true);
    assert_eq!(busy_declined["decision"]["verdict"], "declined");
    assert_eq!(busy_declined["decision"]["reason_code"], "queue_too_busy_for_long_song");

    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}

#[tokio::test]
async fn osu_humanized_7_8_star_mood_autopick_and_f9_soft_stop_outro() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    let app = transport.router();

    // 1. New endpoints must fail closed without auth.
    for (method, path, payload) in [
        (Method::POST, "/api/game/osu/soft-stop", None),
        (Method::GET, "/api/stream/tiktok/status", None),
        (
            Method::POST,
            "/api/stream/tiktok/connect",
            Some(json!({ "username": "@demo_streamer" })),
        ),
        (Method::POST, "/api/stream/tiktok/disconnect", None),
    ] {
        let (st, _) = send_json(&app, method.clone(), path, None, payload).await;
        assert_eq!(st, StatusCode::UNAUTHORIZED, "{method} {path} must require auth");
    }

    // 2. Scan a local directory containing a high-star (~7★-8★) expert beatmap.
    let songs_dir = dir.path().join("expert_songs");
    fs::create_dir_all(&songs_dir).expect("expert songs dir");
    let mut expert_osu = String::from(
        "osu file format v14\n\n\
         [General]\nAudioFilename: galaxy_burst.mp3\nMode: 0\n\n\
         [Metadata]\nTitle:Galaxy Burst Overdrive\nArtist:Yuna Expert\nCreator:Yuna\nVersion:Expert 7.8\nBeatmapID:9907\n\n\
         [Difficulty]\nHPDrainRate:6.5\nCircleSize:4.5\nOverallDifficulty:9.0\nApproachRate:9.8\nSliderMultiplier:2.2\nSliderTickRate:1\n\n\
         [TimingPoints]\n0,285.714,4,2,0,100,1,0\n\n\
         [HitObjects]\n",
    );
    // 48 high-velocity jump & burst circles (~140ms spacing across full playfield).
    let coords = [
        (80, 90),
        (430, 300),
        (110, 310),
        (420, 85),
        (256, 192),
        (450, 192),
        (70, 192),
        (256, 65),
    ];
    for i in 0..48usize {
        let (x, y) = coords[i % coords.len()];
        let t_ms = 500 + (i as u64) * 125;
        let obj_type = if i % 8 == 0 { 5 } else { 1 };
        expert_osu.push_str(&format!("{x},{y},{t_ms},{obj_type},0\n"));
    }
    fs::write(songs_dir.join("galaxy_burst_expert.osu"), expert_osu).expect("write expert .osu");

    let (status, scan_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/library/scan",
        Some("hybrid-secret"),
        Some(json!({ "dir": songs_dir.to_string_lossy() })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(scan_resp["newly_added"].as_u64().unwrap_or(0) >= 1);

    // 3. Activate Headless mode with Expert 7-8★ skill tier & humanize enabled.
    let (status, act_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/activate",
        Some("hybrid-secret"),
        Some(json!({
            "active": true,
            "mode": "headless",
            "skill_tier": "expert_7_to_8_star",
            "humanize_enabled": true,
            "auto_play_enabled": false,
            "auto_pick_enabled": true
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(act_resp["status"]["skill_tier"], "expert_7_to_8_star");
    assert_eq!(act_resp["status"]["humanize_enabled"], true);
    assert_eq!(act_resp["status"]["auto_play_enabled"], false);

    // 4. Mood-driven auto-pick in `focused` mood selects a map with star_rating populated.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/brain/mood",
        Some("hybrid-secret"),
        Some(json!({ "mood": "focused" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, pick_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/queue/auto-pick",
        Some("hybrid-secret"),
        Some(json!({})),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let picked = &pick_resp["item"]["matched"];
    assert!(picked["title"].as_str().is_some_and(|t| !t.is_empty()));
    assert!(
        picked["star_rating"].as_f64().is_some_and(|sr| sr > 0.0),
        "expected positive star_rating on auto-picked map: {picked}"
    );

    // 5. Find and play the scanned Expert map with humanized 7-8★ profile (100% headless).
    let (status, search_resp) = send_json(
        &app,
        Method::GET,
        "/api/game/osu/songs/search?q=Galaxy%20Burst&online=false",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let expert_id = search_resp["results"][0]["id"]
        .as_str()
        .expect("expert song id")
        .to_owned();

    let (status, play_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/play",
        Some("hybrid-secret"),
        Some(json!({
            "song_id": expert_id,
            "mode": "headless",
            "skill_tier": "expert_7_to_8_star",
            "humanize": true,
            "mood": "focused",
            "social_energy": 0.85
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK, "humanized play failed: {play_resp}");
    let report = &play_resp["report"];
    let outcome = report["outcome"].as_str().expect("outcome string");
    assert!(
        matches!(outcome, "passed" | "clutch_passed" | "failed"),
        "unexpected humanized outcome: {outcome}"
    );
    assert_eq!(report["skill_tier"], "expert_7_to_8_star");
    assert!(
        report["star_rating"].as_f64().unwrap_or(0.0) > 0.0,
        "expected positive star_rating in report: {report}"
    );
    let min_hp = report["min_hp_pct"].as_f64().expect("min_hp_pct");
    let final_hp = report["final_hp_pct"].as_f64().expect("final_hp_pct");
    assert!((0.0..=100.0).contains(&min_hp), "min_hp_pct out of range: {min_hp}");
    assert!((0.0..=100.0).contains(&final_hp), "final_hp_pct out of range: {final_hp}");
    assert_eq!(report["safety_audit"]["zero_real_os_input"], true);
    assert_eq!(report["safety_audit"]["keys_released_on_exit"], true);

    // 6. POST /api/game/osu/soft-stop stops gameplay gracefully while keeping AGY + TTS alive.
    let mut lip_rx = transport.mind().subscribe_lip_sync();
    let (status, soft_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/soft-stop",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(soft_resp["ok"], true);
    assert_eq!(soft_resp["soft_stopped"], true);
    assert_eq!(soft_resp["kill_switch_active"], false);
    assert_eq!(soft_resp["tts_and_agy_alive"], true);
    assert!(
        soft_resp["outro_prompt"]
            .as_str()
            .is_some_and(|p| p.contains("[GAME_SOFT_STOPPED_OUTRO]")),
        "expected [GAME_SOFT_STOPPED_OUTRO] in outro_prompt: {soft_resp}"
    );
    let spoken = soft_resp["outro_spoken_vi"]
        .as_str()
        .expect("outro_spoken_vi");
    assert!(!spoken.trim().is_empty());

    // Lip-sync broadcast fired for YUNA Live Stage outro animation.
    let lip_msg = lip_rx.try_recv().expect("expected outro lip-sync broadcast");
    assert_eq!(lip_msg.source, "osu_soft_stop_outro");
    assert!(!lip_msg.frames.is_empty());

    // Global KillSwitch on MindHub must remain untouched (inactive).
    let (status, mind_state) = send_json(
        &app,
        Method::GET,
        "/api/brain/mind-state",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(mind_state["kill_switch"]["active"], false);

    // Status snapshot exposes all new runtime telemetry fields.
    let (status, osu_status) = send_json(
        &app,
        Method::GET,
        "/api/game/osu/status",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(osu_status["skill_tier"], "expert_7_to_8_star");
    assert_eq!(osu_status["humanize_enabled"], true);
    assert_eq!(osu_status["auto_play_enabled"], false);
    assert_eq!(osu_status["live_playing"], false);
    assert_eq!(osu_status["f9_soft_stopped"], true);
    assert_eq!(osu_status["last_outro_message"], spoken);
    assert!(osu_status["tiktok_bridge"].is_object());

    // 7. TikTok Live Chat Bridge status & strict username validation (zero real network).
    let (status, tt_status) = send_json(
        &app,
        Method::GET,
        "/api/stream/tiktok/status",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(tt_status["running"], false);
    assert!(tt_status["username"].is_null());
    assert!(tt_status["script_available"].is_boolean());

    let (status, tt_bad) = send_json(
        &app,
        Method::POST,
        "/api/stream/tiktok/connect",
        Some("hybrid-secret"),
        Some(json!({ "username": "bad user!@#" })),
    )
    .await;
    assert_eq!(status, StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(tt_bad["ok"], false);

    let (status, tt_disc) = send_json(
        &app,
        Method::POST,
        "/api/stream/tiktok/disconnect",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(tt_disc["running"], false);

    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}

#[tokio::test]
async fn one_click_live_status_profile_preflight_calibration_and_unified_kill_switch() {
    let dir = TempDir::new().expect("tempdir");
    let workspace = dir.path().join("Yuna-VTuber");
    fs::create_dir_all(&workspace).expect("workspace");
    let state_file = dir.path().join("acp_state.json");
    let db_path = dir.path().join("yuna_mind.db");

    let (transport, acp, _cm, memory) =
        build_hybrid_transport(dir.path(), &state_file, &db_path, &workspace).await;
    transport
        .osu_service()
        .configure_for_test("http://127.0.0.1:9".to_owned(), dir.path().to_path_buf())
        .await;
    let app = transport.router();

    // 1. All new 1-click Live Stream / Preflight / Calibrate endpoints fail closed without auth.
    for (method, path, payload) in [
        (Method::GET, "/api/game/osu/preflight", None),
        (Method::POST, "/api/game/osu/preflight/fix", None),
        (Method::GET, "/api/game/osu/calibrate", None),
        (Method::POST, "/api/game/osu/calibrate", Some(json!({ "offset_x_px": 2 }))),
        (Method::GET, "/api/stream/live-status", None),
        (Method::POST, "/api/stream/go-live", Some(json!({}))),
        (Method::POST, "/api/stream/stop-live", Some(json!({ "mode": "soft_outro" }))),
        (Method::GET, "/api/stream/profile", None),
    ] {
        let (st, _) = send_json(&app, method.clone(), path, None, payload).await;
        assert_eq!(st, StatusCode::UNAUTHORIZED, "{method} {path} must require auth");
    }

    // 2. Calibration updates persist and sanitize out-of-range offsets.
    let (status, cal_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/calibrate",
        Some("hybrid-secret"),
        Some(json!({
            "offset_x_px": 14,
            "offset_y_px": -8,
            "scale_mult": 1.05,
            "audio_offset_ms": -18,
            "run_probe": false
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(cal_resp["calibration"]["offset_x_px"], 14);
    assert_eq!(cal_resp["calibration"]["offset_y_px"], -8);
    assert_eq!(cal_resp["calibration"]["audio_offset_ms"], -18);

    // 3. Stream profile PUT/GET persists cleanly.
    let (status, saved_prof) = send_json(
        &app,
        Method::PUT,
        "/api/stream/profile",
        Some("hybrid-secret"),
        Some(json!({
            "tiktok_username": "yuna_test_live",
            "skill_tier": "expert_7_to_8_star",
            "humanize_enabled": true,
            "gameplay_mode": "takeover_only",
            "auto_launch_osu": false,
            "auto_launch_stage": false,
            "auto_start_tts": false,
            "auto_connect_tiktok": false,
            "viewer_requests_enabled": true,
            "guest_offline_confirmed": true
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(saved_prof["profile"]["tiktok_username"], "yuna_test_live");
    assert_eq!(saved_prof["profile"]["gameplay_mode"], "takeover_only");

    // 4. Unified live-status returns preflight, telemetry, director, stage, tiktok, and osu blocks.
    let (status, live_st) = send_json(
        &app,
        Method::GET,
        "/api/stream/live-status",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(live_st["preflight"].is_object());
    assert!(live_st["telemetry"].is_object());
    assert!(live_st["director"].is_object());
    assert_eq!(live_st["profile"]["tiktok_username"], "yuna_test_live");

    // 5. Global KillSwitch blocks 1-click go-live AND osu stop does NOT mutate global KillSwitch.
    let (status, stop_resp) = send_json(
        &app,
        Method::POST,
        "/api/game/osu/stop",
        Some("hybrid-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(stop_resp["ok"], true);
    assert!(!transport.mind().kill_switch().is_triggered());

    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/kill",
        Some("hybrid-secret"),
        Some(json!({ "active": true, "reason": "test_unified_kill" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, blocked_live) = send_json(
        &app,
        Method::POST,
        "/api/stream/go-live",
        Some("hybrid-secret"),
        Some(json!({
            "auto_launch_osu": false,
            "auto_launch_stage": false,
            "auto_start_tts": false,
            "auto_connect_tiktok": false,
            "guest_offline_confirmed": true
        })),
    )
    .await;
    assert_eq!(status, StatusCode::UNPROCESSABLE_ENTITY);
    assert_eq!(blocked_live["ok"], false);

    // Reset KillSwitch and verify soft_outro stop-live works cleanly.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/kill",
        Some("hybrid-secret"),
        Some(json!({ "active": false, "action": "reset" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);

    let (status, stopped) = send_json(
        &app,
        Method::POST,
        "/api/stream/stop-live",
        Some("hybrid-secret"),
        Some(json!({ "mode": "soft_outro" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(stopped["ok"], true);
    assert_eq!(stopped["is_live"], false);

    acp.shutdown().await.expect("shutdown acp");
    memory.close().await;
}
