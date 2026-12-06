use std::{
    net::{Ipv4Addr, SocketAddr},
    pin::Pin,
    sync::Arc,
    task::{Context, Poll},
    time::Duration,
};

use axum::{
    Router,
    body::{Body, to_bytes},
    http::{Request, StatusCode, header},
    response::Response,
};
use futures_util::{SinkExt, Stream, StreamExt};
use serde_json::{Value, json};
use tokio::{
    io::AsyncWriteExt,
    net::{TcpListener, TcpStream},
    sync::{Notify, oneshot},
    task::JoinHandle,
    time::timeout,
};
use tokio_tungstenite::{
    MaybeTlsStream, WebSocketStream, connect_async,
    tungstenite::{Error, Message, client::IntoClientRequest},
};
use tower::ServiceExt;
use uuid::Uuid;
use yuna_transport::{
    AppConfig, ChunkStream, Provider, ProviderFailure, ProviderIdentity, Transport, Turn,
    fixture::FixtureProvider,
};

const TOKEN: &str = "fixture-token";
const TEST_DEADLINE: Duration = Duration::from_secs(3);
type Socket = WebSocketStream<MaybeTlsStream<TcpStream>>;

fn config() -> AppConfig {
    AppConfig {
        auth_token: Some(TOKEN.into()),
        ..AppConfig::default()
    }
}

fn fixture() -> Value {
    serde_json::from_str(include_str!("fixtures/chat.json")).unwrap()
}

struct Server {
    address: SocketAddr,
    stop: oneshot::Sender<()>,
    task: JoinHandle<std::io::Result<()>>,
}

impl Server {
    async fn start(transport: Transport) -> Self {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
        let address = listener.local_addr().unwrap();
        let (stop, stopped) = oneshot::channel();
        let task = tokio::spawn(transport.serve(listener, async {
            stopped.await.ok();
        }));
        Self {
            address,
            stop,
            task,
        }
    }

    async fn connect(&self, query: &str, auth: Option<&str>) -> Result<Socket, Error> {
        let mut request = format!("ws://{}/api/chat/stream{query}", self.address)
            .into_client_request()
            .unwrap();
        if let Some(auth) = auth {
            request
                .headers_mut()
                .insert(header::AUTHORIZATION, auth.parse().unwrap());
        }
        timeout(TEST_DEADLINE, connect_async(request))
            .await
            .unwrap()
            .map(|(socket, _)| socket)
    }

    async fn socket(&self) -> Socket {
        self.connect("?session_id=fixture-session", Some("Bearer fixture-token"))
            .await
            .unwrap()
    }

    async fn shutdown(self) {
        self.stop.send(()).unwrap();
        timeout(TEST_DEADLINE, self.task)
            .await
            .unwrap()
            .unwrap()
            .unwrap();
    }
}

async fn rest(router: Router, body: String, auth: Option<&str>) -> Response {
    let mut request = Request::post("/api/chat").header(header::CONTENT_TYPE, "application/json");
    if let Some(auth) = auth {
        request = request.header(header::AUTHORIZATION, auth);
    }
    timeout(
        TEST_DEADLINE,
        router.oneshot(request.body(Body::from(body)).unwrap()),
    )
    .await
    .unwrap()
    .unwrap()
}

async fn json_body(response: Response) -> Value {
    serde_json::from_slice(&to_bytes(response.into_body(), 1024 * 1024).await.unwrap()).unwrap()
}

async fn send(socket: &mut Socket, text: impl Into<String>) {
    socket
        .send(Message::Text(text.into().into()))
        .await
        .unwrap();
}

async fn frame(socket: &mut Socket) -> Value {
    let message = timeout(TEST_DEADLINE, socket.next())
        .await
        .unwrap()
        .unwrap()
        .unwrap();
    serde_json::from_str(message.to_text().unwrap()).unwrap()
}

async fn closes(socket: &mut Socket) {
    let message = timeout(TEST_DEADLINE, socket.next()).await.unwrap();
    assert!(
        matches!(message, Some(Ok(Message::Close(_)))),
        "{message:?}"
    );
}

fn http_rejection(result: Result<Socket, Error>) -> StatusCode {
    match result {
        Err(Error::Http(response)) => response.status(),
        other => panic!("expected a rejected handshake, got {other:?}"),
    }
}

#[tokio::test]
async fn rest_replays_the_fastapi_fixture() {
    let oracle = fixture();
    let app = Transport::new(config(), Arc::new(FixtureProvider)).router();
    let response = rest(
        app,
        oracle["rest"]["request"].to_string(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    let expected = &oracle["rest"]["response"];
    for field in ["session_id", "message_id", "reply"] {
        assert_eq!(body[field], expected[field]);
    }
    assert_eq!(
        body["metadata"]["provider"],
        expected["metadata"]["provider"]
    );
    assert!(body["metadata"]["elapsed_seconds"].as_f64().unwrap() >= 0.0);
    assert!(Uuid::parse_str(body["request_id"].as_str().unwrap()).is_ok());
    assert_eq!(body["source_verified"], false);
}

struct Stub<F>(F);

impl<F> Provider for Stub<F>
where
    F: Fn(Turn) -> ChunkStream + Send + Sync + 'static,
{
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "fixture",
            model: "fixture-v1",
        }
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        (self.0)(turn)
    }
}

#[tokio::test]
async fn rest_routes_structured_text_and_preserves_context_precedence() {
    let provider = Stub(|turn: Turn| -> ChunkStream {
        assert_eq!(turn.text, "  Chào  ");
        assert_eq!(turn.session_id, "session");
        assert_eq!(turn.message_id, "message");
        assert_eq!(turn.request_id, "request");
        assert_eq!(turn.conversation_id, "conversation");
        assert_eq!(turn.context["client"], "context");
        assert_eq!(turn.context["device"], "fixture");
        assert_eq!(turn.context["image"], "ZmFrZQ==");
        assert_eq!(turn.context["image_mime"], "image/jpeg");
        Box::pin(futures_util::stream::iter([Ok("reply".into())]))
    });
    let input = json!({
        "message": {"role": "user", "content": "  Chào  "},
        "context": {"message_id": "message", "client": "context"},
        "metadata": {"client": "metadata", "device": "fixture"},
        "session_id": "session", "request_id": "request", "conversation_id": "conversation",
        "image": "ZmFrZQ==", "persona_version": "fixture-persona"
    });
    let response = rest(
        Transport::new(config(), Arc::new(provider)).router(),
        input.to_string(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    let result = json_body(response).await;
    assert_eq!(result["request_id"], "request");
    assert_eq!(result["conversation_id"], "conversation");
    assert_eq!(result["metadata"]["persona_version"], "fixture-persona");
}

#[tokio::test]
async fn rest_validates_auth_and_input_before_opening_the_provider() {
    let app = Transport::new(
        config(),
        Arc::new(Stub(|_| panic!("invalid input started a turn"))),
    )
    .router();
    let response = rest(app.clone(), "{}".into(), None).await;
    assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
    assert_eq!(response.headers()[header::WWW_AUTHENTICATE], "Bearer");
    assert_eq!(
        json_body(response).await["detail"],
        "Missing authorization header"
    );
    let status = fixture()["rest"]["empty_status"].as_u64().unwrap();
    for body in [
        json!({"message": ""}),
        json!({"message": {"content": false}}),
        json!({"message": "ế".repeat(8001)}),
        json!({"message": "x", "session_id": "a".repeat(129)}),
    ] {
        assert_eq!(
            rest(app.clone(), body.to_string(), Some("Bearer fixture-token"))
                .await
                .status(),
            status as u16
        );
    }
    let huge = json!({"message": "x", "image": "x".repeat(1024 * 1024)}).to_string();
    assert_eq!(
        rest(app, huge, Some("Bearer fixture-token")).await.status(),
        StatusCode::PAYLOAD_TOO_LARGE
    );
}

#[tokio::test]
async fn websocket_replays_android_visible_frames_from_fastapi() {
    let oracle = fixture();
    let server = Server::start(Transport::new(config(), Arc::new(FixtureProvider))).await;
    let mut ws = server.socket().await;
    send(&mut ws, oracle["ws"]["request"].to_string()).await;
    let started = frame(&mut ws).await;
    let id = started["message_id"].as_str().unwrap();
    assert!(Uuid::parse_str(id).is_ok());
    let mut output = vec![started.clone()];
    for _ in 0..3 {
        output.push(frame(&mut ws).await);
    }
    for (actual, expected) in output
        .iter()
        .zip(oracle["ws"]["frames"].as_array().unwrap())
    {
        assert_eq!(actual["message_id"], id);
        for (key, value) in expected.as_object().unwrap() {
            assert_eq!(&actual[key], value, "{key}: {actual}");
        }
    }
    let complete = &output[3];
    assert_eq!(complete["provider"], "fixture");
    let first = complete["first_chunk_seconds"].as_f64().unwrap();
    assert!(first >= 0.0 && first <= complete["elapsed_seconds"].as_f64().unwrap());
    closes(&mut ws).await;
    server.shutdown().await;
}

#[tokio::test]
async fn android_context_identifiers_are_preserved() {
    let ids = json!({
        "request_id": "turn-1", "conversation_id": "conversation-1", "client_msg_id": "message-1"
    });
    let input = json!({"message": "Chào Yuna", "context": ids});
    let app = Transport::new(config(), Arc::new(FixtureProvider)).router();
    let response = rest(app, input.to_string(), Some("Bearer fixture-token")).await;
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    for key in ["request_id", "conversation_id"] {
        assert_eq!(body[key], ids[key]);
    }

    let server = Server::start(Transport::new(config(), Arc::new(FixtureProvider))).await;
    let mut ws = server.socket().await;
    send(&mut ws, input.to_string()).await;
    let started = frame(&mut ws).await;
    let _ = frame(&mut ws).await;
    let _ = frame(&mut ws).await;
    let complete = frame(&mut ws).await;
    assert_eq!(started["type"], "started");
    assert_eq!(complete["type"], "complete");
    for key in ["request_id", "conversation_id", "client_msg_id"] {
        assert_eq!(started[key], ids[key]);
        assert_eq!(complete[key], ids[key]);
    }
    closes(&mut ws).await;
    server.shutdown().await;
}

#[tokio::test]
async fn websocket_accepts_legacy_query_auth_and_rejects_wrong_headers() {
    let server = Server::start(Transport::new(
        config(),
        Arc::new(Stub(|_| panic!("invalid input started a turn"))),
    ))
    .await;
    assert_eq!(
        http_rejection(server.connect("", None).await),
        StatusCode::FORBIDDEN
    );
    assert_eq!(
        http_rejection(
            server
                .connect("?token=fixture-token", Some("Bearer wrong"))
                .await
        ),
        StatusCode::FORBIDDEN,
    );
    let query = "?session_id=fixture-session&token=fixture-token";
    let errors = fixture()["ws"]["errors"].as_array().unwrap().clone();
    for (raw, expected) in [
        "{".to_owned(),
        r#"{"message":"   "}"#.to_owned(),
        json!({"message": "a".repeat(8001)}).to_string(),
    ]
    .into_iter()
    .zip(errors)
    {
        let mut ws = server.connect(query, None).await.unwrap();
        send(&mut ws, raw).await;
        let error = frame(&mut ws).await;
        assert_eq!(error["type"], "error");
        assert_eq!(error["error"], expected);
        assert_eq!(error["session_id"], "fixture-session");
        closes(&mut ws).await;
    }
    let mut ws = server.connect(query, None).await.unwrap();
    send(&mut ws, r#"{"type":"ping"}"#).await;
    assert_eq!(frame(&mut ws).await["type"], "pong");
    closes(&mut ws).await;
    server.shutdown().await;
}

#[tokio::test]
async fn new_rest_turn_interrupts_only_the_matching_websocket_session() {
    let dropped = Arc::new(Notify::new());
    let old_turn = pending_provider(dropped.clone());
    let provider = Stub(move |turn: Turn| -> ChunkStream {
        if turn.text == "replacement" {
            return Box::pin(futures_util::stream::iter([Ok("new reply".into())]));
        }
        old_turn.stream(turn)
    });
    let transport = Transport::new(config(), Arc::new(provider));
    let server = Server::start(transport.clone()).await;
    let mut old = server.socket().await;
    start_stream(&mut old).await;
    let mut independent = server
        .connect("?session_id=other", Some("Bearer fixture-token"))
        .await
        .unwrap();
    start_stream(&mut independent).await;
    let response = rest(
        transport.router(),
        r#"{"session_id":"fixture-session","message":""}"#.into(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::UNPROCESSABLE_ENTITY);
    assert!(
        timeout(Duration::from_millis(30), dropped.notified())
            .await
            .is_err()
    );

    let response = rest(
        transport.router(),
        r#"{"session_id":"fixture-session","message":"replacement"}"#.into(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(json_body(response).await["reply"], "new reply");
    assert_eq!(frame(&mut old).await["type"], "interrupted");
    closes(&mut old).await;
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
    assert!(
        timeout(Duration::from_millis(30), dropped.notified())
            .await
            .is_err()
    );
    send(&mut independent, r#"{"type":"interrupt"}"#).await;
    assert_eq!(frame(&mut independent).await["type"], "interrupted");
    server.shutdown().await;
}

#[tokio::test]
async fn new_websocket_turn_supersedes_the_matching_pending_rest_turn() {
    let started = Arc::new(Notify::new());
    let dropped = Arc::new(Notify::new());
    let provider = {
        let started = started.clone();
        let pending = pending_provider(dropped.clone());
        Stub(move |turn: Turn| -> ChunkStream {
            if turn.text == "old" {
                started.notify_one();
                return pending.stream(turn);
            }
            Box::pin(futures_util::stream::iter([Ok("new reply".into())]))
        })
    };
    let transport = Transport::new(config(), Arc::new(provider));
    let router = transport.router();
    let server = Server::start(transport).await;
    let old = tokio::spawn(rest(
        router,
        r#"{"session_id":"fixture-session","message":"old"}"#.into(),
        Some("Bearer fixture-token"),
    ));
    timeout(TEST_DEADLINE, started.notified()).await.unwrap();
    let mut ws = server.socket().await;
    send(&mut ws, r#"{"message":"new"}"#).await;
    assert_eq!(frame(&mut ws).await["type"], "started");
    assert_eq!(frame(&mut ws).await["chunk"], "new reply");
    assert_eq!(frame(&mut ws).await["type"], "complete");
    closes(&mut ws).await;
    let response = timeout(TEST_DEADLINE, old).await.unwrap().unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);
    assert_eq!(
        json_body(response).await["detail"]["error"],
        "turn_interrupted"
    );
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
    server.shutdown().await;
}

#[tokio::test]
async fn history_carries_only_completed_exchanges_across_rest_and_websocket() {
    let provider = Stub(|turn: Turn| -> ChunkStream {
        let expected: &[(&str, &str)] = match turn.text.as_str() {
            "first" | "another session" => &[],
            "second" => &[("first", "reply to first")],
            "fail" | "review" => &[("first", "reply to first"), ("second", "reply to second")],
            _ => panic!("unexpected fixture turn"),
        };
        let sent: Vec<_> = turn
            .history
            .iter()
            .map(|exchange| (exchange.user.as_str(), exchange.assistant.as_str()))
            .collect();
        assert_eq!(sent, expected);
        if turn.text == "fail" {
            return Box::pin(futures_util::stream::iter([
                Ok("unfinished text".into()),
                Err(ProviderFailure::Unavailable),
            ]));
        }
        Box::pin(futures_util::stream::iter([Ok(format!(
            "reply to {}",
            turn.text
        ))]))
    });
    let transport = Transport::new(
        AppConfig {
            retain_history: true,
            ..config()
        },
        Arc::new(provider),
    );
    let server = Server::start(transport.clone()).await;
    let router = transport.router();
    let rest_turn = |session: &str, message: &str| {
        let request = json!({"session_id": session, "message": message});
        rest(
            router.clone(),
            request.to_string(),
            Some("Bearer fixture-token"),
        )
    };
    assert_eq!(
        rest_turn("fixture-session", "first").await.status(),
        StatusCode::OK
    );

    let mut ws = server.socket().await;
    send(&mut ws, r#"{"message":"second"}"#).await;
    assert_eq!(frame(&mut ws).await["type"], "started");
    assert_eq!(frame(&mut ws).await["chunk"], "reply to second");
    assert_eq!(frame(&mut ws).await["type"], "complete");
    closes(&mut ws).await;

    assert_eq!(
        rest_turn("fixture-session", "fail").await.status(),
        StatusCode::SERVICE_UNAVAILABLE
    );
    assert_eq!(
        rest_turn("fixture-session", "review").await.status(),
        StatusCode::OK
    );
    assert_eq!(
        rest_turn("other", "another session").await.status(),
        StatusCode::OK
    );
    server.shutdown().await;
}

struct PendingReply {
    first: Option<String>,
    dropped: Arc<Notify>,
}

impl Stream for PendingReply {
    type Item = Result<String, ProviderFailure>;

    fn poll_next(mut self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<Option<Self::Item>> {
        match self.first.take() {
            Some(chunk) => Poll::Ready(Some(Ok(chunk))),
            None => Poll::Pending,
        }
    }
}

impl Drop for PendingReply {
    fn drop(&mut self) {
        self.dropped.notify_one();
    }
}

fn pending_provider(dropped: Arc<Notify>) -> Arc<dyn Provider> {
    Arc::new(Stub(move |_: Turn| -> ChunkStream {
        Box::pin(PendingReply {
            first: Some("first".into()),
            dropped: dropped.clone(),
        })
    }))
}

async fn start_stream(ws: &mut Socket) {
    send(ws, r#"{"message":"start"}"#).await;
    assert_eq!(frame(ws).await["type"], "started");
    assert_eq!(frame(ws).await["chunk"], "first");
}

#[tokio::test]
async fn websocket_cancel_releases_capacity_without_committing_a_reply() {
    let dropped = Arc::new(Notify::new());
    let transport = Transport::new(
        AppConfig {
            max_concurrent_turns: 1,
            ..config()
        },
        pending_provider(dropped.clone()),
    );
    let server = Server::start(transport.clone()).await;
    let mut ws = server.socket().await;
    start_stream(&mut ws).await;
    let response = rest(
        transport.router(),
        "{}".into(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
    assert_eq!(response.headers()[header::RETRY_AFTER], "1");
    assert_eq!(
        http_rejection(server.connect("?token=fixture-token", None).await),
        StatusCode::TOO_MANY_REQUESTS,
    );
    send(&mut ws, r#"{"type":"interrupt"}"#).await;
    assert_eq!(frame(&mut ws).await["type"], "interrupted");
    closes(&mut ws).await;
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();

    // The close handshake and permit release may occur on different polls.
    let mut next = timeout(TEST_DEADLINE, async {
        loop {
            match server.connect("?token=fixture-token", None).await {
                Ok(socket) => break socket,
                Err(Error::Http(response))
                    if response.status() == StatusCode::TOO_MANY_REQUESTS =>
                {
                    tokio::time::sleep(Duration::from_millis(10)).await;
                }
                other => panic!("unexpected reconnect result: {other:?}"),
            }
        }
    })
    .await
    .unwrap();
    start_stream(&mut next).await;
    drop(next);
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
    server.shutdown().await;
}

#[tokio::test]
async fn provider_timeout_is_bounded_in_both_transports() {
    let dropped = Arc::new(Notify::new());
    let transport = Transport::new(
        AppConfig {
            turn_timeout: Duration::from_millis(200),
            ..config()
        },
        pending_provider(dropped.clone()),
    );
    let response = rest(
        transport.router(),
        r#"{"message":"start"}"#.into(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::GATEWAY_TIMEOUT);
    assert_eq!(
        json_body(response).await["detail"]["error"],
        "provider_timeout"
    );
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();

    let server = Server::start(transport).await;
    let mut ws = server.socket().await;
    start_stream(&mut ws).await;
    let error = frame(&mut ws).await;
    assert_eq!(error["type"], "error");
    assert_eq!(error["error"], "provider_timeout");
    assert_eq!(error["chunks_sent"], 1);
    closes(&mut ws).await;
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
    server.shutdown().await;
}

#[tokio::test]
async fn shutdown_drops_an_active_stream_and_a_socket_waiting_for_input() {
    let dropped = Arc::new(Notify::new());
    let server = Server::start(Transport::new(config(), pending_provider(dropped.clone()))).await;
    let mut active = server.socket().await;
    start_stream(&mut active).await;
    let _idle = server.socket().await;
    server.shutdown().await;
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
}

#[tokio::test]
async fn http_disconnect_drops_an_in_flight_provider() {
    let started = Arc::new(Notify::new());
    let dropped = Arc::new(Notify::new());
    let notify_started = started.clone();
    let provider = pending_provider(dropped.clone());
    let provider = Stub(move |turn: Turn| {
        notify_started.notify_one();
        provider.stream(turn)
    });
    let server = Server::start(Transport::new(config(), Arc::new(provider))).await;
    let mut socket = TcpStream::connect(server.address).await.unwrap();
    let body = r#"{"message":"start"}"#;
    let request = format!(
        "POST /api/chat HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}",
        body.len()
    );
    socket.write_all(request.as_bytes()).await.unwrap();
    timeout(TEST_DEADLINE, started.notified()).await.unwrap();
    drop(socket);
    timeout(TEST_DEADLINE, dropped.notified()).await.unwrap();
    server.shutdown().await;
}

#[tokio::test]
async fn unavailable_provider_keeps_the_error_vocabulary_after_a_partial_reply() {
    let provider = Stub(|_: Turn| -> ChunkStream {
        Box::pin(futures_util::stream::iter([
            Ok("first".into()),
            Err(ProviderFailure::Unavailable),
        ]))
    });
    let transport = Transport::new(config(), Arc::new(provider));
    let response = rest(
        transport.router(),
        r#"{"message":"start"}"#.into(),
        Some("Bearer fixture-token"),
    )
    .await;
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    assert_eq!(
        json_body(response).await["detail"]["error"],
        "provider_unavailable"
    );

    let server = Server::start(transport).await;
    let mut ws = server.socket().await;
    start_stream(&mut ws).await;
    let error = frame(&mut ws).await;
    assert_eq!(error["type"], "error");
    assert_eq!(error["error"], "provider_unavailable");
    assert_eq!(error["chunks_sent"], 1);
    closes(&mut ws).await;
    server.shutdown().await;
}

#[tokio::test]
async fn fallback_keeps_history_and_provider_metadata_without_replaying_visible_chunks() {
    use std::sync::atomic::{AtomicUsize, Ordering};

    struct Secondary<P>(P);

    impl<P: Provider> Provider for Secondary<P> {
        fn identity(&self) -> ProviderIdentity<'_> {
            ProviderIdentity {
                id: "secondary",
                model: "second-model",
            }
        }

        fn stream(&self, turn: Turn) -> ChunkStream {
            self.0.stream(turn)
        }
    }

    let primary = Stub(|turn: Turn| -> ChunkStream {
        let items = match turn.text.as_str() {
            "seed" => vec![Ok("first answer".into())],
            "reject" => vec![Err(ProviderFailure::ContextLimit)],
            "partial" => vec![
                Ok("already visible".into()),
                Err(ProviderFailure::Unavailable),
            ],
            "hang" => return Box::pin(futures_util::stream::pending()),
            _ => vec![Err(ProviderFailure::Unavailable)],
        };
        Box::pin(futures_util::stream::iter(items))
    });
    let fallback_calls = Arc::new(AtomicUsize::new(0));
    let calls = Arc::clone(&fallback_calls);
    let fallback = Stub(move |turn: Turn| -> ChunkStream {
        calls.fetch_add(1, Ordering::Relaxed);
        assert_eq!(turn.history[0].user, "seed");
        assert_eq!(turn.history[0].assistant, "first answer");
        if turn.text == "hang" {
            assert_eq!(turn.history[1].assistant, "fixture response");
        }
        Box::pin(futures_util::stream::once(async {
            Ok("fixture response".into())
        }))
    });
    let server_config = AppConfig {
        retain_history: true,
        turn_timeout: Duration::from_millis(400),
        ..config()
    };
    let transport = Transport::new(server_config, Arc::new(primary))
        .with_fallback(Arc::new(Secondary(fallback)));
    let request = |message| {
        rest(
            transport.router(),
            json!({"message": message, "session_id": "fixture-session"}).to_string(),
            Some("Bearer fixture-token"),
        )
    };
    assert_eq!(request("seed").await.status(), StatusCode::OK);
    assert_eq!(
        request("reject").await.status(),
        StatusCode::UNPROCESSABLE_ENTITY
    );
    assert_eq!(
        request("partial").await.status(),
        StatusCode::SERVICE_UNAVAILABLE
    );
    assert_eq!(fallback_calls.load(Ordering::Relaxed), 0);
    let recovered = json_body(request("recover").await).await;
    assert_eq!(recovered["reply"], "fixture response");
    assert_eq!(recovered["provider_id"], "secondary");
    assert_eq!(recovered["model_id"], "second-model");

    let server = Server::start(transport).await;
    let mut socket = server.socket().await;
    send(&mut socket, r#"{"message":"hang"}"#).await;
    assert_eq!(frame(&mut socket).await["type"], "started");
    assert_eq!(frame(&mut socket).await["chunk"], "fixture response");
    let complete = frame(&mut socket).await;
    assert_eq!(complete["type"], "complete");
    assert_eq!(complete["provider"], "secondary");
    assert_eq!(fallback_calls.load(Ordering::Relaxed), 2);
    closes(&mut socket).await;
    server.shutdown().await;
}

#[tokio::test]
async fn oversized_provider_output_yields_a_single_safe_terminal_error() {
    let provider = Stub(|_: Turn| -> ChunkStream {
        Box::pin(futures_util::stream::iter([
            Ok("first".into()),
            Ok("x".repeat(128 * 1024)),
        ]))
    });
    let server = Server::start(Transport::new(config(), Arc::new(provider))).await;
    let mut ws = server.socket().await;
    start_stream(&mut ws).await;
    let error = frame(&mut ws).await;
    assert_eq!(error["type"], "error");
    assert_eq!(error["error"], "stream_failed");
    assert_eq!(error["chunks_sent"], 1);
    closes(&mut ws).await;
    server.shutdown().await;
}
