use std::{
    net::Ipv4Addr,
    sync::{Arc, Mutex},
};

use axum::{
    Json, Router,
    body::{Body, to_bytes},
    http::{Request, StatusCode, header},
    routing::{get, post},
};
use serde_json::{Value, json};
use tokio::net::TcpListener;
use tower::ServiceExt;
use yuna_brain::{
    composer::BrainConfig,
    mood::Mood,
    persona::PersonaConfig,
};
use yuna_transport::{
    AppConfig, Transport,
    brain_runtime::NativeBrain,
    bridge::ChatBridge,
    local_provider::LocalProvider,
};

#[tokio::test]
async fn unified_native_brain_and_hybrid_android_bridge() {
    let seen_prompts: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let captured = seen_prompts.clone();
    let model_app = Router::new().route(
        "/v1/chat/completions",
        post(move |Json(body): Json<Value>| {
            let captured = captured.clone();
            async move {
                let sys = body["messages"][0]["content"]
                    .as_str()
                    .unwrap_or("")
                    .to_owned();
                captured.lock().unwrap().push(sys);
                // Intentionally emit corporate filler + coarse pronouns + emoji spam
                // to prove native style() -> validate() cleans the reply end-to-end.
                let reply = "Certainly! Tao thấy mày làm tốt lắm 💀 😭 😂. I hope this helps!";
                (
                    [(header::CONTENT_TYPE, "text/event-stream")],
                    format!(
                        "data: {}\n\ndata: [DONE]\n\n",
                        json!({"choices": [{"delta": {"content": reply}}]})
                    ),
                )
            }
        }),
    );
    let model_listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let model_port = model_listener.local_addr().unwrap().port();
    let model_task = tokio::spawn(async move { axum::serve(model_listener, model_app).await.unwrap() });

    let upstream_app = Router::new().route(
        "/api/settings",
        get(|| async { Json(json!({"source": "python-fastapi", "ok": true})) }),
    );
    let upstream_listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let upstream_port = upstream_listener.local_addr().unwrap().port();
    let upstream_task =
        tokio::spawn(async move { axum::serve(upstream_listener, upstream_app).await.unwrap() });

    let mut brain_cfg = BrainConfig::full_native();
    brain_cfg.enable_time = false;
    brain_cfg.persona = PersonaConfig {
        enabled: true,
        default_style: Some("cau_to".into()),
        brainrot_ceiling: Some(0.0),
        humor_ceiling: Some(0.5),
    };
    let brain = Arc::new(NativeBrain::new(
        brain_cfg,
        Some(Arc::from("===== SYSTEM =====\nStatic rules")),
        Mood::Neutral,
    ));
    let provider = Arc::new(LocalProvider::new(model_port, "fixture-qwen".into()).unwrap());
    let bridge = ChatBridge::new(upstream_port).unwrap().with_android_reads();
    let transport = Transport::new(
        AppConfig {
            auth_token: Some("secret-token".into()),
            retain_history: true,
            ..AppConfig::default()
        },
        provider,
    )
    .with_brain(brain)
    .with_hybrid_bridge(bridge);
    let router = transport.router();

    // 1. Update mood via native Rust endpoint
    let mood_resp = router
        .clone()
        .oneshot(
            Request::post("/api/brain/mood")
                .header(header::AUTHORIZATION, "Bearer secret-token")
                .header(header::CONTENT_TYPE, "application/json")
                .body(Body::from(r#"{"mood":"curious","reason":"unit test"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(mood_resp.status(), StatusCode::OK);
    let mood_json: Value =
        serde_json::from_slice(&to_bytes(mood_resp.into_body(), 4096).await.unwrap()).unwrap();
    assert_eq!(mood_json["mood"], "curious");
    assert_eq!(mood_json["changed"], true);

    // 2. Native chat turn with configured cau_to default, curious mood, current app, and reply validation
    let chat_resp = router
        .clone()
        .oneshot(
            Request::post("/api/chat")
                .header(header::AUTHORIZATION, "Bearer secret-token")
                .header(header::CONTENT_TYPE, "application/json")
                .body(Body::from(
                    json!({
                        "message": "hello",
                        "session_id": "s1",
                        "context": {"app": {"label": "VS Code", "package": "com.vscode"}}
                    })
                    .to_string(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(chat_resp.status(), StatusCode::OK);
    let chat_json: Value =
        serde_json::from_slice(&to_bytes(chat_resp.into_body(), 4096).await.unwrap()).unwrap();
    // Filler stripped ("Certainly!", "I hope this helps!"), Tao->Tớ, mày->cậu, emoji run collapsed
    assert_eq!(chat_json["reply"], "Tớ thấy cậu làm tốt lắm 💀.");

    let prompt = seen_prompts.lock().unwrap()[0].clone();
    assert!(prompt.contains("===== SYSTEM ====="));
    assert!(prompt.contains("===== PERSONA ====="));
    assert!(prompt.contains(r#"call yourself "tớ" and him "cậu""#));
    assert!(prompt.contains("brainrot 0/5"));
    assert!(prompt.contains("humour 0.50"));
    assert!(prompt.contains("===== CURRENT APP ====="));
    assert!(prompt.contains("Application: VS Code"));
    assert!(prompt.contains("===== RESPONSE STYLE ====="));
    assert!(prompt.contains("She is curious right now"));

    // 3. Hybrid Android route still reaches FastAPI upstream on the same listener
    let settings_resp = router
        .clone()
        .oneshot(
            Request::get("/api/settings")
                .header(header::AUTHORIZATION, "Bearer secret-token")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(settings_resp.status(), StatusCode::OK);
    let settings_json: Value =
        serde_json::from_slice(&to_bytes(settings_resp.into_body(), 4096).await.unwrap()).unwrap();
    assert_eq!(settings_json["source"], "python-fastapi");

    // 4. Runtime ownership diagnostics endpoint reports rust-hybrid
    let rt_resp = router
        .oneshot(
            Request::get("/api/brain/runtime")
                .header(header::AUTHORIZATION, "Bearer secret-token")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(rt_resp.status(), StatusCode::OK);
    let rt_json: Value =
        serde_json::from_slice(&to_bytes(rt_resp.into_body(), 4096).await.unwrap()).unwrap();
    assert_eq!(rt_json["runtime"], "rust-hybrid");
    assert_eq!(rt_json["brain"]["enabled"], true);
    assert_eq!(rt_json["ownership"]["python_bridged_port"], upstream_port);

    model_task.abort();
    upstream_task.abort();
}
