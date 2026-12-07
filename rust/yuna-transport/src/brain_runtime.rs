use std::{
    path::Path,
    sync::{Arc, RwLock},
    time::Duration,
};

use axum::{
    Json,
    extract::State,
    http::HeaderMap,
    response::{IntoResponse, Response},
};
use serde::Deserialize;
use serde_json::json;
use tokio::time::timeout;
use yuna_brain::{
    composer::{BrainConfig, BrainEngine, CurrentAppContext, TurnInput},
    mood::{Mood, parse_mood},
    persona::{Message, Persona},
    style::opener_of,
};
use yuna_memory::{episodes::EpisodeScope, hybrid::HybridReader};

use crate::{Transport, Turn, unauthorized};

const MEMORY_RECALL_TIMEOUT: Duration = Duration::from_millis(250);
const DEFAULT_MEMORY_LIMIT: u32 = 5;

pub struct NativeBrain {
    engine: BrainEngine,
    static_system: Option<Arc<str>>,
    mood: RwLock<Mood>,
    memory: Option<Arc<HybridReader>>,
    memory_limit: u32,
}

impl NativeBrain {
    pub fn new(config: BrainConfig, static_system: Option<Arc<str>>, initial_mood: Mood) -> Self {
        Self {
            engine: BrainEngine::new(config),
            static_system,
            mood: RwLock::new(initial_mood),
            memory: None,
            memory_limit: DEFAULT_MEMORY_LIMIT,
        }
    }

    pub async fn with_memory_db(mut self, path: &Path) -> Self {
        match HybridReader::open(path).await {
            Ok(reader) => {
                tracing::info!("native SQLx episodic memory recall enabled");
                self.memory = Some(Arc::new(reader));
            }
            Err(_) => {
                tracing::info!(
                    "native episodic memory FTS5 index unavailable; continuing without memory recall"
                );
            }
        }
        self
    }

    pub fn current_mood(&self) -> Mood {
        *self.mood.read().expect("mood lock")
    }

    pub fn set_mood(&self, next: Mood) -> bool {
        let mut guard = self.mood.write().expect("mood lock");
        if *guard == next {
            return false;
        }
        *guard = next;
        true
    }

    pub fn has_memory_recall(&self) -> bool {
        self.memory.is_some()
    }

    pub fn memory_reader(&self) -> Option<Arc<HybridReader>> {
        self.memory.clone()
    }

    pub fn config(&self) -> &BrainConfig {
        &self.engine.config
    }

    pub async fn prepare_turn(&self, turn: &mut Turn, has_recent_openers: bool) -> Option<Persona> {
        let query = turn.text.clone();
        let memory_lines = self.recall_memories(query).await;

        let history: Vec<Message> = turn
            .history
            .iter()
            .flat_map(|exchange| {
                [
                    Message {
                        role: "user".into(),
                        content: exchange.user.clone(),
                    },
                    Message {
                        role: "assistant".into(),
                        content: exchange.assistant.clone(),
                    },
                ]
            })
            .collect();

        let mood = turn
            .context
            .get("mood")
            .and_then(|value| value.as_str())
            .map(parse_mood)
            .unwrap_or_else(|| self.current_mood());

        let current_app = CurrentAppContext::from_json(&turn.context);
        let prepared = self.engine.prepare_turn(TurnInput {
            static_system: self.static_system.as_deref(),
            history: &history,
            user_text: &turn.text,
            mood,
            has_recent_openers,
            temporal_override: None,
            memory_lines: &memory_lines,
            current_app: current_app.as_ref(),
        });
        turn.system_prompt_override = prepared.system_prompt.map(Arc::from);
        prepared.persona
    }

    pub fn finalize_reply(&self, raw_reply: &str, persona: Option<&Persona>) -> (String, String) {
        let cleaned = self.engine.finalize_reply(raw_reply, persona);
        let opener = opener_of(&cleaned);
        (cleaned, opener)
    }

    async fn recall_memories(&self, query: String) -> Vec<String> {
        let Some(reader) = &self.memory else {
            return Vec::new();
        };
        if query.trim().is_empty() {
            return Vec::new();
        }
        match timeout(
            MEMORY_RECALL_TIMEOUT,
            reader.search(&query, None, EpisodeScope::default(), 0.5, self.memory_limit),
        )
        .await
        {
            Ok(Ok(hits)) => hits
                .into_iter()
                .map(|hit| hit.episode.content)
                .filter(|line| !line.trim().is_empty())
                .collect(),
            _ => Vec::new(),
        }
    }
}

#[derive(Deserialize)]
pub(crate) struct MoodUpdate {
    mood: String,
    #[serde(default)]
    reason: String,
}

pub(crate) async fn get_mood(State(state): State<Transport>, headers: HeaderMap) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let mood = if let Some(brain) = &state.brain {
        brain.current_mood().as_str().to_owned()
    } else {
        state.mind.snapshot().await.mood
    };
    Json(json!({
        "mood": mood,
        "brain_enabled": state.brain.is_some(),
        "mind_synced": true,
    }))
    .into_response()
}

pub(crate) async fn set_mood(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(payload): Json<MoodUpdate>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let next = parse_mood(&payload.mood);
    let prev_mind = state.mind.snapshot().await.mood;
    let updated_snapshot = state.mind.set_mood_preset(next).await;
    let changed = if let Some(brain) = &state.brain {
        brain.set_mood(next)
    } else {
        prev_mind != updated_snapshot.mood
    };
    tracing::info!(mood = next.as_str(), changed, reason = %payload.reason, "mood updated");
    Json(json!({
        "mood": next.as_str(),
        "changed": changed,
        "reason": payload.reason,
        "affect": updated_snapshot.affect,
    }))
    .into_response()
}

pub(crate) async fn runtime_info(State(state): State<Transport>, headers: HeaderMap) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let primary = state.provider.identity();
    let fallback = state.fallback.as_ref().map(|p| {
        let id = p.identity();
        json!({"id": id.id, "model": id.model})
    });
    let brain_info = state.brain.as_ref().map(|brain| {
        let cfg = brain.config();
        json!({
            "enabled": true,
            "mood": brain.current_mood().as_str(),
            "persona_enabled": cfg.persona.enabled,
            "default_pronoun_style": cfg.persona.default_style,
            "brainrot_ceiling": cfg.persona.brainrot_ceiling,
            "humor_ceiling": cfg.persona.humor_ceiling,
            "consistency_enabled": cfg.consistency.enabled,
            "style_enabled": cfg.style.enabled,
            "validate_replies": cfg.validate_replies,
            "time_enabled": cfg.enable_time,
            "memory_recall_enabled": brain.has_memory_recall(),
        })
    });
    let bridged = state.hybrid_bridge.as_ref().map(|b| b.upstream_port());
    let agent_tools: Vec<String> = state
        .agent
        .as_ref()
        .map(|a| {
            a.executor()
                .allowed_specs()
                .into_iter()
                .map(|s| s.name)
                .collect()
        })
        .unwrap_or_default();
    let mut rust_routes = vec![
        "/api/chat",
        "/api/chat/stream",
        "/api/health",
        "/api/ready",
        "/api/brain/mood",
        "/api/brain/runtime",
    ];
    if state.agent.is_some() {
        rust_routes.extend_from_slice(&[
            "/api/agent/tools",
            "/api/agent/tools/execute",
            "/api/agent/tasks",
            "/api/agent/tasks/{task_id}",
            "/api/agent/tasks/{task_id}/approve",
            "/api/agent/tasks/{task_id}/cancel",
        ]);
    }
    Json(json!({
        "runtime": if bridged.is_some() { "rust-hybrid" } else { "rust-native" },
        "provider": {"id": primary.id, "model": primary.model, "vision": state.provider.supports_vision()},
        "fallback": fallback,
        "transcript_read": state.legacy_transcript.is_some(),
        "transcript_write": state.transcript_writer.is_some(),
        "brain": brain_info.unwrap_or_else(|| json!({"enabled": false})),
        "agent": {
            "enabled": state.agent.is_some(),
            "allowed_tools": agent_tools,
        },
        "ownership": {
            "rust_native": rust_routes,
            "python_bridged_port": bridged,
        }
    }))
    .into_response()
}
