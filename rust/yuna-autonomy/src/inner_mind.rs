use std::{future::Future, pin::Pin, time::Duration};

use serde::{Deserialize, Serialize};
use thiserror::Error;
use tokio::sync::broadcast;
use yuna_agent::{
    autonomy_dial::{AutonomyLevel, KillSwitch},
    policy::{PolicyGateDecision, SideEffect, ToolPolicy, ToolRisk},
};
use yuna_brain::{
    emotion_pad::{AffectDecayConfig, AffectState, PadDelta},
    mood::Mood,
};

use crate::arbiter::{ArbiterDecision, AttentionArbiter, Impulse, ImpulsePriority};

#[derive(Debug, Error)]
pub enum InnerMindError {
    #[error("mind thinker returned invalid JSON: {0}")]
    InvalidJson(String),
    #[error("mind thinker failed: {0}")]
    Thinker(String),
    #[error("mind thinker timed out after {0} ms")]
    TimedOut(u64),
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum MindIntent {
    #[default]
    StaySilent,
    Speak,
    UseTool,
    Reflect,
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct MindToolRequest {
    pub tool: String,
    #[serde(default)]
    pub arguments: serde_json::Value,
}

/// Strict Tier-1 JSON contract:
/// `{inner_thought, pad_delta, intent, spoken_text, tool_request}`.
#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct MindThoughtOutput {
    pub inner_thought: String,
    pub pad_delta: PadDelta,
    pub intent: MindIntent,
    pub spoken_text: Option<String>,
    pub tool_request: Option<MindToolRequest>,
}

pub fn parse_mind_thought(raw: &str) -> Result<MindThoughtOutput, InnerMindError> {
    let trimmed = raw.trim();
    let parsed: MindThoughtOutput =
        serde_json::from_str(trimmed).map_err(|err| InnerMindError::InvalidJson(err.to_string()))?;

    if !parsed.pad_delta.pleasure.is_finite()
        || !parsed.pad_delta.arousal.is_finite()
        || !parsed.pad_delta.dominance.is_finite()
    {
        return Err(InnerMindError::InvalidJson(
            "pad_delta contains non-finite value".into(),
        ));
    }

    if parsed.intent == MindIntent::UseTool {
        let valid_tool = parsed
            .tool_request
            .as_ref()
            .is_some_and(|req| !req.tool.trim().is_empty());
        if !valid_tool {
            return Err(InnerMindError::InvalidJson(
                "intent 'use_tool' requires non-empty tool_request.tool".into(),
            ));
        }
    }

    Ok(parsed)
}

#[derive(Clone, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct MindContextSnapshot {
    pub now_ms: i64,
    pub screen_delta: f64,
    pub audio_activity: f64,
    pub active_goal: Option<String>,
    pub recent_context_note: Option<String>,
    pub in_focus_mode: Option<bool>,
    pub in_voice_call: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct MindThinkInput {
    pub now_ms: i64,
    pub tick_index: u64,
    pub autonomy_level: AutonomyLevel,
    pub affect: AffectState,
    pub mood: Mood,
    pub mood_coloration: String,
    pub context: MindContextSnapshot,
    pub impulse: Option<Impulse>,
}

pub type ThinkFuture<'a> =
    Pin<Box<dyn Future<Output = Result<String, InnerMindError>> + Send + 'a>>;

/// Async Tier-1 thinker interface (implemented by local GLM-4 client or deterministic mocks).
pub trait MindThinker: Send + Sync {
    fn think<'a>(&'a self, input: &'a MindThinkInput) -> ThinkFuture<'a>;
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct InnerMindConfig {
    pub autonomy_level: AutonomyLevel,
    pub min_interval_ms: u64,
    pub max_interval_ms: u64,
    pub max_idle_heartbeat_ms: i64,
    pub min_screen_delta: f64,
    pub min_audio_activity: f64,
    pub boredom_trigger_threshold: f64,
    pub think_timeout_ms: u64,
    pub speech_priority: ImpulsePriority,
    pub decay: AffectDecayConfig,
}

impl Default for InnerMindConfig {
    fn default() -> Self {
        Self {
            autonomy_level: AutonomyLevel::L1,
            min_interval_ms: 5_000,
            max_interval_ms: 60_000,
            max_idle_heartbeat_ms: 120_000,
            min_screen_delta: 0.08,
            min_audio_activity: 0.10,
            boredom_trigger_threshold: 0.70,
            think_timeout_ms: 15_000,
            speech_priority: ImpulsePriority::Normal,
            decay: AffectDecayConfig::default(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum TickOutcome {
    Killed {
        reason: String,
    },
    Tier0Skipped {
        reason: String,
    },
    ThoughtApplied {
        thought: Box<MindThoughtOutput>,
        effective_intent: MindIntent,
        spoken_text: Option<String>,
        approved_tool: Option<MindToolRequest>,
        suppression_reason: Option<String>,
        mood: Mood,
    },
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct InnerMindEvent {
    pub tick_index: u64,
    pub now_ms: i64,
    pub outcome: TickOutcome,
    pub affect: AffectState,
    pub mood: Mood,
    pub autonomy_level: AutonomyLevel,
}

/// Rust-native Adaptive Heartbeat & Inner Monologue Loop (`Tier 0 -> Tier 1`).
pub struct InnerMindEngine {
    config: InnerMindConfig,
    affect: AffectState,
    arbiter: AttentionArbiter,
    kill_switch: KillSwitch,
    tool_policy: ToolPolicy,
    started_at_ms: Option<i64>,
    last_tick_ms: Option<i64>,
    last_tier1_ms: Option<i64>,
    tick_count: u64,
    events_tx: broadcast::Sender<InnerMindEvent>,
}

impl InnerMindEngine {
    pub fn new(
        config: InnerMindConfig,
        arbiter: AttentionArbiter,
        kill_switch: KillSwitch,
        tool_policy: ToolPolicy,
    ) -> Self {
        let (events_tx, _rx) = broadcast::channel(64);
        let synced_policy = tool_policy
            .with_autonomy_level(config.autonomy_level)
            .with_kill_switch(kill_switch.clone());
        Self {
            config,
            affect: AffectState::default(),
            arbiter,
            kill_switch,
            tool_policy: synced_policy,
            started_at_ms: None,
            last_tick_ms: None,
            last_tier1_ms: None,
            tick_count: 0,
            events_tx,
        }
    }

    pub fn subscribe_events(&self) -> broadcast::Receiver<InnerMindEvent> {
        self.events_tx.subscribe()
    }

    pub fn config(&self) -> &InnerMindConfig {
        &self.config
    }

    pub fn autonomy_level(&self) -> AutonomyLevel {
        self.config.autonomy_level
    }

    pub fn set_autonomy_level(&mut self, level: AutonomyLevel) {
        self.config.autonomy_level = level;
        self.tool_policy.autonomy_level = level;
    }

    pub fn affect(&self) -> &AffectState {
        &self.affect
    }

    pub fn affect_mut(&mut self) -> &mut AffectState {
        &mut self.affect
    }

    pub fn arbiter(&self) -> &AttentionArbiter {
        &self.arbiter
    }

    pub fn arbiter_mut(&mut self) -> &mut AttentionArbiter {
        &mut self.arbiter
    }

    pub fn kill_switch(&self) -> &KillSwitch {
        &self.kill_switch
    }

    pub fn tick_count(&self) -> u64 {
        self.tick_count
    }

    /// Compute next adaptive sleep interval from PAD arousal, curiosity, and pending impulses.
    pub fn adaptive_interval(&self, ctx: &MindContextSnapshot) -> Duration {
        let min_ms = self.config.min_interval_ms.max(1) as f64;
        let max_ms = self.config.max_interval_ms.max(self.config.min_interval_ms.max(1)) as f64;

        if self.arbiter.window.in_quiet_hours_at(ctx.now_ms)
            || self.config.autonomy_level == AutonomyLevel::L0
        {
            return Duration::from_millis(max_ms as u64);
        }

        let arousal_norm = ((self.affect.pad.arousal + 1.0) * 0.5).clamp(0.0, 1.0);
        let urgency = if !self.arbiter.queue.is_empty() {
            0.35
        } else {
            0.0
        };
        let activity = (0.45 * arousal_norm
            + 0.25 * self.affect.drives.curiosity
            + 0.20 * self.affect.drives.boredom
            + urgency)
            .clamp(0.0, 1.0);

        let interval_ms = max_ms - (max_ms - min_ms) * activity;
        Duration::from_millis(interval_ms.round() as u64)
    }

    /// Execute one deterministic heartbeat tick (`Tier 0` zero-token gate -> `Tier 1` async thinker).
    pub async fn step_once(
        &mut self,
        ctx: MindContextSnapshot,
        thinker: &dyn MindThinker,
    ) -> Result<TickOutcome, InnerMindError> {
        self.tick_count += 1;
        let tick_index = self.tick_count;

        if self.kill_switch.is_triggered() {
            let outcome = TickOutcome::Killed {
                reason: kill_reason(&self.kill_switch),
            };
            self.emit_event(tick_index, ctx.now_ms, &outcome);
            return Ok(outcome);
        }

        if self.started_at_ms.is_none() {
            self.started_at_ms = Some(ctx.now_ms);
        }
        if let Some(prev_ms) = self.last_tick_ms
            && ctx.now_ms > prev_ms
        {
            let dt_secs = (ctx.now_ms - prev_ms) as f64 / 1000.0;
            self.affect.tick_idle(dt_secs, &self.config.decay);
        }
        self.last_tick_ms = Some(ctx.now_ms);

        if let Some(focus) = ctx.in_focus_mode {
            self.arbiter.window.in_focus_mode = focus;
        }
        if let Some(voice) = ctx.in_voice_call {
            self.arbiter.window.in_voice_call = voice;
        }

        // Tier 0 Gate: 0 LLM tokens when L0, quiet hours, or zero meaningful delta.
        self.arbiter.queue.prune_expired(ctx.now_ms);
        let has_critical = self.arbiter.queue.highest_priority() == Some(ImpulsePriority::Critical);

        if self.config.autonomy_level == AutonomyLevel::L0 {
            let outcome = TickOutcome::Tier0Skipped {
                reason: "autonomy_l0_observe_only".into(),
            };
            self.emit_event(tick_index, ctx.now_ms, &outcome);
            return Ok(outcome);
        }

        if self.arbiter.window.in_quiet_hours_at(ctx.now_ms)
            && (self.arbiter.window.strict_quiet_hours || !has_critical)
        {
            let outcome = TickOutcome::Tier0Skipped {
                reason: "quiet_hours".into(),
            };
            self.emit_event(tick_index, ctx.now_ms, &outcome);
            return Ok(outcome);
        }

        let has_pending_impulse = !self.arbiter.queue.is_empty();
        let has_screen_delta = ctx.screen_delta >= self.config.min_screen_delta;
        let has_audio = ctx.audio_activity >= self.config.min_audio_activity;
        let high_boredom = self.affect.drives.boredom >= self.config.boredom_trigger_threshold;
        let heartbeat_due = self
            .last_tier1_ms
            .or(self.started_at_ms)
            .is_some_and(|prev| ctx.now_ms - prev >= self.config.max_idle_heartbeat_ms);

        if !has_pending_impulse && !has_screen_delta && !has_audio && !high_boredom && !heartbeat_due
        {
            let outcome = TickOutcome::Tier0Skipped {
                reason: "tier0_zero_delta".into(),
            };
            self.emit_event(tick_index, ctx.now_ms, &outcome);
            return Ok(outcome);
        }

        let claimed_impulse = match self.arbiter.evaluate_next(ctx.now_ms) {
            ArbiterDecision::Dispatch { impulse, .. } => Some(impulse),
            ArbiterDecision::Suppress { .. } | ArbiterDecision::Empty { .. } => None,
        };

        let mood = self.affect.mood();
        let input = MindThinkInput {
            now_ms: ctx.now_ms,
            tick_index,
            autonomy_level: self.config.autonomy_level,
            affect: self.affect,
            mood,
            mood_coloration: self.affect.prompt_coloration(),
            context: ctx.clone(),
            impulse: claimed_impulse,
        };

        // Tier 1 async call raced against Kill-Switch for < 5ms immediate cancellation.
        let timeout_dur = Duration::from_millis(self.config.think_timeout_ms.max(1));
        let raw_json = tokio::select! {
            biased;
            signal = self.kill_switch.wait_until_triggered() => {
                let reason = if signal.reason.is_empty() {
                    "kill_switch_active".into()
                } else {
                    signal.reason
                };
                let outcome = TickOutcome::Killed { reason };
                self.emit_event(tick_index, ctx.now_ms, &outcome);
                return Ok(outcome);
            }
            res = tokio::time::timeout(timeout_dur, thinker.think(&input)) => {
                match res {
                    Ok(inner) => inner?,
                    Err(_) => return Err(InnerMindError::TimedOut(self.config.think_timeout_ms)),
                }
            }
        };

        if self.kill_switch.is_triggered() {
            let outcome = TickOutcome::Killed {
                reason: kill_reason(&self.kill_switch),
            };
            self.emit_event(tick_index, ctx.now_ms, &outcome);
            return Ok(outcome);
        }

        self.last_tier1_ms = Some(ctx.now_ms);
        let thought = parse_mind_thought(&raw_json)?;
        self.affect.apply_pad_delta(thought.pad_delta);
        let updated_mood = self.affect.mood();

        let from_claimed_impulse = input.impulse.is_some();
        let (effective_intent, spoken_text, approved_tool, suppression_reason) =
            self.resolve_intent(&thought, ctx.now_ms, from_claimed_impulse);

        let outcome = TickOutcome::ThoughtApplied {
            thought: Box::new(thought),
            effective_intent,
            spoken_text,
            approved_tool,
            suppression_reason,
            mood: updated_mood,
        };
        self.emit_event(tick_index, ctx.now_ms, &outcome);
        Ok(outcome)
    }

    /// Run the adaptive heartbeat loop until `KillSwitch` triggers or `max_ticks` completes.
    pub async fn run_loop<F>(
        &mut self,
        mut next_context: F,
        thinker: &dyn MindThinker,
        max_ticks: Option<usize>,
    ) -> Result<Vec<TickOutcome>, InnerMindError>
    where
        F: FnMut(u64) -> MindContextSnapshot,
    {
        let mut outcomes = Vec::new();
        let mut count = 0usize;
        loop {
            if let Some(limit) = max_ticks
                && count >= limit
            {
                break;
            }
            let ctx = next_context(self.tick_count);
            let outcome = self.step_once(ctx.clone(), thinker).await?;
            let killed = matches!(outcome, TickOutcome::Killed { .. });
            outcomes.push(outcome);
            count += 1;
            if killed {
                break;
            }
            if let Some(limit) = max_ticks
                && count >= limit
            {
                break;
            }
            let delay = self.adaptive_interval(&ctx);
            tokio::select! {
                biased;
                signal = self.kill_switch.wait_until_triggered() => {
                    let reason = if signal.reason.is_empty() {
                        "kill_switch_active".into()
                    } else {
                        signal.reason
                    };
                    outcomes.push(TickOutcome::Killed { reason });
                    break;
                }
                _ = tokio::time::sleep(delay) => {}
            }
        }
        Ok(outcomes)
    }

    fn resolve_intent(
        &mut self,
        thought: &MindThoughtOutput,
        now_ms: i64,
        from_claimed_impulse: bool,
    ) -> (MindIntent, Option<String>, Option<MindToolRequest>, Option<String>) {
        match thought.intent {
            MindIntent::StaySilent | MindIntent::Reflect => {
                (thought.intent, None, None, None)
            }
            MindIntent::Speak => {
                let candidate = thought
                    .spoken_text
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_owned);
                let Some(text) = candidate else {
                    return (
                        MindIntent::StaySilent,
                        None,
                        None,
                        Some("empty_spoken_text".into()),
                    );
                };
                if !self.config.autonomy_level.allows_proactive_speech() {
                    return (
                        MindIntent::StaySilent,
                        None,
                        None,
                        Some("autonomy_level_no_speech".into()),
                    );
                }
                if from_claimed_impulse {
                    return (MindIntent::Speak, Some(text), None, None);
                }
                match self
                    .arbiter
                    .check_dispatchable("inner_mind", self.config.speech_priority, now_ms)
                {
                    Ok(()) => {
                        self.arbiter.record_dispatch("inner_mind", now_ms);
                        (MindIntent::Speak, Some(text), None, None)
                    }
                    Err(reason) => (
                        MindIntent::StaySilent,
                        None,
                        None,
                        Some(reason.to_owned()),
                    ),
                }
            }
            MindIntent::UseTool => {
                let Some(ref req) = thought.tool_request else {
                    return (
                        MindIntent::StaySilent,
                        None,
                        None,
                        Some("missing_tool_request".into()),
                    );
                };
                let args = if req.arguments.is_object() {
                    req.arguments.clone()
                } else {
                    serde_json::json!({})
                };
                let gate = self.tool_policy.evaluate_gates(
                    &req.tool,
                    true,
                    ToolRisk::Safe,
                    SideEffect::ReadOnly,
                    &args,
                    false,
                    true,
                );
                match gate {
                    PolicyGateDecision::Allow => (
                        MindIntent::UseTool,
                        None,
                        Some(req.clone()),
                        None,
                    ),
                    PolicyGateDecision::ConfirmationRequired { code, .. }
                    | PolicyGateDecision::Denied { code, .. } => (
                        MindIntent::StaySilent,
                        None,
                        None,
                        Some(code.to_owned()),
                    ),
                }
            }
        }
    }

    fn emit_event(&self, tick_index: u64, now_ms: i64, outcome: &TickOutcome) {
        let _ = self.events_tx.send(InnerMindEvent {
            tick_index,
            now_ms,
            outcome: outcome.clone(),
            affect: self.affect,
            mood: self.affect.mood(),
            autonomy_level: self.config.autonomy_level,
        });
    }
}

fn kill_reason(kill_switch: &KillSwitch) -> String {
    let r = kill_switch.snapshot().reason;
    if r.is_empty() {
        "kill_switch_active".into()
    } else {
        r
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::time::Instant;

    use crate::arbiter::SuppressionWindow;

    // 2026-12-06 07:00:00 UTC => 14:00:00 UTC+07:00 (afternoon)
    const AFTERNOON_MS: i64 = 1_796_540_400_000;
    // 2026-12-06 16:00:00 UTC => 23:00:00 UTC+07:00 (quiet hours)
    const NIGHT_MS: i64 = 1_796_572_800_000;

    struct ScriptedThinker {
        calls: AtomicUsize,
        payload: String,
    }

    impl MindThinker for ScriptedThinker {
        fn think<'a>(&'a self, _input: &'a MindThinkInput) -> ThinkFuture<'a> {
            self.calls.fetch_add(1, Ordering::SeqCst);
            let out = self.payload.clone();
            Box::pin(async move { Ok(out) })
        }
    }

    struct SlowThinker;

    impl MindThinker for SlowThinker {
        fn think<'a>(&'a self, _input: &'a MindThinkInput) -> ThinkFuture<'a> {
            Box::pin(async move {
                tokio::time::sleep(Duration::from_secs(5)).await;
                Ok(r#"{"inner_thought":"slow","pad_delta":{"pleasure":0.0,"arousal":0.0,"dominance":0.0},"intent":"stay_silent","spoken_text":null,"tool_request":null}"#.into())
            })
        }
    }

    #[tokio::test]
    async fn twenty_tick_mock_simulation_gates_tier0_and_enforces_suppression() {
        let thinker = ScriptedThinker {
            calls: AtomicUsize::new(0),
            payload: r#"{
                "inner_thought": "User seems deep in focus; notice screen update.",
                "pad_delta": {"pleasure": 0.15, "arousal": 0.12, "dominance": 0.05},
                "intent": "speak",
                "spoken_text": "Cậu đang debug phần đó à?",
                "tool_request": null
            }"#
            .into(),
        };

        let ks = KillSwitch::new();
        let window = SuppressionWindow {
            global_cooldown_ms: 0,
            ..SuppressionWindow::default()
        };
        let arbiter = AttentionArbiter::new(16, window);
        let cfg = InnerMindConfig {
            max_idle_heartbeat_ms: 10_000_000, // disable idle timer so Tier 0 depends on real delta/stimulus
            ..InnerMindConfig::default()
        };
        let mut engine = InnerMindEngine::new(cfg, arbiter, ks, ToolPolicy::default());
        assert_eq!(engine.autonomy_level(), AutonomyLevel::L1);

        let mut spoken_count = 0usize;
        let mut suppressed_count = 0usize;
        let mut tier0_skipped_count = 0usize;
        let mut peak_pleasure = 0.0_f64;

        for tick in 0..20_i64 {
            let now = AFTERNOON_MS + tick * 5_000;
            let ctx = match tick {
                // Ticks 0..=4: pure zero-delta idle -> Tier 0 must skip (0 tokens).
                0..=4 => MindContextSnapshot {
                    now_ms: now,
                    screen_delta: 0.01,
                    audio_activity: 0.0,
                    ..MindContextSnapshot::default()
                },
                // Ticks 5..=9: active focus mode with screen delta -> Tier 1 thinks, but speech is suppressed to StaySilent.
                5..=9 => MindContextSnapshot {
                    now_ms: now,
                    screen_delta: 0.45,
                    in_focus_mode: Some(true),
                    ..MindContextSnapshot::default()
                },
                // Ticks 10..=11: focus cleared + screen delta -> Tier 1 thinks and speaks!
                10..=11 => MindContextSnapshot {
                    now_ms: now,
                    screen_delta: 0.45,
                    in_focus_mode: Some(false),
                    ..MindContextSnapshot::default()
                },
                // Ticks 12..=14: voice call active + audio -> suppressed to StaySilent.
                12..=14 => MindContextSnapshot {
                    now_ms: now,
                    audio_activity: 0.6,
                    in_voice_call: Some(true),
                    ..MindContextSnapshot::default()
                },
                // Ticks 15..=19: quiet hours (23:00 local) even with delta -> Tier 0 skips at 0 tokens!
                _ => MindContextSnapshot {
                    now_ms: NIGHT_MS + tick * 5_000,
                    screen_delta: 0.8,
                    in_voice_call: Some(false),
                    ..MindContextSnapshot::default()
                },
            };

            match engine.step_once(ctx, &thinker).await.unwrap() {
                TickOutcome::Tier0Skipped { .. } => tier0_skipped_count += 1,
                TickOutcome::ThoughtApplied {
                    effective_intent,
                    spoken_text,
                    suppression_reason,
                    ..
                } => {
                    if effective_intent == MindIntent::Speak {
                        assert!(spoken_text.is_some());
                        assert!(suppression_reason.is_none());
                        spoken_count += 1;
                    } else {
                        assert_eq!(effective_intent, MindIntent::StaySilent);
                        assert!(spoken_text.is_none());
                        assert!(suppression_reason.is_some());
                        suppressed_count += 1;
                    }
                }
                TickOutcome::Killed { .. } => panic!("unexpected kill"),
            }
            if tick == 14 {
                peak_pleasure = engine.affect().pad.pleasure;
            }
        }

        assert_eq!(engine.tick_count(), 20);
        // 5 idle + 5 quiet-hours ticks skipped at Tier 0 = 10 zero-token skips; 10 Tier-1 calls.
        assert_eq!(tier0_skipped_count, 10);
        assert_eq!(thinker.calls.load(Ordering::SeqCst), 10);
        assert_eq!(suppressed_count, 8);
        assert_eq!(spoken_count, 2);
        // PAD pleasure rises during active afternoon ticks and decays toward 0.0 across the 9h night jump.
        assert!(peak_pleasure > 0.5 && peak_pleasure <= 1.0);
        assert!(engine.affect().pad.pleasure < 0.05);
    }

    #[tokio::test]
    async fn kill_switch_aborts_in_flight_tier1_thinker_in_under_5ms() {
        let ks = KillSwitch::new();
        let arbiter = AttentionArbiter::new(8, SuppressionWindow::default());
        let mut engine = InnerMindEngine::new(
            InnerMindConfig::default(),
            arbiter,
            ks.clone(),
            ToolPolicy::default(),
        );

        let trigger_ks = ks.clone();
        let (start_tx, start_rx) = tokio::sync::oneshot::channel::<Instant>();
        tokio::spawn(async move {
            tokio::time::sleep(Duration::from_millis(15)).await;
            let _ = start_tx.send(Instant::now());
            trigger_ks.trigger("hotkey:Ctrl+Shift+Y");
        });

        let outcome = engine
            .step_once(
                MindContextSnapshot {
                    now_ms: AFTERNOON_MS,
                    screen_delta: 0.9,
                    ..MindContextSnapshot::default()
                },
                &SlowThinker,
            )
            .await
            .unwrap();
        let finished_at = Instant::now();
        let triggered_at = start_rx.await.unwrap();
        let elapsed = finished_at.saturating_duration_since(triggered_at);

        assert!(matches!(outcome, TickOutcome::Killed { .. }));
        assert!(
            elapsed.as_millis() < 5,
            "KillSwitch abort took {elapsed:?} (>= 5ms)"
        );
    }

    #[test]
    fn parse_mind_thought_rejects_malformed_or_unknown_fields() {
        assert!(parse_mind_thought("not json").is_err());
        assert!(
            parse_mind_thought(
                r#"{"inner_thought":"ok","pad_delta":{"pleasure":0.0,"arousal":0.0,"dominance":0.0},"intent":"stay_silent","spoken_text":null,"tool_request":null,"extra":1}"#
            )
            .is_err()
        );
        assert!(
            parse_mind_thought(
                r#"{"inner_thought":"ok","pad_delta":{"pleasure":0.0,"arousal":0.0,"dominance":0.0},"intent":"use_tool","spoken_text":null,"tool_request":null}"#
            )
            .is_err()
        );
    }
}
