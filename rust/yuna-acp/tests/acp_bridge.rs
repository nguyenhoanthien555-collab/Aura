use std::{
    fs,
    path::{Path, PathBuf},
    time::Duration,
};

use tempfile::TempDir;
use tokio::sync::mpsc;
use yuna_acp::{
    AcpError, AgyBridge, AgyBridgeConfig, ContentBlock, SessionManager,
};

const MOCK_ACP_SERVER_PY: &str = r#"import json
import os
import sys
import threading
import time

STATE_PATH = sys.argv[1]
WRITE_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
SERVER_RESP_LOCK = threading.Lock()
SERVER_RESPONSES = {}
SERVER_WAITERS = {}
CANCEL_EVENTS = {}


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"counter": 0, "sessions": {}, "events": []}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_PATH)


def record_event(name, detail=None):
    with STATE_LOCK:
        st = load_state()
        st["events"].append({"event": name, "detail": detail})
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


def send_server_request(req_id, method, params):
    ev = threading.Event()
    with SERVER_RESP_LOCK:
        SERVER_WAITERS[str(req_id)] = ev
    send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
    if not ev.wait(timeout=5.0):
        return None
    with SERVER_RESP_LOCK:
        return SERVER_RESPONSES.pop(str(req_id), None)


def handle_prompt(req_id, params):
    sid = params.get("sessionId", "")
    blocks = params.get("prompt", [])
    text = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text")

    if "__CRASH__" in text:
        record_event("crash", sid)
        os._exit(1)

    if "__PERMISSION__" in text:
        resp = send_server_request(
            "srv-perm-1",
            "session/request_permission",
            {"sessionId": sid, "toolCall": {"title": "Run shell command"}},
        )
        code = resp.get("error", {}).get("code") if resp else None
        record_event("permission_reply", code)
        send_json({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": sid,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": f"DENIED:{code}"},
                },
            },
        })
        send_response(req_id, {
            "stopReason": "end_turn",
            "usage": {"inputTokens": 10, "outputTokens": 5, "cachedReadTokens": 0, "totalTokens": 15},
        })
        return

    if "__UNKNOWN_REQ__" in text:
        resp = send_server_request(
            999,
            "fs/read_text_file",
            {"path": "C:/Users/Hoan Thien/secret.txt"},
        )
        code = resp.get("error", {}).get("code") if resp else None
        record_event("unknown_req_reply", code)
        send_json({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": sid,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": f"UNKNOWN_DENIED:{code}"},
                },
            },
        })
        send_response(req_id, {"stopReason": "end_turn"})
        return

    if "__CANCEL__" in text:
        ev = threading.Event()
        CANCEL_EVENTS[sid] = ev
        send_json({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": sid,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": "Đang nghĩ..."},
                },
            },
        })
        ev.wait(timeout=5.0)
        CANCEL_EVENTS.pop(sid, None)
        send_response(req_id, {"stopReason": "cancelled"})
        return

    send_json({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": sid,
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "Chào anh, "},
            },
        },
    })
    time.sleep(0.02)
    send_json({
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {
            "sessionId": sid,
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "em là Yuna!"},
            },
        },
    })
    send_response(req_id, {
        "stopReason": "end_turn",
        "usage": {"inputTokens": 120, "outputTokens": 45, "cachedReadTokens": 30, "totalTokens": 165},
    })


def dispatch_request(msg):
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if method == "initialize":
        record_event("initialize")
        send_response(req_id, {
            "protocolVersion": 1,
            "agentCapabilities": {
                "loadSession": True,
                "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
                "sessionCapabilities": {"resume": {}, "close": {}, "load": {}, "list": {}},
            },
            "agentInfo": {"name": "Mock ACP Server", "version": "1.5.21"},
            "authMethods": [],
        })
        return

    if method == "session/new":
        with STATE_LOCK:
            st = load_state()
            st["counter"] += 1
            sid = f"yuna-sess-{st['counter']}"
            st["sessions"][sid] = {
                "sessionId": sid,
                "cwd": params.get("cwd", ""),
                "modelId": None,
                "closed": False,
            }
            st["events"].append({"event": "session/new", "detail": sid})
            save_state(st)
        send_response(req_id, {"sessionId": sid})
        return

    if method == "session/resume":
        sid = params.get("sessionId", "")
        with STATE_LOCK:
            st = load_state()
            sess = st["sessions"].get(sid)
            ok = sess is not None and not sess.get("closed", False)
            st["events"].append({"event": "session/resume", "detail": sid})
            save_state(st)
        if ok:
            send_response(req_id, {"sessionId": sid})
        else:
            send_response(req_id, error={"code": -32002, "message": f"session not found: {sid}"})
        return

    if method == "session/load":
        sid = params.get("sessionId", "")
        with STATE_LOCK:
            st = load_state()
            sess = st["sessions"].get(sid)
            ok = sess is not None and not sess.get("closed", False)
            st["events"].append({"event": "session/load", "detail": sid})
            save_state(st)
        if ok:
            send_response(req_id, {"sessionId": sid})
        else:
            send_response(req_id, error={"code": -32002, "message": f"session not found: {sid}"})
        return

    if method == "session/list":
        with STATE_LOCK:
            st = load_state()
            sessions = [
                {
                    "sessionId": s["sessionId"],
                    "cwd": s["cwd"],
                    "title": s.get("title"),
                }
                for s in st["sessions"].values()
                if not s.get("closed", False)
            ]
        # Intentionally include external user coding sessions with non-Yuna cwds
        # to verify client-side Windows path normalization filtering.
        sessions.append({
            "sessionId": "user-coding-session-1",
            "cwd": "D:\\YUNA",
            "title": "Main repo coding",
        })
        sessions.append({
            "sessionId": "user-coding-session-2",
            "cwd": "C:\\Users\\Hoan Thien\\Desktop\\SecretProject",
            "title": "Private project",
        })
        send_response(req_id, {"sessions": sessions})
        return

    if method == "session/set_model":
        sid = params.get("sessionId", "")
        model_id = params.get("modelId", "")
        with STATE_LOCK:
            st = load_state()
            if sid in st["sessions"]:
                st["sessions"][sid]["modelId"] = model_id
            st["events"].append({"event": "session/set_model", "detail": f"{sid}:{model_id}"})
            save_state(st)
        send_response(req_id, {})
        return

    if method == "session/close":
        sid = params.get("sessionId", "")
        with STATE_LOCK:
            st = load_state()
            if sid in st["sessions"]:
                st["sessions"][sid]["closed"] = True
            st["events"].append({"event": "session/close", "detail": sid})
            save_state(st)
        send_response(req_id, {})
        return

    if method == "session/prompt":
        t = threading.Thread(target=handle_prompt, args=(req_id, params), daemon=True)
        t.start()
        return

    send_response(req_id, error={"code": -32601, "message": f"method not found: {method}"})


def main():
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        if "method" in msg and "id" in msg and msg["id"] is not None:
            dispatch_request(msg)
        elif "method" in msg:
            method = msg["method"]
            params = msg.get("params") or {}
            if method == "session/cancel":
                sid = params.get("sessionId", "")
                record_event("session/cancel", sid)
                ev = CANCEL_EVENTS.get(sid)
                if ev is not None:
                    ev.set()
        elif "id" in msg and msg["id"] is not None:
            key = str(msg["id"])
            with SERVER_RESP_LOCK:
                SERVER_RESPONSES[key] = msg
                ev = SERVER_WAITERS.pop(key, None)
            if ev is not None:
                ev.set()


if __name__ == "__main__":
    main()
"#;

fn find_python_exe() -> PathBuf {
    let repo_venv = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .map(|root| root.join(".venv").join("Scripts").join("python.exe"));
    if let Some(p) = repo_venv
        && p.is_file()
    {
        return p;
    }
    if cfg!(windows) {
        PathBuf::from("python.exe")
    } else {
        PathBuf::from("python3")
    }
}

struct MockEnv {
    _dir: TempDir,
    workspace_dir: PathBuf,
    script_path: PathBuf,
    state_path: PathBuf,
    db_path: PathBuf,
}

impl MockEnv {
    fn new() -> Self {
        let dir = TempDir::new().expect("tempdir");
        let workspace_dir = dir.path().join("Yuna-VTuber");
        fs::create_dir_all(&workspace_dir).expect("create workspace dir");
        let script_path = dir.path().join("mock_acp.py");
        fs::write(&script_path, MOCK_ACP_SERVER_PY).expect("write mock server");
        let state_path = dir.path().join("mock_state.json");
        let db_path = dir.path().join("yuna_acp.db");
        Self {
            _dir: dir,
            workspace_dir,
            script_path,
            state_path,
            db_path,
        }
    }

    fn bridge_config(&self) -> AgyBridgeConfig {
        let mut cfg = AgyBridgeConfig::custom_command(
            find_python_exe(),
            vec![
                "-u".to_owned(),
                self.script_path.to_string_lossy().into_owned(),
                self.state_path.to_string_lossy().into_owned(),
            ],
            &self.workspace_dir,
        );
        cfg.model_id = Some("gemini-4-hydrogen-low".to_owned());
        cfg.request_timeout = Duration::from_secs(10);
        cfg.prompt_timeout = Duration::from_secs(15);
        cfg
    }

    fn read_events(&self) -> Vec<serde_json::Value> {
        let raw = fs::read_to_string(&self.state_path).expect("read mock state");
        let parsed: serde_json::Value = serde_json::from_str(&raw).expect("parse mock state");
        parsed["events"]
            .as_array()
            .cloned()
            .unwrap_or_default()
    }
}

#[tokio::test]
async fn bridge_initialize_stream_cancel_hard_deny_and_close() {
    let env = MockEnv::new();
    let bridge = AgyBridge::spawn(env.bridge_config())
        .await
        .expect("spawn mock ACP bridge");

    let init = bridge.initialize().await.expect("initialize");
    assert_eq!(init.protocol_version, 1);
    assert!(init.agent_capabilities.load_session);
    assert_eq!(
        init.agent_info.as_ref().map(|a| a.version.as_str()),
        Some("1.5.21")
    );

    let cwd = env.workspace_dir.to_string_lossy().into_owned();
    let created = bridge.session_new(&cwd).await.expect("session/new");
    let sid = created.session_id;
    assert_eq!(sid, "yuna-sess-1");

    // 1. Streaming agent_message_chunk + usage metrics.
    let (tx, mut rx) = mpsc::unbounded_channel();
    let prompt_res = bridge
        .session_prompt_stream(&sid, vec![ContentBlock::text("Chào Yuna!")], tx)
        .await
        .expect("session/prompt");
    assert_eq!(prompt_res.stop_reason.as_deref(), Some("end_turn"));

    let mut collected = String::new();
    while let Some(chunk) = rx.recv().await {
        collected.push_str(&chunk);
    }
    assert_eq!(collected, "Chào anh, em là Yuna!");

    let snap = bridge.metrics().snapshot();
    assert!(snap.connected);
    assert_eq!(snap.turns_total, 1);
    assert_eq!(snap.turns_failed, 0);
    assert_eq!(snap.input_tokens, 120);
    assert_eq!(snap.output_tokens, 45);
    assert_eq!(snap.cached_read_tokens, 30);
    assert!(snap.last_ttft_ms.is_some());

    // 2. Hard-deny unsolicited session/request_permission and unknown server requests (-32000).
    let (tx_perm, mut rx_perm) = mpsc::unbounded_channel();
    let perm_res = bridge
        .session_prompt_stream(&sid, vec![ContentBlock::text("__PERMISSION__")], tx_perm)
        .await
        .expect("prompt with permission probe");
    assert_eq!(perm_res.stop_reason.as_deref(), Some("end_turn"));
    let mut perm_text = String::new();
    while let Some(chunk) = rx_perm.recv().await {
        perm_text.push_str(&chunk);
    }
    assert_eq!(perm_text, "DENIED:-32000");

    let (tx_unk, mut rx_unk) = mpsc::unbounded_channel();
    bridge
        .session_prompt_stream(&sid, vec![ContentBlock::text("__UNKNOWN_REQ__")], tx_unk)
        .await
        .expect("prompt with unknown server request probe");
    let mut unk_text = String::new();
    while let Some(chunk) = rx_unk.recv().await {
        unk_text.push_str(&chunk);
    }
    assert_eq!(unk_text, "UNKNOWN_DENIED:-32000");
    assert_eq!(bridge.metrics().snapshot().permission_denials, 2);

    // 3. Cancellation via session/cancel notification.
    let (tx_cancel, mut rx_cancel) = mpsc::unbounded_channel();
    let cancel_fut = async {
        let first_chunk = rx_cancel.recv().await.expect("first chunk before cancel");
        assert_eq!(first_chunk, "Đang nghĩ...");
        bridge.session_cancel(&sid).await.expect("session/cancel");
    };
    let prompt_fut =
        bridge.session_prompt_stream(&sid, vec![ContentBlock::text("__CANCEL__")], tx_cancel);
    let (_, cancel_res) = tokio::join!(cancel_fut, prompt_fut);
    let cancel_res = cancel_res.expect("cancelled prompt should return stopReason=cancelled");
    assert_eq!(cancel_res.stop_reason.as_deref(), Some("cancelled"));
    assert_eq!(bridge.metrics().snapshot().turns_cancelled, 1);

    // 4. Close session and cleanly shut down subprocess.
    bridge.session_close(&sid).await.expect("session/close");
    bridge.shutdown().await.expect("shutdown");
    assert!(!bridge.is_alive());
    assert!(!bridge.metrics().snapshot().connected);
}

#[tokio::test]
async fn session_manager_persists_resumes_reconnects_and_filters_windows_cwd() {
    let env = MockEnv::new();

    // First lifecycle: create session, run a turn, verify SQLite & cwd filtering.
    let first_sid = {
        let mgr = SessionManager::open(env.bridge_config(), &env.db_path)
            .await
            .expect("open SessionManager");

        let sid = mgr.ensure_active_session().await.expect("create session");
        assert_eq!(sid, "yuna-sess-1");

        let (tx, mut rx) = mpsc::unbounded_channel();
        let res = mgr
            .prompt_stream(vec![ContentBlock::text("Hello")], tx)
            .await
            .expect("turn 1");
        assert_eq!(res.stop_reason.as_deref(), Some("end_turn"));
        let mut reply = String::new();
        while let Some(c) = rx.recv().await {
            reply.push_str(&c);
        }
        assert_eq!(reply, "Chào anh, em là Yuna!");

        // Verify Windows cwd normalization filters out D:\YUNA and C:\Users\...\SecretProject.
        // Also seed a Windows-slash variant into state to prove / vs \ + leading / + case match.
        {
            let raw = fs::read_to_string(&env.state_path).expect("read state");
            let mut st: serde_json::Value = serde_json::from_str(&raw).expect("parse state");
            let alt_cwd = format!(
                "/{}",
                env.workspace_dir
                    .to_string_lossy()
                    .replace('\\', "/")
                    .to_ascii_lowercase()
            );
            st["sessions"]["yuna-sess-alt-slash"] = serde_json::json!({
                "sessionId": "yuna-sess-alt-slash",
                "cwd": alt_cwd,
                "modelId": null,
                "closed": false
            });
            fs::write(&env.state_path, serde_json::to_vec(&st).unwrap()).expect("write state");
        }

        let yuna_sessions = mgr.list_yuna_sessions().await.expect("list_yuna_sessions");
        let ids: Vec<&str> = yuna_sessions.iter().map(|s| s.session_id.as_str()).collect();
        assert!(ids.contains(&"yuna-sess-1"));
        assert!(ids.contains(&"yuna-sess-alt-slash"));
        assert!(!ids.contains(&"user-coding-session-1"));
        assert!(!ids.contains(&"user-coding-session-2"));

        // Refusing to load a non-Yuna workspace session protects user coding sessions.
        let mismatch = mgr
            .load_session("user-coding-session-1")
            .await
            .expect_err("must refuse non-Yuna session");
        assert!(matches!(mismatch, AcpError::WorkspaceMismatch(_)));

        // Trigger subprocess crash -> verify reconnect + session/resume.
        let (crash_tx, _) = mpsc::unbounded_channel();
        let crash_err = mgr
            .prompt_stream(vec![ContentBlock::text("__CRASH__")], crash_tx)
            .await
            .expect_err("crash must fail turn");
        assert!(matches!(crash_err, AcpError::ProcessExited(_)));

        let resumed_after_crash = mgr.reconnect().await.expect("reconnect after crash");
        assert_eq!(resumed_after_crash, sid);
        assert_eq!(mgr.metrics_snapshot().reconnects, 1);

        let rec = mgr
            .store()
            .get_session(&sid)
            .await
            .expect("sqlite get")
            .expect("session persisted");
        assert_eq!(rec.turn_count, 1);
        assert_eq!(rec.model_id.as_deref(), Some("gemini-4-hydrogen-low"));

        mgr.shutdown().await.expect("shutdown manager 1");
        sid
    };

    // Second lifecycle (fresh SessionManager instance against the same SQLite DB):
    // Must automatically resume the persisted session instead of creating yuna-sess-2.
    {
        let mgr2 = SessionManager::open(env.bridge_config(), &env.db_path)
            .await
            .expect("reopen SessionManager");
        let resumed_sid = mgr2
            .ensure_active_session()
            .await
            .expect("resume across restart");
        assert_eq!(resumed_sid, first_sid);

        mgr2.set_model("gemini-4-hydrogen-medium")
            .await
            .expect("set_model");

        let (tx2, mut rx2) = mpsc::unbounded_channel();
        mgr2.prompt_stream(vec![ContentBlock::text("Second turn")], tx2)
            .await
            .expect("turn 2");
        let mut reply2 = String::new();
        while let Some(c) = rx2.recv().await {
            reply2.push_str(&c);
        }
        assert_eq!(reply2, "Chào anh, em là Yuna!");

        let rec = mgr2
            .store()
            .get_session(&first_sid)
            .await
            .expect("get session")
            .expect("record exists");
        assert_eq!(rec.turn_count, 2);
        assert_eq!(rec.model_id.as_deref(), Some("gemini-4-hydrogen-medium"));

        // Reset session closes old session and creates yuna-sess-2.
        let reset_sid = mgr2.reset_session().await.expect("reset_session");
        assert_eq!(reset_sid, "yuna-sess-2");
        let old_rec = mgr2
            .store()
            .get_session(&first_sid)
            .await
            .expect("get old")
            .expect("old exists");
        assert!(!old_rec.active);

        mgr2.shutdown().await.expect("shutdown manager 2");
    }

    let events = env.read_events();
    let resume_count = events
        .iter()
        .filter(|e| e["event"] == "session/resume" && e["detail"] == first_sid)
        .count();
    assert!(
        resume_count >= 2,
        "expected >=2 session/resume calls (post-crash + restart), got {resume_count}"
    );
}
