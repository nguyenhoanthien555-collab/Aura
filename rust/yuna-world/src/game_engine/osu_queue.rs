use serde::{Deserialize, Serialize};

use crate::game_engine::osu_library::{OsuCatalogEntry, fold_for_search};

pub const DEFAULT_MAX_PENDING_REQUESTS: usize = 25;
pub const DEFAULT_MAX_PER_REQUESTER: usize = 3;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SongRequestStatus {
    Queued,
    Active,
    Completed,
    Skipped,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SongRequestItem {
    pub id: String,
    pub requester: String,
    pub raw_query: String,
    pub matched: Option<OsuCatalogEntry>,
    pub status: SongRequestStatus,
    pub requested_at_ms: u64,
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
                SongRequestStatus::Queued | SongRequestStatus::Active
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
                i.status == SongRequestStatus::Queued
                    && i.requester.eq_ignore_ascii_case(&clean_requester)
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
            status: SongRequestStatus::Queued,
            requested_at_ms: now_ms,
        };
        self.items.push(item.clone());
        if self.items.len() > 60 {
            let drain_n = self.items.len() - 60;
            self.items.drain(..drain_n);
        }
        Ok(item)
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
}
