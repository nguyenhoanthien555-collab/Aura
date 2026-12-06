use std::{convert::Infallible, net::Ipv4Addr, sync::Arc, time::Duration};

use axum::{
    Json, Router,
    body::{Body, Bytes, to_bytes},
    http::{Request, StatusCode, header},
    response::{IntoResponse, Response},
    routing::post,
};
use futures_util::StreamExt;
use serde_json::{Value, json};
use tokio::{net::TcpListener, time::timeout};
use tower::ServiceExt;
use yuna_transport::{
    AppConfig, Provider, ProviderFailure, Transport, Turn, local_provider::LocalProvider,
};

async fn probe(app: &Router, path: &str, auth: Option<&str>) -> (StatusCode, Value) {
    let mut request = Request::builder().uri(path);
    if let Some(auth) = auth {
        request = request.header(header::AUTHORIZATION, auth);
    }
    let response = app
        .clone()
        .oneshot(request.body(Body::empty()).unwrap())
        .await
        .unwrap();
    let status = response.status();
    let bytes = to_bytes(response.into_body(), 4096).await.unwrap();
    (status, serde_json::from_slice(&bytes).unwrap())
}

#[tokio::test]
async fn native_health_authenticates_and_readiness_follows_local_provider_health() {
    use std::sync::atomic::{AtomicBool, Ordering};

    let primary_healthy = Arc::new(AtomicBool::new(false));
    let upstream_status = Arc::clone(&primary_healthy);
    let primary = Router::new().route(
        "/health",
        axum::routing::get(move || {
            let status = Arc::clone(&upstream_status);
            async move {
                if status.load(Ordering::Relaxed) {
                    StatusCode::OK
                } else {
                    StatusCode::SERVICE_UNAVAILABLE
                }
            }
        }),
    );
    let (provider, model) = provider_with_vision(primary, true).await;
    let transport = Transport::new(
        AppConfig {
            auth_token: Some("fixture-token".into()),
            ..AppConfig::default()
        },
        provider.clone(),
    );
    let app = transport.router();
    assert_eq!(
        probe(&app, "/api/health", None).await.0,
        StatusCode::UNAUTHORIZED
    );
    let (code, health) = probe(&app, "/api/health", Some("Bearer fixture-token")).await;
    assert_eq!(code, StatusCode::OK);
    assert_eq!(health["status"], "healthy");
    assert_eq!(health["runtime"]["vision"], "enabled");
    assert!(health["uptime_seconds"].as_f64().unwrap() >= 0.0);
    let (status, ready) = probe(&app, "/api/ready", None).await;
    assert_eq!(status, StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(
        ready,
        json!({"ready": false, "llm_provider": "unknown", "problems": ["language model provider unavailable"]})
    );

    let fallback = Router::new().route("/health", axum::routing::get(|| async { StatusCode::OK }));
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let fallback_model =
        tokio::spawn(async move { axum::serve(listener, fallback).await.unwrap() });
    let fallback = Arc::new(
        provider
            .secondary(port, "fixture-secret-model-name".into())
            .unwrap(),
    );
    let app = transport.with_fallback(fallback).router();
    let (status, ready) = probe(&app, "/api/ready", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(
        ready,
        json!({"ready": true, "llm_provider": "local-openai-fallback", "problems": []})
    );
    primary_healthy.store(true, Ordering::Relaxed);
    let (status, ready) = probe(&app, "/api/ready", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(ready["llm_provider"], "local-openai");
    model.abort();
    fallback_model.abort();
}

async fn provider(app: Router) -> (Arc<LocalProvider>, tokio::task::JoinHandle<()>) {
    provider_with_vision(app, false).await
}

async fn provider_with_vision(
    app: Router,
    vision: bool,
) -> (Arc<LocalProvider>, tokio::task::JoinHandle<()>) {
    provider_with(app, |provider| provider.with_vision(vision)).await
}

async fn provider_with(
    app: Router,
    configure: impl FnOnce(LocalProvider) -> LocalProvider,
) -> (Arc<LocalProvider>, tokio::task::JoinHandle<()>) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    (
        Arc::new(configure(
            LocalProvider::new(port, "fixture-model".into()).unwrap(),
        )),
        task,
    )
}

#[tokio::test]
async fn warming_uses_static_identity_without_history_and_only_one_output_token() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|Json(body): Json<Value>| async move {
            assert_eq!(body["cache_prompt"], true);
            assert_eq!(body["max_tokens"], 1);
            assert_eq!(
                body["messages"],
                json!([
                    {"role": "system", "content": "static identity"},
                    {"role": "user", "content": "Reply with one word."}
                ])
            );
            event_stream(vec![Bytes::from_static(b"data: [DONE]\n\n")])
        }),
    );
    let prompt = std::env::temp_dir().join(format!("yuna-warm-prefix-{}.md", uuid::Uuid::new_v4()));
    std::fs::write(&prompt, "static identity").unwrap();
    let (provider, server) = provider_with(app, |provider| {
        provider.with_system_prompt_file(&prompt).unwrap()
    })
    .await;
    std::fs::remove_file(prompt).unwrap();
    provider.warm_prefix().await.unwrap();
    server.abort();
}

#[tokio::test]
async fn explicit_prompt_cache_changes_only_the_local_request_flag() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|Json(body): Json<Value>| async move {
            let marker = match body.get("cache_prompt").and_then(Value::as_bool) {
                Some(true) => "enabled",
                Some(false) => "disabled",
                None => "default",
            };
            assert_eq!(
                body["messages"][0],
                json!({"role": "user", "content": "hello"})
            );
            let frame = format!(
                "data: {}\n\ndata: [DONE]\n\n",
                json!({"choices": [{"delta": {"content": marker}}]})
            );
            event_stream(vec![Bytes::from(frame)])
        }),
    );
    for (flag, expected) in [
        (Some(true), "enabled"),
        (Some(false), "disabled"),
        (None, "default"),
    ] {
        let (provider, server) =
            provider_with(app.clone(), |provider| provider.with_prompt_cache(flag)).await;
        let mut request = turn();
        request.text = "hello".into();
        let mut response = provider.stream(request);
        assert_eq!(response.next().await.unwrap().unwrap(), expected);
        assert!(response.next().await.is_none());
        server.abort();
    }
}

#[tokio::test]
async fn text_budget_retains_complete_recent_history_and_rejects_oversized_input() {
    use yuna_transport::ChatExchange;

    let app = Router::new()
        .route(
            "/apply-template",
            post(|Json(body): Json<Value>| async move {
                assert_eq!(
                    body["messages"][0],
                    json!({"role": "system", "content": "Yuna identity"})
                );
                let rendered = body["messages"].to_string();
                Json(json!({"prompt": rendered}))
            }),
        )
        .route(
            "/tokenize",
            post(|Json(body): Json<Value>| async move {
                assert_eq!(body["parse_special"], true);
                assert_eq!(body["add_special"], true);
                let prompt = body["content"].as_str().unwrap();
                let count = if prompt.contains("oversized") || prompt.contains("old question") {
                    129
                } else {
                    128
                };
                Json(json!({"tokens": vec![0; count]}))
            }),
        )
        .route(
            "/v1/chat/completions",
            post(|Json(body): Json<Value>| async move {
                assert_eq!(body["max_tokens"], 128);
                assert_eq!(
                    body["messages"],
                    json!([
                        {"role": "system", "content": "Yuna identity"},
                        {"role": "user", "content": "recent question"},
                        {"role": "assistant", "content": "recent answer"},
                        {"role": "user", "content": "new question"},
                    ])
                );
                event_stream(vec![Bytes::from_static(
                    b"data: {\"choices\":[{\"delta\":{\"content\":\"fits\"}}]}\n\ndata: [DONE]\n\n",
                )])
            }),
        );
    let prompt = std::env::temp_dir().join(format!("yuna-test-prompt-{}.md", uuid::Uuid::new_v4()));
    std::fs::write(&prompt, "Yuna identity").unwrap();
    let (provider, task) = provider_with(app, |provider| {
        provider
            .with_system_prompt_file(&prompt)
            .unwrap()
            .with_context_window(256)
            .unwrap()
    })
    .await;
    std::fs::remove_file(&prompt).unwrap();
    let mut request = turn();
    request.text = "new question".into();
    request.history = vec![
        ChatExchange {
            user: "old question".into(),
            assistant: "old answer".into(),
        },
        ChatExchange {
            user: "recent question".into(),
            assistant: "recent answer".into(),
        },
    ];
    let mut stream = provider.stream(request);
    assert_eq!(stream.next().await.unwrap().unwrap(), "fits");
    assert!(stream.next().await.is_none());

    let mut oversized = turn();
    oversized.text = "oversized".into();
    let mut stream = provider.stream(oversized);
    assert!(matches!(
        stream.next().await,
        Some(Err(ProviderFailure::ContextLimit))
    ));
    assert!(stream.next().await.is_none());
    task.abort();
}

#[tokio::test]
async fn direct_count_uses_one_endpoint_and_falls_back_only_when_unsupported() {
    use std::sync::atomic::{AtomicUsize, Ordering};

    for (question, expected_calls, expected) in [
        ("supported", [1, 0, 0, 1], Ok("fits")),
        ("unsupported", [1, 1, 1, 1], Ok("fits")),
        (
            "too large",
            [1, 0, 0, 0],
            Err(ProviderFailure::ContextLimit),
        ),
        (
            "bad counter",
            [1, 0, 0, 0],
            Err(ProviderFailure::Unavailable),
        ),
    ] {
        let count = Arc::new([const { AtomicUsize::new(0) }; 4]);
        let app = Router::new()
            .route("/v1/chat/completions/input_tokens", post({
                let count = count.clone();
                move |Json(body): Json<Value>| async move {
                    count[0].fetch_add(1, Ordering::Relaxed);
                    assert_eq!(body["max_tokens"], 128);
                    assert_eq!(body["messages"], json!([{"role": "user", "content": question}]));
                    match question {
                        "supported" => Json(json!({"input_tokens": 128})).into_response(),
                        "unsupported" => StatusCode::NOT_FOUND.into_response(),
                        "too large" => Json(json!({"input_tokens": 129})).into_response(),
                        _ => Json(json!({"input_tokens": "invalid"})).into_response(),
                    }
                }
            }))
            .route("/apply-template", post({
                let count = count.clone();
                move || async move {
                    count[1].fetch_add(1, Ordering::Relaxed);
                    Json(json!({"prompt": "rendered"}))
                }
            }))
            .route("/tokenize", post({
                let count = count.clone();
                move |Json(body): Json<Value>| async move {
                    count[2].fetch_add(1, Ordering::Relaxed);
                    assert_eq!(body["content"], "rendered");
                    Json(json!({"tokens": [1]}))
                }
            }))
            .route("/v1/chat/completions", post({
                let count = count.clone();
                move || async move {
                    count[3].fetch_add(1, Ordering::Relaxed);
                    event_stream(vec![Bytes::from_static(b"data: {\"choices\":[{\"delta\":{\"content\":\"fits\"}}]}\n\ndata: [DONE]\n\n")])
                }
            }));
        let (provider, server) = provider_with(app, |provider| {
            provider
                .with_context_window(256)
                .unwrap()
                .with_direct_token_count()
        })
        .await;
        let mut request = turn();
        request.text = question.into();
        let mut response = provider.stream(request);
        match expected {
            Ok(reply) => assert_eq!(response.next().await.unwrap().unwrap(), reply),
            Err(error) => assert_eq!(
                std::mem::discriminant(&response.next().await.unwrap().unwrap_err()),
                std::mem::discriminant(&error),
            ),
        }
        assert!(response.next().await.is_none());
        for (calls, expected) in count.iter().zip(expected_calls) {
            assert_eq!(calls.load(Ordering::Relaxed), expected);
        }
        server.abort();
    }
}

#[tokio::test]
async fn enabled_vision_sends_only_valid_inline_images_to_the_model() {
    const PNG: &str = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aUrkAAAAASUVORK5CYII=";
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|Json(body): Json<Value>| async move {
            assert_eq!(body["messages"][0], json!({
                "role": "user",
                "content": [
                    {"type": "text", "text": "Look"},
                    {"type": "image_url", "image_url": {"url": format!("data:image/png;base64,{PNG}")}},
                ],
            }));
            event_stream(vec![Bytes::from_static(
                b"data: {\"choices\":[{\"delta\":{\"content\":\"pixel\"}}]}\n\ndata: [DONE]\n\n",
            )])
        }),
    );
    let (provider, task) = provider_with_vision(app, true).await;
    let router = Transport::new(AppConfig::default(), provider).router();
    for (image, mime, expected) in [
        (PNG, "image/png", StatusCode::OK),
        (PNG, "image/jpeg", StatusCode::UNPROCESSABLE_ENTITY),
        ("invalid", "image/png", StatusCode::UNPROCESSABLE_ENTITY),
        (
            "https://example.invalid/image.png",
            "image/png",
            StatusCode::UNPROCESSABLE_ENTITY,
        ),
    ] {
        let request = Request::post("/api/chat")
            .header(header::CONTENT_TYPE, "application/json")
            .body(Body::from(
                json!({"message": "Look", "image": image, "image_mime": mime}).to_string(),
            ))
            .unwrap();
        let response = router.clone().oneshot(request).await.unwrap();
        assert_eq!(response.status(), expected);
        let bytes = to_bytes(response.into_body(), 4096).await.unwrap();
        let body: Value = serde_json::from_slice(&bytes).unwrap();
        if expected == StatusCode::OK {
            assert_eq!(body["reply"], "pixel");
        } else {
            assert_eq!(body["detail"]["error"], "invalid_image");
        }
    }
    task.abort();
}

fn turn() -> Turn {
    Turn {
        text: "Chào".into(),
        session_id: "session".into(),
        message_id: "message".into(),
        request_id: "request".into(),
        conversation_id: "session".into(),
        persona_version: String::new(),
        context: Default::default(),
        history: Vec::new(),
        system_prompt_override: None,
    }
}

fn event_stream(chunks: Vec<Bytes>) -> Response {
    Response::builder()
        .header(header::CONTENT_TYPE, "text/event-stream; charset=utf-8")
        .body(Body::from_stream(futures_util::stream::iter(
            chunks.into_iter().map(Ok::<_, Infallible>),
        )))
        .unwrap()
}

#[tokio::test]
async fn reads_fragmented_crlf_events_and_utf8() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|Json(body): Json<Value>| async move {
            assert_eq!(
                body,
                json!({
                    "model": "fixture-model", "stream": true, "temperature": 0, "max_tokens": 128,
                    "messages": [{"role": "user", "content": "Chào"}]
                })
            );
            let sse = concat!(
                ": keepalive\r\n\r\n",
                "data: {\"choices\":[{\"delta\":{\"role\":\"assistant\"}}]}\r\n\r\n",
                "data: {\"choices\":[{\"delta\":{\"content\":\"Chào 👋\"}}]}\r\n\r\n",
                "data: {\"choices\":[\r\n",
                "data: {\"delta\":{\"content\":\" cậu.\"},\"finish_reason\":\"stop\"}]}\r\n\r\n",
                "data: {\"choices\":[],\"timings\":{\"cache_n\":12,\"prompt_n\":4,\"prompt_ms\":0.5,\"predicted_n\":2,\"predicted_ms\":1.5}}\r\n\r\n",
                "data: {\"choices\":[],\"timings\":{\"unsupported_format\":true}}\r\n\r\n",
                "data: [DONE]\r\n\r\n",
            );
            event_stream(
                sse.as_bytes()
                    .chunks(3)
                    .map(Bytes::copy_from_slice)
                    .collect(),
            )
        }),
    );
    let (provider, task) = provider(app).await;
    let mut stream = provider.stream(turn());
    assert_eq!(
        timeout(Duration::from_secs(3), stream.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap(),
        "Chào 👋"
    );
    assert_eq!(stream.next().await.unwrap().unwrap(), " cậu.");
    assert!(stream.next().await.is_none());
    assert_eq!(provider.identity().model, "fixture-model");
    task.abort();
}

#[tokio::test]
async fn premature_eof_cannot_be_returned_as_complete() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|| async {
            event_stream(vec![Bytes::from_static(
                b"data: {\"choices\":[{\"delta\":{\"content\":\"partial\"}}]}\n\n",
            )])
        }),
    );
    let (provider, task) = provider(app).await;
    let router = Transport::new(AppConfig::default(), provider).router();
    let request = Request::post("/api/chat")
        .header(header::CONTENT_TYPE, "application/json")
        .body(Body::from(r#"{"message":"Chào"}"#))
        .unwrap();
    let response = timeout(Duration::from_secs(3), router.oneshot(request))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    let body = to_bytes(response.into_body(), 4096).await.unwrap();
    let json: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(json["detail"]["error"], "provider_unavailable");
    assert!(!String::from_utf8_lossy(&body).contains("partial"));
    task.abort();
}

#[tokio::test]
async fn unsupported_vision_never_reaches_model_and_tool_frames_fail_closed() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|| async {
            event_stream(vec![Bytes::from_static(
                b"data: {\"choices\":[{\"delta\":{\"tool_calls\":[{}]}}]}\n\ndata: [DONE]\n\n",
            )])
        }),
    );
    let (provider, task) = provider(app).await;
    let mut image_turn = turn();
    image_turn
        .context
        .insert("image".into(), "image-fixture".into());
    let mut image = provider.stream(image_turn);
    assert!(matches!(
        image.next().await,
        Some(Err(ProviderFailure::Unsupported))
    ));
    let mut tools = provider.stream(turn());
    assert!(matches!(
        tools.next().await,
        Some(Err(ProviderFailure::Unsupported))
    ));
    assert!(tools.next().await.is_none());
    task.abort();
}

#[tokio::test]
async fn rejects_non_sse_and_bounds_wire_bytes() {
    for app in [
        Router::new().route(
            "/v1/chat/completions",
            post(|| async { "not event stream" }),
        ),
        Router::new().route(
            "/v1/chat/completions",
            post(|| async { event_stream(vec![Bytes::from(vec![b'x'; 1024 * 1024 + 1])]) }),
        ),
    ] {
        let (provider, task) = provider(app).await;
        let mut stream = provider.stream(turn());
        assert!(matches!(
            timeout(Duration::from_secs(3), stream.next())
                .await
                .unwrap(),
            Some(Err(ProviderFailure::Unavailable)),
        ));
        task.abort();
    }
}

#[tokio::test]
async fn context_limit_has_a_stable_error_without_upstream_diagnostics() {
    let app = Router::new().route(
        "/v1/chat/completions",
        post(|| async {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({"error": {
                    "type": "exceed_context_size_error",
                    "message": "upstream internal diagnostic",
                    "n_prompt_tokens": 6417,
                    "n_ctx": 4096
                }})),
            )
        }),
    );
    let (provider, task) = provider(app).await;
    let router = Transport::new(AppConfig::default(), provider).router();
    let request = Request::post("/api/chat")
        .header(header::CONTENT_TYPE, "application/json")
        .body(Body::from(r#"{"message":"Chào"}"#))
        .unwrap();
    let response = timeout(Duration::from_secs(3), router.oneshot(request))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    let body = to_bytes(response.into_body(), 4096).await.unwrap();
    let json: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(json["detail"]["error"], "context_length_exceeded");
    assert!(!String::from_utf8_lossy(&body).contains("upstream internal diagnostic"));
    task.abort();
}

#[tokio::test]
async fn interrupting_websocket_cancels_the_upstream_sse_body() {
    use futures_util::SinkExt;
    use tokio::sync::{Notify, oneshot};
    use tokio_tungstenite::{connect_async, tungstenite::Message};

    struct BodyGuard(Arc<Notify>);
    impl Drop for BodyGuard {
        fn drop(&mut self) {
            self.0.notify_one();
        }
    }

    let dropped = Arc::new(Notify::new());
    let signal = dropped.clone();
    let app = Router::new().route(
        "/v1/chat/completions",
        post(move || {
            let guard = BodyGuard(signal.clone());
            async move {
                let stream = async_stream::stream! {
                    let _guard = guard;
                    yield Ok::<_, Infallible>(Bytes::from_static(
                        b"data: {\"choices\":[{\"delta\":{\"content\":\"first\"}}]}\n\n",
                    ));
                    std::future::pending::<()>().await;
                };
                Response::builder()
                    .header(header::CONTENT_TYPE, "text/event-stream")
                    .body(Body::from_stream(stream))
                    .unwrap()
            }
        }),
    );
    let (provider, upstream_task) = provider(app).await;
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (stop, stopped) = oneshot::channel();
    let front_task = tokio::spawn(Transport::new(AppConfig::default(), provider).serve(
        listener,
        async {
            stopped.await.ok();
        },
    ));

    timeout(Duration::from_secs(3), async {
        let (mut socket, _) = connect_async(format!("ws://127.0.0.1:{port}/api/chat/stream"))
            .await
            .unwrap();
        socket
            .send(Message::Text(r#"{"message":"start"}"#.into()))
            .await
            .unwrap();
        for expected in ["started", "chunk"] {
            let message = socket.next().await.unwrap().unwrap();
            let frame: Value = serde_json::from_str(message.to_text().unwrap()).unwrap();
            assert_eq!(frame["type"], expected);
        }
        socket
            .send(Message::Text(r#"{"type":"interrupt"}"#.into()))
            .await
            .unwrap();
        let message = socket.next().await.unwrap().unwrap();
        let frame: Value = serde_json::from_str(message.to_text().unwrap()).unwrap();
        assert_eq!(frame["type"], "interrupted");
        dropped.notified().await;
        stop.send(()).unwrap();
        front_task.await.unwrap().unwrap();
    })
    .await
    .unwrap();
    upstream_task.abort();
}
