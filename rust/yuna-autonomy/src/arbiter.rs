use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use uuid::Uuid;

/// Impulse urgency ordered strictly: `Critical > High > Normal > Ambient`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord, Hash, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ImpulsePriority {
    Ambient = 0,
    #[default]
    Normal = 1,
    High = 2,
    Critical = 3,
}

impl ImpulsePriority {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Ambient => "ambient",
            Self::Normal => "normal",
            Self::High => "high",
            Self::Critical => "critical",
        }
    }

    pub fn parse(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "ambient" | "low" => Some(Self::Ambient),
            "normal" | "medium" => Some(Self::Normal),
            "high" => Some(Self::High),
            "critical" | "urgent" => Some(Self::Critical),
            _ => None,
        }
    }
}

/// Candidate stimulus or internal urge competing for Yuna's attention.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct Impulse {
    pub id: String,
    pub kind: String,
    pub source: String,
    pub priority: ImpulsePriority,
    pub summary: String,
    pub created_at_ms: i64,
    #[serde(default)]
    pub expires_at_ms: Option<i64>,
    #[serde(default)]
    pub dedup_key: Option<String>,
}

impl Impulse {
    pub fn new(
        kind: impl Into<String>,
        source: impl Into<String>,
        priority: ImpulsePriority,
        summary: impl Into<String>,
        created_at_ms: i64,
    ) -> Self {
        Self {
            id: Uuid::new_v4().to_string(),
            kind: kind.into(),
            source: source.into(),
            priority,
            summary: summary.into(),
            created_at_ms,
            expires_at_ms: None,
            dedup_key: None,
        }
    }

    pub fn with_id(mut self, id: impl Into<String>) -> Self {
        self.id = id.into();
        self
    }

    pub fn with_expires_at(mut self, expires_at_ms: i64) -> Self {
        self.expires_at_ms = Some(expires_at_ms);
        self
    }

    pub fn with_dedup_key(mut self, key: impl Into<String>) -> Self {
        self.dedup_key = Some(key.into());
        self
    }

    pub fn is_expired(&self, now_ms: i64) -> bool {
        self.expires_at_ms.is_some_and(|exp| now_ms >= exp)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PushOutcome {
    Queued,
    Deduplicated,
    ReplacedLowerPriority,
    DroppedQueueFull,
}

#[derive(Clone, Debug)]
struct QueuedImpulse {
    seq: u64,
    impulse: Impulse,
}

/// Bounded priority-ordered queue (`Critical > High > Normal > Ambient`, FIFO within tier).
#[derive(Clone, Debug)]
pub struct ImpulseQueue {
    items: Vec<QueuedImpulse>,
    max_len: usize,
    next_seq: u64,
}

impl Default for ImpulseQueue {
    fn default() -> Self {
        Self::new(128)
    }
}

impl ImpulseQueue {
    pub fn new(max_len: usize) -> Self {
        Self {
            items: Vec::new(),
            max_len: max_len.max(1),
            next_seq: 0,
        }
    }

    pub fn len(&self) -> usize {
        self.items.len()
    }

    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    pub fn clear(&mut self) {
        self.items.clear();
    }

    pub fn highest_priority(&self) -> Option<ImpulsePriority> {
        self.items.iter().map(|entry| entry.impulse.priority).max()
    }

    pub fn prune_expired(&mut self, now_ms: i64) -> usize {
        let before = self.items.len();
        self.items.retain(|entry| !entry.impulse.is_expired(now_ms));
        before - self.items.len()
    }

    pub fn push(&mut self, mut impulse: Impulse) -> PushOutcome {
        if impulse.id.trim().is_empty() {
            impulse.id = Uuid::new_v4().to_string();
        }
        if let Some(ref key) = impulse.dedup_key
            && let Some(existing) = self
                .items
                .iter_mut()
                .find(|entry| entry.impulse.dedup_key.as_deref() == Some(key.as_str()))
        {
            if impulse.priority > existing.impulse.priority {
                existing.impulse = impulse;
            }
            return PushOutcome::Deduplicated;
        }

        let seq = self.next_seq;
        self.next_seq += 1;

        if self.items.len() < self.max_len {
            self.items.push(QueuedImpulse { seq, impulse });
            return PushOutcome::Queued;
        }

        // Queue is full: evict the lowest-priority, oldest item only if the newcomer outranks it.
        let worst_idx = self
            .items
            .iter()
            .enumerate()
            .min_by(|(_, a), (_, b)| {
                a.impulse
                    .priority
                    .cmp(&b.impulse.priority)
                    .then_with(|| b.impulse.created_at_ms.cmp(&a.impulse.created_at_ms))
                    .then_with(|| b.seq.cmp(&a.seq))
            })
            .map(|(idx, _)| idx);

        if let Some(idx) = worst_idx
            && impulse.priority > self.items[idx].impulse.priority
        {
            self.items[idx] = QueuedImpulse { seq, impulse };
            PushOutcome::ReplacedLowerPriority
        } else {
            PushOutcome::DroppedQueueFull
        }
    }

    pub fn peek_best(&self) -> Option<&Impulse> {
        self.best_index().map(|idx| &self.items[idx].impulse)
    }

    pub fn pop_best(&mut self) -> Option<Impulse> {
        let idx = self.best_index()?;
        Some(self.items.swap_remove(idx).impulse)
    }

    fn best_index(&self) -> Option<usize> {
        self.items
            .iter()
            .enumerate()
            .max_by(|(_, a), (_, b)| compare_queued(a, b))
            .map(|(idx, _)| idx)
    }

    fn sorted_indices(&self) -> Vec<usize> {
        let mut indices: Vec<usize> = (0..self.items.len()).collect();
        indices.sort_by(|&a, &b| compare_queued(&self.items[b], &self.items[a]));
        indices
    }
}

fn compare_queued(a: &QueuedImpulse, b: &QueuedImpulse) -> std::cmp::Ordering {
    a.impulse
        .priority
        .cmp(&b.impulse.priority)
        .then_with(|| b.impulse.created_at_ms.cmp(&a.impulse.created_at_ms))
        .then_with(|| b.seq.cmp(&a.seq))
}

/// Anti-spam and context-awareness rules governing when Yuna may interrupt the user.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct SuppressionWindow {
    pub in_focus_mode: bool,
    pub in_voice_call: bool,
    /// Half-open `[start_hour, end_hour)` windows in local time (supports wrap-around e.g. `(22, 8)`).
    pub quiet_hours: Vec<(u8, u8)>,
    pub utc_offset_minutes: i32,
    pub global_cooldown_ms: i64,
    pub category_cooldowns_ms: BTreeMap<String, i64>,
    /// Optional daily dispatch ceiling (`0` disables cap).
    pub max_per_day: u32,
    pub allow_critical_during_focus: bool,
    pub allow_critical_during_voice_call: bool,
    pub strict_quiet_hours: bool,
}

impl Default for SuppressionWindow {
    fn default() -> Self {
        Self {
            in_focus_mode: false,
            in_voice_call: false,
            quiet_hours: vec![(22, 8)],
            utc_offset_minutes: 7 * 60,
            global_cooldown_ms: 120_000,
            category_cooldowns_ms: BTreeMap::new(),
            max_per_day: 0,
            allow_critical_during_focus: true,
            allow_critical_during_voice_call: true,
            strict_quiet_hours: false,
        }
    }
}

impl SuppressionWindow {
    pub fn local_day_and_hour(now_ms: i64, utc_offset_minutes: i32) -> (i64, u8) {
        let local_secs = now_ms.div_euclid(1000) + i64::from(utc_offset_minutes) * 60;
        let day = local_secs.div_euclid(86_400);
        let hour = (local_secs.rem_euclid(86_400) / 3600) as u8;
        (day, hour)
    }

    pub fn in_quiet_hours_at(&self, now_ms: i64) -> bool {
        let (_, hour) = Self::local_day_and_hour(now_ms, self.utc_offset_minutes);
        self.quiet_hours.iter().any(|&(start, end)| {
            let s = start % 24;
            let e = end % 24;
            if s == e {
                false
            } else if s < e {
                hour >= s && hour < e
            } else {
                hour >= s || hour < e
            }
        })
    }

    pub fn suppression_reason(
        &self,
        kind: &str,
        priority: ImpulsePriority,
        now_ms: i64,
        last_dispatched_at_ms: Option<i64>,
        last_category_dispatch_ms: &BTreeMap<String, i64>,
        daily_count: u32,
    ) -> Option<&'static str> {
        let is_critical = priority == ImpulsePriority::Critical;

        if self.in_voice_call && !(is_critical && self.allow_critical_during_voice_call) {
            return Some("voice_call_active");
        }
        if self.in_focus_mode && !(is_critical && self.allow_critical_during_focus) {
            return Some("focus_mode_active");
        }
        if self.in_quiet_hours_at(now_ms) && (self.strict_quiet_hours || !is_critical) {
            return Some("quiet_hours");
        }
        if self.max_per_day > 0 && daily_count >= self.max_per_day && !is_critical {
            return Some("daily_limit_reached");
        }
        if self.global_cooldown_ms > 0
            && !is_critical
            && let Some(last) = last_dispatched_at_ms
            && now_ms - last < self.global_cooldown_ms
        {
            return Some("global_cooldown");
        }
        if !is_critical
            && let Some(&cooldown_ms) = self.category_cooldowns_ms.get(kind)
            && cooldown_ms > 0
            && let Some(&last_cat) = last_category_dispatch_ms.get(kind)
            && now_ms - last_cat < cooldown_ms
        {
            return Some("category_cooldown");
        }
        None
    }
}

/// Output of `AttentionArbiter::evaluate_next`.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum ArbiterDecision {
    Dispatch {
        impulse: Impulse,
        reason: String,
    },
    Suppress {
        impulse_id: String,
        kind: String,
        priority: ImpulsePriority,
        reason: String,
    },
    Empty {
        reason: String,
    },
}

impl ArbiterDecision {
    pub fn is_dispatch(&self) -> bool {
        matches!(self, Self::Dispatch { .. })
    }

    pub fn is_suppressed(&self) -> bool {
        matches!(self, Self::Suppress { .. })
    }

    pub fn reason(&self) -> &str {
        match self {
            Self::Dispatch { reason, .. }
            | Self::Suppress { reason, .. }
            | Self::Empty { reason } => reason,
        }
    }
}

/// Priority Impulse Arbiter combining `ImpulseQueue`, `SuppressionWindow`, and anti-spam cooldowns.
#[derive(Clone, Debug, Default)]
pub struct AttentionArbiter {
    pub queue: ImpulseQueue,
    pub window: SuppressionWindow,
    last_dispatched_at_ms: Option<i64>,
    last_category_dispatch_ms: BTreeMap<String, i64>,
    daily_count: u32,
    daily_day_index: Option<i64>,
}

impl AttentionArbiter {
    pub fn new(queue_capacity: usize, window: SuppressionWindow) -> Self {
        Self {
            queue: ImpulseQueue::new(queue_capacity),
            window,
            last_dispatched_at_ms: None,
            last_category_dispatch_ms: BTreeMap::new(),
            daily_count: 0,
            daily_day_index: None,
        }
    }

    pub fn submit(&mut self, impulse: Impulse) -> PushOutcome {
        self.queue.push(impulse)
    }

    pub fn check_dispatchable(
        &mut self,
        kind: &str,
        priority: ImpulsePriority,
        now_ms: i64,
    ) -> Result<(), &'static str> {
        self.sync_day(now_ms);
        match self.window.suppression_reason(
            kind,
            priority,
            now_ms,
            self.last_dispatched_at_ms,
            &self.last_category_dispatch_ms,
            self.daily_count,
        ) {
            Some(reason) => Err(reason),
            None => Ok(()),
        }
    }

    pub fn record_dispatch(&mut self, kind: &str, now_ms: i64) {
        self.sync_day(now_ms);
        self.last_dispatched_at_ms = Some(now_ms);
        self.last_category_dispatch_ms
            .insert(kind.to_owned(), now_ms);
        self.daily_count = self.daily_count.saturating_add(1);
    }

    /// Inspect queued impulses in priority order and dispatch the highest eligible one,
    /// or explain why the highest candidate was suppressed.
    pub fn evaluate_next(&mut self, now_ms: i64) -> ArbiterDecision {
        self.sync_day(now_ms);
        self.queue.prune_expired(now_ms);
        if self.queue.is_empty() {
            return ArbiterDecision::Empty {
                reason: "queue_empty".into(),
            };
        }

        let ordered = self.queue.sorted_indices();
        let mut first_suppressed: Option<(String, String, ImpulsePriority, &'static str)> = None;

        for idx in ordered {
            let candidate = &self.queue.items[idx].impulse;
            if let Some(reason) = self.window.suppression_reason(
                &candidate.kind,
                candidate.priority,
                now_ms,
                self.last_dispatched_at_ms,
                &self.last_category_dispatch_ms,
                self.daily_count,
            ) {
                if first_suppressed.is_none() {
                    first_suppressed = Some((
                        candidate.id.clone(),
                        candidate.kind.clone(),
                        candidate.priority,
                        reason,
                    ));
                }
                continue;
            }

            let chosen = self.queue.items.swap_remove(idx).impulse;
            self.record_dispatch(&chosen.kind, now_ms);
            return ArbiterDecision::Dispatch {
                reason: format!("dispatched_{}", chosen.priority.as_str()),
                impulse: chosen,
            };
        }

        let (impulse_id, kind, priority, reason) =
            first_suppressed.expect("non-empty queue had at least one candidate");
        ArbiterDecision::Suppress {
            impulse_id,
            kind,
            priority,
            reason: reason.into(),
        }
    }

    fn sync_day(&mut self, now_ms: i64) {
        let (day, _) = SuppressionWindow::local_day_and_hour(now_ms, self.window.utc_offset_minutes);
        if self.daily_day_index != Some(day) {
            self.daily_day_index = Some(day);
            self.daily_count = 0;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // 2026-12-06 07:00:00 UTC => 14:00:00 UTC+07:00 (afternoon, outside default 22..8 quiet hours)
    const AFTERNOON_MS: i64 = 1_796_540_400_000;
    // 2026-12-06 16:00:00 UTC => 23:00:00 UTC+07:00 (inside default 22..8 quiet hours)
    const NIGHT_MS: i64 = 1_796_572_800_000;

    #[test]
    fn impulse_priority_ordering_and_queue_fifo_tie_breaking() {
        assert!(ImpulsePriority::Critical > ImpulsePriority::High);
        assert!(ImpulsePriority::High > ImpulsePriority::Normal);
        assert!(ImpulsePriority::Normal > ImpulsePriority::Ambient);

        let mut arbiter = AttentionArbiter::new(
            2,
            SuppressionWindow {
                global_cooldown_ms: 0,
                ..SuppressionWindow::default()
            },
        );
        assert_eq!(
            arbiter.submit(Impulse::new("a", "s", ImpulsePriority::Ambient, "amb", AFTERNOON_MS)),
            PushOutcome::Queued
        );
        assert_eq!(
            arbiter.submit(Impulse::new("b", "s", ImpulsePriority::Normal, "norm1", AFTERNOON_MS)),
            PushOutcome::Queued
        );
        // Full queue evicts Ambient when High arrives.
        assert_eq!(
            arbiter.submit(Impulse::new("c", "s", ImpulsePriority::High, "high", AFTERNOON_MS + 10)),
            PushOutcome::ReplacedLowerPriority
        );
        // Another Normal cannot evict Normal/High.
        assert_eq!(
            arbiter.submit(Impulse::new("d", "s", ImpulsePriority::Normal, "norm2", AFTERNOON_MS + 20)),
            PushOutcome::DroppedQueueFull
        );

        let first = arbiter.evaluate_next(AFTERNOON_MS + 30);
        assert!(matches!(first, ArbiterDecision::Dispatch { ref impulse, .. } if impulse.summary == "high"));
        let second = arbiter.evaluate_next(AFTERNOON_MS + 40);
        assert!(matches!(second, ArbiterDecision::Dispatch { ref impulse, .. } if impulse.summary == "norm1"));
    }

    #[test]
    fn suppression_window_enforces_focus_voice_quiet_hours_and_cooldowns() {
        let mut window = SuppressionWindow {
            global_cooldown_ms: 10_000,
            ..SuppressionWindow::default()
        };
        window.category_cooldowns_ms.insert("wellbeing".into(), 60_000);

        let mut arbiter = AttentionArbiter::new(16, window);
        arbiter.submit(Impulse::new("wellbeing", "mind", ImpulsePriority::Normal, "stretch", AFTERNOON_MS));

        // Voice call suppresses Normal, allows Critical.
        arbiter.window.in_voice_call = true;
        let d1 = arbiter.evaluate_next(AFTERNOON_MS);
        assert!(d1.is_suppressed());
        assert_eq!(d1.reason(), "voice_call_active");

        arbiter.submit(Impulse::new("emergency", "neuro", ImpulsePriority::Critical, "urgent", AFTERNOON_MS));
        let d2 = arbiter.evaluate_next(AFTERNOON_MS);
        assert!(d2.is_dispatch());

        // Clear voice call, enable focus mode -> Normal suppressed.
        arbiter.window.in_voice_call = false;
        arbiter.window.in_focus_mode = true;
        let d3 = arbiter.evaluate_next(AFTERNOON_MS + 20_000);
        assert_eq!(d3.reason(), "focus_mode_active");

        // Clear focus mode -> dispatches wellbeing, then global/category cooldown blocks immediate follow-up.
        arbiter.window.in_focus_mode = false;
        let d4 = arbiter.evaluate_next(AFTERNOON_MS + 20_000);
        assert!(d4.is_dispatch());

        arbiter.submit(Impulse::new("chat", "mind", ImpulsePriority::Normal, "hi", AFTERNOON_MS + 21_000));
        assert_eq!(arbiter.evaluate_next(AFTERNOON_MS + 21_000).reason(), "global_cooldown");

        arbiter.submit(Impulse::new("wellbeing", "mind", ImpulsePriority::Normal, "water", AFTERNOON_MS + 35_000));
        let d5 = arbiter.evaluate_next(AFTERNOON_MS + 35_000);
        assert!(d5.is_dispatch()); // "chat" wins first because wellbeing is in category cooldown!
        let d6 = arbiter.evaluate_next(AFTERNOON_MS + 50_000);
        assert_eq!(d6.reason(), "category_cooldown");

        // Quiet hours at 23:00 local time.
        arbiter.submit(Impulse::new("chat", "mind", ImpulsePriority::High, "late", NIGHT_MS));
        assert_eq!(arbiter.evaluate_next(NIGHT_MS).reason(), "quiet_hours");
    }
}
