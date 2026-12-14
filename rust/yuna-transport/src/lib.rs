#![forbid(unsafe_code)]

pub mod acp_provider;
pub mod agent_routes;
pub mod brain_runtime;
pub mod bridge;
pub mod conversation_manager;
pub mod fixture;
#[cfg(feature = "cloud-gemini")]
pub mod gemini_provider;
pub mod glm4_envelope;
mod health;
pub mod hybrid_routes;
mod legacy_context;
pub mod local_inference;
pub mod local_provider;
pub mod mind_routes;
pub mod neuro_routes;
pub mod osu_service;
pub mod osu_telemetry;
mod protocol;
mod provider_routing;
pub mod resource_manager;
mod session_turns;
pub mod stage_window;
pub mod stream_director;
pub mod tracking_routes;
mod websocket;

use std::{future::Future, io, pin::Pin, sync::Arc, time::Duration};

use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, FromRequest, Request, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
    routing::{delete, get, post, put},
};
use futures_util::{Stream, StreamExt};
pub use protocol::{ChatExchange, Turn};
use protocol::{ChatInput, MAX_INPUT_BYTES, MAX_REPLY_BYTES, new_id};
use provider_routing::ProviderSlot;
use serde_json::json;
use session_turns::{SessionTurns, TurnLease};
use subtle::ConstantTimeEq;
use tokio::{
    net::TcpListener,
    sync::Semaphore,
    time::{Instant, timeout_at},
};
use tokio_util::sync::CancellationToken;
use tracing::Instrument;
use yuna_memory::transcript::{LegacyTranscript, TranscriptWriter};

const MAX_PROVIDER_ITEMS: usize = 8_192;

async fn serve_routes(
    listener: TcpListener,
    router: Router,
    stop: impl Future<Output = ()> + Send + 'static,
    shutdown: &CancellationToken,
    slots: &Semaphore,
    capacity: u32,
) -> io::Result<()> {
    let signal = shutdown.clone();
    let result = axum::serve(listener, router)
        .with_graceful_shutdown(async move {
            stop.await;
            signal.cancel();
        })
        .await;
    shutdown.cancel();
    // Upgraded sockets retain their permits until their tasks exit.
    let _drained = slots.acquire_many(capacity).await;
    result
}

pub type ChunkStream = Pin<Box<dyn Stream<Item = Result<String, ProviderFailure>> + Send>>;

pub struct ProviderIdentity<'a> {
    pub id: &'a str,
    pub model: &'a str,
}

/// The transport polls one item at a time and drops the stream when the turn
/// times out, the client disconnects or the server shuts down.
pub trait Provider: Send + Sync + 'static {
    fn identity(&self) -> ProviderIdentity<'_>;
    fn stream(&self, turn: Turn) -> ChunkStream;

    fn readiness(&self) -> Pin<Box<dyn Future<Output = bool> + Send + '_>> {
        Box::pin(std::future::ready(true))
    }

    fn supports_vision(&self) -> bool {
        false
    }
}

#[derive(Clone, Copy, Debug)]
pub enum ProviderFailure {
    Unavailable,
    Timeout,
    Unsupported,
    ContextLimit,
    InvalidImage,
    Blocked,
}

pub struct AppConfig {
    pub auth_token: Option<String>,
    pub retain_history: bool,
    pub max_concurrent_turns: u32,
    pub input_timeout: Duration,
    pub turn_timeout: Duration,
    pub write_timeout: Duration,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            auth_token: None,
            retain_history: false,
            max_concurrent_turns: 8,
            input_timeout: Duration::from_secs(10),
            turn_timeout: Duration::from_secs(30),
            write_timeout: Duration::from_secs(3),
        }
    }
}

#[derive(Clone)]
pub struct Transport {
    config: Arc<AppConfig>,
    provider: Arc<dyn Provider>,
    fallback: Option<Arc<dyn Provider>>,
    legacy_transcript: Option<Arc<LegacyTranscript>>,
    transcript_writer: Option<Arc<legacy_context::Persistence>>,
    brain: Option<Arc<brain_runtime::NativeBrain>>,
    agent: Option<Arc<yuna_agent::runtime::TaskRuntime>>,
    hybrid_bridge: Option<bridge::ChatBridge>,
    pub(crate) acp_provider: Option<Arc<acp_provider::AgyAcpProvider>>,
    pub(crate) conversation_manager: Option<Arc<conversation_manager::ConversationManager>>,
    pub(crate) local_llm: Option<Arc<local_inference::OnDemandLocalLlm>>,
    pub(crate) stage_window: Arc<stage_window::StageWindowManager>,
    pub(crate) mind: Arc<mind_routes::MindHub>,
    pub(crate) neuro: Arc<neuro_routes::NeuroHub>,
    pub(crate) tracking: Arc<tracking_routes::TrackingHub>,
    pub(crate) osu_telemetry: yuna_world::game_engine::osu_state::SharedOsuTelemetry,
    pub(crate) stream_director: Arc<stream_director::StreamDirector>,
    pub(crate) osu_service: Arc<osu_service::OsuSessionService>,
    slots: Arc<Semaphore>,
    probe_slots: Arc<Semaphore>,
    started: Instant,
    shutdown: CancellationToken,
    sessions: Arc<SessionTurns>,
}

impl Transport {
    pub fn new(config: AppConfig, provider: Arc<dyn Provider>) -> Self {
        assert!(
            config.max_concurrent_turns > 0,
            "turn capacity must be positive"
        );
        let mind = Arc::new(mind_routes::MindHub::new(
            yuna_agent::autonomy_dial::AutonomyLevel::L1,
        ));
        let shared_osu_kill = yuna_world::game_engine::osu_input::KillSwitch::from_shared(
            mind.kill_switch().active_flag(),
        );
        let osu_telemetry = yuna_world::game_engine::osu_state::SharedOsuTelemetry::new();
        let stream_director = Arc::new(stream_director::StreamDirector::new(Arc::clone(&mind)));
        let osu_service = Arc::new(osu_service::OsuSessionService::with_shared_runtime(
            shared_osu_kill,
            osu_telemetry.clone(),
            Arc::clone(&stream_director),
        ));
        Self {
            slots: Arc::new(Semaphore::new(config.max_concurrent_turns as usize)),
            probe_slots: Arc::new(Semaphore::new(2)),
            started: Instant::now(),
            sessions: Arc::new(SessionTurns::new(config.retain_history)),
            config: Arc::new(config),
            provider,
            fallback: None,
            legacy_transcript: None,
            transcript_writer: None,
            brain: None,
            agent: None,
            hybrid_bridge: None,
            acp_provider: None,
            conversation_manager: None,
            local_llm: None,
            stage_window: Arc::new(stage_window::StageWindowManager::default()),
            mind,
            neuro: Arc::new(neuro_routes::NeuroHub::new()),
            tracking: Arc::new(tracking_routes::TrackingHub::new()),
            osu_telemetry,
            stream_director,
            osu_service,
            shutdown: CancellationToken::new(),
        }
    }

    pub fn shutdown_token(&self) -> CancellationToken {
        self.shutdown.clone()
    }

    pub fn with_acp_provider(mut self, acp: Arc<acp_provider::AgyAcpProvider>) -> Self {
        self.stream_director.attach_acp_sync(Arc::clone(&acp));
        self.acp_provider = Some(acp);
        self
    }

    pub fn with_conversation_manager(
        mut self,
        manager: Arc<conversation_manager::ConversationManager>,
    ) -> Self {
        self.conversation_manager = Some(manager);
        self
    }

    pub fn osu_service(&self) -> &Arc<osu_service::OsuSessionService> {
        &self.osu_service
    }

    pub(crate) fn auth_token(&self) -> Option<&str> {
        self.config.auth_token.as_deref()
    }

    pub fn with_local_llm(mut self, local_llm: Arc<local_inference::OnDemandLocalLlm>) -> Self {
        self.local_llm = Some(local_llm);
        self
    }

    pub fn acp_provider(&self) -> Option<&Arc<acp_provider::AgyAcpProvider>> {
        self.acp_provider.as_ref()
    }

    pub fn conversation_manager(
        &self,
    ) -> Option<&Arc<conversation_manager::ConversationManager>> {
        self.conversation_manager.as_ref()
    }

    pub fn local_llm(&self) -> Option<&Arc<local_inference::OnDemandLocalLlm>> {
        self.local_llm.as_ref()
    }

    pub fn stage_window(&self) -> &Arc<stage_window::StageWindowManager> {
        &self.stage_window
    }

    pub fn mind(&self) -> &Arc<mind_routes::MindHub> {
        &self.mind
    }

    pub fn neuro(&self) -> &Arc<neuro_routes::NeuroHub> {
        &self.neuro
    }

    pub fn tracking(&self) -> &Arc<tracking_routes::TrackingHub> {
        &self.tracking
    }

    pub fn with_studio_dir(self, path: std::path::PathBuf) -> Self {
        self.mind.set_studio_dir(path);
        self
    }

    pub fn with_vrm_path(self, path: std::path::PathBuf) -> Self {
        self.mind.set_vrm_path(Some(path));
        self
    }

    pub fn without_vrm_avatar(self) -> Self {
        self.mind.set_vrm_path(None);
        self
    }

    pub async fn with_mind_db(self, db_path: &std::path::Path) -> io::Result<Self> {
        let core = yuna_memory::core_blocks::CoreMemoryStore::open(db_path)
            .await
            .map_err(io::Error::other)?;
        let graph = yuna_memory::graph::TemporalGraphStore::open(db_path)
            .await
            .map_err(io::Error::other)?;
        let diary = yuna_memory::diary::DiaryStore::open(db_path)
            .await
            .map_err(io::Error::other)?;
        self.mind.set_core_blocks(Arc::new(core)).await;
        self.mind.set_graph(Arc::new(graph)).await;
        self.mind.set_diary(Arc::new(diary)).await;
        Ok(self)
    }

    pub fn with_fallback(mut self, fallback: Arc<dyn Provider>) -> Self {
        self.fallback = Some(fallback);
        self
    }

    pub fn with_brain(mut self, brain: Arc<brain_runtime::NativeBrain>) -> Self {
        self.brain = Some(brain);
        self
    }

    pub fn with_agent(mut self, agent: Arc<yuna_agent::runtime::TaskRuntime>) -> Self {
        self.agent = Some(agent);
        self
    }

    pub fn with_hybrid_bridge(mut self, bridge: bridge::ChatBridge) -> Self {
        self.hybrid_bridge = Some(bridge);
        self
    }

    /// Bind legacy conversation context to authenticated local chat only.
    pub async fn with_legacy_transcript(mut self, path: &std::path::Path) -> io::Result<Self> {
        if self.transcript_writer.is_some() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "the persisted transcript already supplies conversation history",
            ));
        }
        if self.config.auth_token.as_ref().is_none_or(String::is_empty) {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "legacy transcript requires transport authentication",
            ));
        }
        let transcript = LegacyTranscript::open(path)
            .await
            .map_err(io::Error::other)?;
        self.legacy_transcript = Some(Arc::new(transcript));
        Ok(self)
    }

    pub async fn with_persisted_transcript(self, path: &std::path::Path) -> io::Result<Self> {
        if self.config.retain_history {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "choose either SQLite transcript or in-memory history",
            ));
        }
        let mut transport = self.with_legacy_transcript(path).await?;
        let writer = TranscriptWriter::open(path)
            .await
            .map_err(io::Error::other)?;
        transport.transcript_writer = Some(Arc::new(legacy_context::Persistence {
            writer,
            order: tokio::sync::Mutex::new(()),
        }));
        Ok(transport)
    }

    fn begin_turn(&self, mut turn: Turn) -> (Turn, TurnLease) {
        let (lease, history) = self.sessions.start(&turn.session_id, &turn.text);
        turn.history = history;
        (turn, lease)
    }

    pub(crate) async fn prepare_turn_context(
        &self,
        mut turn: Turn,
    ) -> (Turn, Option<yuna_brain::persona::Persona>) {
        if let Some(transcript) = &self.legacy_transcript {
            let _ordered = match &self.transcript_writer {
                Some(persistence) => Some(persistence.order.lock().await),
                None => None,
            };
            legacy_context::load(transcript, &mut turn).await;
        }
        let persona = if let Some(brain) = self.brain.as_ref() {
            let has_openers = self.sessions.has_recent_openers(&turn.session_id);
            brain.prepare_turn(&mut turn, has_openers).await
        } else {
            None
        };
        if let Some(cm) = &self.conversation_manager {
            match cm.prepare_prompt(&turn.session_id, &turn.text, 2_000).await {
                Ok(enriched) => turn.text = enriched,
                Err(err) => tracing::warn!(error = %err, "conversation memory prefix skipped"),
            }
        }
        (turn, persona)
    }

    pub(crate) fn finalize_reply(
        &self,
        session_id: &str,
        raw_reply: &str,
        persona: Option<&yuna_brain::persona::Persona>,
    ) -> String {
        let Some(brain) = &self.brain else {
            return sanitize_vietnamese_reply(raw_reply);
        };
        let (cleaned, opener) = brain.finalize_reply(raw_reply, persona);
        self.sessions
            .record_opener(session_id, opener, brain.config().style.avoid_repeats);
        sanitize_vietnamese_reply(&cleaned)
    }

    pub(crate) async fn post_turn_conversation(
        &self,
        session_id: &str,
        speaker: &str,
        user_input: &str,
        reply_text: &str,
    ) -> String {
        let Some(cm) = &self.conversation_manager else {
            return reply_text.to_owned();
        };
        match cm
            .process_assistant_reply(session_id, speaker, user_input, reply_text)
            .await
        {
            Ok(processed) => processed.spoken_text,
            Err(err) => {
                tracing::warn!(error = %err, "conversation post-turn persistence failed");
                yuna_agent::tool_router::parse_action_intents(reply_text).spoken_text
            }
        }
    }

    async fn finish_turn(
        &self,
        lease: &TurnLease,
        session_id: &str,
        input: Option<&str>,
        reply: &str,
        deadline: Instant,
    ) -> Result<(), TurnFailure> {
        let Some((persistence, input)) = self.transcript_writer.as_ref().zip(input) else {
            return lease
                .finish(reply)
                .then_some(())
                .ok_or(TurnFailure::Interrupted);
        };
        let _ordered = tokio::select! {
            biased;
            _ = self.shutdown.cancelled() => return Err(TurnFailure::Stopping),
            _ = lease.superseded() => return Err(TurnFailure::Interrupted),
            guard = timeout_at(deadline, persistence.order.lock()) => {
                guard.map_err(|_| TurnFailure::Storage)?
            }
        };
        // Retiring the current lease is the acceptance boundary. Only an
        // accepted turn may enter the single SQLite write operation.
        if !lease.finish(reply) {
            return Err(TurnFailure::Interrupted);
        }
        if !reply.trim().is_empty() {
            persistence
                .writer
                .append_exchange(session_id, input, reply)
                .await
                .map_err(|_| {
                    tracing::warn!("native transcript write failed");
                    TurnFailure::Storage
                })?;
        }
        Ok(())
    }

    pub fn router(&self) -> Router {
        let mut router = Router::new()
            .route("/api/health", get(health::liveness))
            .route("/api/ready", get(health::readiness))
            .route("/api/chat", post(chat))
            .route("/api/chat/stream", get(websocket::upgrade))
            .route(
                "/api/brain/mood",
                get(brain_runtime::get_mood).post(brain_runtime::set_mood),
            )
            .route("/api/brain/runtime", get(brain_runtime::runtime_info))
            .route("/api/brain/mind-state", get(mind_routes::get_mind_state))
            .route("/api/brain/mind-stream", get(mind_routes::mind_stream))
            .route("/api/brain/mind-tick", post(mind_routes::trigger_mind_tick))
            .route("/api/autonomy/level", post(mind_routes::set_autonomy_level))
            .route("/api/autonomy/kill", post(mind_routes::kill_switch_control))
            .route("/api/memory/core-blocks", get(mind_routes::get_core_blocks))
            .route(
                "/api/memory/core-blocks/{key}",
                put(mind_routes::update_core_block),
            )
            .route(
                "/api/memory/temporal-graph",
                get(mind_routes::get_memory_graph),
            )
            .route("/api/memory/diary", get(mind_routes::get_memory_diary))
            .route("/api/world/neuro/status", get(neuro_routes::get_neuro_status))
            .route(
                "/api/world/neuro/dispatch",
                post(neuro_routes::dispatch_neuro_action),
            )
            .route("/ws/neuro", get(neuro_routes::neuro_ws_upgrade))
            .route("/api/avatar/yuna.vrm", get(mind_routes::serve_vrm_avatar))
            .route("/api/voice/plan-clauses", post(mind_routes::plan_voice_clauses))
            .route(
                "/api/voice/process-chunk",
                post(mind_routes::process_voice_chunk)
                    .layer(DefaultBodyLimit::max(8 * 1024 * 1024)),
            )
            .route(
                "/api/voice/stitch-stream",
                post(mind_routes::stitch_voice_stream)
                    .layer(DefaultBodyLimit::max(8 * 1024 * 1024)),
            )
            .route("/api/voice/lip-sync", post(mind_routes::push_voice_lip_sync))
            .route("/api/avatar/cue", post(mind_routes::push_avatar_cue))
            .route("/api/voice/fillers", get(mind_routes::list_voice_fillers))
            .route(
                "/api/voice/fillers/next",
                post(mind_routes::next_voice_filler),
            )
            .route(
                "/api/stream/chat/ingest",
                post(mind_routes::ingest_stream_chat),
            )
            .route("/api/stream/chat/pop", post(mind_routes::pop_stream_chat))
            .route("/api/stream/chat/stats", get(mind_routes::stream_chat_stats))
            .route(
                "/api/stream/chat/clear",
                delete(mind_routes::clear_stream_chat),
            )
            .route("/studio", get(mind_routes::serve_studio_index))
            .route("/studio/", get(mind_routes::serve_studio_index))
            .route("/studio/{*path}", get(mind_routes::serve_studio_asset))
            .route("/api/agent/tools", get(agent_routes::list_tools))
            .route("/api/agent/tools/execute", post(agent_routes::execute_tool))
            .route("/api/agent/tasks", post(agent_routes::create_task))
            .route("/api/agent/tasks/{task_id}", get(agent_routes::get_task))
            .route(
                "/api/agent/tasks/{task_id}/approve",
                post(agent_routes::approve_task_step),
            )
            .route(
                "/api/agent/tasks/{task_id}/cancel",
                post(agent_routes::cancel_task),
            )
            .route("/api/acp/status", get(hybrid_routes::get_acp_status))
            .route("/api/acp/sessions", get(hybrid_routes::list_acp_sessions))
            .route(
                "/api/acp/session/resume",
                post(hybrid_routes::resume_acp_session),
            )
            .route(
                "/api/acp/session/reset",
                post(hybrid_routes::reset_acp_session),
            )
            .route("/api/acp/model", post(hybrid_routes::set_acp_model))
            .route("/api/acp/cancel", post(hybrid_routes::cancel_acp_turn))
            .route(
                "/api/memory/hybrid-stats",
                get(hybrid_routes::get_hybrid_memory_stats),
            )
            .route(
                "/api/memory/summary",
                post(hybrid_routes::save_memory_summary),
            )
            .route("/api/tools/route", post(hybrid_routes::route_tool_intent))
            .route("/api/tools/audit", get(hybrid_routes::get_tool_audit))
            .route(
                "/api/warudo/expression",
                post(hybrid_routes::set_warudo_expression),
            )
            .route("/api/warudo/status", get(hybrid_routes::get_warudo_status))
            .route("/api/game/osu/event", post(hybrid_routes::post_osu_event))
            .route("/api/game/osu/status", get(hybrid_routes::get_osu_status))
            .route(
                "/api/game/osu/arm",
                post(hybrid_routes::arm_osu_controller),
            )
            .route(
                "/api/game/osu/beatmap/load",
                post(hybrid_routes::post_osu_load_beatmap),
            )
            .route(
                "/api/game/osu/simulate",
                post(hybrid_routes::post_osu_simulate),
            )
            .route("/api/game/osu/stop", post(hybrid_routes::post_osu_stop))
            .route(
                "/api/game/osu/soft-stop",
                post(hybrid_routes::post_osu_soft_stop),
            )
            .route(
                "/api/stream/tiktok/status",
                get(hybrid_routes::get_tiktok_bridge_status),
            )
            .route(
                "/api/stream/tiktok/connect",
                post(hybrid_routes::post_tiktok_bridge_connect),
            )
            .route(
                "/api/stream/tiktok/disconnect",
                post(hybrid_routes::post_tiktok_bridge_disconnect),
            )
            .route(
                "/api/game/osu/songs/search",
                get(hybrid_routes::get_osu_song_search),
            )
            .route(
                "/api/game/osu/library/scan",
                post(hybrid_routes::post_osu_library_scan),
            )
            .route("/api/game/osu/queue", get(hybrid_routes::get_osu_queue))
            .route(
                "/api/game/osu/queue/request",
                post(hybrid_routes::post_osu_queue_request),
            )
            .route(
                "/api/game/osu/queue/auto-pick",
                post(hybrid_routes::post_osu_auto_pick),
            )
            .route(
                "/api/game/osu/queue/{id}/approve",
                post(hybrid_routes::post_osu_queue_approve),
            )
            .route(
                "/api/game/osu/queue/{id}/skip",
                post(hybrid_routes::post_osu_queue_skip),
            )
            .route(
                "/api/game/osu/queue/{id}",
                delete(hybrid_routes::delete_osu_queue_item),
            )
            .route(
                "/api/game/osu/activate",
                post(hybrid_routes::post_osu_activate),
            )
            .route("/api/game/osu/play", post(hybrid_routes::post_osu_play))
            .route(
                "/api/game/osu/beatmap/download",
                post(hybrid_routes::post_osu_download_beatmap),
            )
            .route(
                "/api/game/osu/open-in-game",
                post(hybrid_routes::post_osu_open_in_game),
            )
            .route(
                "/api/game/osu/preflight",
                get(hybrid_routes::get_osu_preflight),
            )
            .route(
                "/api/game/osu/preflight/fix",
                post(hybrid_routes::post_osu_preflight_fix),
            )
            .route(
                "/api/game/osu/calibrate",
                get(hybrid_routes::get_osu_calibrate).post(hybrid_routes::post_osu_calibrate),
            )
            .route(
                "/api/stream/live-status",
                get(hybrid_routes::get_stream_live_status),
            )
            .route(
                "/api/stream/go-live",
                post(hybrid_routes::post_stream_go_live),
            )
            .route(
                "/api/stream/stop-live",
                post(hybrid_routes::post_stream_stop_live),
            )
            .route(
                "/api/stream/profile",
                get(hybrid_routes::get_stream_profile).put(hybrid_routes::put_stream_profile),
            )
            .route(
                "/api/voice/barge-in",
                post(hybrid_routes::post_voice_barge_in),
            )
            .route(
                "/api/voice/engine/status",
                get(hybrid_routes::get_voice_engine_status),
            )
            .route(
                "/api/local-llm/status",
                get(hybrid_routes::get_local_llm_status),
            )
            .route("/api/local-llm/load", post(hybrid_routes::post_local_llm_load))
            .route(
                "/api/local-llm/unload",
                post(hybrid_routes::post_local_llm_unload),
            )
            .route("/api/stage/status", get(hybrid_routes::get_stage_status))
            .route(
                "/api/stage/launch",
                post(hybrid_routes::post_stage_launch),
            )
            .route("/api/stage/close", post(hybrid_routes::post_stage_close))
            .route("/ws/tracking", get(tracking_routes::tracking_ws_upgrade))
            .route(
                "/api/tracking/status",
                get(tracking_routes::get_tracking_status),
            )
            .route(
                "/api/tracking/frame",
                post(tracking_routes::post_tracking_frame),
            );
        let has_bridge_graph = self
            .hybrid_bridge
            .as_ref()
            .is_some_and(bridge::ChatBridge::handles_memory_graph);
        if !has_bridge_graph {
            router = router.route("/api/memory/graph", get(mind_routes::get_memory_graph));
        }
        let mut router = router
            .layer(DefaultBodyLimit::max(MAX_INPUT_BYTES))
            .with_state(self.clone());
        if let Some(bridge) = &self.hybrid_bridge {
            router = router.merge(bridge.android_routes());
        }
        router
    }

    pub async fn serve(
        self,
        listener: TcpListener,
        stop: impl Future<Output = ()> + Send + 'static,
    ) -> io::Result<()> {
        let _telemetry_task = osu_telemetry::spawn_osu_telemetry_monitor(
            self.osu_telemetry.clone(),
            self.shutdown.clone(),
        );
        let _director_task =
            Arc::clone(&self.stream_director).spawn_loop(self.shutdown.clone());
        let _takeover_task = self
            .osu_service
            .spawn_auto_takeover_watcher(Arc::clone(&self.mind), self.shutdown.clone());
        serve_routes(
            listener,
            self.router(),
            stop,
            &self.shutdown,
            &self.slots,
            self.config.max_concurrent_turns,
        )
        .await
    }

    fn authenticate(
        &self,
        headers: &HeaderMap,
        query_token: Option<&str>,
    ) -> Result<(), &'static str> {
        let Some(expected) = self.config.auth_token.as_deref() else {
            return Ok(());
        };
        let token = match headers.get(header::AUTHORIZATION) {
            Some(value) => {
                let text = value
                    .to_str()
                    .map_err(|_| "Invalid authorization header format")?;
                let mut parts = text.split_whitespace();
                let scheme = parts.next();
                let token = parts.next();
                if token.is_none() || parts.next().is_some() {
                    return Err("Invalid authorization header format");
                }
                if !scheme.is_some_and(|scheme| scheme.eq_ignore_ascii_case("bearer")) {
                    return Err("Invalid authentication scheme");
                }
                token
            }
            None => query_token,
        };
        match token {
            Some(token) if bool::from(token.as_bytes().ct_eq(expected.as_bytes())) => Ok(()),
            Some(_) => Err("Invalid token"),
            None => Err("Missing authorization header"),
        }
    }
}

#[derive(Default)]
struct Reply {
    provider: ProviderSlot,
    text: String,
    chunks: usize,
    items: usize,
    first_chunk_seconds: Option<f64>,
}

impl Reply {
    fn record(&mut self, fragment: &str, started: Instant) -> Result<Option<usize>, TurnFailure> {
        self.items += 1;
        if self.items > MAX_PROVIDER_ITEMS || fragment.len() > MAX_REPLY_BYTES - self.text.len() {
            return Err(TurnFailure::OutputLimit);
        }
        if fragment.is_empty() {
            return Ok(None);
        }
        self.first_chunk_seconds
            .get_or_insert_with(|| started.elapsed().as_secs_f64());
        let index = self.chunks;
        self.chunks += 1;
        self.text.push_str(fragment);
        Ok(Some(index))
    }
}

#[derive(Clone, Copy)]
enum TurnFailure {
    Timeout,
    Provider,
    OutputLimit,
    Stopping,
    Unsupported,
    ContextLimit,
    InvalidImage,
    Interrupted,
    Storage,
    Blocked,
}

impl From<ProviderFailure> for TurnFailure {
    fn from(error: ProviderFailure) -> Self {
        match error {
            ProviderFailure::Unavailable => Self::Provider,
            ProviderFailure::Timeout => Self::Timeout,
            ProviderFailure::Unsupported => Self::Unsupported,
            ProviderFailure::ContextLimit => Self::ContextLimit,
            ProviderFailure::InvalidImage => Self::InvalidImage,
            ProviderFailure::Blocked => Self::Blocked,
        }
    }
}

impl TurnFailure {
    fn response(self) -> (StatusCode, &'static str, &'static str) {
        match self {
            Self::Timeout => (
                StatusCode::GATEWAY_TIMEOUT,
                "provider_timeout",
                "The language model request timed out. Try again shortly.",
            ),
            Self::Provider | Self::Stopping => (
                StatusCode::SERVICE_UNAVAILABLE,
                "provider_unavailable",
                "The language model is temporarily unavailable.",
            ),
            Self::Unsupported => (
                StatusCode::NOT_IMPLEMENTED,
                "capability_unavailable",
                "This chat provider does not support the requested input.",
            ),
            Self::ContextLimit => (
                StatusCode::UNPROCESSABLE_ENTITY,
                "context_length_exceeded",
                "The input exceeds the model's context window.",
            ),
            Self::InvalidImage => (
                StatusCode::UNPROCESSABLE_ENTITY,
                "invalid_image",
                "Use a supported JPEG or PNG image within the upload limits.",
            ),
            Self::Blocked => (
                StatusCode::UNPROCESSABLE_ENTITY,
                "content_blocked",
                "The provider blocked this request or response.",
            ),
            Self::Interrupted => (
                StatusCode::CONFLICT,
                "turn_interrupted",
                "A newer turn replaced this request.",
            ),
            Self::OutputLimit | Self::Storage => (
                StatusCode::INTERNAL_SERVER_ERROR,
                "chat_failed",
                "The request could not be completed.",
            ),
        }
    }

    fn rest(self, message_id: &str, started: Instant) -> Response {
        let (status, error, message) = self.response();
        (
            status,
            Json(json!({"detail": {
                "error": error, "message": message,
                "elapsed_seconds": started.elapsed().as_secs_f64(),
                "message_id": message_id,
            }})),
        )
            .into_response()
    }
}

fn capacity_exhausted() -> Response {
    (
        StatusCode::TOO_MANY_REQUESTS,
        [(header::RETRY_AFTER, "1")],
        Json(json!({"detail": {"error": "rate_limited", "message": "Chat transport is busy."}})),
    )
        .into_response()
}

async fn chat(State(state): State<Transport>, request: Request) -> Response {
    if let Err(reason) = state.authenticate(request.headers(), None) {
        return unauthorized(reason);
    }
    let Ok(_permit) = state.slots.try_acquire() else {
        return capacity_exhausted();
    };
    let span = tracing::info_span!("chat", transport = "rest", trace_id = %new_id());
    async {
        let input = tokio::select! {
            _ = state.shutdown.cancelled() => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
            result = timeout_at(Instant::now() + state.config.input_timeout, Json::<ChatInput>::from_request(request, &state)) => result,
        };
        let input = match input {
            Ok(Ok(Json(input))) => input,
            Ok(Err(error)) if error.status() == StatusCode::PAYLOAD_TOO_LARGE => {
                return StatusCode::PAYLOAD_TOO_LARGE.into_response();
            }
            Ok(Err(_)) => return invalid_input("invalid_json"),
            Err(_) => return StatusCode::REQUEST_TIMEOUT.into_response(),
        };
        let turn = match input.rest() {
            Ok(turn) => turn,
            Err(error) => return invalid_input(error.code()),
        };
        let started = Instant::now();
        let (turn, lease) = state.begin_turn(turn);
        let message_id = turn.message_id.clone();
        let session_id = turn.session_id.clone();
        let request_id = turn.request_id.clone();
        let conversation_id = turn.conversation_id.clone();
        let persona_version = turn.persona_version.clone();
        let raw_user_input = turn.text.clone();
        let speaker = turn
            .context
            .get("speaker")
            .and_then(serde_json::Value::as_str)
            .unwrap_or("owner")
            .to_owned();
        let saved_input = state.transcript_writer.is_some().then(|| turn.text.clone());
        let deadline = started + state.config.turn_timeout;
        let reply = tokio::select! {
            biased;
            _ = state.shutdown.cancelled() => Err(TurnFailure::Stopping),
            _ = lease.superseded() => Err(TurnFailure::Interrupted),
            result = timeout_at(deadline, async {
                let (turn, persona) = state.prepare_turn_context(turn).await;
                let mut reply = Reply::default();
                let mut fragments = state.routed_stream(turn, deadline);
                while let Some(fragment) = fragments.next().await {
                    let (provider, fragment) = fragment.map_err(TurnFailure::from)?;
                    if reply.record(&fragment, started)?.is_some() {
                        reply.provider = provider;
                    }
                }
                reply.text = state.finalize_reply(&session_id, &reply.text, persona.as_ref());
                reply.text = state
                    .post_turn_conversation(&session_id, &speaker, &raw_user_input, &reply.text)
                    .await;
                Ok(reply)
            }) => result.unwrap_or(Err(TurnFailure::Timeout)),
        };
        let reply = match reply {
            Ok(reply) => state.finish_turn(&lease, &session_id, saved_input.as_deref(), &reply.text, deadline).await.map(|()| reply),
            Err(failure) => Err(failure),
        };
        match reply {
            Ok(reply) => {
                let provider = state.provider_identity(reply.provider);
                tracing::info!(
                    chunks = reply.chunks,
                    first_chunk_seconds = reply.first_chunk_seconds,
                    elapsed_ms = started.elapsed().as_millis(),
                    "chat complete",
                );
                Json(json!({
                    "session_id": session_id, "reply": reply.text, "message_id": message_id,
                    "request_id": request_id, "conversation_id": conversation_id,
                    "status": "ok", "provider_id": provider.id, "model_id": provider.model,
                    "source_verified": false, "transport_id": "LAN",
                    "metadata": {
                        "provider": provider.id, "persona_version": persona_version,
                        "elapsed_seconds": started.elapsed().as_secs_f64(),
                    }
                })).into_response()
            }
            Err(failure) => {
                tracing::info!(error = failure.response().1, "chat ended");
                failure.rest(&message_id, started)
            }
        }
    }.instrument(span).await
}

fn unauthorized(reason: &'static str) -> Response {
    (
        StatusCode::UNAUTHORIZED,
        [(header::WWW_AUTHENTICATE, "Bearer")],
        Json(json!({"detail": reason})),
    )
        .into_response()
}

fn invalid_input(code: &'static str) -> Response {
    (
        StatusCode::UNPROCESSABLE_ENTITY,
        Json(json!({"detail": [{"type": code}]})),
    )
        .into_response()
}

fn is_cjk_ideograph(ch: char) -> bool {
    matches!(ch, '\u{3400}'..='\u{4DBF}' | '\u{4E00}'..='\u{9FFF}' | '\u{F900}'..='\u{FAFF}')
}

/// Trims stray leading/trailing newlines and strips rare CJK ideograph leaks
/// from predominantly Latin/Vietnamese local-model replies without touching
/// intentional Chinese text.
pub(crate) fn sanitize_vietnamese_reply(raw: &str) -> String {
    let trimmed = raw.trim_matches(['\r', '\n']);
    let has_cjk = trimmed.chars().any(is_cjk_ideograph);
    if !has_cjk {
        return trimmed.to_owned();
    }
    let latin_count = trimmed
        .chars()
        .filter(|c| c.is_alphabetic() && !is_cjk_ideograph(*c))
        .count();
    let cjk_count = trimmed.chars().filter(|c| is_cjk_ideograph(*c)).count();
    // Only strip when clearly a Latin/Vietnamese reply with a stray CJK leak.
    if latin_count < cjk_count * 3 {
        return trimmed.to_owned();
    }
    let mut out = String::with_capacity(trimmed.len());
    let mut prev_space = false;
    for ch in trimmed.chars() {
        if is_cjk_ideograph(ch) {
            if !prev_space && !out.is_empty() {
                out.push(' ');
                prev_space = true;
            }
            continue;
        }
        if ch == ' ' {
            if !prev_space {
                out.push(' ');
                prev_space = true;
            }
        } else {
            out.push(ch);
            prev_space = false;
        }
    }
    out.trim().to_owned()
}

#[cfg(test)]
mod reply_sanitize_tests {
    use super::sanitize_vietnamese_reply;

    #[test]
    fn trims_stray_newlines_and_strips_rare_cjk_leaks_in_vietnamese() {
        assert_eq!(
            sanitize_vietnamese_reply("\nChào anh, em ổn lắm ạ!\n"),
            "Chào anh, em ổn lắm ạ!"
        );
        assert_eq!(
            sanitize_vietnamese_reply("Em mới 打赢 một ván osu khó quá nè anh."),
            "Em mới một ván osu khó quá nè anh."
        );
        // Intentional Chinese reply is preserved untouched.
        assert_eq!(sanitize_vietnamese_reply("你好世界"), "你好世界");
    }
}
