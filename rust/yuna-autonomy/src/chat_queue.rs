#![forbid(unsafe_code)]

use std::collections::{BTreeMap, HashMap, VecDeque};

use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize, Default)]
#[serde(rename_all = "snake_case")]
pub enum ChatEventKind {
    #[default]
    Comment,
    Gift,
    Manual,
    OperatorVoice,
}

#[derive(Clone, Debug, Deserialize)]
pub struct IncomingChatEvent {
    pub id: String,
    #[serde(default)]
    pub user: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub kind: ChatEventKind,
    #[serde(default)]
    pub source: String,
    #[serde(default = "default_one")]
    pub count: u32,
    #[serde(default)]
    pub gift_id: Option<String>,
    #[serde(default)]
    pub final_gift: bool,
    #[serde(default)]
    pub now_ms: Option<i64>,
}

fn default_one() -> u32 {
    1
}

#[derive(Clone, Debug, Serialize)]
pub struct QueuedChatEvent {
    pub id: String,
    pub user: String,
    pub name: String,
    pub text: String,
    pub kind: ChatEventKind,
    pub source: String,
    pub count: u32,
    pub gift_id: Option<String>,
    pub enqueued_ms: i64,
    pub coalesced_count: u32,
    pub coalesced_users: Vec<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ChatQueueConfig {
    pub queue_limit: usize,
    pub comment_ttl_ms: i64,
    pub focus_comment_ttl_ms: i64,
    pub gift_ttl_ms: i64,
    pub viewer_cooldown_ms: i64,
    pub duplicate_ttl_ms: i64,
    pub gift_rollup_window_ms: i64,
    pub coalesce_window_ms: i64,
    pub max_tracked_keys: usize,
}

impl Default for ChatQueueConfig {
    fn default() -> Self {
        Self {
            queue_limit: 40,
            comment_ttl_ms: 30_000,
            focus_comment_ttl_ms: 6_000,
            gift_ttl_ms: 120_000,
            viewer_cooldown_ms: 20_000,
            duplicate_ttl_ms: 60_000,
            gift_rollup_window_ms: 8_000,
            coalesce_window_ms: 2_000,
            max_tracked_keys: 4_000,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum IngestOutcome {
    Enqueued,
    RolledUpGift,
    CoalescedBurst,
    RejectedInvalid,
    RejectedDuplicate,
}

#[derive(Clone, Debug, Serialize)]
pub struct ChatQueueStats {
    pub queue_len: usize,
    pub dropped: u64,
    pub drop_reasons: BTreeMap<String, u64>,
    pub last_gift: bool,
    pub coalesced_total: u64,
}

#[derive(Default)]
struct BoundedTimestampMap {
    map: HashMap<String, i64>,
    order: VecDeque<String>,
}

impl BoundedTimestampMap {
    fn insert(&mut self, key: String, ts: i64, max_entries: usize) {
        if !self.map.contains_key(&key) {
            self.order.push_back(key.clone());
        }
        self.map.insert(key, ts);
        while self.order.len() > max_entries {
            if let Some(oldest) = self.order.pop_front() {
                self.map.remove(&oldest);
            }
        }
    }

    fn contains(&self, key: &str) -> bool {
        self.map.contains_key(key)
    }

    fn get(&self, key: &str) -> Option<i64> {
        self.map.get(key).copied()
    }

    fn prune_expired(&mut self, now_ms: i64, ttl_ms: i64, max_entries: usize) {
        self.map.retain(|_, &mut ts| now_ms - ts <= ttl_ms);
        self.order.retain(|k| self.map.contains_key(k));
        while self.order.len() > max_entries {
            if let Some(oldest) = self.order.pop_front() {
                self.map.remove(&oldest);
            }
        }
    }
}

/// Normalize text into lowercase ASCII-folded Vietnamese for fast priority & burst matching.
pub fn fold_vietnamese(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut prev_space = true;
    for raw_ch in input.trim().chars() {
        for ch in raw_ch.to_lowercase() {
            let mapped = match ch {
                'à' | 'á' | 'ạ' | 'ả' | 'ã' | 'â' | 'ầ' | 'ấ' | 'ậ' | 'ẩ' | 'ẫ' | 'ă'
                | 'ằ' | 'ắ' | 'ặ' | 'ẳ' | 'ẵ' => 'a',
                'è' | 'é' | 'ẹ' | 'ẻ' | 'ẽ' | 'ê' | 'ề' | 'ế' | 'ệ' | 'ể' | 'ễ' => 'e',
                'ì' | 'í' | 'ị' | 'ỉ' | 'ĩ' => 'i',
                'ò' | 'ó' | 'ọ' | 'ỏ' | 'õ' | 'ô' | 'ồ' | 'ố' | 'ộ' | 'ổ' | 'ỗ' | 'ơ'
                | 'ờ' | 'ớ' | 'ợ' | 'ở' | 'ỡ' => 'o',
                'ù' | 'ú' | 'ụ' | 'ủ' | 'ũ' | 'ư' | 'ừ' | 'ứ' | 'ự' | 'ử' | 'ữ' => 'u',
                'ỳ' | 'ý' | 'ỵ' | 'ỷ' | 'ỹ' => 'y',
                'đ' => 'd',
                c => c,
            };
            if mapped.is_whitespace() {
                if !prev_space {
                    out.push(' ');
                    prev_space = true;
                }
            } else {
                out.push(mapped);
                prev_space = false;
            }
        }
    }
    if out.ends_with(' ') {
        out.pop();
    }
    out
}

fn clean_text(raw: &str, max_chars: usize) -> String {
    let trimmed = raw.trim();
    if trimmed.is_empty() || max_chars == 0 {
        return String::new();
    }
    trimmed
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(max_chars)
        .collect()
}

/// Pure-Rust bounded viewer chat priority queue with Vietnamese burst coalescing,
/// gift rollups, cooldown fairness, and focus-mode stale comment shedding.
pub struct ViewerChatQueue {
    config: ChatQueueConfig,
    items: Vec<QueuedChatEvent>,
    seen: BoundedTimestampMap,
    recent: BoundedTimestampMap,
    cooldown: BoundedTimestampMap,
    dropped: u64,
    drop_reasons: BTreeMap<String, u64>,
    last_gift: bool,
    coalesced_total: u64,
}

impl Default for ViewerChatQueue {
    fn default() -> Self {
        Self::new(ChatQueueConfig::default())
    }
}

impl ViewerChatQueue {
    pub fn new(config: ChatQueueConfig) -> Self {
        Self {
            config,
            items: Vec::new(),
            seen: BoundedTimestampMap::default(),
            recent: BoundedTimestampMap::default(),
            cooldown: BoundedTimestampMap::default(),
            dropped: 0,
            drop_reasons: BTreeMap::new(),
            last_gift: false,
            coalesced_total: 0,
        }
    }

    fn record_drop(&mut self, reason: &str) {
        self.dropped += 1;
        *self.drop_reasons.entry(reason.to_string()).or_insert(0) += 1;
    }

    fn ttl_for(&self, event: &QueuedChatEvent, in_focus_mode: bool) -> Option<i64> {
        match event.kind {
            ChatEventKind::Manual => None,
            ChatEventKind::Gift => Some(self.config.gift_ttl_ms),
            ChatEventKind::Comment | ChatEventKind::OperatorVoice => Some(if in_focus_mode {
                self.config.focus_comment_ttl_ms
            } else {
                self.config.comment_ttl_ms
            }),
        }
    }

    fn prune(&mut self, now_ms: i64, in_focus_mode: bool) {
        let max_keys = self.config.max_tracked_keys;
        self.seen.prune_expired(now_ms, 600_000, max_keys);
        self.recent
            .prune_expired(now_ms, self.config.duplicate_ttl_ms, max_keys);
        self.cooldown.prune_expired(now_ms, 180_000, max_keys);

        let mut kept = Vec::with_capacity(self.items.len());
        let old_items = std::mem::take(&mut self.items);
        for item in old_items {
            if let Some(ttl) = self.ttl_for(&item, in_focus_mode)
                && now_ms - item.enqueued_ms > ttl
            {
                self.record_drop("expired");
                continue;
            }
            kept.push(item);
        }
        self.items = kept;
    }

    pub fn ingest(&mut self, raw: IncomingChatEvent, now_ms: i64, in_focus_mode: bool) -> IngestOutcome {
        let ts = raw.now_ms.unwrap_or(now_ms);
        self.prune(ts, in_focus_mode);

        let id = clean_text(&raw.id, 160);
        let user = clean_text(
            if raw.user.trim().is_empty() {
                &raw.name
            } else {
                &raw.user
            },
            64,
        );
        let name = clean_text(&raw.name, 64);
        let text = clean_text(&raw.text, 2_000);
        let source = clean_text(&raw.source, 64);

        if id.is_empty() || self.seen.contains(&id) {
            return IngestOutcome::RejectedDuplicate;
        }
        if raw.kind == ChatEventKind::Gift && !raw.final_gift {
            return IngestOutcome::RejectedInvalid;
        }
        if raw.kind == ChatEventKind::Comment && text.is_empty() {
            return IngestOutcome::RejectedInvalid;
        }

        let max_keys = self.config.max_tracked_keys;
        self.seen.insert(id.clone(), ts, max_keys);

        if raw.kind == ChatEventKind::Comment {
            let folded = fold_vietnamese(&text);
            let dup_key = format!("{user}|{folded}");
            if self.recent.contains(&dup_key) {
                self.record_drop("duplicate");
                return IngestOutcome::RejectedDuplicate;
            }
            self.recent.insert(dup_key, ts, max_keys);

            // Coalesce viewer chat bursts (e.g. multiple viewers reacting identically within 2s).
            if let Some(existing) = self.items.iter_mut().find(|queued| {
                queued.kind == ChatEventKind::Comment
                    && queued.user != user
                    && ts - queued.enqueued_ms <= self.config.coalesce_window_ms
                    && fold_vietnamese(&queued.text) == folded
            }) {
                existing.coalesced_count += 1;
                if !user.is_empty() && !existing.coalesced_users.contains(&user) {
                    existing.coalesced_users.push(user);
                }
                self.coalesced_total += 1;
                return IngestOutcome::CoalescedBurst;
            }
        } else if raw.kind == ChatEventKind::Gift {
            let count = raw.count.clamp(1, 1_000_000);
            if let Some(existing) = self.items.iter_mut().find(|queued| {
                queued.kind == ChatEventKind::Gift
                    && queued.user == user
                    && queued.gift_id == raw.gift_id
                    && queued.source == source
                    && ts - queued.enqueued_ms < self.config.gift_rollup_window_ms
            }) {
                existing.count = existing.count.saturating_add(count).min(1_000_000);
                return IngestOutcome::RolledUpGift;
            }
        }

        if self.items.len() >= self.config.queue_limit {
            let drop_idx = self
                .items
                .iter()
                .position(|old| old.kind == ChatEventKind::Comment)
                .unwrap_or(0);
            self.items.remove(drop_idx);
            self.record_drop("full");
        }

        self.items.push(QueuedChatEvent {
            id,
            user,
            name,
            text,
            kind: raw.kind,
            source,
            count: raw.count.clamp(1, 1_000_000),
            gift_id: raw.gift_id,
            enqueued_ms: ts,
            coalesced_count: 1,
            coalesced_users: Vec::new(),
        });
        IngestOutcome::Enqueued
    }

    pub fn pop(&mut self, now_ms: i64, in_focus_mode: bool) -> Option<QueuedChatEvent> {
        self.prune(now_ms, in_focus_mode);

        let manual_idx = self
            .items
            .iter()
            .position(|e| e.kind == ChatEventKind::Manual);
        let operator_voice_idx = self.items.iter().position(|e| {
            (e.kind == ChatEventKind::OperatorVoice
                || (e.kind == ChatEventKind::Comment && e.source == "operator_voice"))
                && self.viewer_ready(&e.user, now_ms)
        });
        let first_gift_idx = self.items.iter().position(|e| e.kind == ChatEventKind::Gift);

        let best_comment_idx = self
            .items
            .iter()
            .enumerate()
            .filter(|(_, e)| {
                e.kind == ChatEventKind::Comment && self.viewer_ready(&e.user, now_ms)
            })
            .max_by(|(_, a), (_, b)| {
                let score_a = comment_priority(a, now_ms);
                let score_b = comment_priority(b, now_ms);
                score_a.total_cmp(&score_b)
            })
            .map(|(idx, _)| idx);

        let chosen_idx = if let Some(idx) = manual_idx {
            Some(idx)
        } else if let Some(idx) = operator_voice_idx {
            Some(idx)
        } else if !self.last_gift && first_gift_idx.is_some() {
            first_gift_idx
        } else if best_comment_idx.is_some() {
            best_comment_idx
        } else {
            first_gift_idx
        }?;

        let selected = self.items.remove(chosen_idx);
        let max_keys = self.config.max_tracked_keys;
        if !selected.user.is_empty() {
            self.cooldown.insert(selected.user.clone(), now_ms, max_keys);
        }
        self.last_gift = selected.kind == ChatEventKind::Gift;
        Some(selected)
    }

    fn viewer_ready(&self, user: &str, now_ms: i64) -> bool {
        if user.is_empty() {
            return true;
        }
        match self.cooldown.get(user) {
            Some(last_ms) => now_ms - last_ms >= self.config.viewer_cooldown_ms,
            None => true,
        }
    }

    pub fn stats(&mut self, now_ms: i64, in_focus_mode: bool) -> ChatQueueStats {
        self.prune(now_ms, in_focus_mode);
        ChatQueueStats {
            queue_len: self.items.len(),
            dropped: self.dropped,
            drop_reasons: self.drop_reasons.clone(),
            last_gift: self.last_gift,
            coalesced_total: self.coalesced_total,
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
}

fn comment_priority(event: &QueuedChatEvent, now_ms: i64) -> f64 {
    let text = fold_vietnamese(&event.text);
    let has_question = text.contains('?')
        || ["vi sao", "the nao", "la gi", "why ", "how "]
            .iter()
            .any(|kw| text.contains(kw));
    let mentions_yuna = text.contains("yuna");
    let word_count = text.split_whitespace().count() as f64;
    let age_secs = ((now_ms - event.enqueued_ms).max(0) as f64) / 1_000.0;
    let burst_bonus = f64::from(event.coalesced_count.saturating_sub(1)) * 1.5;

    (if has_question { 3.0 } else { 0.0 })
        + (if mentions_yuna { 2.0 } else { 0.0 })
        + (word_count / 12.0).min(1.0)
        + (age_secs / 15.0).min(2.0)
        + burst_bonus
}

#[cfg(test)]
mod tests {
    use super::*;

    fn comment(id: &str, user: &str, text: &str) -> IncomingChatEvent {
        IncomingChatEvent {
            id: id.into(),
            user: user.into(),
            name: user.into(),
            text: text.into(),
            kind: ChatEventKind::Comment,
            source: "tiktok".into(),
            count: 1,
            gift_id: None,
            final_gift: false,
            now_ms: None,
        }
    }

    #[test]
    fn vietnamese_folding_and_burst_coalescing_collapse_chatter() {
        assert_eq!(fold_vietnamese("Ủa Yuna Đánh Hay Quá!!"), "ua yuna danh hay qua!!");
        let mut q = ViewerChatQueue::default();

        assert_eq!(
            q.ingest(comment("c1", "u1", "Miss rồi haha"), 1_000, false),
            IngestOutcome::Enqueued
        );
        assert_eq!(
            q.ingest(comment("c2", "u2", "miss roi haha"), 1_500, false),
            IngestOutcome::CoalescedBurst
        );
        assert_eq!(q.len(), 1);
        let popped = q.pop(2_000, false).unwrap();
        assert_eq!(popped.coalesced_count, 2);
        assert_eq!(popped.coalesced_users, vec!["u2"]);
    }

    #[test]
    fn gift_rollup_question_priority_and_focus_ttl_work() {
        let mut q = ViewerChatQueue::default();

        let gift1 = IncomingChatEvent {
            id: "g1".into(),
            user: "donor".into(),
            name: "Donor".into(),
            text: String::new(),
            kind: ChatEventKind::Gift,
            source: "tiktok".into(),
            count: 2,
            gift_id: Some("rose".into()),
            final_gift: true,
            now_ms: None,
        };
        let mut gift2 = gift1.clone();
        gift2.id = "g2".into();
        gift2.count = 3;

        assert_eq!(q.ingest(gift1, 1_000, false), IngestOutcome::Enqueued);
        assert_eq!(q.ingest(gift2, 3_000, false), IngestOutcome::RolledUpGift);

        q.ingest(comment("c1", "u1", "hello"), 3_100, false);
        q.ingest(comment("c2", "u2", "Yuna sao đánh nhanh thế?"), 3_200, false);

        // First pop selects Gift (since last_gift == false) with rolled-up count 5.
        let first = q.pop(3_500, false).unwrap();
        assert_eq!(first.kind, ChatEventKind::Gift);
        assert_eq!(first.count, 5);

        // Next pop selects the question directed at Yuna.
        let second = q.pop(3_600, false).unwrap();
        assert_eq!(second.id, "c2");

        // In focus mode (6s TTL), stale comment c1 expires by t=12_000ms.
        assert!(q.pop(12_000, true).is_none());
    }
}
