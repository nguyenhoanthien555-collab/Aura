use std::{
    sync::{
        Arc,
        atomic::{AtomicI64, AtomicUsize, Ordering},
    },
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
use serde_json::json;
use tokio::sync::watch;

use crate::{Transport, unauthorized};

fn unix_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

fn clamp_finite(value: f32, min: f32, max: f32) -> f32 {
    if value.is_finite() {
        value.clamp(min, max)
    } else {
        0.0
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct FaceTrackingHead {
    pub yaw: f32,
    pub pitch: f32,
    pub roll: f32,
    pub x: f32,
    pub y: f32,
}

impl FaceTrackingHead {
    pub fn sanitized(self) -> Self {
        Self {
            yaw: clamp_finite(self.yaw, -1.0, 1.0),
            pitch: clamp_finite(self.pitch, -1.0, 1.0),
            roll: clamp_finite(self.roll, -1.0, 1.0),
            x: clamp_finite(self.x, -1.0, 1.0),
            y: clamp_finite(self.y, -1.0, 1.0),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct FaceTrackingEyes {
    pub blink_left: f32,
    pub blink_right: f32,
    pub gaze_x: f32,
    pub gaze_y: f32,
}

impl FaceTrackingEyes {
    pub fn sanitized(self) -> Self {
        Self {
            blink_left: clamp_finite(self.blink_left, 0.0, 1.0),
            blink_right: clamp_finite(self.blink_right, 0.0, 1.0),
            gaze_x: clamp_finite(self.gaze_x, -1.0, 1.0),
            gaze_y: clamp_finite(self.gaze_y, -1.0, 1.0),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct FaceTrackingMouth {
    pub open: f32,
    pub aa: f32,
    pub ih: f32,
    pub ou: f32,
    pub ee: f32,
    pub oh: f32,
}

impl FaceTrackingMouth {
    pub fn sanitized(self) -> Self {
        Self {
            open: clamp_finite(self.open, 0.0, 1.0),
            aa: clamp_finite(self.aa, 0.0, 1.0),
            ih: clamp_finite(self.ih, 0.0, 1.0),
            ou: clamp_finite(self.ou, 0.0, 1.0),
            ee: clamp_finite(self.ee, 0.0, 1.0),
            oh: clamp_finite(self.oh, 0.0, 1.0),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct FaceTrackingExpressions {
    pub smile: f32,
    pub brow_up: f32,
    pub brow_down: f32,
    pub frown: f32,
}

impl FaceTrackingExpressions {
    pub fn sanitized(self) -> Self {
        Self {
            smile: clamp_finite(self.smile, 0.0, 1.0),
            brow_up: clamp_finite(self.brow_up, 0.0, 1.0),
            brow_down: clamp_finite(self.brow_down, 0.0, 1.0),
            frown: clamp_finite(self.frown, 0.0, 1.0),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct FaceTrackingFrame {
    pub active: bool,
    pub ts: i64,
    pub source: String,
    pub head: FaceTrackingHead,
    pub eyes: FaceTrackingEyes,
    pub mouth: FaceTrackingMouth,
    pub expressions: FaceTrackingExpressions,
}

impl FaceTrackingFrame {
    pub fn sanitized(mut self) -> Self {
        let source = self.source.trim().chars().take(48).collect::<String>();
        self.source = if source.is_empty() {
            "unknown".to_owned()
        } else {
            source
        };
        if self.ts <= 0 {
            self.ts = unix_ms();
        }
        self.head = self.head.sanitized();
        self.eyes = self.eyes.sanitized();
        self.mouth = self.mouth.sanitized();
        self.expressions = self.expressions.sanitized();
        self
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TrackingStatusSnapshot {
    pub active: bool,
    pub source: String,
    pub publisher_count: usize,
    pub subscriber_count: usize,
    pub last_frame_ms: i64,
    pub last_frame: FaceTrackingFrame,
}

/// Latest-frame-wins lock-free relay hub for webcam/motion face tracking.
pub struct TrackingHub {
    tx: watch::Sender<FaceTrackingFrame>,
    publishers: AtomicUsize,
    subscribers: AtomicUsize,
    last_frame_ms: AtomicI64,
}

impl Default for TrackingHub {
    fn default() -> Self {
        Self::new()
    }
}

impl TrackingHub {
    pub fn new() -> Self {
        let (tx, _) = watch::channel(FaceTrackingFrame::default());
        Self {
            tx,
            publishers: AtomicUsize::new(0),
            subscribers: AtomicUsize::new(0),
            last_frame_ms: AtomicI64::new(0),
        }
    }

    pub fn publish(&self, frame: FaceTrackingFrame) -> FaceTrackingFrame {
        let clean = frame.sanitized();
        let now = unix_ms();
        self.last_frame_ms.store(now, Ordering::Relaxed);
        self.tx.send_replace(clean.clone());
        clean
    }

    pub fn subscribe(&self) -> watch::Receiver<FaceTrackingFrame> {
        self.tx.subscribe()
    }

    pub fn deactivate_if_no_publishers(&self) {
        if self.publishers.load(Ordering::Acquire) == 0 && self.tx.borrow().active {
            let reset = FaceTrackingFrame {
                active: false,
                ts: unix_ms(),
                source: "publisher_disconnected".to_owned(),
                ..FaceTrackingFrame::default()
            };
            self.tx.send_replace(reset);
        }
    }

    pub fn status(&self) -> TrackingStatusSnapshot {
        let last_frame = self.tx.borrow().clone();
        let source = if last_frame.source.is_empty() {
            "none".to_owned()
        } else {
            last_frame.source.clone()
        };
        TrackingStatusSnapshot {
            active: last_frame.active,
            source,
            publisher_count: self.publishers.load(Ordering::Acquire),
            subscriber_count: self.subscribers.load(Ordering::Acquire),
            last_frame_ms: self.last_frame_ms.load(Ordering::Relaxed),
            last_frame,
        }
    }
}

#[derive(Deserialize, Default)]
pub(crate) struct TrackingWsQuery {
    token: Option<String>,
    role: Option<String>,
}

#[derive(Clone, Copy)]
struct TrackingRole {
    is_pub: bool,
    is_sub: bool,
}

impl TrackingRole {
    fn parse(raw: Option<&str>) -> Self {
        match raw.map(|s| s.trim().to_ascii_lowercase()).as_deref() {
            Some("publisher") | Some("pub") => Self {
                is_pub: true,
                is_sub: false,
            },
            Some("subscriber") | Some("sub") => Self {
                is_pub: false,
                is_sub: true,
            },
            _ => Self {
                is_pub: true,
                is_sub: true,
            },
        }
    }
}

struct TrackingRoleGuard {
    hub: Arc<TrackingHub>,
    role: TrackingRole,
}

impl TrackingRoleGuard {
    fn enter(hub: Arc<TrackingHub>, role: TrackingRole) -> Self {
        if role.is_pub {
            hub.publishers.fetch_add(1, Ordering::AcqRel);
        }
        if role.is_sub {
            hub.subscribers.fetch_add(1, Ordering::AcqRel);
        }
        Self { hub, role }
    }
}

impl Drop for TrackingRoleGuard {
    fn drop(&mut self) {
        if self.role.is_sub {
            self.hub.subscribers.fetch_sub(1, Ordering::AcqRel);
        }
        if self.role.is_pub {
            self.hub.publishers.fetch_sub(1, Ordering::AcqRel);
            self.hub.deactivate_if_no_publishers();
        }
    }
}

pub(crate) async fn get_tracking_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.tracking.status()).into_response()
}

pub(crate) async fn post_tracking_frame(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(frame): Json<FaceTrackingFrame>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let published = state.tracking.publish(frame);
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "frame": published,
            "status": state.tracking.status(),
        })),
    )
        .into_response()
}

pub(crate) async fn tracking_ws_upgrade(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<TrackingWsQuery>,
    ws: WebSocketUpgrade,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, query.token.as_deref()) {
        return unauthorized(reason);
    }
    let role = TrackingRole::parse(query.role.as_deref());
    ws.on_upgrade(move |socket| handle_tracking_socket(state, socket, role))
}

async fn handle_tracking_socket(state: Transport, socket: WebSocket, role: TrackingRole) {
    let _guard = TrackingRoleGuard::enter(Arc::clone(&state.tracking), role);
    let (mut ws_sink, mut ws_stream) = socket.split();
    let mut rx = state.tracking.subscribe();

    if role.is_sub {
        let initial = rx.borrow_and_update().clone();
        if initial.active
            && let Ok(text) = serde_json::to_string(&initial)
            && ws_sink.send(Message::Text(text.into())).await.is_err()
        {
            return;
        }
    }

    loop {
        tokio::select! {
            changed = rx.changed(), if role.is_sub => {
                if changed.is_err() {
                    break;
                }
                let latest = rx.borrow_and_update().clone();
                if let Ok(text) = serde_json::to_string(&latest)
                    && ws_sink.send(Message::Text(text.into())).await.is_err()
                {
                    break;
                }
            }
            incoming = ws_stream.next() => {
                match incoming {
                    Some(Ok(Message::Text(raw))) => {
                        if role.is_pub
                            && let Ok(frame) = serde_json::from_str::<FaceTrackingFrame>(&raw)
                        {
                            state.tracking.publish(frame);
                        }
                    }
                    Some(Ok(Message::Close(_))) | None | Some(Err(_)) => break,
                    Some(Ok(_)) => {}
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitizes_out_of_range_and_non_finite_values() {
        let frame = FaceTrackingFrame {
            active: true,
            ts: 0,
            source: "  webcam_mediapipe_test_with_a_very_long_name_that_truncates  ".to_owned(),
            head: FaceTrackingHead {
                yaw: 2.5,
                pitch: -3.0,
                roll: f32::NAN,
                x: f32::INFINITY,
                y: -0.4,
            },
            eyes: FaceTrackingEyes {
                blink_left: 1.5,
                blink_right: -0.2,
                gaze_x: 1.8,
                gaze_y: -1.8,
            },
            mouth: FaceTrackingMouth {
                open: 2.0,
                aa: -1.0,
                ih: 0.3,
                ou: f32::NEG_INFINITY,
                ee: 0.4,
                oh: 0.9,
            },
            expressions: FaceTrackingExpressions {
                smile: 1.2,
                brow_up: -0.5,
                brow_down: 0.3,
                frown: f32::NAN,
            },
        };
        let clean = frame.sanitized();
        assert!(clean.ts > 0);
        assert!(clean.source.chars().count() <= 48);
        assert_eq!(clean.head.yaw, 1.0);
        assert_eq!(clean.head.pitch, -1.0);
        assert_eq!(clean.head.roll, 0.0);
        assert_eq!(clean.head.x, 0.0);
        assert_eq!(clean.head.y, -0.4);
        assert_eq!(clean.eyes.blink_left, 1.0);
        assert_eq!(clean.eyes.blink_right, 0.0);
        assert_eq!(clean.eyes.gaze_x, 1.0);
        assert_eq!(clean.eyes.gaze_y, -1.0);
        assert_eq!(clean.mouth.open, 1.0);
        assert_eq!(clean.mouth.aa, 0.0);
        assert_eq!(clean.mouth.ou, 0.0);
        assert_eq!(clean.expressions.smile, 1.0);
        assert_eq!(clean.expressions.brow_up, 0.0);
        assert_eq!(clean.expressions.frown, 0.0);
    }

    #[test]
    fn tracking_hub_deactivates_when_no_publishers_remain() {
        let hub = TrackingHub::new();
        assert!(!hub.status().active);
        hub.publish(FaceTrackingFrame {
            active: true,
            source: "webcam".to_owned(),
            ..FaceTrackingFrame::default()
        });
        assert!(hub.status().active);
        hub.deactivate_if_no_publishers();
        let status = hub.status();
        assert!(!status.active);
        assert_eq!(status.source, "publisher_disconnected");
    }
}
