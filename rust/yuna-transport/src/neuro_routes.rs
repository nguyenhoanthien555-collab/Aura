use std::{
    collections::VecDeque,
    time::{SystemTime, UNIX_EPOCH},
};

use axum::{
    Json,
    extract::{
        Query, State,
        ws::{Message, WebSocket, WebSocketUpgrade},
    },
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::sync::{Mutex, RwLock, mpsc};
use yuna_autonomy::arbiter::{Impulse, ImpulsePriority};
use yuna_world::neuro_sdk::{
    ForcePriority, NeuroAction, NeuroError, NeuroEvent, NeuroSession, NeuroSessionState,
    OutboundMessage,
};

use crate::{Transport, unauthorized};

const MAX_RECENT_EVENTS: usize = 50;

#[derive(Clone, Debug, Serialize)]
pub struct ForcedActionSummary {
    pub state: Option<String>,
    pub query: String,
    pub ephemeral_context: bool,
    pub action_names: Vec<String>,
    pub priority: ForcePriority,
}

#[derive(Clone, Debug, Serialize)]
pub struct NeuroEventRecord {
    pub timestamp_ms: i64,
    pub kind: String,
    pub detail: Value,
}

#[derive(Clone, Debug, Serialize)]
pub struct NeuroHubSnapshot {
    pub connected: bool,
    pub game: Option<String>,
    pub session_state: &'static str,
    pub registered_actions: Vec<NeuroAction>,
    pub pending_action_count: usize,
    pub pending_force: Option<ForcedActionSummary>,
    pub recent_events: VecDeque<NeuroEventRecord>,
}

fn session_state_str(state: NeuroSessionState) -> &'static str {
    match state {
        NeuroSessionState::AwaitingStartup => "awaiting_startup",
        NeuroSessionState::Ready => "ready",
        NeuroSessionState::Cancelled => "cancelled",
    }
}

impl Default for NeuroHubSnapshot {
    fn default() -> Self {
        Self {
            connected: false,
            game: None,
            session_state: session_state_str(NeuroSessionState::AwaitingStartup),
            registered_actions: Vec::new(),
            pending_action_count: 0,
            pending_force: None,
            recent_events: VecDeque::with_capacity(MAX_RECENT_EVENTS),
        }
    }
}

struct ActiveNeuroConnection {
    connection_id: u64,
    session: NeuroSession,
    outbound_tx: mpsc::UnboundedSender<OutboundMessage>,
}

pub struct NeuroHub {
    active: Mutex<Option<ActiveNeuroConnection>>,
    snapshot: RwLock<NeuroHubSnapshot>,
    next_conn_id: std::sync::atomic::AtomicU64,
}

impl Default for NeuroHub {
    fn default() -> Self {
        Self::new()
    }
}

impl NeuroHub {
    pub fn new() -> Self {
        Self {
            active: Mutex::new(None),
            snapshot: RwLock::new(NeuroHubSnapshot::default()),
            next_conn_id: std::sync::atomic::AtomicU64::new(1),
        }
    }

    pub async fn snapshot(&self) -> NeuroHubSnapshot {
        self.snapshot.read().await.clone()
    }

    async fn record_event(&self, kind: &str, detail: Value) {
        let mut snap = self.snapshot.write().await;
        if snap.recent_events.len() >= MAX_RECENT_EVENTS {
            snap.recent_events.pop_front();
        }
        snap.recent_events.push_back(NeuroEventRecord {
            timestamp_ms: unix_ms(),
            kind: kind.to_owned(),
            detail,
        });
    }

    async fn sync_from_session(&self, connected: bool, session: &NeuroSession) {
        let mut snap = self.snapshot.write().await;
        snap.connected = connected;
        snap.game = session.game().map(ToOwned::to_owned);
        snap.session_state = session_state_str(session.state());
        snap.registered_actions = session.registered_actions().values().cloned().collect();
        snap.pending_action_count = session.pending_actions().len();
        snap.pending_force = session.pending_force().map(|force| ForcedActionSummary {
            state: force.state.clone(),
            query: force.query.clone(),
            ephemeral_context: force.ephemeral_context,
            action_names: force.action_names.iter().cloned().collect(),
            priority: force.priority,
        });
    }
}

#[derive(Deserialize, Default)]
pub(crate) struct NeuroWsQuery {
    token: Option<String>,
}

#[derive(Deserialize)]
pub(crate) struct DispatchActionRequest {
    name: String,
    #[serde(default)]
    arguments: Option<Value>,
}

fn unix_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

pub(crate) async fn get_neuro_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.neuro.snapshot().await).into_response()
}

pub(crate) async fn dispatch_neuro_action(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<DispatchActionRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if state.mind.kill_switch().is_triggered() {
        return (
            StatusCode::LOCKED,
            Json(json!({
                "error": "kill_switch_triggered",
                "message": "autonomy kill-switch is active; refusing outbound neuro action",
            })),
        )
            .into_response();
    }

    let mut guard = state.neuro.active.lock().await;
    let Some(conn) = guard.as_mut() else {
        return (
            StatusCode::CONFLICT,
            Json(json!({
                "error": "neuro_disconnected",
                "message": "no active /ws/neuro game session is connected",
            })),
        )
            .into_response();
    };

    match conn.session.dispatch_action(&body.name, body.arguments.as_ref()) {
        Ok(outbound) => {
            if conn.outbound_tx.send(outbound.clone()).is_err() {
                return (
                    StatusCode::CONFLICT,
                    Json(json!({
                        "error": "neuro_channel_closed",
                        "message": "game websocket outbound channel closed",
                    })),
                )
                    .into_response();
            }
            state.neuro.sync_from_session(true, &conn.session).await;
            drop(guard);
            state
                .neuro
                .record_event("action_dispatched", json!({ "name": body.name, "outbound": outbound }))
                .await;
            Json(json!({
                "dispatched": outbound,
            }))
            .into_response()
        }
        Err(err) => neuro_error_response(err),
    }
}

fn neuro_error_response(err: NeuroError) -> Response {
    let status = match &err {
        NeuroError::NotStarted | NeuroError::Cancelled => StatusCode::CONFLICT,
        NeuroError::ActionNotRegistered(_) | NeuroError::ActionNotInForceSet(_) => {
            StatusCode::BAD_REQUEST
        }
        _ => StatusCode::UNPROCESSABLE_ENTITY,
    };
    (
        status,
        Json(json!({
            "error": "neuro_error",
            "message": err.to_string(),
        })),
    )
        .into_response()
}

pub(crate) async fn neuro_ws_upgrade(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<NeuroWsQuery>,
    ws: WebSocketUpgrade,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, query.token.as_deref()) {
        return unauthorized(reason);
    }
    ws.on_upgrade(move |socket| handle_neuro_socket(state, socket))
}

async fn handle_neuro_socket(state: Transport, socket: WebSocket) {
    let conn_id = state
        .neuro
        .next_conn_id
        .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let (outbound_tx, mut outbound_rx) = mpsc::unbounded_channel::<OutboundMessage>();
    let session = NeuroSession::new();
    {
        let mut guard = state.neuro.active.lock().await;
        *guard = Some(ActiveNeuroConnection {
            connection_id: conn_id,
            session,
            outbound_tx,
        });
    }
    state
        .neuro
        .sync_from_session(true, &NeuroSession::new())
        .await;
    state
        .neuro
        .record_event("socket_connected", json!({ "connection_id": conn_id }))
        .await;

    let (mut ws_sink, mut ws_stream) = socket.split();
    let outbound_task = tokio::spawn(async move {
        while let Some(msg) = outbound_rx.recv().await {
            if let Ok(text) = msg.to_json_string()
                && ws_sink.send(Message::Text(text.into())).await.is_err()
            {
                break;
            }
        }
    });

    while let Some(incoming) = ws_stream.next().await {
        match incoming {
            Ok(Message::Text(raw)) => {
                process_inbound_text(&state, conn_id, &raw).await;
            }
            Ok(Message::Close(_)) => break,
            Ok(_) => {}
            Err(_) => break,
        }
    }

    outbound_task.abort();

    let mut guard = state.neuro.active.lock().await;
    if guard.as_ref().is_some_and(|active| active.connection_id == conn_id)
        && let Some(mut old) = guard.take()
    {
        let _ = old.session.cancel();
        state.neuro.sync_from_session(false, &old.session).await;
    }
    drop(guard);
    state
        .neuro
        .record_event("socket_disconnected", json!({ "connection_id": conn_id }))
        .await;
}

async fn process_inbound_text(state: &Transport, conn_id: u64, raw: &str) {
    let result = {
        let mut guard = state.neuro.active.lock().await;
        let Some(conn) = guard.as_mut().filter(|c| c.connection_id == conn_id) else {
            return;
        };
        let res = conn.session.handle_json(raw);
        if res.is_ok() {
            state.neuro.sync_from_session(true, &conn.session).await;
        }
        res
    };

    match result {
        Ok(events) => {
            for ev in events {
                forward_neuro_event(state, ev).await;
            }
        }
        Err(err) => {
            state
                .neuro
                .record_event(
                    "protocol_error",
                    json!({ "error": err.to_string(), "raw": raw }),
                )
                .await;
        }
    }
}

async fn forward_neuro_event(state: &Transport, event: NeuroEvent) {
    let now_ms = unix_ms();
    match event {
        NeuroEvent::Started { game } => {
            state
                .neuro
                .record_event("started", json!({ "game": game }))
                .await;
        }
        NeuroEvent::ContextReceived {
            game,
            message,
            silent,
        } => {
            state
                .neuro
                .record_event(
                    "context",
                    json!({ "game": game, "message": message, "silent": silent }),
                )
                .await;
            if !state.mind.kill_switch().is_triggered() {
                let priority = if silent {
                    ImpulsePriority::Ambient
                } else {
                    ImpulsePriority::Normal
                };
                let impulse = Impulse::new(
                    "neuro_context",
                    format!("neuro:{game}"),
                    priority,
                    message,
                    now_ms,
                );
                state.mind.submit_impulse(impulse).await;
            }
        }
        NeuroEvent::ActionsRegistered { game, names } => {
            state
                .neuro
                .record_event("actions_registered", json!({ "game": game, "names": names }))
                .await;
        }
        NeuroEvent::ActionsUnregistered { game, removed } => {
            state
                .neuro
                .record_event("actions_unregistered", json!({ "game": game, "removed": removed }))
                .await;
        }
        NeuroEvent::ForceRequested { game, request } => {
            let names: Vec<String> = request.action_names.into_iter().collect();
            state
                .neuro
                .record_event(
                    "actions_force",
                    json!({
                        "game": game,
                        "query": request.query,
                        "state": request.state,
                        "action_names": names,
                        "priority": request.priority,
                    }),
                )
                .await;
            if !state.mind.kill_switch().is_triggered() {
                let impulse = Impulse::new(
                    "neuro_force",
                    format!("neuro:{game}"),
                    ImpulsePriority::Critical,
                    format!("[Force: {}] {}", names.join(", "), request.query),
                    now_ms,
                );
                state.mind.submit_impulse(impulse).await;
            }
        }
        NeuroEvent::ActionResultReceived {
            game,
            id,
            action_name,
            success,
            message,
            retry_force_required,
        } => {
            state
                .neuro
                .record_event(
                    "action_result",
                    json!({
                        "game": game,
                        "id": id,
                        "action_name": action_name,
                        "success": success,
                        "message": message,
                        "retry_force_required": retry_force_required,
                    }),
                )
                .await;
        }
        NeuroEvent::SessionCancelled => {
            state
                .neuro
                .record_event("session_cancelled", json!({}))
                .await;
        }
    }
}
