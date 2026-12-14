use std::{
    convert::Infallible,
    path::{Component, Path as FsPath, PathBuf},
    sync::{Arc, RwLock},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use async_stream::stream;
use axum::{
    Json,
    body::Body,
    extract::{Path, Query, State},
    http::{HeaderMap, HeaderValue, StatusCode, header},
    response::{
        IntoResponse, Response,
        sse::{Event, KeepAlive, Sse},
    },
};
use base64::{Engine as _, engine::general_purpose::STANDARD as BASE64_STD};
use futures_util::Stream;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::sync::{
    Mutex, RwLock as AsyncRwLock,
    broadcast::{self, error::RecvError},
};
use yuna_agent::{
    autonomy_dial::{AutonomyLevel, KillSignal, KillSwitch},
    policy::ToolPolicy,
};
use yuna_autonomy::{
    arbiter::{AttentionArbiter, Impulse, ImpulsePriority, PushOutcome, SuppressionWindow},
    chat_queue::{IncomingChatEvent, QueuedChatEvent, ViewerChatQueue},
    inner_mind::{
        InnerMindConfig, InnerMindEngine, InnerMindError, InnerMindEvent, MindContextSnapshot,
        MindThinkInput, MindThinker, ThinkFuture, TickOutcome,
    },
};
use yuna_memory::{
    core_blocks::{CoreMemoryError, CoreMemoryStore},
    diary::DiaryStore,
    graph::TemporalGraphStore,
};
use yuna_voice::{
    audio_dsp::{
        AudioDspConfig, compute_lip_sync_envelope, decode_wav, encode_pcm16_wav,
        process_clause_pcm, stitch_clauses,
    },
    filler_bank::{FillerBank, FillerCategory},
    tts_client::{ClauseSegmenter, ClauseSegmenterConfig, PadEmotionInput, TtsPacing},
};

use crate::{Transport, unauthorized};

const DEFAULT_STUDIO_DIR: &str = "web-studio/dist";

fn default_vrm_path() -> Option<PathBuf> {
    if let Some(explicit) = std::env::var_os("YUNA_VRM_PATH") {
        let candidate = PathBuf::from(explicit);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    let candidates = [
        r"D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm",
        "../YUNA-VTuber/avatar/assets/aura_v0/yuna.vrm",
        "avatar/yuna.vrm",
    ];
    candidates
        .into_iter()
        .map(PathBuf::from)
        .find(|p| p.is_file())
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct LipSyncBroadcast {
    pub frames: Vec<f32>,
    pub frame_ms: u32,
    pub duration_ms: u64,
    pub source: String,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum AvatarCue {
    Smile,
    Wink,
    Surprise,
    Nod,
    Shy,
    Reset,
}

#[derive(Deserialize)]
pub(crate) struct AvatarCueRequest {
    cue: AvatarCue,
}

#[derive(Clone, Copy, Debug)]
enum AvatarEvent {
    Cue(AvatarCue),
    StopSpeech,
}

/// Shared Rust-native inner mind, autonomy dial, and memory/studio hub state.
pub struct MindHub {
    engine: Mutex<InnerMindEngine>,
    kill_switch: KillSwitch,
    autonomy_level: RwLock<AutonomyLevel>,
    last_event: AsyncRwLock<Option<InnerMindEvent>>,
    lip_sync_tx: broadcast::Sender<LipSyncBroadcast>,
    avatar_tx: broadcast::Sender<AvatarEvent>,
    core_blocks: AsyncRwLock<Option<Arc<CoreMemoryStore>>>,
    graph: AsyncRwLock<Option<Arc<TemporalGraphStore>>>,
    diary: AsyncRwLock<Option<Arc<DiaryStore>>>,
    chat_queue: Mutex<ViewerChatQueue>,
    filler_bank: Mutex<FillerBank>,
    studio_dir: RwLock<PathBuf>,
    vrm_path: RwLock<Option<PathBuf>>,
}

impl MindHub {
    pub fn new(initial_level: AutonomyLevel) -> Self {
        let kill_switch = KillSwitch::new();
        let config = InnerMindConfig {
            autonomy_level: initial_level,
            ..InnerMindConfig::default()
        };
        let arbiter = AttentionArbiter::new(128, SuppressionWindow::default());
        let engine = InnerMindEngine::new(
            config,
            arbiter,
            kill_switch.clone(),
            ToolPolicy::default(),
        );
        let studio_dir = std::env::var_os("YUNA_STUDIO_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(DEFAULT_STUDIO_DIR));
        let (lip_sync_tx, _) = broadcast::channel(32);

        Self {
            engine: Mutex::new(engine),
            kill_switch,
            autonomy_level: RwLock::new(initial_level),
            last_event: AsyncRwLock::new(None),
            lip_sync_tx,
            avatar_tx: broadcast::channel(16).0,
            core_blocks: AsyncRwLock::new(None),
            graph: AsyncRwLock::new(None),
            diary: AsyncRwLock::new(None),
            chat_queue: Mutex::new(ViewerChatQueue::default()),
            filler_bank: Mutex::new(FillerBank::with_dir(PathBuf::from("data/fillers"))),
            studio_dir: RwLock::new(studio_dir),
            vrm_path: RwLock::new(default_vrm_path()),
        }
    }

    pub fn publish_lip_sync(&self, payload: LipSyncBroadcast) -> usize {
        self.lip_sync_tx.send(payload).unwrap_or(0)
    }

    pub fn subscribe_lip_sync(&self) -> broadcast::Receiver<LipSyncBroadcast> {
        self.lip_sync_tx.subscribe()
    }

    pub(crate) fn stop_avatar_speech(&self) {
        let _ = self.avatar_tx.send(AvatarEvent::StopSpeech);
    }

    pub async fn pop_next_chat_event(&self) -> Option<QueuedChatEvent> {
        let focus_mode = self.snapshot().await.in_focus_mode;
        let now_ms = unix_ms();
        let mut queue = self.chat_queue.lock().await;
        queue.pop(now_ms, focus_mode)
    }

    pub async fn set_focus_mode(&self, in_focus: bool) {
        let mut engine = self.engine.lock().await;
        engine.arbiter_mut().window.in_focus_mode = in_focus;
    }

    pub fn kill_switch(&self) -> KillSwitch {
        self.kill_switch.clone()
    }

    pub fn autonomy_level(&self) -> AutonomyLevel {
        *self.autonomy_level.read().expect("autonomy lock")
    }

    pub async fn set_autonomy_level(&self, level: AutonomyLevel) {
        *self.autonomy_level.write().expect("autonomy lock") = level;
        let mut engine = self.engine.lock().await;
        engine.set_autonomy_level(level);
    }

    pub async fn set_core_blocks(&self, store: Arc<CoreMemoryStore>) {
        *self.core_blocks.write().await = Some(store);
    }

    pub async fn core_blocks_store(&self) -> Option<Arc<CoreMemoryStore>> {
        self.core_blocks.read().await.clone()
    }

    pub async fn set_graph(&self, store: Arc<TemporalGraphStore>) {
        *self.graph.write().await = Some(store);
    }

    pub async fn set_diary(&self, store: Arc<DiaryStore>) {
        *self.diary.write().await = Some(store);
    }

    pub fn set_studio_dir(&self, path: PathBuf) {
        *self.studio_dir.write().expect("studio_dir lock") = path;
    }

    pub fn studio_dir(&self) -> PathBuf {
        self.studio_dir.read().expect("studio_dir lock").clone()
    }

    pub fn set_vrm_path(&self, path: Option<PathBuf>) {
        *self.vrm_path.write().expect("vrm_path lock") = path;
    }

    pub fn vrm_path(&self) -> Option<PathBuf> {
        self.vrm_path.read().expect("vrm_path lock").clone()
    }

    pub async fn submit_impulse(&self, impulse: Impulse) -> PushOutcome {
        let mut engine = self.engine.lock().await;
        engine.arbiter_mut().submit(impulse)
    }

    pub async fn step_tick(
        &self,
        ctx: MindContextSnapshot,
        thinker: &dyn MindThinker,
    ) -> Result<TickOutcome, InnerMindError> {
        let mut engine = self.engine.lock().await;
        let outcome = engine.step_once(ctx.clone(), thinker).await?;
        let event = InnerMindEvent {
            tick_index: engine.tick_count(),
            now_ms: ctx.now_ms,
            outcome: outcome.clone(),
            affect: *engine.affect(),
            mood: engine.affect().mood(),
            autonomy_level: engine.autonomy_level(),
        };
        drop(engine);
        *self.last_event.write().await = Some(event);
        Ok(outcome)
    }

    pub async fn set_mood_preset(&self, mood: yuna_brain::mood::Mood) -> MindSnapshotPayload {
        {
            let mut engine = self.engine.lock().await;
            let (pad, drives) = match mood {
                yuna_brain::mood::Mood::Neutral => (
                    yuna_brain::emotion_pad::PadState::new(0.0, 0.0, 0.0),
                    yuna_brain::emotion_pad::DriveState::default(),
                ),
                yuna_brain::mood::Mood::Focused => (
                    yuna_brain::emotion_pad::PadState::new(0.20, 0.12, 0.45),
                    yuna_brain::emotion_pad::DriveState {
                        boredom: 0.08,
                        curiosity: 0.45,
                        social_energy: 0.80,
                        playfulness: 0.35,
                    },
                ),
                yuna_brain::mood::Mood::Happy => (
                    yuna_brain::emotion_pad::PadState::new(0.55, 0.15, 0.20),
                    yuna_brain::emotion_pad::DriveState {
                        boredom: 0.05,
                        curiosity: 0.45,
                        social_energy: 0.85,
                        playfulness: 0.55,
                    },
                ),
                yuna_brain::mood::Mood::Curious => (
                    yuna_brain::emotion_pad::PadState::new(0.15, 0.42, 0.15),
                    yuna_brain::emotion_pad::DriveState {
                        boredom: 0.08,
                        curiosity: 0.78,
                        social_energy: 0.72,
                        playfulness: 0.38,
                    },
                ),
                yuna_brain::mood::Mood::Teasing => (
                    yuna_brain::emotion_pad::PadState::new(0.42, 0.38, 0.35),
                    yuna_brain::emotion_pad::DriveState {
                        boredom: 0.10,
                        curiosity: 0.50,
                        social_energy: 0.75,
                        playfulness: 0.80,
                    },
                ),
                yuna_brain::mood::Mood::Sleepy => (
                    yuna_brain::emotion_pad::PadState::new(-0.12, -0.48, -0.20),
                    yuna_brain::emotion_pad::DriveState {
                        boredom: 0.40,
                        curiosity: 0.15,
                        social_energy: 0.25,
                        playfulness: 0.15,
                    },
                ),
            };
            *engine.affect_mut() = yuna_brain::emotion_pad::AffectState::new(pad, drives);
        }
        self.snapshot().await
    }

    pub async fn snapshot(&self) -> MindSnapshotPayload {
        let (rx_snapshot, affect, mood, tick_count, autonomy_level, pending_impulses, in_focus, in_voice) = {
            let engine = self.engine.lock().await;
            (
                engine.kill_switch().snapshot(),
                *engine.affect(),
                engine.affect().mood(),
                engine.tick_count(),
                engine.autonomy_level(),
                engine.arbiter().queue.len(),
                engine.arbiter().window.in_focus_mode,
                engine.arbiter().window.in_voice_call,
            )
        };
        let last_event = self.last_event.read().await.clone();
        let has_core_blocks = self.core_blocks.read().await.is_some();
        let has_graph = self.graph.read().await.is_some();
        let has_diary = self.diary.read().await.is_some();

        MindSnapshotPayload {
            autonomy_level,
            kill_switch: rx_snapshot,
            affect,
            mood: mood.as_str().to_owned(),
            tick_count,
            pending_impulses,
            in_focus_mode: in_focus,
            in_voice_call: in_voice,
            last_event,
            stores: StoreAvailability {
                core_blocks: has_core_blocks,
                graph: has_graph,
                diary: has_diary,
            },
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct StoreAvailability {
    pub core_blocks: bool,
    pub graph: bool,
    pub diary: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct MindSnapshotPayload {
    pub autonomy_level: AutonomyLevel,
    pub kill_switch: KillSignal,
    pub affect: yuna_brain::emotion_pad::AffectState,
    pub mood: String,
    pub tick_count: u64,
    pub pending_impulses: usize,
    pub in_focus_mode: bool,
    pub in_voice_call: bool,
    pub last_event: Option<InnerMindEvent>,
    pub stores: StoreAvailability,
}

pub(crate) fn mood_snapshot_from_mind(
    snap: &MindSnapshotPayload,
) -> yuna_world::game_engine::osu_queue::YunaMoodSnapshot {
    yuna_world::game_engine::osu_queue::YunaMoodSnapshot {
        mood: snap.mood.clone(),
        pleasure: snap.affect.pad.pleasure,
        arousal: snap.affect.pad.arousal,
        dominance: snap.affect.pad.dominance,
        social_energy: snap.affect.drives.social_energy,
        playfulness: snap.affect.drives.playfulness,
        boredom: snap.affect.drives.boredom,
    }
}

/// Deterministic offline-capable Tier-1 thinker for manual ticks and heartbeats.
struct DeterministicMindThinker;

impl MindThinker for DeterministicMindThinker {
    fn think<'a>(&'a self, input: &'a MindThinkInput) -> ThinkFuture<'a> {
        Box::pin(async move {
            let (intent, spoken_text, thought, delta) = if let Some(ref impulse) = input.impulse {
                let should_speak = !matches!(input.autonomy_level, AutonomyLevel::L0 | AutonomyLevel::L1);
                if should_speak {
                    (
                        "speak",
                        Some(format!("Mình vừa chú ý tới: {}", impulse.summary)),
                        format!("Noticed {} impulse: {}", impulse.kind, impulse.summary),
                        (0.04, 0.08, 0.02),
                    )
                } else {
                    (
                        "reflect",
                        None,
                        format!(
                            "Observing {} impulse ({}); staying quiet at {}.",
                            impulse.kind,
                            impulse.summary,
                            input.autonomy_level.as_str()
                        ),
                        (0.01, 0.03, 0.0),
                    )
                }
            } else {
                let thought = if let Some(note) = &input.context.recent_context_note {
                    format!("Reflecting quietly on context: {note}")
                } else {
                    format!(
                        "Inner check-in #{} (mood={}, boredom={:.2}, curiosity={:.2}).",
                        input.tick_index,
                        input.mood.as_str(),
                        input.affect.drives.boredom,
                        input.affect.drives.curiosity
                    )
                };
                ("reflect", None, thought, (0.01, 0.0, 0.01))
            };

            let payload = json!({
                "inner_thought": thought,
                "pad_delta": {
                    "pleasure": delta.0,
                    "arousal": delta.1,
                    "dominance": delta.2
                },
                "intent": intent,
                "spoken_text": spoken_text,
                "tool_request": Value::Null,
            });
            Ok(payload.to_string())
        })
    }
}

#[derive(Deserialize, Default)]
pub(crate) struct StreamQuery {
    token: Option<String>,
}

#[derive(Deserialize, Default)]
pub(crate) struct MindTickRequest {
    now_ms: Option<i64>,
    #[serde(default)]
    screen_delta: f64,
    #[serde(default)]
    audio_activity: f64,
    active_goal: Option<String>,
    recent_context_note: Option<String>,
    in_focus_mode: Option<bool>,
    in_voice_call: Option<bool>,
    impulse_summary: Option<String>,
    impulse_kind: Option<String>,
    impulse_priority: Option<String>,
}

#[derive(Deserialize)]
pub(crate) struct AutonomyLevelRequest {
    level: String,
}

#[derive(Deserialize, Default)]
pub(crate) struct KillSwitchRequest {
    active: Option<bool>,
    triggered: Option<bool>,
    action: Option<String>,
    reason: Option<String>,
}

#[derive(Deserialize, Default)]
pub(crate) struct CoreBlockUpdateRequest {
    append: Option<String>,
    old_text: Option<String>,
    new_text: Option<String>,
    content: Option<String>,
    description: Option<String>,
    char_limit: Option<usize>,
}

#[derive(Deserialize, Default)]
pub(crate) struct GraphQuery {
    entities: Option<String>,
    valid_at: Option<String>,
    known_at: Option<String>,
    history_source: Option<String>,
    history_relation: Option<String>,
    limit: Option<u32>,
}

#[derive(Deserialize, Default)]
pub(crate) struct DiaryQuery {
    limit: Option<u32>,
    digest_limit: Option<u32>,
    seed_limit: Option<u32>,
}

fn unix_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

pub(crate) async fn get_mind_state(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.mind.snapshot().await).into_response()
}

pub(crate) async fn mind_stream(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<StreamQuery>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, query.token.as_deref()) {
        return unauthorized(reason);
    }

    let mut rx = {
        let engine = state.mind.engine.lock().await;
        engine.subscribe_events()
    };
    let mut lip_rx = state.mind.subscribe_lip_sync();
    let mut avatar_rx = state.mind.avatar_tx.subscribe();
    let mut kill_rx = state.mind.kill_switch.subscribe();
    let initial = state.mind.snapshot().await;

    let sse_stream: std::pin::Pin<
        Box<dyn Stream<Item = Result<Event, Infallible>> + Send>,
    > = Box::pin(stream! {
        if let Ok(event) = Event::default().event("snapshot").json_data(&initial) {
            yield Ok(event);
        }
        loop {
            tokio::select! {
                res = rx.recv() => match res {
                    Ok(ev) => {
                        if let Ok(event) = Event::default().event("mind_event").json_data(&ev) {
                            yield Ok(event);
                        }
                    }
                    Err(RecvError::Lagged(_)) => continue,
                    Err(RecvError::Closed) => break,
                },
                res = kill_rx.changed() => {
                    if res.is_err() {
                        break;
                    }
                    let signal = kill_rx.borrow_and_update().clone();
                    if let Ok(event) = Event::default().event("kill_switch").json_data(signal) {
                        yield Ok(event);
                    }
                },
                res = avatar_rx.recv() => match res {
                    Ok(AvatarEvent::StopSpeech) => {
                        yield Ok(Event::default().event("stop_speech").data("stop"));
                    }
                    Ok(AvatarEvent::Cue(cue)) => {
                        if let Ok(event) = Event::default().event("avatar_cue").json_data(cue) {
                            yield Ok(event);
                        }
                    }
                    Err(RecvError::Lagged(_)) => continue,
                    Err(RecvError::Closed) => break,
                },
                res = lip_rx.recv() => match res {
                    Ok(lip) => {
                        if let Ok(event) = Event::default().event("lip_sync").json_data(&lip) {
                            yield Ok(event);
                        }
                    }
                    Err(RecvError::Lagged(_)) => continue,
                    Err(RecvError::Closed) => break,
                },
            }
        }
    });

    Sse::new(sse_stream)
        .keep_alive(KeepAlive::new().interval(Duration::from_secs(15)).text("heartbeat"))
        .into_response()
}

pub(crate) async fn push_avatar_cue(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<AvatarCueRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if state.mind.kill_switch.is_triggered() {
        return (StatusCode::CONFLICT, Json(json!({"error": "kill_switch_active"}))).into_response();
    }
    let receivers = state.mind.avatar_tx.send(AvatarEvent::Cue(body.cue)).unwrap_or(0);
    Json(json!({"cue": body.cue, "receivers": receivers})).into_response()
}

pub(crate) async fn trigger_mind_tick(
    State(state): State<Transport>,
    headers: HeaderMap,
    payload: Option<Json<MindTickRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let body = payload.map(|Json(v)| v).unwrap_or_default();
    let now_ms = body.now_ms.unwrap_or_else(unix_ms);

    if let Some(summary) = body.impulse_summary.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let priority = body
            .impulse_priority
            .as_deref()
            .and_then(ImpulsePriority::parse)
            .unwrap_or(ImpulsePriority::Normal);
        let kind = body
            .impulse_kind
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or("studio_stimulus");
        let impulse = Impulse::new(kind, "api", priority, summary, now_ms);
        state.mind.submit_impulse(impulse).await;
    }

    let ctx = MindContextSnapshot {
        now_ms,
        screen_delta: body.screen_delta,
        audio_activity: body.audio_activity,
        active_goal: body.active_goal,
        recent_context_note: body.recent_context_note,
        in_focus_mode: body.in_focus_mode,
        in_voice_call: body.in_voice_call,
    };

    let thinker = DeterministicMindThinker;
    match state.mind.step_tick(ctx, &thinker).await {
        Ok(outcome) => {
            let snapshot = state.mind.snapshot().await;
            Json(json!({
                "outcome": outcome,
                "state": snapshot,
            }))
            .into_response()
        }
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({
                "error": "mind_tick_failed",
                "message": err.to_string(),
            })),
        )
            .into_response(),
    }
}

fn autonomy_label(level: AutonomyLevel) -> &'static str {
    match level {
        AutonomyLevel::L0 => "Observe only (no proactive speech or autonomous tools)",
        AutonomyLevel::L1 => "Proactive speech + safe read-only tools",
        AutonomyLevel::L2 => "Co-pilot (proposes sensitive tools with confirmation)",
        AutonomyLevel::L3 => "Trusted workflow (auto-executes allowlisted safe/sensitive tools)",
        AutonomyLevel::L4 => "Full companion mode (autonomous within policy & kill-switch)",
    }
}

pub(crate) async fn set_autonomy_level(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<AutonomyLevelRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(level) = AutonomyLevel::parse(&body.level) else {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "error": "invalid_autonomy_level",
                "message": "autonomy level must be one of L0, L1, L2, L3, L4",
            })),
        )
            .into_response();
    };
    state.mind.set_autonomy_level(level).await;
    Json(json!({
        "autonomy_level": level.as_str(),
        "label": autonomy_label(level),
    }))
    .into_response()
}

pub(crate) async fn kill_switch_control(
    State(state): State<Transport>,
    headers: HeaderMap,
    payload: Option<Json<KillSwitchRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let body = payload.map(|Json(v)| v).unwrap_or_default();
    let requested = body.active.or(body.triggered);
    let should_reset = body
        .action
        .as_deref()
        .is_some_and(|a| a.eq_ignore_ascii_case("reset"))
        || requested == Some(false);

    if should_reset {
        state.mind.kill_switch.reset();
    } else {
        let reason = body
            .reason
            .unwrap_or_else(|| "api_panic_kill".to_owned());
        state.mind.kill_switch.trigger(reason);
    }

    Json(json!({
        "kill_switch": state.mind.kill_switch.snapshot(),
    }))
    .into_response()
}

pub(crate) async fn get_core_blocks(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let guard = state.mind.core_blocks.read().await;
    let Some(store) = guard.as_ref() else {
        return Json(json!({
            "enabled": false,
            "blocks": [],
        }))
        .into_response();
    };
    match store.list_blocks().await {
        Ok(blocks) => Json(json!({
            "enabled": true,
            "blocks": blocks,
        }))
        .into_response(),
        Err(err) => core_memory_error_response(err),
    }
}

pub(crate) async fn update_core_block(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(key): Path<String>,
    Json(body): Json<CoreBlockUpdateRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let guard = state.mind.core_blocks.read().await;
    let Some(store) = guard.as_ref().cloned() else {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({
                "error": "core_memory_unavailable",
                "message": "core memory store is not configured",
            })),
        )
            .into_response();
    };
    drop(guard);

    let updated_at = unix_ms().to_string();
    let res = if let (Some(old_text), Some(new_text)) = (body.old_text.as_deref(), body.new_text.as_deref()) {
        store.replace(&key, old_text, new_text, &updated_at).await
    } else if let Some(addition) = body.append.as_deref() {
        store.append(&key, addition, &updated_at).await
    } else if let Some(content) = body.content.as_deref() {
        if body.description.is_some() || body.char_limit.is_some() {
            let desc = body.description.as_deref().unwrap_or("");
            let limit = body.char_limit.unwrap_or(2000);
            if let Err(err) = store.ensure_block(&key, desc, limit).await {
                return core_memory_error_response(err);
            }
        }
        store.set_content(&key, content, &updated_at).await
    } else if let Some(limit) = body.char_limit {
        store.set_budget(&key, limit).await
    } else {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "error": "missing_edit_operation",
                "message": "provide content, append, old_text+new_text, or char_limit",
            })),
        )
            .into_response();
    };

    match res {
        Ok(block) => Json(json!({ "block": block })).into_response(),
        Err(err) => core_memory_error_response(err),
    }
}

fn core_memory_error_response(err: CoreMemoryError) -> Response {
    let (status, code) = match &err {
        CoreMemoryError::InvalidInput(_) => (StatusCode::BAD_REQUEST, "invalid_input"),
        CoreMemoryError::SecretRejected(_) => {
            (StatusCode::UNPROCESSABLE_ENTITY, "secret_redacted_or_rejected")
        }
        CoreMemoryError::UnknownBlock(_) | CoreMemoryError::TargetNotFound { .. } => {
            (StatusCode::NOT_FOUND, "block_or_target_not_found")
        }
        CoreMemoryError::BudgetExceeded { .. } => {
            (StatusCode::UNPROCESSABLE_ENTITY, "char_limit_exceeded")
        }
        CoreMemoryError::Sqlx(_) => (StatusCode::INTERNAL_SERVER_ERROR, "storage_error"),
    };
    (
        status,
        Json(json!({
            "error": code,
            "message": err.to_string(),
        })),
    )
        .into_response()
}

pub(crate) async fn get_memory_graph(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<GraphQuery>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let guard = state.mind.graph.read().await;
    let Some(store) = guard.as_ref().cloned() else {
        return Json(json!({
            "enabled": false,
            "triples": [],
            "history": [],
        }))
        .into_response();
    };
    drop(guard);

    let limit = query.limit.unwrap_or(50).min(200);
    if let (Some(src), Some(rel)) = (query.history_source.as_deref(), query.history_relation.as_deref()) {
        return match store.get_relation_history(src, rel).await {
            Ok(history) => Json(json!({
                "enabled": true,
                "mode": "relation_history",
                "history": history,
            }))
            .into_response(),
            Err(err) => (
                StatusCode::BAD_REQUEST,
                Json(json!({ "error": "graph_query_failed", "message": err.to_string() })),
            )
                .into_response(),
        };
    }

    let entity_list: Vec<String> = query
        .entities
        .as_deref()
        .unwrap_or("")
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToOwned::to_owned)
        .collect();

    let triples = if entity_list.is_empty() {
        store.list_recent_active_triples(limit).await
    } else {
        let refs: Vec<&str> = entity_list.iter().map(String::as_str).collect();
        match (query.valid_at.as_deref(), query.known_at.as_deref()) {
            (Some(v), Some(k)) => store.query_bitemporal_subgraph(&refs, v, k, limit).await,
            (Some(v), None) => store.query_subgraph_at(&refs, v, limit).await,
            _ => store.query_active_subgraph(&refs, limit).await,
        }
    };

    match triples {
        Ok(triples) => Json(json!({
            "enabled": true,
            "triples": triples,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::BAD_REQUEST,
            Json(json!({ "error": "graph_query_failed", "message": err.to_string() })),
        )
            .into_response(),
    }
}

pub(crate) async fn get_memory_diary(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<DiaryQuery>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let guard = state.mind.diary.read().await;
    let Some(store) = guard.as_ref().cloned() else {
        return Json(json!({
            "enabled": false,
            "entries": [],
            "digests": [],
            "pending_goal_seeds": [],
        }))
        .into_response();
    };
    drop(guard);

    let limit = query.limit.unwrap_or(20).min(100);
    let digest_limit = query.digest_limit.unwrap_or(7).min(30);
    let seed_limit = query.seed_limit.unwrap_or(10).min(50);

    match tokio::try_join!(
        store.recent_entries(limit),
        store.recent_digests(digest_limit),
        store.list_pending_goal_seeds(seed_limit),
    ) {
        Ok((entries, digests, pending_goal_seeds)) => Json(json!({
            "enabled": true,
            "entries": entries,
            "digests": digests,
            "pending_goal_seeds": pending_goal_seeds,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": "diary_query_failed", "message": err.to_string() })),
        )
            .into_response(),
    }
}

pub(crate) async fn serve_studio_index(State(state): State<Transport>) -> Response {
    serve_studio_file(&state.mind.studio_dir(), "index.html").await
}

pub(crate) async fn serve_studio_asset(
    State(state): State<Transport>,
    Path(asset_path): Path<String>,
) -> Response {
    serve_studio_file(&state.mind.studio_dir(), &asset_path).await
}

async fn serve_studio_file(base_dir: &FsPath, rel_path: &str) -> Response {
    let trimmed = rel_path.trim_start_matches('/');
    let rel = if trimmed.is_empty() {
        FsPath::new("index.html")
    } else {
        FsPath::new(trimmed)
    };

    for component in rel.components() {
        if !matches!(component, Component::Normal(_)) {
            return (StatusCode::BAD_REQUEST, "invalid studio asset path").into_response();
        }
    }

    let mut candidate = base_dir.to_path_buf();
    candidate.push(rel);
    let fallback_index = base_dir.join("index.html");
    let has_extension = rel.extension().is_some();

    let resolved = tokio::task::spawn_blocking(move || -> Result<(PathBuf, Vec<u8>), StatusCode> {
        let target = if candidate.is_file() {
            candidate
        } else if !has_extension && fallback_index.is_file() {
            fallback_index
        } else {
            return Err(if fallback_index.is_file() {
                StatusCode::NOT_FOUND
            } else {
                StatusCode::SERVICE_UNAVAILABLE
            });
        };
        std::fs::read(&target)
            .map(|bytes| (target, bytes))
            .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)
    })
    .await;

    match resolved {
        Ok(Ok((path, bytes))) => {
            let mime = content_type_for(&path);
            let mut resp = Response::new(Body::from(bytes));
            *resp.status_mut() = StatusCode::OK;
            resp.headers_mut()
                .insert(header::CONTENT_TYPE, HeaderValue::from_static(mime));
            let cache_val = if mime.starts_with("text/html") {
                "no-cache"
            } else {
                "public, max-age=3600"
            };
            resp.headers_mut()
                .insert(header::CACHE_CONTROL, HeaderValue::from_static(cache_val));
            resp
        }
        Ok(Err(StatusCode::SERVICE_UNAVAILABLE)) => (
            StatusCode::SERVICE_UNAVAILABLE,
            [(header::CONTENT_TYPE, "text/html; charset=utf-8")],
            "<!doctype html><html><body style=\"background:#1E1B29;color:#F3EFFA;font-family:sans-serif;padding:2rem\"><h1>YUNA Web Studio Not Built</h1><p>Build <code>web-studio/dist</code> with <code>pnpm run build</code> to enable <code>/studio</code>.</p></body></html>",
        )
            .into_response(),
        Ok(Err(status)) => (status, "studio asset unavailable").into_response(),
        Err(_) => (StatusCode::INTERNAL_SERVER_ERROR, "studio read failed").into_response(),
    }
}

fn content_type_for(path: &FsPath) -> &'static str {
    match path.extension().and_then(|s| s.to_str()).unwrap_or("") {
        "html" => "text/html; charset=utf-8",
        "js" | "mjs" => "application/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" => "application/json; charset=utf-8",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "ico" => "image/x-icon",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "wasm" => "application/wasm",
        "txt" => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

pub(crate) async fn serve_vrm_avatar(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    let Some(path) = state.mind.vrm_path() else {
        return (
            StatusCode::NOT_FOUND,
            Json(json!({
                "error": "vrm_not_configured",
                "message": "no yuna.vrm model file found on disk",
            })),
        )
            .into_response();
    };

    let req_etag = headers
        .get(header::IF_NONE_MATCH)
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned);

    enum VrmReadOutcome {
        NotModified(String),
        Body { etag: String, data: Vec<u8> },
    }

    let result = tokio::task::spawn_blocking(move || {
        let meta = std::fs::metadata(&path).map_err(|err| {
            if err.kind() == std::io::ErrorKind::NotFound {
                StatusCode::NOT_FOUND
            } else {
                StatusCode::INTERNAL_SERVER_ERROR
            }
        })?;
        if !meta.is_file() {
            return Err(StatusCode::NOT_FOUND);
        }
        let mtime_nanos = meta
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let etag = format!("W/\"{}-{}\"", meta.len(), mtime_nanos);
        if req_etag.as_deref() == Some(etag.as_str()) {
            return Ok(VrmReadOutcome::NotModified(etag));
        }
        let data = std::fs::read(&path).map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
        Ok(VrmReadOutcome::Body { etag, data })
    })
    .await;

    match result {
        Ok(Ok(VrmReadOutcome::NotModified(etag))) => {
            let mut resp = Response::new(Body::empty());
            *resp.status_mut() = StatusCode::NOT_MODIFIED;
            if let Ok(val) = HeaderValue::from_str(&etag) {
                resp.headers_mut().insert(header::ETAG, val);
            }
            resp.headers_mut().insert(
                header::ACCESS_CONTROL_ALLOW_ORIGIN,
                HeaderValue::from_static("*"),
            );
            resp.headers_mut().insert(
                header::CACHE_CONTROL,
                HeaderValue::from_static("public, max-age=86400"),
            );
            resp
        }
        Ok(Ok(VrmReadOutcome::Body { etag, data })) => {
            let mut resp = Response::new(Body::from(data));
            *resp.status_mut() = StatusCode::OK;
            resp.headers_mut().insert(
                header::CONTENT_TYPE,
                HeaderValue::from_static("model/gltf-binary"),
            );
            if let Ok(val) = HeaderValue::from_str(&etag) {
                resp.headers_mut().insert(header::ETAG, val);
            }
            resp.headers_mut().insert(
                header::ACCESS_CONTROL_ALLOW_ORIGIN,
                HeaderValue::from_static("*"),
            );
            resp.headers_mut().insert(
                header::CACHE_CONTROL,
                HeaderValue::from_static("public, max-age=86400"),
            );
            resp
        }
        Ok(Err(status)) => (
            status,
            Json(json!({
                "error": "vrm_unavailable",
                "message": "configured yuna.vrm file could not be read",
            })),
        )
            .into_response(),
        Err(_) => (StatusCode::INTERNAL_SERVER_ERROR, "vrm read failed").into_response(),
    }
}

#[derive(Deserialize)]
pub(crate) struct VoicePlanRequest {
    text: String,
    first_clause_min_chars: Option<usize>,
    max_clause_chars: Option<usize>,
    crossfade_ms: Option<u32>,
}

#[derive(Serialize)]
struct PlannedVoiceClause {
    index: usize,
    text: String,
    pause_ms: u32,
    crossfade_ms: u32,
}

fn clause_pause_ms(clause: &str, scale: f32) -> u32 {
    let last = clause.trim_end().chars().last().unwrap_or(' ');
    let base_ms: f32 = match last {
        '.' | '!' | '?' | '…' => 190.0,
        ',' | ';' | ':' | '—' | '-' => 95.0,
        _ => 65.0,
    };
    (base_ms * scale.clamp(0.65, 1.4)).round() as u32
}

pub(crate) async fn plan_voice_clauses(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<VoicePlanRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let trimmed = body.text.trim();
    if trimmed.is_empty() {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "error": "empty_text",
                "message": "text must not be empty",
            })),
        )
            .into_response();
    }

    let snap = state.mind.snapshot().await;
    let pacing = TtsPacing::from_pad(PadEmotionInput {
        pleasure: snap.affect.pad.pleasure as f32,
        arousal: snap.affect.pad.arousal as f32,
        dominance: snap.affect.pad.dominance as f32,
    });

    let first_min = body.first_clause_min_chars.unwrap_or(24).clamp(12, 80);
    let max_chars = body.max_clause_chars.unwrap_or(140).clamp(48, 220);
    let crossfade_ms = body.crossfade_ms.unwrap_or(20).min(80);

    // Phase 1: break quickly on the first clause for <1s TTFA; Phase 2: preserve coherent longer phrases.
    let mut seg = ClauseSegmenter::new(ClauseSegmenterConfig {
        min_soft_clause_chars: first_min,
        max_clause_chars: max_chars,
    });
    let raw_clauses = seg.push_delta(trimmed);
    let mut all_clauses = raw_clauses;
    all_clauses.extend(seg.flush_all());

    let mut merged: Vec<String> = Vec::with_capacity(all_clauses.len());
    for (idx, clause) in all_clauses.into_iter().enumerate() {
        if idx == 0 {
            merged.push(clause);
        } else if let Some(prev) = merged.last_mut()
            && idx > 1
            && prev.chars().count() < 55
            && prev.chars().count() + 1 + clause.chars().count() <= max_chars
        {
            prev.push(' ');
            prev.push_str(&clause);
        } else {
            merged.push(clause);
        }
    }

    let total = merged.len();
    let planned: Vec<PlannedVoiceClause> = merged
        .into_iter()
        .enumerate()
        .map(|(index, clause)| {
            let pause_ms = if index + 1 == total {
                0
            } else {
                clause_pause_ms(&clause, pacing.pause_scale)
            };
            PlannedVoiceClause {
                index,
                text: clause,
                pause_ms,
                crossfade_ms: if index + 1 == total { 0 } else { crossfade_ms },
            }
        })
        .collect();

    Json(json!({
        "mood": snap.mood,
        "pacing": pacing,
        "clause_count": planned.len(),
        "clauses": planned,
    }))
    .into_response()
}

#[derive(Deserialize)]
pub(crate) struct ProcessVoiceChunkRequest {
    wav_b64: String,
    warmth_db: Option<f32>,
    gain_db: Option<f32>,
    limiter_ceiling: Option<f32>,
    trim_pad_ms: Option<u32>,
    frame_ms: Option<u32>,
    broadcast_lip_sync: Option<bool>,
}

pub(crate) async fn process_voice_chunk(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<ProcessVoiceChunkRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let raw_bytes = match BASE64_STD.decode(body.wav_b64.trim()) {
        Ok(b) => b,
        Err(_) => {
            return (
                StatusCode::BAD_REQUEST,
                Json(json!({ "error": "invalid_base64", "message": "wav_b64 must be valid base64" })),
            )
                .into_response();
        }
    };
    let wav = match decode_wav(&raw_bytes) {
        Ok(w) => w,
        Err(err) => {
            return (
                StatusCode::BAD_REQUEST,
                Json(json!({ "error": "invalid_wav", "message": err.to_string() })),
            )
                .into_response();
        }
    };
    let cfg = AudioDspConfig {
        warmth_db: body.warmth_db.unwrap_or(0.0),
        gain_db: body.gain_db.unwrap_or(0.0),
        limiter_ceiling: body.limiter_ceiling.unwrap_or(0.95),
        trim_pad_ms: body.trim_pad_ms.unwrap_or(20),
        ..AudioDspConfig::default()
    };
    let frame_ms = body.frame_ms.unwrap_or(20).clamp(5, 100);
    let processed = process_clause_pcm(&wav.samples, wav.sample_rate, &cfg);
    let duration_ms = ((processed.len() as u64 * 1_000) / u64::from(wav.sample_rate)) as u64;
    let lip_sync_frames = compute_lip_sync_envelope(&processed, wav.sample_rate, frame_ms);
    if body.broadcast_lip_sync.unwrap_or(true) && !lip_sync_frames.is_empty() {
        state.mind.publish_lip_sync(LipSyncBroadcast {
            frames: lip_sync_frames.clone(),
            frame_ms,
            duration_ms,
            source: "process_chunk".into(),
        });
    }
    let out_wav = encode_pcm16_wav(&processed, wav.sample_rate);

    Json(json!({
        "wav_b64": BASE64_STD.encode(out_wav),
        "sample_rate": wav.sample_rate,
        "duration_ms": duration_ms,
        "frame_ms": frame_ms,
        "lip_sync_frames": lip_sync_frames,
    }))
    .into_response()
}

#[derive(Deserialize)]
pub(crate) struct StitchChunkItem {
    wav_b64: String,
    pause_ms: Option<u32>,
}

#[derive(Deserialize)]
pub(crate) struct StitchVoiceStreamRequest {
    chunks: Vec<StitchChunkItem>,
    crossfade_ms: Option<u32>,
    warmth_db: Option<f32>,
    gain_db: Option<f32>,
    frame_ms: Option<u32>,
    broadcast_lip_sync: Option<bool>,
}

pub(crate) async fn stitch_voice_stream(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<StitchVoiceStreamRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if body.chunks.is_empty() || body.chunks.len() > 64 {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({ "error": "invalid_chunks", "message": "Provide 1..64 audio chunks" })),
        )
            .into_response();
    }

    let cfg = AudioDspConfig {
        warmth_db: body.warmth_db.unwrap_or(0.0),
        gain_db: body.gain_db.unwrap_or(0.0),
        ..AudioDspConfig::default()
    };
    let crossfade_ms = body.crossfade_ms.unwrap_or(20).min(200);
    let frame_ms = body.frame_ms.unwrap_or(20).clamp(5, 100);

    let mut sample_rate: Option<u32> = None;
    let mut parts: Vec<(Vec<f32>, u32)> = Vec::with_capacity(body.chunks.len());
    for item in &body.chunks {
        let raw_bytes = match BASE64_STD.decode(item.wav_b64.trim()) {
            Ok(b) => b,
            Err(_) => {
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "error": "invalid_base64", "message": "chunk wav_b64 invalid" })),
                )
                    .into_response();
            }
        };
        let wav = match decode_wav(&raw_bytes) {
            Ok(w) => w,
            Err(err) => {
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "error": "invalid_wav", "message": err.to_string() })),
                )
                    .into_response();
            }
        };
        if let Some(prev_sr) = sample_rate {
            if prev_sr != wav.sample_rate {
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({
                        "error": "sample_rate_mismatch",
                        "message": "All stitched chunks must share the same sample rate"
                    })),
                )
                    .into_response();
            }
        } else {
            sample_rate = Some(wav.sample_rate);
        }
        let processed = process_clause_pcm(&wav.samples, wav.sample_rate, &cfg);
        parts.push((processed, item.pause_ms.unwrap_or(0)));
    }

    let sr = sample_rate.unwrap_or(24_000);
    let chunk_count = parts.len();
    let stitched = stitch_clauses(&parts, sr, crossfade_ms);
    let duration_ms = ((stitched.len() as u64 * 1_000) / u64::from(sr)) as u64;
    let lip_sync_frames = compute_lip_sync_envelope(&stitched, sr, frame_ms);
    if body.broadcast_lip_sync.unwrap_or(true) && !lip_sync_frames.is_empty() {
        state.mind.publish_lip_sync(LipSyncBroadcast {
            frames: lip_sync_frames.clone(),
            frame_ms,
            duration_ms,
            source: "stitch_stream".into(),
        });
    }
    let out_wav = encode_pcm16_wav(&stitched, sr);

    Json(json!({
        "wav_b64": BASE64_STD.encode(out_wav),
        "sample_rate": sr,
        "duration_ms": duration_ms,
        "chunk_count": chunk_count,
        "frame_ms": frame_ms,
        "lip_sync_frames": lip_sync_frames,
    }))
    .into_response()
}

#[derive(Deserialize)]
pub(crate) struct PushLipSyncRequest {
    frames: Vec<f32>,
    frame_ms: Option<u32>,
    source: Option<String>,
}

pub(crate) async fn push_voice_lip_sync(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<PushLipSyncRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let frame_ms = body.frame_ms.unwrap_or(20).clamp(5, 100);
    let frames: Vec<f32> = body
        .frames
        .into_iter()
        .take(3_000)
        .filter(|v| v.is_finite() && *v >= 0.0)
        .map(|v| v.clamp(0.0, 1.0))
        .collect();
    if frames.is_empty() {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "error": "empty_frames",
                "message": "Provide 1..3000 non-negative finite RMS lip-sync frames"
            })),
        )
            .into_response();
    }
    let frame_count = frames.len();
    let duration_ms = frame_count as u64 * u64::from(frame_ms);
    let source = body
        .source
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("external_tts")
        .chars()
        .take(48)
        .collect::<String>();
    let receivers = state.mind.publish_lip_sync(LipSyncBroadcast {
        frames,
        frame_ms,
        duration_ms,
        source,
    });
    Json(json!({
        "broadcast": true,
        "receivers": receivers,
        "frame_count": frame_count,
        "frame_ms": frame_ms,
        "duration_ms": duration_ms,
    }))
    .into_response()
}

pub(crate) async fn list_voice_fillers(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let bank = state.mind.filler_bank.lock().await;
    Json(json!({ "fillers": bank.list() })).into_response()
}

#[derive(Deserialize)]
pub(crate) struct NextFillerRequest {
    category: FillerCategory,
}

pub(crate) async fn next_voice_filler(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<NextFillerRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let mut bank = state.mind.filler_bank.lock().await;
    match bank.next_for(body.category) {
        Some((clip, wav)) => Json(json!({
            "clip": clip,
            "wav_b64": wav.map(|bytes| BASE64_STD.encode(bytes)),
        }))
        .into_response(),
        None => (
            StatusCode::NOT_FOUND,
            Json(json!({ "error": "no_filler", "message": "No fillers registered for category" })),
        )
            .into_response(),
    }
}

pub(crate) async fn ingest_stream_chat(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(event): Json<IncomingChatEvent>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let chat_user = if !event.name.trim().is_empty() {
        event.name.clone()
    } else {
        event.user.clone()
    };
    let chat_text = event.text.clone();
    let mind_snapshot = state.mind.snapshot().await;
    let mood_snapshot = mood_snapshot_from_mind(&mind_snapshot);
    let enqueue_outcome = state
        .osu_service
        .enqueue_request(&chat_user, &chat_text, true, false, &mood_snapshot, false)
        .await;
    let (song_request, song_filter_decision, song_request_declined) = match enqueue_outcome {
        Ok(crate::osu_service::OsuEnqueueOutcome::Enqueued { item, decision }) => {
            (Some(item), Some(decision), false)
        }
        Ok(crate::osu_service::OsuEnqueueOutcome::Declined { decision, .. }) => {
            (None, Some(decision), true)
        }
        Ok(crate::osu_service::OsuEnqueueOutcome::Ignored) | Err(_) => (None, None, false),
    };

    let focus_mode = mind_snapshot.in_focus_mode;
    let now_ms = unix_ms();
    let mut queue = state.mind.chat_queue.lock().await;
    let outcome = queue.ingest(event, now_ms, focus_mode);
    let stats = queue.stats(now_ms, focus_mode);
    Json(json!({
        "outcome": outcome,
        "queue_len": stats.queue_len,
        "dropped": stats.dropped,
        "coalesced_total": stats.coalesced_total,
        "song_request": song_request,
        "song_filter_decision": song_filter_decision,
        "song_request_declined": song_request_declined,
    }))
    .into_response()
}

#[derive(Default, Deserialize)]
pub(crate) struct PopStreamChatRequest {
    in_focus_mode: Option<bool>,
    now_ms: Option<i64>,
}

pub(crate) async fn pop_stream_chat(
    State(state): State<Transport>,
    headers: HeaderMap,
    payload: Option<Json<PopStreamChatRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let body = payload.map(|Json(v)| v).unwrap_or_default();
    let live_focus = state.mind.snapshot().await.in_focus_mode;
    let focus_mode = body.in_focus_mode.unwrap_or(live_focus);
    let now_ms = body.now_ms.unwrap_or_else(unix_ms);
    let mut queue = state.mind.chat_queue.lock().await;
    let event = queue.pop(now_ms, focus_mode);
    let queue_len = queue.len();
    Json(json!({
        "event": event,
        "queue_len": queue_len,
    }))
    .into_response()
}

pub(crate) async fn stream_chat_stats(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let focus_mode = state.mind.snapshot().await.in_focus_mode;
    let now_ms = unix_ms();
    let mut queue = state.mind.chat_queue.lock().await;
    Json(queue.stats(now_ms, focus_mode)).into_response()
}

pub(crate) async fn clear_stream_chat(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let mut queue = state.mind.chat_queue.lock().await;
    queue.clear();
    Json(json!({ "cleared": true, "queue_len": 0 })).into_response()
}
