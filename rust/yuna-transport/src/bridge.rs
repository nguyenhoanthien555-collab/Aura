use std::{future::Future, io, sync::Arc, time::Duration};

use axum::{
    Json, Router,
    body::{Body, Bytes, to_bytes},
    extract::{
        MatchedPath, Path, Request, State, WebSocketUpgrade,
        ws::{Message, WebSocket},
    },
    http::{HeaderMap, HeaderName, HeaderValue, Method, StatusCode, header},
    response::{IntoResponse, Response},
    routing::{MethodFilter, get, on, post},
};
use futures_util::StreamExt;
use serde_json::json;
use tokio::{net::TcpListener, sync::Semaphore, time::timeout};
use tokio_tungstenite::{
    MaybeTlsStream, WebSocketStream, connect_async_with_config,
    tungstenite::{self, client::IntoClientRequest, protocol::WebSocketConfig},
};
use tokio_util::sync::CancellationToken;
use tracing::Instrument;

use crate::{
    capacity_exhausted,
    protocol::{MAX_INPUT_BYTES, new_id},
    serve_routes,
};

const CAPACITY: u32 = 8;
const MAX_WIRE_BYTES: usize = 1024 * 1024;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);
const WRITE_TIMEOUT: Duration = Duration::from_secs(3);
const BODY_TIMEOUT: Duration = Duration::from_secs(10);
const TURN_TIMEOUT: Duration = Duration::from_secs(120);
const PROBE_TIMEOUT: Duration = Duration::from_secs(3);
const READ_TIMEOUT: Duration = Duration::from_secs(10);
const MAX_READ_BYTES: usize = 8 * 1024 * 1024;
const MAX_QUERY_BYTES: usize = 8192;
const MAX_NOTIFICATION_REQUEST_BYTES: usize = 8192;
const MAX_SYNC_REQUEST_BYTES: usize = 8 * 1024 * 1024;
const MAX_MEMORY_REQUEST_BYTES: usize = 128 * 1024;
const MAX_SETTINGS_REQUEST_BYTES: usize = 128 * 1024;
const MAX_SCREEN_MULTIPART_BYTES: usize = 9 * 1024 * 1024;
const DEVICE_POLL_TIMEOUT: Duration = Duration::from_secs(35);
const SCREEN_BODY_TIMEOUT: Duration = Duration::from_secs(60);
const ANDROID_SYNC_WRITES: &[&str] = &[
    "/api/sync/register",
    "/api/sync/events/push",
    "/api/sync/events/ack",
];
const ANDROID_SYNC_RESOLVE: &str = "/api/sync/conflicts/{conflict_id}/resolve";
const ANDROID_MEMORY_POSTS: &[&str] = &[
    "/api/memory/facts",
    "/api/memory/entities",
    "/api/memory/relations",
    "/api/memory/purge",
];
const ANDROID_MEMORY_DELETES: &[&str] = &[
    "/api/memory/facts/{key}",
    "/api/memory/entities/{name}",
    "/api/memory/episodes/{episode_id}",
];
const ANDROID_SETTINGS_WRITES: &[(&str, MethodFilter)] = &[
    ("/api/settings", MethodFilter::PATCH),
    ("/api/settings/reset", MethodFilter::POST),
    ("/api/providers/test", MethodFilter::POST),
];
const ANDROID_PROVIDER_KEY: &str = "/api/providers/{provider}/key";
const ANDROID_SCREEN_POSTS: &[&str] = &["/api/screen", "/api/screen/upload"];
const ANDROID_DEVICE_POSTS: &[&str] =
    &["/api/device/poll", "/api/device/results", "/api/agent/step"];
const ANDROID_READ_PATHS: &[&str] = &[
    "/api/settings",
    "/api/providers",
    "/api/providers/health",
    "/api/sync/events/pull",
    "/api/sync/status",
    "/api/sync/conflicts",
    "/api/memory/overview",
    "/api/memory/facts",
    "/api/memory/graph",
    "/api/memory/episodes",
    "/api/system/telemetry",
];
const AUTH_HEADERS: &[HeaderName] = &[header::AUTHORIZATION, header::ORIGIN];
const REST_RESPONSE_HEADERS: &[HeaderName] = &[
    header::CONTENT_TYPE,
    header::RETRY_AFTER,
    header::WWW_AUTHENTICATE,
];

type Upstream = WebSocketStream<MaybeTlsStream<tokio::net::TcpStream>>;
type UpstreamMessage = tungstenite::Message;

/// Explicit loopback bridge to the existing FastAPI routes.
#[derive(Clone)]
pub struct ChatBridge {
    client: reqwest::Client,
    port: u16,
    slots: Arc<Semaphore>,
    probe_slots: Arc<Semaphore>,
    read_slots: Arc<Semaphore>,
    android_reads: bool,
    notification_slots: Option<Arc<Semaphore>>,
    sync_slots: Option<Arc<Semaphore>>,
    memory_slots: Option<Arc<Semaphore>>,
    settings_slots: Option<Arc<Semaphore>>,
    screen_slots: Option<Arc<Semaphore>>,
    device_slots: Option<Arc<DeviceSlots>>,
    shutdown: CancellationToken,
}

struct DeviceSlots {
    polls: Semaphore,
    actions: Semaphore,
}

impl ChatBridge {
    pub fn new(port: u16) -> io::Result<Self> {
        if port == 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "upstream port must be positive",
            ));
        }
        let client = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(CONNECT_TIMEOUT)
            .build()
            .map_err(io::Error::other)?;
        Ok(Self {
            client,
            port,
            slots: Arc::new(Semaphore::new(CAPACITY as usize)),
            probe_slots: Arc::new(Semaphore::new(2)),
            read_slots: Arc::new(Semaphore::new(4)),
            android_reads: false,
            notification_slots: None,
            sync_slots: None,
            memory_slots: None,
            settings_slots: None,
            screen_slots: None,
            device_slots: None,
            shutdown: CancellationToken::new(),
        })
    }

    pub fn with_android_reads(mut self) -> Self {
        self.android_reads = true;
        self
    }

    pub fn with_android_notifications(mut self) -> Self {
        self.notification_slots = Some(Arc::new(Semaphore::new(2)));
        self
    }

    pub fn with_android_sync_writes(mut self) -> Self {
        self.sync_slots = Some(Arc::new(Semaphore::new(2)));
        self
    }

    pub fn with_android_memory_writes(mut self) -> Self {
        self.memory_slots = Some(Arc::new(Semaphore::new(2)));
        self
    }

    pub fn with_android_settings_writes(mut self) -> Self {
        self.settings_slots = Some(Arc::new(Semaphore::new(2)));
        self
    }

    pub fn with_android_screen(mut self) -> Self {
        self.screen_slots = Some(Arc::new(Semaphore::new(2)));
        self
    }

    pub fn with_android_device(mut self) -> Self {
        self.device_slots = Some(Arc::new(DeviceSlots {
            polls: Semaphore::new(2),
            actions: Semaphore::new(2),
        }));
        self
    }

    pub fn upstream_port(&self) -> u16 {
        self.port
    }

    pub fn handles_memory_graph(&self) -> bool {
        self.android_reads
    }

    /// All non-chat Android compatibility routes, mountable alongside the
    /// native Rust chat/Brain/Memory router in hybrid mode.
    pub fn android_routes(&self) -> Router {
        let mut router = Router::new();
        if self.android_reads {
            for path in ANDROID_READ_PATHS {
                router = router.route(path, get(android_read));
            }
        }
        if self.notification_slots.is_some() {
            router = router
                .route(
                    "/api/notifications",
                    on(MethodFilter::GET, android_notification),
                )
                .route("/api/notifications/claim", post(android_notification))
                .route("/api/notifications/acknowledge", post(android_notification));
        }
        if self.sync_slots.is_some() {
            for path in ANDROID_SYNC_WRITES {
                router = router.route(path, post(android_sync_write));
            }
            router = router.route(ANDROID_SYNC_RESOLVE, post(android_sync_resolve));
        }
        if self.memory_slots.is_some() {
            for path in ANDROID_MEMORY_POSTS {
                router = router.route(path, post(android_memory_write));
            }
            for path in ANDROID_MEMORY_DELETES {
                router = router.route(path, on(MethodFilter::DELETE, android_memory_delete));
            }
            router = router.route(
                "/api/memory/relations",
                on(MethodFilter::DELETE, android_memory_write),
            );
        }
        if self.settings_slots.is_some() {
            for (path, method) in ANDROID_SETTINGS_WRITES {
                router = router.route(path, on(*method, android_settings_write));
            }
            router = router.route(
                ANDROID_PROVIDER_KEY,
                on(
                    MethodFilter::PUT.or(MethodFilter::DELETE),
                    android_provider_key,
                ),
            );
        }
        if self.screen_slots.is_some() {
            for path in ANDROID_SCREEN_POSTS {
                router = router.route(path, post(android_screen));
            }
        }
        if self.device_slots.is_some() {
            for path in ANDROID_DEVICE_POSTS {
                router = router.route(path, post(android_device));
            }
        }
        router.with_state(self.clone())
    }

    pub fn router(&self) -> Router {
        Router::new()
            .route("/api/chat", post(rest))
            .route("/api/chat/stream", get(websocket))
            .route("/api/health", get(probe))
            .route("/api/ready", get(probe))
            .with_state(self.clone())
            .merge(self.android_routes())
    }

    pub async fn serve(
        self,
        listener: TcpListener,
        stop: impl Future<Output = ()> + Send + 'static,
    ) -> io::Result<()> {
        let address = listener.local_addr()?;
        if !address.ip().is_loopback() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "bridge must listen on loopback",
            ));
        }
        if address.port() == self.port {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "bridge and upstream ports must differ",
            ));
        }
        serve_routes(
            listener,
            self.router(),
            stop,
            &self.shutdown,
            &self.slots,
            CAPACITY,
        )
        .await
    }
}

fn headers_from(from: &HeaderMap, to: &mut HeaderMap, names: &[HeaderName]) {
    for name in names {
        for value in from.get_all(name) {
            to.append(name, value.clone());
        }
    }
}

fn upstream_failure(status: StatusCode) -> Response {
    let code = if status == StatusCode::GATEWAY_TIMEOUT {
        "provider_timeout"
    } else {
        "provider_unavailable"
    };
    (
        status,
        Json(json!({"detail": {
            "error": code,
            "message": "The FastAPI upstream did not complete the request."
        }})),
    )
        .into_response()
}

async fn probe(State(state): State<ChatBridge>, route: MatchedPath, request: Request) -> Response {
    let Ok(_permit) = state.probe_slots.try_acquire() else {
        return capacity_exhausted();
    };
    let mut headers = HeaderMap::new();
    headers_from(request.headers(), &mut headers, AUTH_HEADERS);
    let url = format!("http://127.0.0.1:{}{}", state.port, route.as_str());
    let method = request.method().clone();
    tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => StatusCode::SERVICE_UNAVAILABLE.into_response(),
        response = timeout(PROBE_TIMEOUT, async {
            relay_response(state.client.request(method, url).headers(headers).send().await, MAX_WIRE_BYTES).await
        }) => response.unwrap_or_else(|_| upstream_failure(StatusCode::GATEWAY_TIMEOUT)),
    }
}

async fn android_read(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    let Ok(_permit) = state.read_slots.try_acquire() else {
        return capacity_exhausted();
    };
    relay_android_http(&state, route.as_str(), request, 0).await
}

async fn android_notification(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    let Some(slots) = &state.notification_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let Ok(_permit) = slots.try_acquire() else {
        return capacity_exhausted();
    };
    relay_android_http(
        &state,
        route.as_str(),
        request,
        MAX_NOTIFICATION_REQUEST_BYTES,
    )
    .await
}

async fn android_sync_write(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    relay_sync_write(&state, route.as_str(), request).await
}

async fn android_sync_resolve(
    State(state): State<ChatBridge>,
    Path(id): Path<String>,
    request: Request,
) -> Response {
    if !is_ascii_identifier(&id) {
        return StatusCode::BAD_REQUEST.into_response();
    }
    let path = format!("/api/sync/conflicts/{id}/resolve");
    relay_sync_write(&state, &path, request).await
}

async fn relay_sync_write(state: &ChatBridge, path: &str, request: Request) -> Response {
    let Some(slots) = &state.sync_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let Ok(_permit) = slots.try_acquire() else {
        return capacity_exhausted();
    };
    relay_android_http(state, path, request, MAX_SYNC_REQUEST_BYTES).await
}

async fn android_memory_write(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    relay_memory_write(&state, route.as_str(), request).await
}

async fn android_memory_delete(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    Path(key): Path<String>,
    request: Request,
) -> Response {
    if key.is_empty()
        || key.len() > MAX_QUERY_BYTES
        || matches!(key.as_str(), "." | "..")
        || key.contains('/')
    {
        return StatusCode::NOT_FOUND.into_response();
    }
    let (collection, _) = route
        .as_str()
        .rsplit_once("/{")
        .expect("registered memory route");
    let mut url = reqwest::Url::parse(&format!("http://127.0.0.1:{0}{collection}", state.port))
        .expect("static loopback URL");
    url.path_segments_mut().expect("HTTP URL").push(&key);
    relay_memory_write(&state, url.path(), request).await
}

async fn relay_memory_write(state: &ChatBridge, path: &str, request: Request) -> Response {
    let Some(slots) = &state.memory_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let Ok(_permit) = slots.try_acquire() else {
        return capacity_exhausted();
    };
    relay_android_http(state, path, request, MAX_MEMORY_REQUEST_BYTES).await
}

async fn android_settings_write(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    relay_settings_write(&state, route.as_str(), request).await
}

async fn android_provider_key(
    State(state): State<ChatBridge>,
    Path(provider): Path<String>,
    request: Request,
) -> Response {
    if !is_ascii_identifier(&provider) {
        return StatusCode::BAD_REQUEST.into_response();
    }
    let path = format!("/api/providers/{provider}/key");
    relay_settings_write(&state, &path, request).await
}

async fn relay_settings_write(state: &ChatBridge, path: &str, request: Request) -> Response {
    let Some(slots) = &state.settings_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let Ok(_permit) = slots.try_acquire() else {
        return capacity_exhausted();
    };
    relay_android_http(state, path, request, MAX_SETTINGS_REQUEST_BYTES).await
}

fn is_ascii_identifier(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 128
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
}

async fn android_screen(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    let Some(slots) = &state.screen_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let Ok(_permit) = slots.try_acquire() else {
        return capacity_exhausted();
    };
    let path = route.as_str();
    let limits = if path == "/api/screen/upload" {
        RelayLimits {
            request_bytes: MAX_SCREEN_MULTIPART_BYTES,
            body_timeout: SCREEN_BODY_TIMEOUT,
            total_timeout: TURN_TIMEOUT,
        }
    } else {
        RelayLimits::standard(MAX_INPUT_BYTES)
    };
    relay_bounded_android_http(&state, path, request, limits).await
}

async fn android_device(
    State(state): State<ChatBridge>,
    route: MatchedPath,
    request: Request,
) -> Response {
    let Some(slots) = &state.device_slots else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let path = route.as_str();
    let (admission, total_timeout) = match path {
        "/api/device/poll" => (&slots.polls, DEVICE_POLL_TIMEOUT),
        "/api/device/results" => (&slots.actions, READ_TIMEOUT),
        _ => (&slots.actions, TURN_TIMEOUT),
    };
    let Ok(_permit) = admission.try_acquire() else {
        return capacity_exhausted();
    };
    let limits = RelayLimits {
        total_timeout,
        ..RelayLimits::standard(MAX_INPUT_BYTES)
    };
    relay_bounded_android_http(&state, path, request, limits).await
}

struct RelayLimits {
    request_bytes: usize,
    body_timeout: Duration,
    total_timeout: Duration,
}

impl RelayLimits {
    fn standard(request_bytes: usize) -> Self {
        Self {
            request_bytes,
            body_timeout: BODY_TIMEOUT,
            total_timeout: READ_TIMEOUT,
        }
    }
}

async fn relay_android_http(
    state: &ChatBridge,
    path: &str,
    request: Request,
    request_limit: usize,
) -> Response {
    relay_bounded_android_http(state, path, request, RelayLimits::standard(request_limit)).await
}

async fn relay_bounded_android_http(
    state: &ChatBridge,
    path: &str,
    request: Request,
    limits: RelayLimits,
) -> Response {
    let query = request.uri().query();
    if query.is_some_and(|value| value.len() > MAX_QUERY_BYTES) {
        return StatusCode::URI_TOO_LONG.into_response();
    }
    let mut url = format!("http://127.0.0.1:{}{path}", state.port);
    if let Some(query) = query {
        url.push('?');
        url.push_str(query);
    }
    let mut headers = HeaderMap::new();
    headers_from(request.headers(), &mut headers, AUTH_HEADERS);
    let (parts, body) = request.into_parts();
    let mut response = tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => StatusCode::SERVICE_UNAVAILABLE.into_response(),
        response = timeout(limits.total_timeout, async {
            let has_body = matches!(parts.method, Method::POST | Method::PATCH | Method::PUT);
            let mut upstream_request = state.client.request(parts.method, url);
            if has_body {
                headers_from(&parts.headers, &mut headers, &[header::CONTENT_TYPE]);
                let body = match read_request_body(body, limits.request_bytes, limits.body_timeout).await {
                    Ok(body) => body,
                    Err(status) => return status.into_response(),
                };
                upstream_request = upstream_request.body(body);
            }
            let upstream = upstream_request.headers(headers).send().await;
            relay_response(upstream, MAX_READ_BYTES).await
        }) => response.unwrap_or_else(|_| upstream_failure(StatusCode::GATEWAY_TIMEOUT)),
    };
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}

async fn rest(State(state): State<ChatBridge>, request: Request) -> Response {
    let Ok(_permit) = state.slots.try_acquire() else {
        return capacity_exhausted();
    };
    let span = tracing::info_span!("chat_bridge", relay = "rest", trace_id = %new_id());
    async {
        let reply = tokio::select! {
            biased;
            _ = state.shutdown.cancelled() => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
            reply = timeout(TURN_TIMEOUT, forward_rest(&state, request)) => reply,
        };
        let response = reply.unwrap_or_else(|_| upstream_failure(StatusCode::GATEWAY_TIMEOUT));
        tracing::info!(status = %response.status(), "chat relay ended");
        response
    }.instrument(span).await
}

async fn forward_rest(state: &ChatBridge, request: Request) -> Response {
    let (parts, body) = request.into_parts();
    let body = match read_request_body(body, MAX_INPUT_BYTES, BODY_TIMEOUT).await {
        Ok(body) => body,
        Err(status) => return status.into_response(),
    };

    let mut headers = HeaderMap::new();
    headers_from(&parts.headers, &mut headers, AUTH_HEADERS);
    headers_from(&parts.headers, &mut headers, &[header::CONTENT_TYPE]);
    let url = format!("http://127.0.0.1:{}/api/chat", state.port);
    let reply = state
        .client
        .post(url)
        .headers(headers)
        .body(body)
        .send()
        .await;
    relay_response(reply, MAX_WIRE_BYTES).await
}

async fn read_request_body(
    body: Body,
    limit: usize,
    deadline: Duration,
) -> Result<Bytes, StatusCode> {
    match timeout(deadline, to_bytes(body, limit)).await {
        Ok(Ok(body)) => Ok(body),
        Ok(Err(error))
            if std::error::Error::source(&error)
                .is_some_and(|source| source.is::<http_body_util::LengthLimitError>()) =>
        {
            Err(StatusCode::PAYLOAD_TOO_LARGE)
        }
        Ok(Err(_)) => Err(StatusCode::BAD_REQUEST),
        Err(_) => Err(StatusCode::REQUEST_TIMEOUT),
    }
}

async fn relay_response(
    reply: Result<reqwest::Response, reqwest::Error>,
    limit: usize,
) -> Response {
    let Ok(mut reply) = reply else {
        return upstream_failure(StatusCode::BAD_GATEWAY);
    };
    let mut headers = HeaderMap::new();
    headers_from(reply.headers(), &mut headers, REST_RESPONSE_HEADERS);
    let status = reply.status();
    let body = match bounded_body(&mut reply, limit).await {
        Ok(body) => body,
        Err(()) => return upstream_failure(StatusCode::BAD_GATEWAY),
    };
    let mut response = Response::new(Body::from(body));
    *response.status_mut() = status;
    *response.headers_mut() = headers;
    response
}

async fn bounded_body(reply: &mut reqwest::Response, limit: usize) -> Result<Bytes, ()> {
    if reply
        .content_length()
        .is_some_and(|size| size > limit as u64)
    {
        return Err(());
    }
    let mut body = Vec::new();
    while let Some(chunk) = reply.chunk().await.map_err(|_| ())? {
        if chunk.len() > limit - body.len() {
            return Err(());
        }
        body.extend_from_slice(&chunk);
    }
    Ok(Bytes::from(body))
}

async fn websocket(
    State(state): State<ChatBridge>,
    ws: WebSocketUpgrade,
    request: Request,
) -> Response {
    let Ok(permit) = state.slots.clone().try_acquire_owned() else {
        return capacity_exhausted();
    };
    let suffix = request
        .uri()
        .query()
        .map_or_else(String::new, |query| format!("?{query}"));
    let url = format!("ws://127.0.0.1:{}/api/chat/stream{suffix}", state.port);
    let Ok(mut upstream_request) = url.into_client_request() else {
        return StatusCode::BAD_REQUEST.into_response();
    };
    headers_from(
        request.headers(),
        upstream_request.headers_mut(),
        AUTH_HEADERS,
    );
    let config = WebSocketConfig::default()
        .max_message_size(Some(MAX_WIRE_BYTES))
        .max_frame_size(Some(MAX_WIRE_BYTES))
        .max_write_buffer_size(2 * MAX_WIRE_BYTES);
    let upstream = tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
        result = timeout(CONNECT_TIMEOUT, connect_async_with_config(upstream_request, Some(config), false)) => result,
    };
    let upstream = match upstream {
        Ok(Ok((socket, _))) => socket,
        Ok(Err(tungstenite::Error::Http(rejection))) => {
            let mut headers = HeaderMap::new();
            headers_from(rejection.headers(), &mut headers, REST_RESPONSE_HEADERS);
            return (
                rejection.status(),
                headers,
                rejection.into_body().unwrap_or_default(),
            )
                .into_response();
        }
        Ok(Err(_)) => return StatusCode::BAD_GATEWAY.into_response(),
        Err(_) => return StatusCode::GATEWAY_TIMEOUT.into_response(),
    };
    ws.max_message_size(MAX_INPUT_BYTES)
        .max_frame_size(MAX_INPUT_BYTES)
        .max_write_buffer_size(2 * MAX_WIRE_BYTES)
        .on_upgrade(move |client| async move {
            let _permit = permit;
            let span = tracing::info_span!("chat_bridge", relay = "ws", trace_id = %new_id());
            relay(client, upstream, state.shutdown)
                .instrument(span)
                .await;
        })
}

async fn relay(mut client: WebSocket, mut upstream: Upstream, shutdown: CancellationToken) {
    let result = tokio::select! {
        biased;
        _ = shutdown.cancelled() => "shutdown",
        result = timeout(TURN_TIMEOUT, pump(&mut client, &mut upstream)) => result.unwrap_or("timeout"),
    };
    tracing::info!(result, "chat relay ended");
}

async fn pump(client: &mut WebSocket, upstream: &mut Upstream) -> &'static str {
    use futures_util::SinkExt;
    let (mut client_out, mut client_in) = client.split();
    let (mut upstream_out, mut upstream_in) = upstream.split();

    let toward_upstream = async {
        while let Some(Ok(message)) = client_in.next().await {
            let message = match message {
                Message::Text(text) => UpstreamMessage::Text(text.as_str().into()),
                Message::Binary(bytes) => UpstreamMessage::Binary(bytes),
                Message::Close(frame) => {
                    let frame = frame.map(|frame| tungstenite::protocol::CloseFrame {
                        code: frame.code.into(),
                        reason: frame.reason.as_str().into(),
                    });
                    let _ = timeout(
                        WRITE_TIMEOUT,
                        upstream_out.send(UpstreamMessage::Close(frame)),
                    )
                    .await;
                    break;
                }
                Message::Ping(_) | Message::Pong(_) => continue,
            };
            if !timeout(WRITE_TIMEOUT, upstream_out.send(message))
                .await
                .is_ok_and(|r| r.is_ok())
            {
                return "upstream_write_failed";
            }
        }
        "client_disconnected"
    };

    let toward_client = async {
        while let Some(Ok(message)) = upstream_in.next().await {
            let message = match message {
                UpstreamMessage::Text(text) => Message::Text(text.as_str().into()),
                UpstreamMessage::Binary(bytes) => Message::Binary(bytes),
                UpstreamMessage::Close(frame) => {
                    let frame = frame.map(|frame| axum::extract::ws::CloseFrame {
                        code: frame.code.into(),
                        reason: frame.reason.as_str().into(),
                    });
                    let _ = timeout(WRITE_TIMEOUT, client_out.send(Message::Close(frame))).await;
                    return "upstream_closed";
                }
                _ => continue,
            };
            if !timeout(WRITE_TIMEOUT, client_out.send(message))
                .await
                .is_ok_and(|r| r.is_ok())
            {
                return "client_write_failed";
            }
        }
        "upstream_disconnected"
    };

    tokio::select! {
        biased;
        reason = toward_client => reason,
        reason = toward_upstream => reason,
    }
}
