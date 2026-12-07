use std::collections::{BTreeMap, HashSet};
use std::fmt;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use sqlx::{Row, SqliteConnection, SqlitePool};

use crate::core_blocks::{CoreBlock, CoreMemoryError, CoreMemoryStore, SecretSanitizer, SecretViolation};
use crate::diary::{DiaryEntry, DiaryEntryInput, DiaryError, DiaryStore};
use crate::graph::{GraphError, SubgraphTriple, TemporalGraphStore, UpsertRelationInput, UpsertRelationOutcome};

#[derive(Debug)]
pub enum MemoryManagerError {
    Sqlx(sqlx::Error),
    CoreMemory(CoreMemoryError),
    Graph(GraphError),
    Diary(DiaryError),
    SecretRejected(SecretViolation),
    InvalidInput(String),
}

impl fmt::Display for MemoryManagerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sqlx(err) => write!(f, "sqlite error: {err}"),
            Self::CoreMemory(err) => write!(f, "core memory error: {err}"),
            Self::Graph(err) => write!(f, "semantic graph error: {err}"),
            Self::Diary(err) => write!(f, "diary error: {err}"),
            Self::SecretRejected(v) => write!(f, "secret rejected by SecretSanitizer: {v}"),
            Self::InvalidInput(msg) => write!(f, "invalid memory input: {msg}"),
        }
    }
}

impl std::error::Error for MemoryManagerError {}

impl From<sqlx::Error> for MemoryManagerError {
    fn from(err: sqlx::Error) -> Self {
        Self::Sqlx(err)
    }
}

impl From<CoreMemoryError> for MemoryManagerError {
    fn from(err: CoreMemoryError) -> Self {
        Self::CoreMemory(err)
    }
}

impl From<GraphError> for MemoryManagerError {
    fn from(err: GraphError) -> Self {
        Self::Graph(err)
    }
}

impl From<DiaryError> for MemoryManagerError {
    fn from(err: DiaryError) -> Self {
        Self::Diary(err)
    }
}

impl From<SecretViolation> for MemoryManagerError {
    fn from(err: SecretViolation) -> Self {
        Self::SecretRejected(err)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkingEntry {
    pub key: String,
    pub value: String,
    pub updated_at_ms: i64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkingSnapshot {
    pub entries: BTreeMap<String, WorkingEntry>,
    pub core_blocks: Vec<CoreBlock>,
}

impl WorkingSnapshot {
    pub fn get(&self, key: &str) -> Option<&str> {
        self.entries.get(key.trim()).map(|entry| entry.value.as_str())
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConversationTurn {
    pub id: i64,
    pub session_id: String,
    pub role: String,
    pub speaker: String,
    pub channel: String,
    pub content: String,
    pub created_at_ms: i64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct EpisodeRecord {
    pub id: i64,
    pub summary: String,
    pub tags: Vec<String>,
    pub importance: f64,
    pub created_at_ms: i64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SessionSummary {
    pub id: i64,
    pub session_id: String,
    pub summary: String,
    pub turn_range: String,
    pub created_at_ms: i64,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct MemoryStats {
    pub working_entries: u64,
    pub core_blocks: u64,
    pub core_blocks_non_empty: u64,
    pub conversation_turns: u64,
    pub episodes: u64,
    pub semantic_entities: u64,
    pub semantic_relations_active: u64,
    pub session_summaries: u64,
    pub diary_entries: u64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct MemoryContextPacket {
    pub session_id: String,
    pub query: String,
    pub max_chars: usize,
    pub working: WorkingSnapshot,
    pub latest_summary: Option<SessionSummary>,
    pub semantic_facts: Vec<SubgraphTriple>,
    pub episodes: Vec<EpisodeRecord>,
    pub recent_turns: Vec<ConversationTurn>,
    pub recent_diary: Vec<DiaryEntry>,
}

impl MemoryContextPacket {
    /// Format all 5 memory layers into a deterministic prompt prefix strictly
    /// bounded by `self.max_chars` Unicode scalar characters.
    pub fn format_prompt_prefix(&self) -> String {
        if self.max_chars == 0 {
            return String::new();
        }

        let mut sections: Vec<String> = Vec::new();

        // Layer 1: Working memory + non-empty CoreBlocks
        let mut working_lines = Vec::new();
        for (k, entry) in &self.working.entries {
            working_lines.push(format!("- {k}: {}", entry.value));
        }
        for block in &self.working.core_blocks {
            if !block.content.trim().is_empty() {
                working_lines.push(format!("- [core:{}] {}", block.label, block.content.trim()));
            }
        }
        if !working_lines.is_empty() {
            sections.push(format!("[WORKING MEMORY]\n{}", working_lines.join("\n")));
        }

        // Layer 5: Cross-session continuity summary + latest diary
        if let Some(summary) = &self.latest_summary {
            let range = if summary.turn_range.is_empty() {
                String::new()
            } else {
                format!(" ({})", summary.turn_range)
            };
            sections.push(format!(
                "[LAST SESSION SUMMARY · {}{}]\n{}",
                summary.session_id, range, summary.summary
            ));
        }
        if !self.recent_diary.is_empty() {
            let diary_lines: Vec<String> = self
                .recent_diary
                .iter()
                .map(|d| format!("- [{} · {}] {}", d.entry_date, d.mood, d.reflection))
                .collect();
            sections.push(format!("[RECENT DIARY]\n{}", diary_lines.join("\n")));
        }

        // Layer 4: Semantic facts
        if !self.semantic_facts.is_empty() {
            let fact_lines: Vec<String> = self
                .semantic_facts
                .iter()
                .map(|f| format!("- {} {} {}", f.source, f.relation, f.target))
                .collect();
            sections.push(format!("[SEMANTIC FACTS]\n{}", fact_lines.join("\n")));
        }

        // Layer 3: Episodic memories
        if !self.episodes.is_empty() {
            let ep_lines: Vec<String> = self
                .episodes
                .iter()
                .map(|e| {
                    if e.tags.is_empty() {
                        format!("- {}", e.summary)
                    } else {
                        format!("- {} [{}]", e.summary, e.tags.join(", "))
                    }
                })
                .collect();
            sections.push(format!("[EPISODES]\n{}", ep_lines.join("\n")));
        }

        // Layer 2: Recent conversation history
        if !self.recent_turns.is_empty() {
            let turn_lines: Vec<String> = self
                .recent_turns
                .iter()
                .map(|t| {
                    let who = if !t.speaker.is_empty() {
                        t.speaker.as_str()
                    } else {
                        t.role.as_str()
                    };
                    format!("- {who}: {}", t.content)
                })
                .collect();
            sections.push(format!("[RECENT HISTORY]\n{}", turn_lines.join("\n")));
        }

        if sections.is_empty() {
            return String::new();
        }

        let header = "[MEMORY CONTEXT]\n";
        let full = format!("{header}{}", sections.join("\n\n"));
        if full.chars().count() <= self.max_chars {
            return full;
        }

        if self.max_chars <= 3 {
            return ".".repeat(self.max_chars);
        }

        let header_chars = header.chars().count();
        if self.max_chars <= header_chars + 3 {
            return truncate_chars(&full, self.max_chars);
        }

        let mut out = String::from(header);
        let mut used = header_chars;
        for (idx, section) in sections.iter().enumerate() {
            let sep = if idx == 0 { "" } else { "\n\n" };
            let sep_len = sep.chars().count();
            let sec_len = section.chars().count();
            if used + sep_len + sec_len <= self.max_chars {
                out.push_str(sep);
                out.push_str(section);
                used += sep_len + sec_len;
            } else {
                let remaining = self.max_chars.saturating_sub(used + sep_len);
                if remaining >= 16 {
                    out.push_str(sep);
                    out.push_str(&truncate_chars(section, remaining));
                }
                break;
            }
        }

        if out.chars().count() > self.max_chars {
            truncate_chars(&out, self.max_chars)
        } else {
            out
        }
    }
}

/// Idempotent schema creation for the dedicated `MemoryManager` tables.
/// Never alters `PRAGMA user_version` or legacy tables.
pub async fn migrate_manager(conn: &mut SqliteConnection) -> Result<(), sqlx::Error> {
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_working_memory (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at_ms INTEGER NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_conversation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            speaker TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            created_at_ms INTEGER NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_yuna_conv_history_session
         ON yuna_conversation_history (session_id, id DESC)",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_episodes_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            summary TEXT NOT NULL,
            tags_json TEXT NOT NULL DEFAULT '[]',
            importance REAL NOT NULL DEFAULT 0.5,
            created_at_ms INTEGER NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_yuna_episodes_log_imp
         ON yuna_episodes_log (importance DESC, id DESC)",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_session_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            turn_range TEXT NOT NULL DEFAULT '',
            created_at_ms INTEGER NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_yuna_session_summaries_latest
         ON yuna_session_summaries (created_at_ms DESC, id DESC)",
    )
    .execute(&mut *conn)
    .await?;

    Ok(())
}

/// Unified 5-layer persistent memory orchestrator backed by SQLite WAL:
/// 1. Working memory (`CoreMemoryStore` + `yuna_working_memory`)
/// 2. Conversation history (`yuna_conversation_history`)
/// 3. Episodic memory (`yuna_episodes_log` + `SecretSanitizer`)
/// 4. Semantic memory (`TemporalGraphStore`)
/// 5. Session summaries (`yuna_session_summaries` + `DiaryStore`)
#[derive(Clone)]
pub struct MemoryManager {
    db: SqlitePool,
    core: CoreMemoryStore,
    graph: TemporalGraphStore,
    diary: DiaryStore,
}

impl MemoryManager {
    pub async fn open(db_path: impl AsRef<Path>) -> Result<Self, MemoryManagerError> {
        let db = crate::open_rw_pool(db_path.as_ref(), true, 4).await?;
        Self::from_pool(db).await
    }

    pub async fn from_pool(db: SqlitePool) -> Result<Self, MemoryManagerError> {
        let core = CoreMemoryStore::from_pool(db.clone()).await?;
        let graph = TemporalGraphStore::from_pool(db.clone()).await?;
        let diary = DiaryStore::from_pool(db.clone()).await?;
        let mut conn = db.acquire().await?;
        migrate_manager(&mut conn).await?;
        drop(conn);
        Ok(Self {
            db,
            core,
            graph,
            diary,
        })
    }

    pub fn pool(&self) -> &SqlitePool {
        &self.db
    }

    pub fn core(&self) -> &CoreMemoryStore {
        &self.core
    }

    pub fn graph(&self) -> &TemporalGraphStore {
        &self.graph
    }

    pub fn diary(&self) -> &DiaryStore {
        &self.diary
    }

    pub async fn close(&self) {
        self.db.close().await;
    }

    pub async fn record_turn(
        &self,
        session_id: &str,
        role: &str,
        speaker: &str,
        channel: &str,
        content: &str,
    ) -> Result<ConversationTurn, MemoryManagerError> {
        let clean_session = require_non_empty(session_id, "session_id")?;
        let clean_role = require_non_empty(role, "role")?;
        let clean_content = require_non_empty(content, "content")?;
        let clean_speaker = speaker.trim();
        let clean_channel = channel.trim();
        let created_at_ms = now_unix_ms();

        let id: i64 = sqlx::query_scalar(
            "INSERT INTO yuna_conversation_history
                (session_id, role, speaker, channel, content, created_at_ms)
             VALUES (?, ?, ?, ?, ?, ?)
             RETURNING id",
        )
        .bind(clean_session)
        .bind(clean_role)
        .bind(clean_speaker)
        .bind(clean_channel)
        .bind(clean_content)
        .bind(created_at_ms)
        .fetch_one(&self.db)
        .await?;

        Ok(ConversationTurn {
            id,
            session_id: clean_session.to_string(),
            role: clean_role.to_string(),
            speaker: clean_speaker.to_string(),
            channel: clean_channel.to_string(),
            content: clean_content.to_string(),
            created_at_ms,
        })
    }

    pub async fn recent_history(
        &self,
        session_id: &str,
        limit: usize,
    ) -> Result<Vec<ConversationTurn>, MemoryManagerError> {
        let clean_session = session_id.trim();
        if clean_session.is_empty() || limit == 0 {
            return Ok(Vec::new());
        }
        let bounded = (limit.min(200)) as i64;
        let rows = sqlx::query(
            "SELECT id, session_id, role, speaker, channel, content, created_at_ms
             FROM yuna_conversation_history
             WHERE session_id = ?
             ORDER BY id DESC
             LIMIT ?",
        )
        .bind(clean_session)
        .bind(bounded)
        .fetch_all(&self.db)
        .await?;

        let mut turns = rows
            .into_iter()
            .map(conversation_turn_from_row)
            .collect::<Result<Vec<_>, _>>()?;
        turns.reverse();
        Ok(turns)
    }

    pub async fn set_working(
        &self,
        key: &str,
        value: &str,
    ) -> Result<WorkingEntry, MemoryManagerError> {
        let clean_key = require_non_empty(key, "key")?;
        let clean_value = value.trim();
        SecretSanitizer::inspect(clean_key)?;
        SecretSanitizer::inspect(clean_value)?;
        let updated_at_ms = now_unix_ms();

        sqlx::query(
            "INSERT INTO yuna_working_memory (key, value, updated_at_ms)
             VALUES (?, ?, ?)
             ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at_ms = excluded.updated_at_ms",
        )
        .bind(clean_key)
        .bind(clean_value)
        .bind(updated_at_ms)
        .execute(&self.db)
        .await?;

        Ok(WorkingEntry {
            key: clean_key.to_string(),
            value: clean_value.to_string(),
            updated_at_ms,
        })
    }

    pub async fn get_working_snapshot(&self) -> Result<WorkingSnapshot, MemoryManagerError> {
        let rows = sqlx::query(
            "SELECT key, value, updated_at_ms
             FROM yuna_working_memory
             ORDER BY key ASC",
        )
        .fetch_all(&self.db)
        .await?;

        let mut entries = BTreeMap::new();
        for row in rows {
            let key: String = row.try_get("key")?;
            let value: String = row.try_get("value")?;
            let updated_at_ms: i64 = row.try_get("updated_at_ms")?;
            entries.insert(
                key.clone(),
                WorkingEntry {
                    key,
                    value,
                    updated_at_ms,
                },
            );
        }

        let core_blocks = self.core.list_blocks().await?;
        Ok(WorkingSnapshot {
            entries,
            core_blocks,
        })
    }

    pub async fn remember_episode(
        &self,
        summary: &str,
        tags: &[&str],
        importance: f64,
    ) -> Result<EpisodeRecord, MemoryManagerError> {
        let clean_summary = require_non_empty(summary, "summary")?;
        SecretSanitizer::inspect(clean_summary)?;

        let mut clean_tags = Vec::with_capacity(tags.len());
        let mut seen = HashSet::new();
        for &tag in tags {
            let trimmed = tag.trim();
            if trimmed.is_empty() {
                continue;
            }
            SecretSanitizer::inspect(trimmed)?;
            if seen.insert(trimmed.to_lowercase()) {
                clean_tags.push(trimmed.to_string());
            }
        }

        let clamped_importance = if importance.is_finite() {
            importance.clamp(0.0, 1.0)
        } else {
            0.5
        };
        let tags_json = serde_json::to_string(&clean_tags).unwrap_or_else(|_| "[]".to_string());
        let created_at_ms = now_unix_ms();

        let id: i64 = sqlx::query_scalar(
            "INSERT INTO yuna_episodes_log (summary, tags_json, importance, created_at_ms)
             VALUES (?, ?, ?, ?)
             RETURNING id",
        )
        .bind(clean_summary)
        .bind(&tags_json)
        .bind(clamped_importance)
        .bind(created_at_ms)
        .fetch_one(&self.db)
        .await?;

        Ok(EpisodeRecord {
            id,
            summary: clean_summary.to_string(),
            tags: clean_tags,
            importance: clamped_importance,
            created_at_ms,
        })
    }

    pub async fn search_episodes(
        &self,
        query: &str,
        limit: usize,
    ) -> Result<Vec<EpisodeRecord>, MemoryManagerError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let rows = sqlx::query(
            "SELECT id, summary, tags_json, importance, created_at_ms
             FROM yuna_episodes_log
             ORDER BY importance DESC, id DESC
             LIMIT 500",
        )
        .fetch_all(&self.db)
        .await?;

        let episodes = rows
            .into_iter()
            .map(episode_from_row)
            .collect::<Result<Vec<_>, _>>()?;

        let terms = tokenize_query_terms(query);
        if terms.is_empty() {
            return Ok(episodes.into_iter().take(limit.min(50)).collect());
        }

        let mut scored: Vec<(f64, EpisodeRecord)> = episodes
            .into_iter()
            .filter_map(|ep| {
                let hay_summary = ep.summary.to_lowercase();
                let hay_tags: Vec<String> = ep.tags.iter().map(|t| t.to_lowercase()).collect();
                let mut hits = 0usize;
                for term in &terms {
                    if hay_summary.contains(term) || hay_tags.iter().any(|t| t.contains(term)) {
                        hits += 1;
                    }
                }
                if hits == 0 {
                    None
                } else {
                    let score = (hits as f64) * 2.0 + ep.importance;
                    Some((score, ep))
                }
            })
            .collect();

        scored.sort_by(|a, b| {
            b.0.total_cmp(&a.0)
                .then_with(|| b.1.created_at_ms.cmp(&a.1.created_at_ms))
                .then_with(|| b.1.id.cmp(&a.1.id))
        });

        Ok(scored
            .into_iter()
            .take(limit.min(50))
            .map(|(_, ep)| ep)
            .collect())
    }

    pub async fn upsert_semantic_fact(
        &self,
        subject: &str,
        relation: &str,
        object: &str,
        confidence: f64,
        source: &str,
    ) -> Result<UpsertRelationOutcome, MemoryManagerError> {
        let now_iso = now_iso_utc();
        let outcome = self
            .graph
            .upsert_temporal_relation(UpsertRelationInput {
                source_name: subject,
                relation,
                target_name: object,
                confidence,
                source,
                valid_from: &now_iso,
                evidence_episode_id: None,
                supersede_contradictions: true,
            })
            .await?;
        Ok(outcome)
    }

    pub async fn save_session_summary(
        &self,
        session_id: &str,
        summary: &str,
        turn_range: &str,
    ) -> Result<SessionSummary, MemoryManagerError> {
        let clean_session = require_non_empty(session_id, "session_id")?;
        let clean_summary = require_non_empty(summary, "summary")?;
        let clean_range = turn_range.trim();
        SecretSanitizer::inspect(clean_summary)?;
        SecretSanitizer::inspect(clean_range)?;
        let created_at_ms = now_unix_ms();

        let id: i64 = sqlx::query_scalar(
            "INSERT INTO yuna_session_summaries (session_id, summary, turn_range, created_at_ms)
             VALUES (?, ?, ?, ?)
             RETURNING id",
        )
        .bind(clean_session)
        .bind(clean_summary)
        .bind(clean_range)
        .bind(created_at_ms)
        .fetch_one(&self.db)
        .await?;

        let now_iso = now_iso_utc();
        let entry_date = &now_iso[..10];
        let title = if clean_range.is_empty() {
            format!("Session {clean_session}")
        } else {
            format!("Session {clean_session} ({clean_range})")
        };
        self.diary
            .record_entry(DiaryEntryInput {
                entry_date,
                mood: "neutral",
                title: &title,
                reflection: clean_summary,
                highlights: &[],
                friction: "",
                tags: &["session_summary", clean_session],
                source: "session_summary",
                created_at: &now_iso,
            })
            .await?;

        Ok(SessionSummary {
            id,
            session_id: clean_session.to_string(),
            summary: clean_summary.to_string(),
            turn_range: clean_range.to_string(),
            created_at_ms,
        })
    }

    pub async fn latest_session_summary(&self) -> Result<Option<SessionSummary>, MemoryManagerError> {
        let row = sqlx::query(
            "SELECT id, session_id, summary, turn_range, created_at_ms
             FROM yuna_session_summaries
             ORDER BY created_at_ms DESC, id DESC
             LIMIT 1",
        )
        .fetch_optional(&self.db)
        .await?;
        row.map(session_summary_from_row)
            .transpose()
            .map_err(MemoryManagerError::Sqlx)
    }

    pub async fn build_context_packet(
        &self,
        query: &str,
        session_id: &str,
        max_chars: usize,
    ) -> Result<MemoryContextPacket, MemoryManagerError> {
        let working = self.get_working_snapshot().await?;
        let recent_turns = self.recent_history(session_id, 12).await?;
        let episodes = self.search_episodes(query, 6).await?;
        let latest_summary = self.latest_session_summary().await?;
        let recent_diary = self.diary.recent_entries(2).await?;

        let query_terms = tokenize_query_terms(query);
        let term_refs: Vec<&str> = query_terms.iter().map(String::as_str).collect();
        let mut semantic_facts = if term_refs.is_empty() {
            Vec::new()
        } else {
            self.graph.query_active_subgraph(&term_refs, 8).await?
        };
        if semantic_facts.is_empty() {
            semantic_facts = self.graph.list_recent_active_triples(8).await?;
        } else if semantic_facts.len() < 4 {
            let mut seen_ids: HashSet<i64> = semantic_facts.iter().map(|t| t.id).collect();
            for extra in self.graph.list_recent_active_triples(6).await? {
                if seen_ids.insert(extra.id) {
                    semantic_facts.push(extra);
                    if semantic_facts.len() >= 8 {
                        break;
                    }
                }
            }
        }

        Ok(MemoryContextPacket {
            session_id: session_id.trim().to_string(),
            query: query.trim().to_string(),
            max_chars,
            working,
            latest_summary,
            semantic_facts,
            episodes,
            recent_turns,
            recent_diary,
        })
    }

    pub async fn stats(&self) -> Result<MemoryStats, MemoryManagerError> {
        let working_entries: i64 =
            sqlx::query_scalar("SELECT count(*) FROM yuna_working_memory")
                .fetch_one(&self.db)
                .await?;
        let core_blocks: i64 =
            sqlx::query_scalar("SELECT count(*) FROM core_memory_blocks")
                .fetch_one(&self.db)
                .await?;
        let core_blocks_non_empty: i64 = sqlx::query_scalar(
            "SELECT count(*) FROM core_memory_blocks WHERE trim(content) != ''",
        )
        .fetch_one(&self.db)
        .await?;
        let conversation_turns: i64 =
            sqlx::query_scalar("SELECT count(*) FROM yuna_conversation_history")
                .fetch_one(&self.db)
                .await?;
        let episodes: i64 =
            sqlx::query_scalar("SELECT count(*) FROM yuna_episodes_log")
                .fetch_one(&self.db)
                .await?;
        let semantic_entities: i64 =
            sqlx::query_scalar("SELECT count(*) FROM entity_nodes")
                .fetch_one(&self.db)
                .await?;
        let semantic_relations_active: i64 = sqlx::query_scalar(
            "SELECT count(*) FROM entity_relations
             WHERE invalidated_at IS NULL AND (valid_to IS NULL OR trim(valid_to) = '')",
        )
        .fetch_one(&self.db)
        .await?;
        let session_summaries: i64 =
            sqlx::query_scalar("SELECT count(*) FROM yuna_session_summaries")
                .fetch_one(&self.db)
                .await?;
        let diary_entries: i64 =
            sqlx::query_scalar("SELECT count(*) FROM yuna_diary")
                .fetch_one(&self.db)
                .await?;

        Ok(MemoryStats {
            working_entries: working_entries.max(0) as u64,
            core_blocks: core_blocks.max(0) as u64,
            core_blocks_non_empty: core_blocks_non_empty.max(0) as u64,
            conversation_turns: conversation_turns.max(0) as u64,
            episodes: episodes.max(0) as u64,
            semantic_entities: semantic_entities.max(0) as u64,
            semantic_relations_active: semantic_relations_active.max(0) as u64,
            session_summaries: session_summaries.max(0) as u64,
            diary_entries: diary_entries.max(0) as u64,
        })
    }
}

fn require_non_empty<'a>(value: &'a str, field: &str) -> Result<&'a str, MemoryManagerError> {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        return Err(MemoryManagerError::InvalidInput(format!(
            "{field} cannot be empty"
        )));
    }
    Ok(trimmed)
}

fn now_unix_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

fn now_iso_utc() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86_400);
    let secs_of_day = secs.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    let hour = secs_of_day / 3_600;
    let minute = (secs_of_day % 3_600) / 60;
    let second = secs_of_day % 60;
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z")
}

/// Howard Hinnant's civil-from-days conversion (days since 1970-01-01).
fn civil_from_days(days_since_epoch: i64) -> (i64, u32, u32) {
    let z = days_since_epoch + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + if m <= 2 { 1 } else { 0 };
    (year, m as u32, d as u32)
}

fn tokenize_query_terms(query: &str) -> Vec<String> {
    let mut terms = Vec::new();
    let mut seen = HashSet::new();
    for raw in query.split(|c: char| !c.is_alphanumeric() && c != '_' && c != '-') {
        let lower = raw.trim().to_lowercase();
        if lower.chars().count() >= 2 && seen.insert(lower.clone()) {
            terms.push(lower);
            if terms.len() >= 16 {
                break;
            }
        }
    }
    terms
}

fn truncate_chars(text: &str, max_chars: usize) -> String {
    if text.chars().count() <= max_chars {
        return text.to_string();
    }
    if max_chars <= 3 {
        return ".".repeat(max_chars);
    }
    let mut out: String = text.chars().take(max_chars - 3).collect();
    out.push_str("...");
    out
}

fn conversation_turn_from_row(row: sqlx::sqlite::SqliteRow) -> Result<ConversationTurn, sqlx::Error> {
    Ok(ConversationTurn {
        id: row.try_get("id")?,
        session_id: row.try_get("session_id")?,
        role: row.try_get("role")?,
        speaker: row.try_get("speaker")?,
        channel: row.try_get("channel")?,
        content: row.try_get("content")?,
        created_at_ms: row.try_get("created_at_ms")?,
    })
}

fn episode_from_row(row: sqlx::sqlite::SqliteRow) -> Result<EpisodeRecord, sqlx::Error> {
    let tags_raw: String = row.try_get("tags_json")?;
    let tags = serde_json::from_str(&tags_raw).unwrap_or_default();
    Ok(EpisodeRecord {
        id: row.try_get("id")?,
        summary: row.try_get("summary")?,
        tags,
        importance: row.try_get("importance")?,
        created_at_ms: row.try_get("created_at_ms")?,
    })
}

fn session_summary_from_row(row: sqlx::sqlite::SqliteRow) -> Result<SessionSummary, sqlx::Error> {
    Ok(SessionSummary {
        id: row.try_get("id")?,
        session_id: row.try_get("session_id")?,
        summary: row.try_get("summary")?,
        turn_range: row.try_get("turn_range")?,
        created_at_ms: row.try_get("created_at_ms")?,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sqlx::{ConnectOptions, Connection, sqlite::SqliteConnectOptions};

    #[tokio::test]
    async fn persists_all_five_layers_across_reopen_without_touching_user_version() {
        let dir = tempfile::tempdir().unwrap();
        let db_path = dir.path().join("yuna_mind.db");

        // Pre-seed PRAGMA user_version to verify preservation.
        let mut conn = SqliteConnectOptions::new()
            .filename(&db_path)
            .create_if_missing(true)
            .connect()
            .await
            .unwrap();
        sqlx::raw_sql("PRAGMA user_version = 42;")
            .execute(&mut conn)
            .await
            .unwrap();
        conn.close().await.unwrap();

        {
            let mgr = MemoryManager::open(&db_path).await.unwrap();
            mgr.set_working("active_game", "osu!lazer").await.unwrap();
            mgr.set_working("mood", "happy").await.unwrap();
            mgr.core()
                .append(
                    crate::core_blocks::CORE_USER_HOAN_THIEN,
                    "Hoan Thien thích uống matcha latte.",
                    "2026-12-07T06:00:00Z",
                )
                .await
                .unwrap();

            mgr.record_turn("sess_1", "user", "Hoan Thien", "voice", "Hôm nay chơi osu nhé Yuna")
                .await
                .unwrap();
            mgr.record_turn("sess_1", "assistant", "Yuna", "voice", "Dạ em sẵn sàng rồi nè anh!")
                .await
                .unwrap();

            mgr.remember_episode(
                "Đạt FC map Blue Zenith trên osu!lazer cùng anh",
                &["osu", "milestone"],
                0.92,
            )
            .await
            .unwrap();

            mgr.upsert_semantic_fact("Hoan Thien", "plays", "osu!lazer", 0.98, "conversation")
                .await
                .unwrap();

            mgr.save_session_summary(
                "sess_1",
                "Anh và Yuna đã luyện map osu!lazer và set kỉ lục combo mới.",
                "turns 1-2",
            )
            .await
            .unwrap();

            let stats = mgr.stats().await.unwrap();
            assert_eq!(stats.working_entries, 2);
            assert!(stats.core_blocks >= 4);
            assert_eq!(stats.core_blocks_non_empty, 1);
            assert_eq!(stats.conversation_turns, 2);
            assert_eq!(stats.episodes, 1);
            assert_eq!(stats.semantic_entities, 2);
            assert_eq!(stats.semantic_relations_active, 1);
            assert_eq!(stats.session_summaries, 1);
            assert_eq!(stats.diary_entries, 1);
            mgr.close().await;
        }

        // Reopen and verify full durability + PRAGMA user_version preservation.
        let reopened = MemoryManager::open(&db_path).await.unwrap();
        let report = crate::inspect(&db_path).await.unwrap();
        assert_eq!(report.user_version, 42);
        assert_eq!(report.journal_mode, "wal");

        let snapshot = reopened.get_working_snapshot().await.unwrap();
        assert_eq!(snapshot.get("active_game"), Some("osu!lazer"));
        assert_eq!(snapshot.get("mood"), Some("happy"));

        let history = reopened.recent_history("sess_1", 10).await.unwrap();
        assert_eq!(history.len(), 2);
        assert_eq!(history[0].role, "user");
        assert_eq!(history[1].role, "assistant");

        let episodes = reopened.search_episodes("osu", 5).await.unwrap();
        assert_eq!(episodes.len(), 1);
        assert!(episodes[0].summary.contains("Blue Zenith"));

        let packet = reopened
            .build_context_packet("osu Hoan Thien", "sess_1", 2000)
            .await
            .unwrap();
        let prefix = packet.format_prompt_prefix();
        assert!(prefix.contains("[WORKING MEMORY]"));
        assert!(prefix.contains("osu!lazer"));
        assert!(prefix.contains("[SEMANTIC FACTS]"));
        assert!(prefix.contains("[EPISODES]"));
        assert!(prefix.contains("[RECENT HISTORY]"));
        assert!(prefix.contains("[LAST SESSION SUMMARY"));
        reopened.close().await;
    }

    #[tokio::test]
    async fn rejects_secrets_across_memory_writes() {
        let dir = tempfile::tempdir().unwrap();
        let mgr = MemoryManager::open(dir.path().join("secrets.db"))
            .await
            .unwrap();

        let ep_err = mgr
            .remember_episode(
                "My OpenAI key is sk-proj-1234567890abcdef1234567890",
                &["secret"],
                0.8,
            )
            .await
            .unwrap_err();
        assert!(matches!(ep_err, MemoryManagerError::SecretRejected(_)));

        let working_err = mgr
            .set_working("token", "ghp_1234567890abcdef1234567890abcd")
            .await
            .unwrap_err();
        assert!(matches!(working_err, MemoryManagerError::SecretRejected(_)));

        let summary_err = mgr
            .save_session_summary("s1", "password: super_secret_password_99", "1-2")
            .await
            .unwrap_err();
        assert!(matches!(summary_err, MemoryManagerError::SecretRejected(_)));

        let stats = mgr.stats().await.unwrap();
        assert_eq!(stats.episodes, 0);
        assert_eq!(stats.working_entries, 0);
        assert_eq!(stats.session_summaries, 0);
    }

    #[tokio::test]
    async fn preserves_session_summary_continuity_when_session_id_changes() {
        let dir = tempfile::tempdir().unwrap();
        let mgr = MemoryManager::open(dir.path().join("continuity.db"))
            .await
            .unwrap();

        mgr.save_session_summary(
            "session_alpha",
            "Trước đó Yuna và anh đã bàn về kế hoạch tối ưu Rust latency.",
            "turns 1-14",
        )
        .await
        .unwrap();

        mgr.record_turn("session_beta", "user", "Hoan Thien", "text", "Tiếp tục thôi em!")
            .await
            .unwrap();

        let latest = mgr.latest_session_summary().await.unwrap().unwrap();
        assert_eq!(latest.session_id, "session_alpha");
        assert!(latest.summary.contains("tối ưu Rust latency"));

        let packet = mgr
            .build_context_packet("kế hoạch Rust", "session_beta", 1500)
            .await
            .unwrap();
        let prefix = packet.format_prompt_prefix();
        assert!(prefix.contains("session_alpha"));
        assert!(prefix.contains("tối ưu Rust latency"));
        assert!(prefix.contains("Tiếp tục thôi em!"));
    }

    #[tokio::test]
    async fn formats_context_packet_within_strict_max_chars_bound() {
        let dir = tempfile::tempdir().unwrap();
        let mgr = MemoryManager::open(dir.path().join("bounded.db"))
            .await
            .unwrap();

        mgr.set_working("topic", "Học lập trình Rust async với SQLite WAL")
            .await
            .unwrap();
        for idx in 0..8 {
            mgr.record_turn(
                "s_bound",
                if idx % 2 == 0 { "user" } else { "assistant" },
                if idx % 2 == 0 { "Hoan Thien" } else { "Yuna" },
                "text",
                "Đây là một đoạn hội thoại tiếng Việt khá dài để kiểm tra giới hạn ký tự đầu ra của bộ nhớ.",
            )
            .await
            .unwrap();
        }
        mgr.remember_episode(
            "Một kỷ niệm rất dài về việc debug và tối ưu bộ đệm âm thanh trong Rust.",
            &["rust", "audio"],
            0.9,
        )
        .await
        .unwrap();
        mgr.save_session_summary(
            "s_prev",
            "Tóm tắt phiên trước về kiến trúc 5 tầng bộ nhớ thống nhất.",
            "1-20",
        )
        .await
        .unwrap();

        for limit in [0usize, 12, 80, 220, 480] {
            let packet = mgr
                .build_context_packet("Rust audio", "s_bound", limit)
                .await
                .unwrap();
            let formatted = packet.format_prompt_prefix();
            assert!(
                formatted.chars().count() <= limit,
                "formatted len {} exceeded max_chars {limit}",
                formatted.chars().count()
            );
            if limit == 0 {
                assert!(formatted.is_empty());
            }
        }
    }
}
