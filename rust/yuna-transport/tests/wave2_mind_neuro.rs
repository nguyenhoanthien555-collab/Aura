use std::{fs, net::Ipv4Addr, sync::Arc};

use axum::{
    body::Body,
    http::{Method, Request, StatusCode, header},
};
use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tempfile::tempdir;
use tokio::{net::TcpListener, sync::oneshot};
use tokio_tungstenite::{connect_async, tungstenite::Message};
use tower::ServiceExt;
use yuna_memory::{
    core_blocks::CoreMemoryStore,
    diary::{DiaryEntryInput, DiaryStore},
    graph::{TemporalGraphStore, UpsertRelationInput},
};
use yuna_transport::{AppConfig, Transport, fixture::FixtureProvider};

fn test_transport() -> Transport {
    Transport::new(
        AppConfig {
            auth_token: Some("test-secret".into()),
            ..AppConfig::default()
        },
        Arc::new(FixtureProvider),
    )
}

async fn send_json(
    app: &axum::Router,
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

#[tokio::test]
async fn mind_state_autonomy_tick_and_kill_switch_work() {
    let app = test_transport().router();

    // Unauthenticated request rejected.
    let (status, _) = send_json(&app, Method::GET, "/api/brain/mind-state", None, None).await;
    assert_eq!(status, StatusCode::UNAUTHORIZED);

    // Initial snapshot has L1 and un-triggered kill switch.
    let (status, body) = send_json(
        &app,
        Method::GET,
        "/api/brain/mind-state",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["autonomy_level"], "L1");
    assert_eq!(body["kill_switch"]["active"], false);
    assert_eq!(body["tick_count"], 0);

    // Dial autonomy to L3.
    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/level",
        Some("test-secret"),
        Some(json!({ "level": "L3" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["autonomy_level"], "L3");

    // Invalid autonomy rejected.
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/level",
        Some("test-secret"),
        Some(json!({ "level": "L99" })),
    )
    .await;
    assert_eq!(status, StatusCode::BAD_REQUEST);

    // Trigger mind tick with an impulse at deterministic daytime (13:46 UTC+7) so quiet hours never flake.
    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/brain/mind-tick",
        Some("test-secret"),
        Some(json!({
            "now_ms": 1_765_000_000_000_i64,
            "impulse_summary": "Minecraft creeper spotted near house",
            "impulse_priority": "high",
            "screen_delta": 0.4
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["outcome"]["status"], "thought_applied");
    assert_eq!(body["state"]["tick_count"], 1);
    assert!(body["outcome"]["spoken_text"].as_str().is_some());

    // Trigger kill-switch and ensure subsequent tick reports Killed.
    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/kill",
        Some("test-secret"),
        Some(json!({ "reason": "manual_stop" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["kill_switch"]["active"], true);
    assert_eq!(body["kill_switch"]["reason"], "manual_stop");

    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/brain/mind-tick",
        Some("test-secret"),
        Some(json!({ "screen_delta": 0.9 })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["outcome"]["status"], "killed");

    // Reset kill-switch.
    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/autonomy/kill",
        Some("test-secret"),
        Some(json!({ "action": "reset" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["kill_switch"]["active"], false);
}

#[tokio::test]
async fn memory_routes_read_and_update_core_blocks_graph_and_diary() {
    let dir = tempdir().expect("tempdir");
    let db_path = dir.path().join("mind_test.db");

    // Seed stores using shared SQLite database.
    let core = CoreMemoryStore::open(&db_path).await.expect("core");
    core.ensure_block("persona", "Yuna identity block", 1200)
        .await
        .expect("ensure");
    core.set_content("persona", "Yuna is cheerful.", "2026-12-06T10:00:00Z")
        .await
        .expect("set");

    let graph = TemporalGraphStore::open(&db_path).await.expect("graph");
    graph
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Yuna",
            "prefers_game",
            "Minecraft",
            "2026-12-06T10:00:00Z",
        ))
        .await
        .expect("upsert");

    let diary = DiaryStore::open(&db_path).await.expect("diary");
    diary
        .record_entry(DiaryEntryInput {
            entry_date: "2026-12-06",
            mood: "happy",
            title: "Minecraft co-op",
            reflection: "Building a redstone farm together was fun.",
            highlights: &["Built automated farm"],
            friction: "",
            tags: &["minecraft", "co-op"],
            source: "manual",
            created_at: "2026-12-06T10:30:00Z",
        })
        .await
        .expect("diary entry");

    let transport = test_transport()
        .with_mind_db(&db_path)
        .await
        .expect("with_mind_db");
    let app = transport.router();

    // Core blocks list + edit.
    let (status, body) = send_json(
        &app,
        Method::GET,
        "/api/memory/core-blocks",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["enabled"], true);
    assert!(!body["blocks"].as_array().expect("arr").is_empty());

    let (status, body) = send_json(
        &app,
        Method::PUT,
        "/api/memory/core-blocks/persona",
        Some("test-secret"),
        Some(json!({ "append": " Loves tea." })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert!(
        body["block"]["content"]
            .as_str()
            .expect("content")
            .contains("Loves tea.")
    );

    // Graph triples.
    let (status, body) = send_json(
        &app,
        Method::GET,
        "/api/memory/graph?entities=Yuna",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let triples = body["triples"].as_array().expect("triples");
    assert_eq!(triples.len(), 1);
    assert_eq!(triples[0]["target"], "Minecraft");

    // Diary.
    let (status, body) = send_json(
        &app,
        Method::GET,
        "/api/memory/diary?limit=5",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let entries = body["entries"].as_array().expect("entries");
    assert_eq!(entries.len(), 1);
    assert_eq!(entries[0]["mood"], "happy");
}

#[tokio::test]
async fn studio_serves_assets_and_blocks_traversal() {
    let dir = tempdir().expect("tempdir");
    let app_missing = test_transport()
        .with_studio_dir(dir.path().join("missing-dist"))
        .router();

    let resp = app_missing
        .oneshot(
            Request::builder()
                .uri("/studio")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp.status(), StatusCode::SERVICE_UNAVAILABLE);

    let dist = dir.path().join("dist");
    fs::create_dir_all(dist.join("assets")).expect("mkdir");
    fs::write(dist.join("index.html"), "<html><body>YUNA Studio</body></html>").expect("index");
    fs::write(dist.join("assets/app.js"), "console.log('prisma');").expect("js");

    let app = test_transport().with_studio_dir(dist).router();
    let resp = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/studio")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp.status(), StatusCode::OK);

    let resp = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/studio/assets/app.js")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp.status(), StatusCode::OK);

    let resp = app
        .oneshot(
            Request::builder()
                .uri("/studio/../secret.txt")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp.status(), StatusCode::BAD_REQUEST);
}

#[tokio::test]
async fn neuro_websocket_and_dispatch_roundtrip_over_live_server() {
    let transport = test_transport();
    let router = transport.router();
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))
        .await
        .expect("bind");
    let addr = listener.local_addr().expect("local_addr");
    let (stop_tx, stop_rx) = oneshot::channel::<()>();

    let server_task = tokio::spawn(async move {
        let _ = transport
            .serve(listener, async move {
                let _ = stop_rx.await;
            })
            .await;
    });

    let ws_url = format!("ws://{addr}/ws/neuro?token=test-secret");
    let (mut ws_stream, _) = connect_async(&ws_url).await.expect("connect ws");

    // 1. Startup + Register + Context + Force
    ws_stream
        .send(Message::Text(
            json!({ "command": "startup", "game": "NeuroChess" })
                .to_string()
                .into(),
        ))
        .await
        .expect("send startup");

    ws_stream
        .send(Message::Text(
            json!({
                "command": "actions/register",
                "game": "NeuroChess",
                "data": {
                    "actions": [{
                        "name": "make_move",
                        "description": "Play a legal chess move",
                        "schema": {
                            "type": "object",
                            "properties": { "uci": { "type": "string" } },
                            "required": ["uci"]
                        }
                    }]
                }
            })
            .to_string()
            .into(),
        ))
        .await
        .expect("send register");

    ws_stream
        .send(Message::Text(
            json!({
                "command": "actions/force",
                "game": "NeuroChess",
                "data": {
                    "query": "Your turn as White.",
                    "action_names": ["make_move"],
                    "priority": "high"
                }
            })
            .to_string()
            .into(),
        ))
        .await
        .expect("send force");

    tokio::time::sleep(std::time::Duration::from_millis(60)).await;

    let (status, body) = send_json(
        &router,
        Method::GET,
        "/api/world/neuro/status",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["connected"], true);
    assert_eq!(body["game"], "NeuroChess");
    assert_eq!(body["registered_actions"][0]["name"], "make_move");
    assert_eq!(body["pending_force"]["action_names"][0], "make_move");

    // 2. Dispatch validated action -> delivered on WS.
    let (status, dispatch_body) = send_json(
        &router,
        Method::POST,
        "/api/world/neuro/dispatch",
        Some("test-secret"),
        Some(json!({ "name": "make_move", "arguments": { "uci": "e2e4" } })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let action_id = dispatch_body["dispatched"]["data"]["id"]
        .as_str()
        .expect("id")
        .to_owned();

    let incoming = tokio::time::timeout(std::time::Duration::from_secs(2), ws_stream.next())
        .await
        .expect("ws frame timeout")
        .expect("ws item")
        .expect("ws ok");
    let frame_json: Value =
        serde_json::from_str(incoming.to_text().expect("text")).expect("json");
    assert_eq!(frame_json["command"], "action");
    assert_eq!(frame_json["data"]["name"], "make_move");
    assert_eq!(frame_json["data"]["id"], action_id);

    // 3. Send action/result back.
    ws_stream
        .send(Message::Text(
            json!({
                "command": "action/result",
                "game": "NeuroChess",
                "data": { "id": action_id, "success": true, "message": "Accepted" }
            })
            .to_string()
            .into(),
        ))
        .await
        .expect("send result");
    tokio::time::sleep(std::time::Duration::from_millis(50)).await;

    let (status, body) = send_json(
        &router,
        Method::GET,
        "/api/world/neuro/status",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["pending_action_count"], 0);

    // 4. Kill switch refuses outbound action dispatch.
    let _ = send_json(
        &router,
        Method::POST,
        "/api/autonomy/kill",
        Some("test-secret"),
        Some(json!({ "reason": "emergency_stop" })),
    )
    .await;
    let (status, _) = send_json(
        &router,
        Method::POST,
        "/api/world/neuro/dispatch",
        Some("test-secret"),
        Some(json!({ "name": "make_move", "arguments": { "uci": "d2d4" } })),
    )
    .await;
    assert_eq!(status, StatusCode::LOCKED);

    let _ = ws_stream.close(None).await;
    let _ = stop_tx.send(());
    let _ = server_task.await;
}

#[tokio::test]
async fn avatar_vrm_endpoint_serves_binary_or_404() {
    let dir = tempdir().expect("tempdir");
    let vrm_file = dir.path().join("yuna.vrm");
    let fake_glb = b"glTF\x02\x00\x00\x00yuna-vrm-fixture";
    fs::write(&vrm_file, fake_glb).expect("write vrm");

    let app_ok = test_transport().with_vrm_path(vrm_file).router();
    let resp = app_ok
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/avatar/yuna.vrm")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp.status(), StatusCode::OK);
    assert_eq!(
        resp.headers()
            .get(header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok()),
        Some("model/gltf-binary")
    );
    let etag = resp
        .headers()
        .get(header::ETAG)
        .and_then(|v| v.to_str().ok())
        .expect("ETag header")
        .to_owned();
    let body = http_body_util::BodyExt::collect(resp.into_body())
        .await
        .expect("body")
        .to_bytes();
    assert_eq!(body.as_ref(), fake_glb);

    let resp_304 = app_ok
        .oneshot(
            Request::builder()
                .uri("/api/avatar/yuna.vrm")
                .header(header::IF_NONE_MATCH, etag)
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp_304.status(), StatusCode::NOT_MODIFIED);

    let app_missing = test_transport().without_vrm_avatar().router();
    let resp_404 = app_missing
        .oneshot(
            Request::builder()
                .uri("/api/avatar/yuna.vrm")
                .body(Body::empty())
                .expect("req"),
        )
        .await
        .expect("resp");
    assert_eq!(resp_404.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn voice_plan_clauses_splits_for_fast_ttfa_and_preserves_pacing() {
    let app = test_transport().router();
    let (status, body) = send_json(
        &app,
        Method::POST,
        "/api/voice/plan-clauses",
        Some("test-secret"),
        Some(json!({
            "text": "Chào mọi người trên livestream nha, hôm nay tớ với anh Thiện sẽ chơi osu map mới cực cháy luôn! Để tớ khởi động tay một xíu rồi vào bài nhé.",
            "first_clause_min_chars": 24,
            "max_clause_chars": 120
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let clauses = body["clauses"].as_array().expect("clauses");
    assert!(clauses.len() >= 2, "expected multi-clause split: {body}");
    assert!(clauses[0]["pause_ms"].as_u64().unwrap_or(0) >= 60);
    assert_eq!(
        clauses.last().unwrap()["pause_ms"].as_u64(),
        Some(0),
        "final clause should have 0 trailing pause"
    );
    assert!(body["pacing"]["speed"].as_f64().is_some());
}

#[tokio::test]
async fn voice_process_chunk_and_stitch_stream_produce_wav_and_lip_sync() {
    use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
    use yuna_voice::audio_dsp::encode_pcm16_wav;

    let app = test_transport().router();
    let sr = 24_000u32;
    let tone: Vec<f32> = (0..2_400)
        .map(|i| (i as f32 * 0.05).sin() * 0.45)
        .collect();
    let wav_b64 = B64.encode(encode_pcm16_wav(&tone, sr));

    let (status, processed) = send_json(
        &app,
        Method::POST,
        "/api/voice/process-chunk",
        Some("test-secret"),
        Some(json!({
            "wav_b64": wav_b64,
            "warmth_db": 1.5,
            "gain_db": 2.0,
            "frame_ms": 20
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(processed["sample_rate"].as_u64(), Some(24_000));
    let out_bytes = B64
        .decode(processed["wav_b64"].as_str().expect("wav_b64"))
        .expect("b64");
    assert_eq!(&out_bytes[0..4], b"RIFF");
    let frames = processed["lip_sync_frames"].as_array().expect("frames");
    assert!(!frames.is_empty());

    let (status, stitched) = send_json(
        &app,
        Method::POST,
        "/api/voice/stitch-stream",
        Some("test-secret"),
        Some(json!({
            "chunks": [
                { "wav_b64": wav_b64, "pause_ms": 40 },
                { "wav_b64": wav_b64, "pause_ms": 0 }
            ],
            "crossfade_ms": 20
        })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(stitched["chunk_count"].as_u64(), Some(2));
    assert!(stitched["duration_ms"].as_u64().unwrap_or(0) >= 220);
}

#[tokio::test]
async fn stream_chat_queue_coalesces_bursts_and_prioritizes_gifts_and_questions() {
    let app = test_transport().router();

    let (status, fillers) =
        send_json(&app, Method::GET, "/api/voice/fillers", Some("test-secret"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert!(!fillers["fillers"].as_array().unwrap().is_empty());

    let (status, next_filler) = send_json(
        &app,
        Method::POST,
        "/api/voice/fillers/next",
        Some("test-secret"),
        Some(json!({ "category": "osu_miss" })),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(next_filler["clip"]["category"], "osu_miss");

    let (s1, r1) = send_json(
        &app,
        Method::POST,
        "/api/stream/chat/ingest",
        Some("test-secret"),
        Some(json!({
            "id": "m1",
            "user": "viewer_a",
            "name": "Viewer A",
            "text": "Miss rồi haha",
            "kind": "comment",
            "source": "tiktok"
        })),
    )
    .await;
    assert_eq!(s1, StatusCode::OK);
    assert_eq!(r1["outcome"], "enqueued");

    let (s2, r2) = send_json(
        &app,
        Method::POST,
        "/api/stream/chat/ingest",
        Some("test-secret"),
        Some(json!({
            "id": "m2",
            "user": "viewer_b",
            "name": "Viewer B",
            "text": "miss roi haha",
            "kind": "comment",
            "source": "tiktok"
        })),
    )
    .await;
    assert_eq!(s2, StatusCode::OK);
    assert_eq!(r2["outcome"], "coalesced_burst");
    assert_eq!(r2["queue_len"].as_u64(), Some(1));

    let (sp, popped) = send_json(
        &app,
        Method::POST,
        "/api/stream/chat/pop",
        Some("test-secret"),
        Some(json!({})),
    )
    .await;
    assert_eq!(sp, StatusCode::OK);
    assert_eq!(popped["event"]["coalesced_count"].as_u64(), Some(2));
}

#[tokio::test]
async fn voice_lip_sync_broadcasts_over_mind_stream_sse_and_serves_2d_sprites() {
    let dir = tempdir().expect("tempdir");
    let avatar_dir = dir.path().join("avatar-2d");
    fs::create_dir_all(&avatar_dir).expect("mkdir avatar-2d");
    fs::write(dir.path().join("index.html"), "<!doctype html><html></html>").expect("index");
    let png_sig: &[u8] = &[0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A];
    fs::write(avatar_dir.join("idle.png"), png_sig).expect("idle.png");

    let transport = test_transport().with_studio_dir(dir.path().to_path_buf());
    let app = transport.router();

    // Verify subdirectory 2D sprite asset serving returns image/png + Cache-Control.
    let asset_req = Request::builder()
        .method(Method::GET)
        .uri("/studio/avatar-2d/idle.png")
        .body(Body::empty())
        .expect("asset req");
    let asset_resp = app.clone().oneshot(asset_req).await.expect("asset resp");
    assert_eq!(asset_resp.status(), StatusCode::OK);
    assert_eq!(
        asset_resp
            .headers()
            .get(header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok()),
        Some("image/png")
    );
    assert!(asset_resp.headers().contains_key(header::CACHE_CONTROL));

    // Empty lip-sync frames rejected with 400.
    let (bad_status, _) = send_json(
        &app,
        Method::POST,
        "/api/voice/lip-sync",
        Some("test-secret"),
        Some(json!({ "frames": [], "frame_ms": 20 })),
    )
    .await;
    assert_eq!(bad_status, StatusCode::BAD_REQUEST);

    // Subscribe to /api/brain/mind-stream SSE and push a lip-sync envelope over HTTP.
    let mut lip_rx = transport.mind().subscribe_lip_sync();
    let sse_req = Request::builder()
        .method(Method::GET)
        .uri("/api/brain/mind-stream?token=test-secret")
        .body(Body::empty())
        .expect("sse req");
    let sse_resp = app.clone().oneshot(sse_req).await.expect("sse resp");
    assert_eq!(sse_resp.status(), StatusCode::OK);

    let (ok_status, ok_body) = send_json(
        &app,
        Method::POST,
        "/api/voice/lip-sync",
        Some("test-secret"),
        Some(json!({
            "frames": [0.05, 0.18, 0.34, 0.0],
            "frame_ms": 20,
            "source": "studio_test"
        })),
    )
    .await;
    assert_eq!(ok_status, StatusCode::OK);
    assert_eq!(ok_body["broadcast"], true);
    assert_eq!(ok_body["frame_count"].as_u64(), Some(4));
    assert_eq!(ok_body["duration_ms"].as_u64(), Some(80));
    assert!(ok_body["receivers"].as_u64().unwrap_or(0) >= 1);

    let received = lip_rx.try_recv().expect("lip_sync broadcast");
    assert_eq!(received.frame_ms, 20);
    assert_eq!(received.source, "studio_test");
    assert_eq!(received.frames.len(), 4);

    // Read first 2 SSE frames (snapshot + lip_sync) from the live response body.
    let mut body_stream = sse_resp.into_body().into_data_stream();
    let mut collected = String::new();
    for _ in 0..4 {
        let chunk = tokio::time::timeout(std::time::Duration::from_secs(2), body_stream.next())
            .await
            .expect("sse timeout")
            .expect("sse chunk")
            .expect("chunk bytes");
        collected.push_str(&String::from_utf8_lossy(&chunk));
        if collected.contains("event: lip_sync") {
            break;
        }
    }
    assert!(collected.contains("event: snapshot"));
    assert!(collected.contains("event: lip_sync"));
    assert!(collected.contains("\"studio_test\""));
}

#[tokio::test]
async fn tracking_ws_relay_status_and_publisher_disconnect_reset() {
    let transport = test_transport();
    let router = transport.router();

    // Unauthenticated HTTP endpoints are rejected.
    let (s_unauth, _) = send_json(&router, Method::GET, "/api/tracking/status", None, None).await;
    assert_eq!(s_unauth, StatusCode::UNAUTHORIZED);
    let (s_unauth_post, _) = send_json(
        &router,
        Method::POST,
        "/api/tracking/frame",
        None,
        Some(json!({ "active": true })),
    )
    .await;
    assert_eq!(s_unauth_post, StatusCode::UNAUTHORIZED);

    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))
        .await
        .expect("bind");
    let addr = listener.local_addr().expect("local_addr");
    let (stop_tx, stop_rx) = oneshot::channel::<()>();

    let server_task = tokio::spawn(async move {
        let _ = transport
            .serve(listener, async move {
                let _ = stop_rx.await;
            })
            .await;
    });

    // Unauthenticated WS upgrade is rejected.
    let bad_ws = connect_async(format!("ws://{addr}/ws/tracking")).await;
    assert!(bad_ws.is_err());

    let sub_url = format!("ws://{addr}/ws/tracking?role=subscriber&token=test-secret");
    let pub_url = format!("ws://{addr}/ws/tracking?role=publisher&token=test-secret");

    let (mut sub_ws, _) = connect_async(&sub_url).await.expect("connect sub");
    let (mut pub_ws, _) = connect_async(&pub_url).await.expect("connect pub");
    tokio::time::sleep(std::time::Duration::from_millis(40)).await;

    pub_ws
        .send(Message::Text(
            json!({
                "active": true,
                "ts": 123456,
                "source": "webcam_mediapipe",
                "head": { "yaw": 1.8, "pitch": -0.25, "roll": 0.15, "x": 0.1, "y": -0.1 },
                "eyes": { "blinkLeft": 0.9, "blinkRight": 0.05, "gazeX": 0.2, "gazeY": -0.1 },
                "mouth": { "open": 0.72, "aa": 0.68, "ih": 0.1, "ou": 0.0, "ee": 0.0, "oh": 0.1 },
                "expressions": { "smile": 0.65, "browUp": 0.2, "browDown": 0.0, "frown": 0.0 }
            })
            .to_string()
            .into(),
        ))
        .await
        .expect("send pub frame");

    let incoming = tokio::time::timeout(std::time::Duration::from_secs(2), sub_ws.next())
        .await
        .expect("sub timeout")
        .expect("sub item")
        .expect("sub msg");
    let relayed: Value = serde_json::from_str(incoming.to_text().expect("text")).expect("json");
    assert_eq!(relayed["active"], true);
    assert_eq!(relayed["source"], "webcam_mediapipe");
    assert_eq!(relayed["head"]["yaw"].as_f64(), Some(1.0));
    assert_eq!(relayed["eyes"]["blinkLeft"].as_f64(), Some(0.9));
    assert_eq!(relayed["mouth"]["open"].as_f64(), Some(0.72));

    let (status_code, status_body) = send_json(
        &router,
        Method::GET,
        "/api/tracking/status",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status_code, StatusCode::OK);
    assert_eq!(status_body["active"], true);
    assert_eq!(status_body["publisher_count"].as_u64(), Some(1));
    assert_eq!(status_body["subscriber_count"].as_u64(), Some(1));

    // Close publisher -> subscriber automatically receives inactive reset frame.
    let _ = pub_ws.close(None).await;
    drop(pub_ws);

    let reset_msg = tokio::time::timeout(std::time::Duration::from_secs(2), sub_ws.next())
        .await
        .expect("reset timeout")
        .expect("reset item")
        .expect("reset msg");
    let reset_json: Value = serde_json::from_str(reset_msg.to_text().expect("text")).expect("json");
    assert_eq!(reset_json["active"], false);

    tokio::time::sleep(std::time::Duration::from_millis(40)).await;
    let (status_code, status_after_close) = send_json(
        &router,
        Method::GET,
        "/api/tracking/status",
        Some("test-secret"),
        None,
    )
    .await;
    assert_eq!(status_code, StatusCode::OK);
    assert_eq!(status_after_close["active"], false);
    assert_eq!(status_after_close["publisher_count"].as_u64(), Some(0));

    // HTTP POST /api/tracking/frame injects and resets cleanly.
    let (inject_code, inject_body) = send_json(
        &router,
        Method::POST,
        "/api/tracking/frame",
        Some("test-secret"),
        Some(json!({
            "active": true,
            "source": "http_probe",
            "head": { "yaw": -0.5, "pitch": 0.2, "roll": 0.1 }
        })),
    )
    .await;
    assert_eq!(inject_code, StatusCode::OK);
    assert_eq!(inject_body["ok"], true);
    assert_eq!(inject_body["status"]["active"], true);

    let injected_msg = tokio::time::timeout(std::time::Duration::from_secs(2), sub_ws.next())
        .await
        .expect("inject sub timeout")
        .expect("inject sub item")
        .expect("inject sub msg");
    let injected_json: Value =
        serde_json::from_str(injected_msg.to_text().expect("text")).expect("json");
    assert_eq!(injected_json["active"], true);
    assert_eq!(injected_json["source"], "http_probe");

    let (reset_code, reset_http) = send_json(
        &router,
        Method::POST,
        "/api/tracking/frame",
        Some("test-secret"),
        Some(json!({ "active": false, "source": "http_probe" })),
    )
    .await;
    assert_eq!(reset_code, StatusCode::OK);
    assert_eq!(reset_http["status"]["active"], false);

    let _ = sub_ws.close(None).await;
    let _ = stop_tx.send(());
    let _ = server_task.await;
}

#[test]
fn go_live_accepts_studio_framing_and_preserves_legacy_defaults() {
    use yuna_transport::{osu_service::GoLiveRequest, stage_window::StageLaunchRequest};
    let legacy: GoLiveRequest = serde_json::from_value(json!({})).unwrap();
    assert_eq!(legacy.stage, StageLaunchRequest::default());
    let live: GoLiveRequest = serde_json::from_value(json!({
        "stage": {"mode": "3d", "camera": "full", "fps": 60, "bg": "chroma-green", "always_on_top": true}
    })).unwrap();
    assert_eq!(live.stage.mode, "3d");
    assert_eq!(live.stage.camera, "full");
    assert_eq!(live.stage.fps, 60);
    assert_eq!(live.stage.bg, "chroma-green");
    assert_eq!(live.stage.always_on_top, Some(true));
}

#[tokio::test]
async fn avatar_cues_and_kill_changes_reach_live_stages() {
    let transport = test_transport();
    let app = transport.clone().router();
    let post = |token, cue: &str| {
        send_json(&app, Method::POST, "/api/avatar/cue", token, Some(json!({"cue": cue})))
    };
    assert_eq!(post(None, "wink").await.0, StatusCode::UNAUTHORIZED);
    assert_eq!(post(Some("test-secret"), "other").await.0, StatusCode::UNPROCESSABLE_ENTITY);
    let req = Request::builder()
        .uri("/api/brain/mind-stream?token=test-secret")
        .body(Body::empty())
        .unwrap();
    let mut stream = app.clone().oneshot(req).await.unwrap().into_body().into_data_stream();
    macro_rules! next_event {
        () => {{
            let bytes = tokio::time::timeout(std::time::Duration::from_secs(2), stream.next())
                .await.expect("SSE timeout").unwrap().unwrap();
            String::from_utf8(bytes.to_vec()).unwrap()
        }};
    }
    assert!(next_event!().contains("event: snapshot"));
    for cue in ["smile", "wink", "surprise", "nod", "shy", "reset"] {
        let (status, body) = post(Some("test-secret"), cue).await;
        assert_eq!(status, StatusCode::OK);
        assert_eq!(body["receivers"], 1);
        let event = next_event!();
        assert!(event.contains("event: avatar_cue"));
        assert!(event.contains(&format!("data: \"{cue}\"")));
    }
    let (status, _) = send_json(
        &app,
        Method::POST,
        "/api/voice/barge-in",
        Some("test-secret"),
        None,
    ).await;
    assert_eq!(status, StatusCode::OK);
    assert!(next_event!().contains("event: stop_speech"));
    transport.mind().kill_switch().trigger("test");
    assert_eq!(post(Some("test-secret"), "nod").await.0, StatusCode::CONFLICT);
    let stopped = next_event!();
    assert!(stopped.contains("event: kill_switch"));
    assert!(stopped.contains("\"active\":true"));
    transport.mind().kill_switch().reset();
    assert!(next_event!().contains("\"active\":false"));
}
