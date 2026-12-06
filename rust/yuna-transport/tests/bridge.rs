use std::{
    net::{Ipv4Addr, SocketAddr},
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
    time::Duration,
};

use axum::{
    Router,
    body::{Body, Bytes, to_bytes},
    extract::{
        RawQuery, WebSocketUpgrade,
        ws::{CloseFrame, Message},
    },
    http::{HeaderMap, Request, StatusCode, header},
    response::IntoResponse,
    routing::{get, post},
};
use futures_util::{SinkExt, StreamExt};
use tokio::{net::TcpListener, sync::oneshot, time::timeout};
use tokio_tungstenite::{
    connect_async,
    tungstenite::{self, client::IntoClientRequest},
};
use tower::ServiceExt;
use yuna_transport::bridge::ChatBridge;

const TEST_TIMEOUT: Duration = Duration::from_secs(3);

async fn listener() -> TcpListener {
    TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap()
}

async fn upstream(app: Router) -> (SocketAddr, tokio::task::JoinHandle<()>) {
    let listener = listener().await;
    let address = listener.local_addr().unwrap();
    let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    (address, task)
}

#[tokio::test]
async fn rest_preserves_authorization_body_status_and_retry_after() {
    let calls = Arc::new(AtomicUsize::new(0));
    let count = calls.clone();
    let app = Router::new().route(
        "/api/chat",
        post(move |headers: HeaderMap, body: Bytes| {
            let count = count.clone();
            async move {
                assert_eq!(headers[header::AUTHORIZATION], "Bearer fixture");
                assert_eq!(headers[header::CONTENT_TYPE], "application/json");
                assert_eq!(body, r#"{"image":"fixture","message":"Hello"}"#);
                count.fetch_add(1, Ordering::Relaxed);
                (
                    StatusCode::TOO_MANY_REQUESTS,
                    [
                        (header::RETRY_AFTER, "9"),
                        (header::CONTENT_TYPE, "application/json"),
                    ],
                    r#"{"detail":{"error":"rate_limited"}}"#,
                )
            }
        }),
    );
    let (address, task) = upstream(app).await;
    let bridge = ChatBridge::new(address.port()).unwrap().router();
    let request = Request::post("/api/chat")
        .header(header::AUTHORIZATION, "Bearer fixture")
        .header(header::CONTENT_TYPE, "application/json")
        .body(Body::from(r#"{"image":"fixture","message":"Hello"}"#))
        .unwrap();
    let reply = timeout(TEST_TIMEOUT, bridge.clone().oneshot(request))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(reply.status(), StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(reply.headers()[header::RETRY_AFTER], "9");
    assert_eq!(
        to_bytes(reply.into_body(), 1024).await.unwrap(),
        r#"{"detail":{"error":"rate_limited"}}"#
    );

    let oversized = Request::post("/api/chat")
        .body(Body::from(vec![b'x'; 1024 * 1024 + 1]))
        .unwrap();
    let reply = timeout(TEST_TIMEOUT, bridge.oneshot(oversized))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(reply.status(), StatusCode::PAYLOAD_TOO_LARGE);
    assert_eq!(calls.load(Ordering::Relaxed), 1);
    task.abort();
}

#[tokio::test]
async fn rest_does_not_follow_an_upstream_redirect() {
    let app = Router::new()
        .route(
            "/api/chat",
            post(|| async {
                (
                    StatusCode::TEMPORARY_REDIRECT,
                    [(header::LOCATION, "/redirected")],
                )
            }),
        )
        .route("/redirected", post(|| async { StatusCode::OK }));
    let (address, task) = upstream(app).await;
    let bridge = ChatBridge::new(address.port()).unwrap().router();
    let request = Request::post("/api/chat").body(Body::from("{}")).unwrap();
    let reply = timeout(TEST_TIMEOUT, bridge.oneshot(request))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(reply.status(), StatusCode::TEMPORARY_REDIRECT);
    assert!(!reply.headers().contains_key(header::LOCATION));
    task.abort();
}

#[tokio::test]
async fn bridge_preserves_known_probe_status_and_keeps_other_paths_closed() {
    let app = Router::new()
        .route(
            "/api/health",
            get(|headers: HeaderMap| async move {
                if headers
                    .get(header::AUTHORIZATION)
                    .is_some_and(|value| value == "Bearer fixture")
                {
                    return (StatusCode::OK, "fixture health").into_response();
                }
                (
                    StatusCode::UNAUTHORIZED,
                    [(header::WWW_AUTHENTICATE, "Bearer")],
                )
                    .into_response()
            }),
        )
        .route(
            "/api/ready",
            get(|| async { (StatusCode::SERVICE_UNAVAILABLE, "fixture warming") }),
        )
        .route("/api/other", get(|| async { StatusCode::OK }));
    let (address, task) = upstream(app).await;
    let bridge = ChatBridge::new(address.port()).unwrap().router();
    for (path, token, status, body) in [
        (
            "/api/health",
            Some("Bearer fixture"),
            StatusCode::OK,
            "fixture health",
        ),
        ("/api/health", None, StatusCode::UNAUTHORIZED, ""),
        (
            "/api/ready",
            None,
            StatusCode::SERVICE_UNAVAILABLE,
            "fixture warming",
        ),
    ] {
        let mut request = Request::get(path);
        if let Some(token) = token {
            request = request.header(header::AUTHORIZATION, token);
        }
        let response = timeout(
            TEST_TIMEOUT,
            bridge.clone().oneshot(request.body(Body::empty()).unwrap()),
        )
        .await
        .unwrap()
        .unwrap();
        assert_eq!(response.status(), status);
        if status == StatusCode::UNAUTHORIZED {
            assert_eq!(response.headers()[header::WWW_AUTHENTICATE], "Bearer");
        }
        assert_eq!(to_bytes(response.into_body(), 1024).await.unwrap(), body);
    }
    let ignored = Request::get("/api/other").body(Body::empty()).unwrap();
    assert_eq!(
        bridge.oneshot(ignored).await.unwrap().status(),
        StatusCode::NOT_FOUND
    );
    task.abort();
}

#[tokio::test]
async fn android_reads_require_opt_in_and_relay_the_known_query_and_headers() {
    let routes = Router::new()
        .route(
            "/api/memory/facts",
            get(|RawQuery(query): RawQuery, headers: HeaderMap| async move {
                assert_eq!(query.as_deref(), Some("q=ch%C3%A0o%20Yuna&limit=3&q=2%2F3"));
                assert_eq!(headers[header::ORIGIN], "http://localhost");
                if headers.get(header::AUTHORIZATION).is_none() {
                    return (
                        StatusCode::UNAUTHORIZED,
                        [(header::WWW_AUTHENTICATE, "Bearer")],
                    )
                        .into_response();
                }
                assert_eq!(headers[header::AUTHORIZATION], "Bearer fixture");
                assert!(!headers.contains_key(header::COOKIE));
                (StatusCode::OK, "fixture memory").into_response()
            }),
        )
        .route(
            "/api/memory/graph",
            get(|| async { vec![b'x'; 8 * 1024 * 1024 + 1] }),
        )
        .route(
            "/api/notifications",
            get(|| async { StatusCode::IM_A_TEAPOT }),
        )
        .route(
            "/api/memory/export",
            get(|| async { StatusCode::IM_A_TEAPOT }),
        )
        .route(
            "/api/sync/conflicts",
            post(|| async { StatusCode::IM_A_TEAPOT }),
        );
    let (address, task) = upstream(routes).await;
    let bridge = ChatBridge::new(address.port()).unwrap();
    let query = "/api/memory/facts?q=ch%C3%A0o%20Yuna&limit=3&q=2%2F3";
    let request = || Request::get(query).header(header::ORIGIN, "http://localhost");

    let default = bridge
        .router()
        .oneshot(request().body(Body::empty()).unwrap())
        .await
        .unwrap();
    assert_eq!(default.status(), StatusCode::NOT_FOUND);
    let app = bridge.with_android_reads().router();
    let denied = app
        .clone()
        .oneshot(request().body(Body::empty()).unwrap())
        .await
        .unwrap();
    assert_eq!(denied.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(denied.headers()[header::WWW_AUTHENTICATE], "Bearer");
    let request = request()
        .header(header::AUTHORIZATION, "Bearer fixture")
        .header(header::COOKIE, "fixture=sensitive")
        .body(Body::empty())
        .unwrap();
    let reply = app.clone().oneshot(request).await.unwrap();
    assert_eq!(reply.status(), StatusCode::OK);
    assert_eq!(reply.headers()[header::CACHE_CONTROL], "no-store");
    assert_eq!(
        to_bytes(reply.into_body(), 1024).await.unwrap(),
        "fixture memory"
    );
    for (method, path, expected) in [
        ("GET", "/api/memory/graph", StatusCode::BAD_GATEWAY),
        ("GET", "/api/notifications", StatusCode::NOT_FOUND),
        ("GET", "/api/memory/export", StatusCode::NOT_FOUND),
        (
            "POST",
            "/api/sync/conflicts",
            StatusCode::METHOD_NOT_ALLOWED,
        ),
    ] {
        let req = Request::builder()
            .method(method)
            .uri(path)
            .body(Body::empty())
            .unwrap();
        assert_eq!(app.clone().oneshot(req).await.unwrap().status(), expected);
    }
    let too_long = Request::get(format!("/api/memory/facts?q={}", "x".repeat(8192)))
        .body(Body::empty())
        .unwrap();
    assert_eq!(
        app.oneshot(too_long).await.unwrap().status(),
        StatusCode::URI_TOO_LONG
    );
    task.abort();
}

#[tokio::test]
async fn websocket_relays_bidirectional_control_and_upstream_close() {
    let app = Router::new().route(
        "/api/chat/stream",
        get(
            |RawQuery(query): RawQuery, headers: HeaderMap, ws: WebSocketUpgrade| async move {
                assert_eq!(headers[header::AUTHORIZATION], "Bearer fixture");
                assert_eq!(query.as_deref(), Some("session_id=demo%20id"));
                ws.on_upgrade(|mut ws| async move {
                    let input = ws.recv().await.unwrap().unwrap();
                    assert_eq!(input.to_text().unwrap(), r#"{"message":"hello"}"#);
                    ws.send(Message::Text(
                        r#"{"type":"tool_consent_request","request_id":"id"}"#.into(),
                    ))
                    .await
                    .unwrap();
                    let control = ws.recv().await.unwrap().unwrap();
                    assert_eq!(
                        control.to_text().unwrap(),
                        r#"{"type":"tool_consent_response","request_id":"id","approved":false}"#
                    );
                    ws.send(Message::Text(r#"{"type":"complete"}"#.into()))
                        .await
                        .unwrap();
                    ws.send(Message::Close(Some(CloseFrame {
                        code: 1000,
                        reason: "fixture done".into(),
                    })))
                    .await
                    .unwrap();
                })
                .into_response()
            },
        ),
    );
    let (address, upstream_task) = upstream(app).await;
    let listener = listener().await;
    let front_port = listener.local_addr().unwrap().port();
    let (stop, stopped) = oneshot::channel();
    let bridge = ChatBridge::new(address.port()).unwrap();
    let task = tokio::spawn(bridge.serve(listener, async {
        stopped.await.ok();
    }));

    timeout(TEST_TIMEOUT, async {
        let mut request =
            format!("ws://127.0.0.1:{front_port}/api/chat/stream?session_id=demo%20id")
                .into_client_request()
                .unwrap();
        request
            .headers_mut()
            .insert(header::AUTHORIZATION, "Bearer fixture".parse().unwrap());
        let (mut ws, _) = connect_async(request).await.unwrap();
        ws.send(tungstenite::Message::Text(r#"{"message":"hello"}"#.into()))
            .await
            .unwrap();
        let frame = ws.next().await.unwrap().unwrap();
        assert!(frame.to_text().unwrap().contains("tool_consent_request"));
        ws.send(tungstenite::Message::Text(
            r#"{"type":"tool_consent_response","request_id":"id","approved":false}"#.into(),
        ))
        .await
        .unwrap();
        assert_eq!(
            ws.next().await.unwrap().unwrap().to_text().unwrap(),
            r#"{"type":"complete"}"#
        );
        let tungstenite::Message::Close(Some(frame)) = ws.next().await.unwrap().unwrap() else {
            panic!("missing close frame");
        };
        assert_eq!(u16::from(frame.code), 1000);
        assert_eq!(frame.reason.as_str(), "fixture done");
        stop.send(()).unwrap();
        task.await.unwrap().unwrap();
    })
    .await
    .unwrap();
    upstream_task.abort();
}

#[tokio::test]
async fn client_close_is_forwarded_to_upstream() {
    let (reported, mut closed) = tokio::sync::mpsc::channel(1);
    let app = Router::new().route(
        "/api/chat/stream",
        get(move |ws: WebSocketUpgrade| {
            let reported = reported.clone();
            async move {
                ws.on_upgrade(move |mut ws| async move {
                    let received = ws.recv().await.unwrap().unwrap();
                    if let Message::Close(Some(frame)) = received {
                        reported.send(frame.code).await.unwrap();
                    }
                })
            }
        }),
    );
    let (address, upstream_task) = upstream(app).await;
    let listener = listener().await;
    let front_port = listener.local_addr().unwrap().port();
    let (stop, stopped) = oneshot::channel();
    let bridge = ChatBridge::new(address.port()).unwrap();
    let task = tokio::spawn(bridge.serve(listener, async {
        stopped.await.ok();
    }));

    timeout(TEST_TIMEOUT, async {
        let (mut ws, _) = connect_async(format!("ws://127.0.0.1:{front_port}/api/chat/stream"))
            .await
            .unwrap();
        ws.close(Some(tungstenite::protocol::CloseFrame {
            code: tungstenite::protocol::frame::coding::CloseCode::Away,
            reason: "client done".into(),
        }))
        .await
        .unwrap();
        assert_eq!(closed.recv().await.unwrap(), 1001);
        stop.send(()).unwrap();
        task.await.unwrap().unwrap();
    })
    .await
    .unwrap();
    upstream_task.abort();
}
