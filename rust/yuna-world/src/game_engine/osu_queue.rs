use serde::{Deserialize, Serialize};

use crate::game_engine::osu_library::{OsuCatalogEntry, fold_for_search};

pub const DEFAULT_MAX_PENDING_REQUESTS: usize = 25;
pub const DEFAULT_MAX_PER_REQUESTER: usize = 3;
pub const DEFAULT_AUTO_ACCEPT_MAX_SECS: u64 = 300; // 5:00
pub const DEFAULT_HESITATE_MIN_SECS: u64 = 360; // 6:00
pub const DEFAULT_HARD_REJECT_MAX_SECS: u64 = 600; // 10:00
pub const DEFAULT_BUSY_QUEUE_THRESHOLD: usize = 3;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SongRequestStatus {
    Queued,
    PendingReview,
    Active,
    Completed,
    Skipped,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SongFilterConfig {
    pub enabled: bool,
    pub auto_accept_max_secs: u64,
    pub hesitate_min_secs: u64,
    pub hard_reject_max_secs: u64,
    pub busy_queue_threshold: usize,
}

impl Default for SongFilterConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            auto_accept_max_secs: DEFAULT_AUTO_ACCEPT_MAX_SECS,
            hesitate_min_secs: DEFAULT_HESITATE_MIN_SECS,
            hard_reject_max_secs: DEFAULT_HARD_REJECT_MAX_SECS,
            busy_queue_threshold: DEFAULT_BUSY_QUEUE_THRESHOLD,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct YunaMoodSnapshot {
    pub mood: String,
    pub pleasure: f64,
    pub arousal: f64,
    pub dominance: f64,
    pub social_energy: f64,
    pub playfulness: f64,
    pub boredom: f64,
}

impl Default for YunaMoodSnapshot {
    fn default() -> Self {
        Self {
            mood: "neutral".to_owned(),
            pleasure: 0.0,
            arousal: 0.0,
            dominance: 0.0,
            social_energy: 0.75,
            playfulness: 0.30,
            boredom: 0.10,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SongFilterVerdict {
    Accepted,
    AcceptedAfterConsideration,
    NeedsReview,
    Declined,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SongFilterDecision {
    pub verdict: SongFilterVerdict,
    pub reason_code: String,
    pub explanation_vi: String,
    pub willingness_score: f32,
    pub duration_secs: u64,
    pub queue_pending: usize,
    pub mood: String,
}

fn format_mm_ss(secs: u64) -> String {
    format!("{}:{:02}", secs / 60, secs % 60)
}

/// Evaluates whether a requested beatmap fits Yuna's queue load and live Mood/PAD state:
/// - `<= 5:00`: auto-accepted cleanly.
/// - `>= 6:00`: inspects queue backlog first (`>= busy_queue_threshold` declines),
///   then weighs mood + energy + playfulness to accept, hesitate (`NeedsReview`), or decline.
pub fn evaluate_song_filter(
    duration_ms: u64,
    queue_pending: usize,
    mood: &YunaMoodSnapshot,
    config: &SongFilterConfig,
    force_accept: bool,
) -> SongFilterDecision {
    let duration_secs = duration_ms.div_ceil(1000);
    let clean_mood = mood.mood.trim().to_ascii_lowercase();
    let mood_label = if clean_mood.is_empty() {
        "neutral".to_owned()
    } else {
        clean_mood.clone()
    };
    let len_str = format_mm_ss(duration_secs);

    if !config.enabled || force_accept {
        return SongFilterDecision {
            verdict: SongFilterVerdict::Accepted,
            reason_code: "filter_bypassed".to_owned(),
            explanation_vi: if force_accept {
                format!("Host đã duyệt thẳng bài {len_str} vào hàng đợi.")
            } else {
                format!("Đang tắt lọc độ dài — nhận thẳng bài {len_str}.")
            },
            willingness_score: 1.0,
            duration_secs,
            queue_pending,
            mood: mood_label,
        };
    }

    if duration_secs <= config.auto_accept_max_secs {
        return SongFilterDecision {
            verdict: SongFilterVerdict::Accepted,
            reason_code: "within_5min_limit".to_owned(),
            explanation_vi: format!("Bài dài {len_str} (≤ 5:00) — hợp lý, Yuna nhận luôn!"),
            willingness_score: 0.95,
            duration_secs,
            queue_pending,
            mood: mood_label,
        };
    }

    let mood_bias = match mood_label.as_str() {
        "focused" => 0.37,
        "happy" => 0.30,
        "curious" => 0.20,
        "teasing" => 0.18,
        "sleepy" => -0.35,
        _ => 0.14,
    };
    let raw_score = mood_bias
        + 0.25 * mood.social_energy.clamp(0.0, 1.0)
        + 0.15 * mood.playfulness.clamp(0.0, 1.0)
        + 0.15 * ((mood.pleasure.clamp(-1.0, 1.0) + 1.0) * 0.5)
        + 0.10 * ((mood.arousal.clamp(-1.0, 1.0) + 1.0) * 0.5)
        - 0.05 * (queue_pending as f64)
        - 0.08 * (duration_secs.saturating_sub(config.hesitate_min_secs) as f64 / 60.0);
    let willingness = raw_score.clamp(0.0, 1.0) as f32;

    if duration_secs >= config.hesitate_min_secs {
        if queue_pending >= config.busy_queue_threshold {
            return SongFilterDecision {
                verdict: SongFilterVerdict::Declined,
                reason_code: "queue_too_busy_for_long_song".to_owned(),
                explanation_vi: format!(
                    "Bài này dài tới {len_str} (≥ 6:00) mà hàng đợi đang có {queue_pending} bài chờ rồi, sợ mọi người đợi lâu nên Yuna xin phép từ chối khéo nha."
                ),
                willingness_score: willingness,
                duration_secs,
                queue_pending,
                mood: mood_label,
            };
        }

        if duration_secs > config.hard_reject_max_secs && willingness < 0.80 {
            return SongFilterDecision {
                verdict: SongFilterVerdict::Declined,
                reason_code: "too_long_for_mood".to_owned(),
                explanation_vi: format!(
                    "Bài siêu dài {len_str} (> 10:00) quá sức với mood {mood_label} hiện tại, hẹn lúc Yuna sung sức hẳn nhé!"
                ),
                willingness_score: willingness,
                duration_secs,
                queue_pending,
                mood: mood_label,
            };
        }

        if willingness >= 0.62 {
            return SongFilterDecision {
                verdict: SongFilterVerdict::AcceptedAfterConsideration,
                reason_code: "long_song_accepted_by_mood".to_owned(),
                explanation_vi: format!(
                    "Hàng chờ đang thoáng ({queue_pending} bài) và Yuna đang mood {mood_label}, nên nhận chơi luôn bài dài {len_str}!"
                ),
                willingness_score: willingness,
                duration_secs,
                queue_pending,
                mood: mood_label,
            };
        }

        if willingness >= 0.40 {
            return SongFilterDecision {
                verdict: SongFilterVerdict::NeedsReview,
                reason_code: "long_song_hesitating".to_owned(),
                explanation_vi: format!(
                    "Bài dài {len_str} (≥ 6:00): hàng đợi {queue_pending} bài, mood {mood_label} — Yuna hơi đắn đo, anh duyệt giúp em nhé?"
                ),
                willingness_score: willingness,
                duration_secs,
                queue_pending,
                mood: mood_label,
            };
        }

        return SongFilterDecision {
            verdict: SongFilterVerdict::Declined,
            reason_code: "declined_by_mood".to_owned(),
            explanation_vi: format!(
                "Hôm nay Yuna hơi {mood_label} nên chưa đủ sức ôm bài dài {len_str}, đổi bài ngắn dưới 5 phút cho sung nha!"
            ),
            willingness_score: willingness,
            duration_secs,
            queue_pending,
            mood: mood_label,
        };
    }

    // Mid zone: 5:01 .. 5:59
    if queue_pending >= config.busy_queue_threshold || mood_label == "sleepy" {
        SongFilterDecision {
            verdict: SongFilterVerdict::NeedsReview,
            reason_code: "mid_long_hesitating".to_owned(),
            explanation_vi: format!(
                "Bài hơi dài ({len_str}) trong lúc hàng đợi {queue_pending} bài / mood {mood_label} — chờ anh duyệt nhé."
            ),
            willingness_score: willingness,
            duration_secs,
            queue_pending,
            mood: mood_label,
        }
    } else {
        SongFilterDecision {
            verdict: SongFilterVerdict::Accepted,
            reason_code: "mid_long_ok".to_owned(),
            explanation_vi: format!("Bài dài {len_str} (< 6:00) — hàng đợi ổn, nhận vào chơi!"),
            willingness_score: willingness,
            duration_secs,
            queue_pending,
            mood: mood_label,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SongRequestItem {
    pub id: String,
    pub requester: String,
    pub raw_query: String,
    pub matched: Option<OsuCatalogEntry>,
    pub status: SongRequestStatus,
    pub requested_at_ms: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub filter_decision: Option<SongFilterDecision>,
}

/// Extracts an `osu!` song search query from TikTok/live viewer chat lines
/// (`!req sakura`, `!play midnight jump`, `"chơi bài sakura đi em"`, etc.).
pub fn parse_song_request(message: &str) -> Option<String> {
    let trimmed = message.trim();
    if trimmed.is_empty() {
        return None;
    }

    let prefixes = [
        "!request ",
        "!req ",
        "!osu ",
        "!play ",
        "!song ",
        "req ",
        "chơi bài ",
        "choi bai ",
        "đánh bài ",
        "danh bai ",
        "tìm bài ",
        "tim bai ",
        "yuna chơi ",
        "yuna choi ",
    ];

    let lower = trimmed.to_lowercase();
    let mut extracted: Option<&str> = None;
    for prefix in prefixes {
        if let Some(rest) = lower.strip_prefix(prefix) {
            let offset = lower.len().saturating_sub(rest.len());
            // Slice on char boundary if UTF-8 casing preserved byte length; otherwise search in `trimmed`.
            extracted = trimmed.get(offset..).or(Some(rest));
            break;
        }
    }

    if extracted.is_none() {
        for needle in ["!req ", "!play ", "chơi bài ", "choi bai "] {
            if let Some(pos) = lower.find(needle) {
                let start = pos + needle.len();
                if let Some(slice) = trimmed.get(start..) {
                    extracted = Some(slice);
                    break;
                }
            }
        }
    }

    let raw = extracted?;
    let cleaned = clean_song_query(raw);
    if cleaned.chars().count() < 2 || cleaned.chars().count() > 120 {
        return None;
    }
    Some(cleaned)
}

fn clean_song_query(raw: &str) -> String {
    let mut s = raw
        .trim()
        .trim_matches(|c: char| matches!(c, '"' | '\'' | '`' | '?' | '!' | '.' | ',' | ';'))
        .trim()
        .to_owned();

    let trailing_fillers = [" đi", " di", " nha", " nhé", " nhe", " ạ", " a", " yuna", " em"];
    loop {
        let lower = s.to_lowercase();
        let mut stripped = false;
        for filler in trailing_fillers {
            if lower.ends_with(filler) {
                let keep_bytes = s.len().saturating_sub(filler.len());
                if s.is_char_boundary(keep_bytes) {
                    s = s[..keep_bytes]
                        .trim()
                        .trim_matches(|c: char| matches!(c, '?' | '!' | '.' | ',' | '"' | '\''))
                        .trim()
                        .to_owned();
                    stripped = true;
                    break;
                }
            }
        }
        if !stripped {
            break;
        }
    }
    s
}

/// Bounded FIFO viewer song-request queue with per-viewer spam protection & deduplication.
#[derive(Clone, Debug)]
pub struct OsuSongQueue {
    items: Vec<SongRequestItem>,
    next_seq: u64,
    max_pending: usize,
    max_per_requester: usize,
}

impl Default for OsuSongQueue {
    fn default() -> Self {
        Self::new(DEFAULT_MAX_PENDING_REQUESTS, DEFAULT_MAX_PER_REQUESTER)
    }
}

impl OsuSongQueue {
    pub fn new(max_pending: usize, max_per_requester: usize) -> Self {
        Self {
            items: Vec::new(),
            next_seq: 1,
            max_pending: max_pending.max(1),
            max_per_requester: max_per_requester.max(1),
        }
    }

    pub fn items(&self) -> &[SongRequestItem] {
        &self.items
    }

    pub fn pending_count(&self) -> usize {
        self.items
            .iter()
            .filter(|i| i.status == SongRequestStatus::Queued)
            .count()
    }

    pub fn next_queued(&self) -> Option<&SongRequestItem> {
        self.items
            .iter()
            .find(|i| i.status == SongRequestStatus::Queued)
    }

    pub fn enqueue(
        &mut self,
        requester: &str,
        raw_query: &str,
        matched: Option<OsuCatalogEntry>,
        now_ms: u64,
    ) -> Result<SongRequestItem, String> {
        self.enqueue_with_status(
            requester,
            raw_query,
            matched,
            SongRequestStatus::Queued,
            None,
            now_ms,
        )
    }

    pub fn enqueue_with_status(
        &mut self,
        requester: &str,
        raw_query: &str,
        matched: Option<OsuCatalogEntry>,
        status: SongRequestStatus,
        filter_decision: Option<SongFilterDecision>,
        now_ms: u64,
    ) -> Result<SongRequestItem, String> {
        let clean_requester = if requester.trim().is_empty() {
            "host".to_owned()
        } else {
            requester.trim().chars().take(48).collect()
        };
        let clean_query: String = raw_query.trim().chars().take(120).collect();
        if clean_query.is_empty() {
            return Err("song request query is empty".to_owned());
        }

        let norm_query = fold_for_search(&clean_query);
        let duplicate = self.items.iter().any(|existing| {
            matches!(
                existing.status,
                SongRequestStatus::Queued
                    | SongRequestStatus::PendingReview
                    | SongRequestStatus::Active
            ) && (matched
                .as_ref()
                .zip(existing.matched.as_ref())
                .is_some_and(|(a, b)| a.id == b.id)
                || fold_for_search(&existing.raw_query) == norm_query)
        });
        if duplicate {
            return Err(format!("song \"{clean_query}\" is already in the queue"));
        }

        if self.pending_count() >= self.max_pending {
            return Err(format!("song queue is full ({} pending)", self.max_pending));
        }

        let requester_pending = self
            .items
            .iter()
            .filter(|i| {
                matches!(
                    i.status,
                    SongRequestStatus::Queued | SongRequestStatus::PendingReview
                ) && i.requester.eq_ignore_ascii_case(&clean_requester)
            })
            .count();
        if clean_requester != "host"
            && clean_requester != "Yuna"
            && requester_pending >= self.max_per_requester
        {
            return Err(format!(
                "{clean_requester} already has {} pending requests",
                self.max_per_requester
            ));
        }

        let id = format!("req-{}", self.next_seq);
        self.next_seq += 1;
        let item = SongRequestItem {
            id,
            requester: clean_requester,
            raw_query: clean_query,
            matched,
            status,
            requested_at_ms: now_ms,
            filter_decision,
        };
        self.items.push(item.clone());
        if self.items.len() > 60 {
            let drain_n = self.items.len() - 60;
            self.items.drain(..drain_n);
        }
        Ok(item)
    }

    pub fn approve_review(&mut self, id: &str) -> Option<SongRequestItem> {
        let target = self.items.iter_mut().find(|i| i.id == id)?;
        if target.status == SongRequestStatus::PendingReview {
            target.status = SongRequestStatus::Queued;
        }
        Some(target.clone())
    }

    pub fn mark_active(&mut self, id: &str) -> Option<SongRequestItem> {
        for item in &mut self.items {
            if item.status == SongRequestStatus::Active && item.id != id {
                item.status = SongRequestStatus::Completed;
            }
        }
        let target = self.items.iter_mut().find(|i| i.id == id)?;
        target.status = SongRequestStatus::Active;
        Some(target.clone())
    }

    pub fn mark_completed(&mut self, id: &str) -> Option<SongRequestItem> {
        let target = self.items.iter_mut().find(|i| i.id == id)?;
        target.status = SongRequestStatus::Completed;
        Some(target.clone())
    }

    pub fn skip(&mut self, id: &str) -> bool {
        if let Some(target) = self.items.iter_mut().find(|i| i.id == id) {
            target.status = SongRequestStatus::Skipped;
            true
        } else {
            false
        }
    }

    pub fn remove(&mut self, id: &str) -> bool {
        let before = self.items.len();
        self.items.retain(|i| i.id != id);
        self.items.len() != before
    }

    pub fn update_matched_for_set(
        &mut self,
        request_id: Option<&str>,
        beatmapset_id: u64,
        entry: &OsuCatalogEntry,
    ) {
        for item in &mut self.items {
            let matches_id = request_id.is_some_and(|rid| item.id == rid);
            let matches_set = item
                .matched
                .as_ref()
                .and_then(|m| m.beatmapset_id)
                .is_some_and(|sid| sid == beatmapset_id);
            if matches_id || matches_set {
                item.matched = Some(entry.clone());
            }
        }
    }

    pub fn clear(&mut self) {
        self.items.clear();
    }

    pub fn recently_played_ids(&self) -> Vec<String> {
        self.items
            .iter()
            .filter(|i| {
                matches!(
                    i.status,
                    SongRequestStatus::Active
                        | SongRequestStatus::Completed
                        | SongRequestStatus::Queued
                )
            })
            .filter_map(|i| i.matched.as_ref().map(|m| m.id.clone()))
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game_engine::osu_library::{BUILTIN_ID_SAKURA_STREAM, OsuLibraryIndex};

    #[test]
    fn parses_english_and_vietnamese_viewer_song_requests() {
        assert_eq!(parse_song_request("!req Sakura Stream").as_deref(), Some("Sakura Stream"));
        assert_eq!(parse_song_request("!play \"Midnight Jump\"?").as_deref(), Some("Midnight Jump"));
        assert_eq!(
            parse_song_request("chơi bài Sakura đi em!").as_deref(),
            Some("Sakura")
        );
        assert_eq!(
            parse_song_request("Yuna ơi !req Aetheria Tech nhé").as_deref(),
            Some("Aetheria Tech")
        );
        assert_eq!(parse_song_request("chào Yuna hôm nay xinh quá"), None);
        assert_eq!(parse_song_request("!req a"), None);
    }

    #[test]
    fn queue_enforces_dedup_limits_and_lifecycle() {
        let lib = OsuLibraryIndex::new_with_builtins();
        let sakura = lib.get_by_id(BUILTIN_ID_SAKURA_STREAM).cloned();
        let mut q = OsuSongQueue::new(10, 2);

        let item = q
            .enqueue("viewer_an", "sakura", sakura.clone(), 100)
            .expect("first enqueue");
        assert_eq!(q.pending_count(), 1);
        assert!(q.enqueue("viewer_an", "Sakura", sakura, 101).is_err());

        q.enqueue("viewer_an", "midnight", None, 102)
            .expect("second enqueue");
        assert!(q.enqueue("viewer_an", "aetheria", None, 103).is_err());

        let active = q.mark_active(&item.id).expect("active");
        assert_eq!(active.status, SongRequestStatus::Active);
        assert_eq!(q.pending_count(), 1);

        let done = q.mark_completed(&item.id).expect("completed");
        assert_eq!(done.status, SongRequestStatus::Completed);
        assert!(q.recently_played_ids().contains(&BUILTIN_ID_SAKURA_STREAM.to_owned()));
    }

    #[test]
    fn mood_and_queue_duration_filter_handles_short_marathon_and_review() {
        let cfg = SongFilterConfig::default();
        let focused = YunaMoodSnapshot {
            mood: "focused".to_owned(),
            pleasure: 0.25,
            arousal: 0.15,
            dominance: 0.45,
            social_energy: 0.78,
            playfulness: 0.35,
            boredom: 0.1,
        };
        let neutral = YunaMoodSnapshot::default();
        let sleepy = YunaMoodSnapshot {
            mood: "sleepy".to_owned(),
            pleasure: -0.1,
            arousal: -0.45,
            dominance: -0.2,
            social_energy: 0.25,
            playfulness: 0.15,
            boredom: 0.4,
        };

        // <= 5:00 accepted even if sleepy or busy
        let short = evaluate_song_filter(240_000, 4, &sleepy, &cfg, false);
        assert_eq!(short.verdict, SongFilterVerdict::Accepted);

        // >= 6:00 declined immediately when queue already has >= 3 songs
        let busy = evaluate_song_filter(390_000, 3, &focused, &cfg, false);
        assert_eq!(busy.verdict, SongFilterVerdict::Declined);
        assert_eq!(busy.reason_code, "queue_too_busy_for_long_song");

        // >= 6:00 accepted after consideration when focused & queue empty
        let foc_ok = evaluate_song_filter(390_000, 0, &focused, &cfg, false);
        assert_eq!(foc_ok.verdict, SongFilterVerdict::AcceptedAfterConsideration);

        // >= 6:00 hesitates (NeedsReview) when neutral & queue light
        let neu_rev = evaluate_song_filter(390_000, 0, &neutral, &cfg, false);
        assert_eq!(neu_rev.verdict, SongFilterVerdict::NeedsReview);

        // >= 6:00 declined when sleepy
        let slp_no = evaluate_song_filter(390_000, 0, &sleepy, &cfg, false);
        assert_eq!(slp_no.verdict, SongFilterVerdict::Declined);

        // PendingReview -> Queued via approve_review
        let mut q = OsuSongQueue::default();
        let rev_item = q
            .enqueue_with_status(
                "viewer_hoa",
                "odyssey",
                None,
                SongRequestStatus::PendingReview,
                Some(neu_rev),
                200,
            )
            .expect("enqueue pending review");
        assert_eq!(q.pending_count(), 0);
        let approved = q.approve_review(&rev_item.id).expect("approved");
        assert_eq!(approved.status, SongRequestStatus::Queued);
        assert_eq!(q.pending_count(), 1);
    }
}
