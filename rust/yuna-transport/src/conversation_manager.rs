use std::{
    collections::BTreeSet,
    sync::Arc,
    time::{SystemTime, UNIX_EPOCH},
};

use serde::Serialize;
use serde_json::{Value, json};
use tokio::sync::Mutex;
use yuna_agent::{
    autonomy_dial::{AutonomyLevel, KillSwitch},
    executor::ApprovalGrant,
    policy::{ToolPolicy, ToolRisk},
    tool_router::{
        ActionIntent, AuditDecision, RoutedDecision, ToolRouter, default_yuna_action_allowlist,
        parse_action_intents,
    },
};
use yuna_memory::manager::{MemoryManager, MemoryManagerError};
use yuna_voice::voice_engine::{VoiceEngine, VoiceEngineState};
use yuna_world::{
    game_engine::{
        event_summarizer::GameEventSummarizer,
        osu_input::{OsuKeyController, Win32KeyBackend},
        osu_state::OsuGameplayState,
    },
    warudo_bridge::WarudoBridge,
};

use crate::{
    acp_provider::AgyAcpProvider,
    osu_service::{OsuDownloadRequest, OsuSessionService},
    sanitize_vietnamese_reply,
};

#[derive(Clone, Debug, Serialize)]
pub struct ExecutedActionOutcome {
    pub routed: RoutedDecision,
    pub executed: bool,
    pub detail: Value,
}

#[derive(Clone, Debug, Serialize)]
pub struct ProcessedAssistantReply {
    pub spoken_text: String,
    pub actions: Vec<ExecutedActionOutcome>,
}

#[derive(Clone, Debug, Serialize)]
pub struct BargeInOutcome {
    pub ok: bool,
    pub cancelled_acp: bool,
    pub voice_state: VoiceEngineState,
    pub generation: u64,
}

/// Coordinates memory context injection, `[YUNA_ACTION]` routing & execution,
/// summarized `osu!` event ingestion, and full-duplex voice/ACP barge-in.
pub struct ConversationManager {
    memory: Arc<MemoryManager>,
    tool_router: Arc<ToolRouter>,
    warudo: Arc<Mutex<WarudoBridge>>,
    game_summarizer: Arc<Mutex<GameEventSummarizer>>,
    osu_controller: Arc<Mutex<OsuKeyController<Win32KeyBackend>>>,
    voice_engine: Arc<Mutex<VoiceEngine>>,
    acp_provider: Option<Arc<AgyAcpProvider>>,
    osu_service: Option<Arc<OsuSessionService>>,
}

impl ConversationManager {
    pub fn new(
        memory: Arc<MemoryManager>,
        tool_router: Arc<ToolRouter>,
        warudo: Arc<Mutex<WarudoBridge>>,
        game_summarizer: Arc<Mutex<GameEventSummarizer>>,
        osu_controller: Arc<Mutex<OsuKeyController<Win32KeyBackend>>>,
        voice_engine: Arc<Mutex<VoiceEngine>>,
    ) -> Self {
        Self {
            memory,
            tool_router,
            warudo,
            game_summarizer,
            osu_controller,
            voice_engine,
            acp_provider: None,
            osu_service: None,
        }
    }

    pub fn with_osu_service(mut self, service: Arc<OsuSessionService>) -> Self {
        self.osu_service = Some(service);
        self
    }

    /// Creates a policy-safe default [`ToolRouter`] for Yuna VTuber interactions:
    /// allows safe Warudo/Voice/OsuStatus and `memory.remember`, while refusing
    /// dangerous `osu.arm`/`osu.tap` unless an explicit [`ApprovalGrant`] is given.
    pub fn default_tool_router(
        autonomy_level: AutonomyLevel,
        kill_switch: Option<KillSwitch>,
    ) -> Arc<ToolRouter> {
        let mut policy = ToolPolicy {
            enabled: true,
            allowed: default_yuna_action_allowlist(),
            allow_all: false,
            auto_approve: BTreeSet::from([ToolRisk::Safe, ToolRisk::Sensitive]),
            autonomy_level,
            ..ToolPolicy::default()
        };
        if let Some(ks) = kill_switch {
            policy = policy.with_kill_switch(ks);
        }
        Arc::new(ToolRouter::new(policy))
    }

    pub fn with_acp_provider(mut self, acp: Arc<AgyAcpProvider>) -> Self {
        self.acp_provider = Some(acp);
        self
    }

    pub fn memory(&self) -> &Arc<MemoryManager> {
        &self.memory
    }

    pub fn tool_router(&self) -> &Arc<ToolRouter> {
        &self.tool_router
    }

    pub fn warudo(&self) -> &Arc<Mutex<WarudoBridge>> {
        &self.warudo
    }

    pub fn game_summarizer(&self) -> &Arc<Mutex<GameEventSummarizer>> {
        &self.game_summarizer
    }

    pub fn osu_controller(&self) -> &Arc<Mutex<OsuKeyController<Win32KeyBackend>>> {
        &self.osu_controller
    }

    pub fn voice_engine(&self) -> &Arc<Mutex<VoiceEngine>> {
        &self.voice_engine
    }

    pub fn acp_provider(&self) -> Option<&Arc<AgyAcpProvider>> {
        self.acp_provider.as_ref()
    }

    pub async fn osu_status_json(&self) -> Value {
        let ctrl = self.osu_controller.lock().await;
        let guard = ctrl.guard();
        json!({
            "armed": ctrl.is_armed(),
            "guard_armed": guard.armed,
            "kill_switch_triggered": guard.kill_switch.is_triggered(),
            "bound_window": guard.bound_window,
            "max_age_ms": guard.max_age_ms,
        })
    }

    /// Prepends bounded `[MEMORY CONTEXT]` from all 5 memory layers when non-empty.
    pub async fn prepare_prompt(
        &self,
        session_id: &str,
        user_input: &str,
        max_chars: usize,
    ) -> Result<String, MemoryManagerError> {
        let packet = self
            .memory
            .build_context_packet(user_input, session_id, max_chars)
            .await?;
        let prefix = packet.format_prompt_prefix();
        if prefix.is_empty() {
            Ok(user_input.to_owned())
        } else {
            Ok(format!("{prefix}\n\n{user_input}"))
        }
    }

    /// Evaluates a single [`ActionIntent`] through [`ToolRouter`] and executes
    /// permitted side effects on Warudo, Memory, Voice, or read-only osu! status.
    pub async fn route_and_execute_intent(
        &self,
        intent: &ActionIntent,
        approval: Option<&ApprovalGrant>,
        autonomous: bool,
    ) -> ExecutedActionOutcome {
        let routed = self.tool_router.evaluate_intent(intent, approval, autonomous);
        if routed.decision != AuditDecision::Allowed {
            return ExecutedActionOutcome {
                routed,
                executed: false,
                detail: Value::Null,
            };
        }

        let (executed, detail) = self.execute_allowed_intent(intent).await;
        ExecutedActionOutcome {
            routed,
            executed,
            detail,
        }
    }

    async fn execute_allowed_intent(&self, intent: &ActionIntent) -> (bool, Value) {
        match intent.action_type.trim() {
            "warudo.expression" => {
                let preset = intent
                    .args
                    .get("preset")
                    .or_else(|| intent.args.get("expression"))
                    .or_else(|| intent.args.get("mood"))
                    .or_else(|| intent.args.get("name"))
                    .and_then(Value::as_str)
                    .unwrap_or("neutral");
                let intensity = intent
                    .args
                    .get("intensity")
                    .and_then(Value::as_f64)
                    .unwrap_or(0.75) as f32;
                let mut warudo = self.warudo.lock().await;
                match warudo.set_expression(preset, intensity) {
                    Ok(snap) => (true, serde_json::to_value(snap).unwrap_or(Value::Null)),
                    Err(err) => (false, json!({ "error": err.to_string() })),
                }
            }
            "warudo.animation" => {
                let name = intent
                    .args
                    .get("name")
                    .or_else(|| intent.args.get("animation"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let mut warudo = self.warudo.lock().await;
                match warudo.trigger_animation(name) {
                    Ok(snap) => (true, serde_json::to_value(snap).unwrap_or(Value::Null)),
                    Err(err) => (false, json!({ "error": err.to_string() })),
                }
            }
            "warudo.reset" => {
                let mut warudo = self.warudo.lock().await;
                match warudo.reset() {
                    Ok(snap) => (true, serde_json::to_value(snap).unwrap_or(Value::Null)),
                    Err(err) => (false, json!({ "error": err.to_string() })),
                }
            }
            "memory.remember" => {
                let summary = intent
                    .args
                    .get("summary")
                    .or_else(|| intent.args.get("fact"))
                    .or_else(|| intent.args.get("content"))
                    .or_else(|| intent.args.get("text"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let tags: Vec<String> = intent
                    .args
                    .get("tags")
                    .and_then(Value::as_array)
                    .map(|arr| {
                        arr.iter()
                            .filter_map(Value::as_str)
                            .map(str::to_owned)
                            .collect()
                    })
                    .unwrap_or_default();
                let tag_refs: Vec<&str> = tags.iter().map(String::as_str).collect();
                let importance = intent
                    .args
                    .get("importance")
                    .and_then(Value::as_f64)
                    .unwrap_or(0.7);
                match self
                    .memory
                    .remember_episode(summary, &tag_refs, importance)
                    .await
                {
                    Ok(ep) => (true, serde_json::to_value(ep).unwrap_or(Value::Null)),
                    Err(err) => (false, json!({ "error": err.to_string() })),
                }
            }
            "voice.stop" => {
                let barge = self.trigger_barge_in().await;
                (true, serde_json::to_value(barge).unwrap_or(Value::Null))
            }
            "osu.status" => {
                let status = self.osu_status_json().await;
                (true, status)
            }
            "osu.search_song" => {
                let query = intent
                    .args
                    .get("query")
                    .or_else(|| intent.args.get("q"))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                if let Some(svc) = &self.osu_service {
                    let results = svc.search_songs(query, false, 5).await;
                    (true, json!({ "query": query, "results": results }))
                } else {
                    let lib = yuna_world::game_engine::osu_library::OsuLibraryIndex::new_with_builtins();
                    let results = lib.search(query, 5);
                    (true, json!({ "query": query, "results": results }))
                }
            }
            "osu.auto_pick" => {
                let mood = intent.args.get("mood").and_then(Value::as_str);
                if let Some(svc) = &self.osu_service {
                    match svc.auto_pick_song(mood, Some("Yuna")).await {
                        Ok(item) => (true, json!({ "queued": item })),
                        Err(err) => (false, json!({ "error": err })),
                    }
                } else {
                    let lib = yuna_world::game_engine::osu_library::OsuLibraryIndex::new_with_builtins();
                    let picked = lib.auto_pick(&[], mood);
                    (true, json!({ "picked": picked }))
                }
            }
            "osu.download_song" => {
                let beatmapset_id = intent
                    .args
                    .get("beatmapset_id")
                    .and_then(Value::as_u64);
                let query = intent
                    .args
                    .get("query")
                    .or_else(|| intent.args.get("q"))
                    .and_then(Value::as_str)
                    .map(str::to_owned);
                if let Some(svc) = &self.osu_service {
                    let req = OsuDownloadRequest {
                        beatmapset_id,
                        query,
                        request_id: None,
                        import_to_game: Some(true),
                        in_game_overlay_only: Some(false),
                    };
                    match svc.download_beatmap(&req).await {
                        Ok(outcome) => (true, serde_json::to_value(outcome).unwrap_or(Value::Null)),
                        Err(err) => (false, json!({ "error": err })),
                    }
                } else {
                    (
                        false,
                        json!({ "error": "osu download service is not attached" }),
                    )
                }
            }
            // `osu.arm` and `osu.tap` must never auto-execute from assistant tags.
            "osu.arm" | "osu.tap" => (
                false,
                json!({ "error": "dangerous osu! input action requires dedicated endpoint and explicit approval" }),
            ),
            other => (false, json!({ "error": format!("unsupported action {other}") })),
        }
    }

    /// Parses `[YUNA_ACTION]` tags, strips them from spoken text, routes & executes
    /// allowed intents, and persists both user & assistant turns in [`MemoryManager`].
    pub async fn process_assistant_reply(
        &self,
        session_id: &str,
        speaker: &str,
        user_input: &str,
        raw_reply: &str,
    ) -> Result<ProcessedAssistantReply, MemoryManagerError> {
        let parsed = parse_action_intents(raw_reply);
        let spoken_text = sanitize_vietnamese_reply(&parsed.spoken_text);

        let mut outcomes = Vec::with_capacity(parsed.actions.len());
        for intent in &parsed.actions {
            outcomes.push(self.route_and_execute_intent(intent, None, false).await);
        }

        let clean_session = if session_id.trim().is_empty() {
            "default"
        } else {
            session_id.trim()
        };
        let clean_speaker = if speaker.trim().is_empty() {
            "owner"
        } else {
            speaker.trim()
        };

        if !user_input.trim().is_empty() {
            self.memory
                .record_turn(clean_session, "user", clean_speaker, "chat", user_input)
                .await?;
        }
        if !spoken_text.trim().is_empty() {
            self.memory
                .record_turn(clean_session, "assistant", "Yuna", "chat", &spoken_text)
                .await?;
        }

        Ok(ProcessedAssistantReply {
            spoken_text,
            actions: outcomes,
        })
    }

    /// Summarizes an `osu!` gameplay update via [`GameEventSummarizer`] without passing raw frames.
    pub async fn ingest_osu_state(&self, state: &OsuGameplayState) -> Option<String> {
        self.ingest_osu_state_at(state, now_unix_ms()).await
    }

    pub async fn ingest_osu_state_at(
        &self,
        state: &OsuGameplayState,
        now_ms: u64,
    ) -> Option<String> {
        let events = {
            let mut summarizer = self.game_summarizer.lock().await;
            summarizer.update(state, now_ms)
        };
        if events.is_empty() {
            None
        } else {
            Some(GameEventSummarizer::format_for_brain(&events))
        }
    }

    /// Triggers immediate voice barge-in, resets Warudo mouth, and cancels any active ACP turn.
    pub async fn trigger_barge_in(&self) -> BargeInOutcome {
        let (voice_state, generation) = {
            let mut engine = self.voice_engine.lock().await;
            let _ = engine.on_vad_speech_start();
            (engine.state(), engine.generation())
        };

        {
            let mut warudo = self.warudo.lock().await;
            let _ = warudo.end_speech();
        }

        let cancelled_acp = if let Some(acp) = &self.acp_provider {
            if acp.active_session_id().await.is_some() {
                acp.cancel_active_turn().await.is_ok()
            } else {
                false
            }
        } else {
            false
        };

        BargeInOutcome {
            ok: true,
            cancelled_acp,
            voice_state,
            generation,
        }
    }
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}
