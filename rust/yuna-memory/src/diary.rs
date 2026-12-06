use std::collections::{BTreeMap, HashSet};
use std::fmt;
use std::path::Path;

use serde::{Deserialize, Serialize};
use sqlx::{Row, SqliteConnection, SqlitePool};

use crate::core_blocks::{SecretSanitizer, SecretViolation};

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct DiaryEntry {
    pub id: i64,
    pub entry_date: String,
    pub mood: String,
    pub title: String,
    pub reflection: String,
    pub highlights: Vec<String>,
    pub friction: String,
    pub tags: Vec<String>,
    pub source: String,
    pub created_at: String,
}

#[derive(Clone, Debug)]
pub struct DiaryEntryInput<'a> {
    pub entry_date: &'a str,
    pub mood: &'a str,
    pub title: &'a str,
    pub reflection: &'a str,
    pub highlights: &'a [&'a str],
    pub friction: &'a str,
    pub tags: &'a [&'a str],
    pub source: &'a str,
    pub created_at: &'a str,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct DailyDigest {
    pub digest_date: String,
    pub summary: String,
    pub entry_count: u32,
    pub dominant_mood: String,
    pub source_entry_ids: Vec<i64>,
    pub fingerprint: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum GoalSeedStatus {
    Pending,
    Adopted,
    Dismissed,
}

impl GoalSeedStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Pending => "pending",
            Self::Adopted => "adopted",
            Self::Dismissed => "dismissed",
        }
    }

    pub fn from_db(value: &str) -> Self {
        match value.trim().to_ascii_lowercase().as_str() {
            "adopted" => Self::Adopted,
            "dismissed" => Self::Dismissed,
            _ => Self::Pending,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct GoalSeed {
    pub seed_id: String,
    pub diary_entry_id: Option<i64>,
    pub digest_date: Option<String>,
    pub title: String,
    pub rationale: String,
    pub suggested_next_action: String,
    pub priority: i32,
    pub status: GoalSeedStatus,
    pub adopted_goal_id: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Clone, Debug)]
pub struct GoalSeedInput<'a> {
    pub seed_id: &'a str,
    pub diary_entry_id: Option<i64>,
    pub digest_date: Option<&'a str>,
    pub title: &'a str,
    pub rationale: &'a str,
    pub suggested_next_action: &'a str,
    pub priority: i32,
    pub created_at: &'a str,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct DigestSynthesisOutcome {
    pub digest: DailyDigest,
    pub extracted_seeds: Vec<GoalSeed>,
    pub unchanged: bool,
}

#[derive(Debug)]
pub enum DiaryError {
    Sqlx(sqlx::Error),
    InvalidInput(String),
    SecretRejected(SecretViolation),
}

impl fmt::Display for DiaryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sqlx(err) => write!(f, "sqlite error: {err}"),
            Self::InvalidInput(msg) => write!(f, "invalid diary input: {msg}"),
            Self::SecretRejected(v) => write!(f, "secret rejected by SecretSanitizer: {v}"),
        }
    }
}

impl std::error::Error for DiaryError {}

impl From<sqlx::Error> for DiaryError {
    fn from(err: sqlx::Error) -> Self {
        Self::Sqlx(err)
    }
}

/// Idempotent schema creation for `yuna_diary`, `yuna_diary_digests`, and
/// `yuna_goal_seeds`. Never touches `PRAGMA user_version`.
pub async fn migrate_diary(conn: &mut SqliteConnection) -> Result<(), sqlx::Error> {
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_diary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_date TEXT NOT NULL,
            mood TEXT NOT NULL DEFAULT 'neutral',
            title TEXT NOT NULL DEFAULT '',
            reflection TEXT NOT NULL,
            highlights_json TEXT NOT NULL DEFAULT '[]',
            friction TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT 'inner_mind',
            created_at TEXT NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query("CREATE INDEX IF NOT EXISTS ix_yuna_diary_date ON yuna_diary (entry_date)")
        .execute(&mut *conn)
        .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_diary_digests (
            digest_date TEXT PRIMARY KEY,
            summary TEXT NOT NULL,
            entry_count INTEGER NOT NULL DEFAULT 0,
            dominant_mood TEXT NOT NULL DEFAULT 'neutral',
            source_entry_ids_json TEXT NOT NULL DEFAULT '[]',
            fingerprint TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS yuna_goal_seeds (
            seed_id TEXT PRIMARY KEY,
            diary_entry_id INTEGER REFERENCES yuna_diary(id) ON DELETE SET NULL,
            digest_date TEXT,
            title TEXT NOT NULL,
            rationale TEXT NOT NULL DEFAULT '',
            suggested_next_action TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 50,
            status TEXT NOT NULL DEFAULT 'pending',
            adopted_goal_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_yuna_goal_seeds_status
         ON yuna_goal_seeds (status, priority DESC, created_at ASC)",
    )
    .execute(&mut *conn)
    .await?;

    Ok(())
}

/// SQLite-backed reflection diary, daily digest synthesizer, and goal-seed
/// store designed for `yuna-autonomy::planner` consumption.
#[derive(Clone)]
pub struct DiaryStore {
    db: SqlitePool,
}

impl DiaryStore {
    pub async fn open(path: &Path) -> Result<Self, DiaryError> {
        let db = crate::open_rw_pool(path, true, 4).await?;
        Self::from_pool(db).await
    }

    pub async fn from_pool(db: SqlitePool) -> Result<Self, DiaryError> {
        let mut conn = db.acquire().await?;
        migrate_diary(&mut conn).await?;
        drop(conn);
        Ok(Self { db })
    }

    pub fn pool(&self) -> &SqlitePool {
        &self.db
    }

    pub async fn close(&self) {
        self.db.close().await;
    }

    pub async fn record_entry(
        &self,
        input: DiaryEntryInput<'_>,
    ) -> Result<DiaryEntry, DiaryError> {
        let entry_date = validate_non_empty(input.entry_date, "entry_date")?;
        let reflection = validate_non_empty(input.reflection, "reflection")?;
        let created_at = validate_non_empty(input.created_at, "created_at")?;
        let title = input.title.trim();
        let friction = input.friction.trim();
        let mood = non_empty_or(input.mood, "neutral");
        let source = non_empty_or(input.source, "inner_mind");

        for text in [title, reflection, friction]
            .into_iter()
            .chain(input.highlights.iter().copied())
            .chain(input.tags.iter().copied())
        {
            SecretSanitizer::inspect(text).map_err(DiaryError::SecretRejected)?;
        }

        let highlights: Vec<String> = input
            .highlights
            .iter()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .collect();
        let tags: Vec<String> = input
            .tags
            .iter()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .collect();
        let highlights_json =
            serde_json::to_string(&highlights).unwrap_or_else(|_| "[]".to_string());
        let tags_json = serde_json::to_string(&tags).unwrap_or_else(|_| "[]".to_string());

        let id: i64 = sqlx::query_scalar(
            "INSERT INTO yuna_diary
                (entry_date, mood, title, reflection, highlights_json, friction, tags_json, source, created_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
             RETURNING id",
        )
        .bind(entry_date)
        .bind(mood)
        .bind(title)
        .bind(reflection)
        .bind(&highlights_json)
        .bind(friction)
        .bind(&tags_json)
        .bind(source)
        .bind(created_at)
        .fetch_one(&self.db)
        .await?;

        self.get_entry(id)
            .await?
            .ok_or_else(|| DiaryError::InvalidInput("inserted diary entry missing".into()))
    }

    pub async fn get_entry(&self, id: i64) -> Result<Option<DiaryEntry>, DiaryError> {
        let row = sqlx::query(
            "SELECT id, entry_date, mood, title, reflection, highlights_json, friction, tags_json, source, created_at
             FROM yuna_diary WHERE id = ?",
        )
        .bind(id)
        .fetch_optional(&self.db)
        .await?;
        row.map(diary_entry_from_row)
            .transpose()
            .map_err(DiaryError::Sqlx)
    }

    pub async fn entries_for_date(&self, entry_date: &str) -> Result<Vec<DiaryEntry>, DiaryError> {
        let date = validate_non_empty(entry_date, "entry_date")?;
        let rows = sqlx::query(
            "SELECT id, entry_date, mood, title, reflection, highlights_json, friction, tags_json, source, created_at
             FROM yuna_diary
             WHERE entry_date = ?
             ORDER BY created_at ASC, id ASC",
        )
        .bind(date)
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(diary_entry_from_row)
            .collect::<Result<Vec<_>, _>>()
            .map_err(DiaryError::Sqlx)
    }

    pub async fn recent_entries(&self, limit: u32) -> Result<Vec<DiaryEntry>, DiaryError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let rows = sqlx::query(
            "SELECT id, entry_date, mood, title, reflection, highlights_json, friction, tags_json, source, created_at
             FROM yuna_diary
             ORDER BY entry_date DESC, created_at DESC, id DESC
             LIMIT ?",
        )
        .bind(i64::from(limit.min(100)))
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(diary_entry_from_row)
            .collect::<Result<Vec<_>, _>>()
            .map_err(DiaryError::Sqlx)
    }

    /// Synthesize an idempotent daily digest for `digest_date` from `yuna_diary`
    /// entries (and optional non-assistant `episodic_memories` if present) and
    /// extract pending `GoalSeed` candidates for `yuna-autonomy::planner`.
    pub async fn synthesize_daily_digest(
        &self,
        digest_date: &str,
        now_iso: &str,
    ) -> Result<DigestSynthesisOutcome, DiaryError> {
        let date = validate_non_empty(digest_date, "digest_date")?;
        let now = validate_non_empty(now_iso, "now_iso")?;

        let entries = self.entries_for_date(date).await?;
        let episodic_lines = self.read_day_episode_notes(date).await?;

        let mut fp_parts: Vec<String> = Vec::with_capacity(entries.len() + episodic_lines.len());
        for entry in &entries {
            fp_parts.push(format!(
                "d:{}:{}:{}:{}:{}",
                entry.id, entry.mood, entry.title, entry.reflection, entry.friction
            ));
        }
        for (ep_id, ep_content) in &episodic_lines {
            fp_parts.push(format!("e:{ep_id}:{ep_content}"));
        }
        let fingerprint = fnv1a_hex(&fp_parts.join("\n"));

        if let Some(existing) = self.get_digest(date).await?
            && existing.fingerprint == fingerprint
        {
            return Ok(DigestSynthesisOutcome {
                digest: existing,
                extracted_seeds: Vec::new(),
                unchanged: true,
            });
        }

        let source_ids: Vec<i64> = entries.iter().map(|e| e.id).collect();
        let dominant_mood = compute_dominant_mood(&entries);
        let summary = build_digest_summary(date, &entries, &episodic_lines);
        let source_ids_json =
            serde_json::to_string(&source_ids).unwrap_or_else(|_| "[]".to_string());

        let mut tx = self.db.begin().await?;
        sqlx::query(
            "INSERT INTO yuna_diary_digests
                (digest_date, summary, entry_count, dominant_mood, source_entry_ids_json, fingerprint, created_at, updated_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?)
             ON CONFLICT(digest_date) DO UPDATE SET
                summary = excluded.summary,
                entry_count = excluded.entry_count,
                dominant_mood = excluded.dominant_mood,
                source_entry_ids_json = excluded.source_entry_ids_json,
                fingerprint = excluded.fingerprint,
                updated_at = excluded.updated_at",
        )
        .bind(date)
        .bind(&summary)
        .bind(entries.len() as i64)
        .bind(&dominant_mood)
        .bind(&source_ids_json)
        .bind(&fingerprint)
        .bind(now)
        .bind(now)
        .execute(&mut *tx)
        .await?;

        let extracted_seeds = extract_and_insert_seeds_tx(&mut tx, date, &entries, now).await?;
        tx.commit().await?;

        let digest = self
            .get_digest(date)
            .await?
            .ok_or_else(|| DiaryError::InvalidInput("synthesized digest missing".into()))?;

        Ok(DigestSynthesisOutcome {
            digest,
            extracted_seeds,
            unchanged: false,
        })
    }

    pub async fn get_digest(&self, digest_date: &str) -> Result<Option<DailyDigest>, DiaryError> {
        let date = validate_non_empty(digest_date, "digest_date")?;
        let row = sqlx::query(
            "SELECT digest_date, summary, entry_count, dominant_mood, source_entry_ids_json, fingerprint, created_at, updated_at
             FROM yuna_diary_digests WHERE digest_date = ?",
        )
        .bind(date)
        .fetch_optional(&self.db)
        .await?;
        row.map(digest_from_row).transpose().map_err(DiaryError::Sqlx)
    }

    pub async fn recent_digests(&self, limit: u32) -> Result<Vec<DailyDigest>, DiaryError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let rows = sqlx::query(
            "SELECT digest_date, summary, entry_count, dominant_mood, source_entry_ids_json, fingerprint, created_at, updated_at
             FROM yuna_diary_digests
             ORDER BY digest_date DESC
             LIMIT ?",
        )
        .bind(i64::from(limit.min(90)))
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(digest_from_row)
            .collect::<Result<Vec<_>, _>>()
            .map_err(DiaryError::Sqlx)
    }

    pub async fn record_goal_seed(
        &self,
        input: GoalSeedInput<'_>,
    ) -> Result<GoalSeed, DiaryError> {
        let seed_id = validate_non_empty(input.seed_id, "seed_id")?;
        let title = validate_non_empty(input.title, "title")?;
        let created_at = validate_non_empty(input.created_at, "created_at")?;
        let rationale = input.rationale.trim();
        let next_action = input.suggested_next_action.trim();

        for text in [title, rationale, next_action] {
            SecretSanitizer::inspect(text).map_err(DiaryError::SecretRejected)?;
        }

        let priority = input.priority.clamp(0, 100);
        sqlx::query(
            "INSERT INTO yuna_goal_seeds
                (seed_id, diary_entry_id, digest_date, title, rationale, suggested_next_action,
                 priority, status, adopted_goal_id, created_at, updated_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)
             ON CONFLICT(seed_id) DO UPDATE SET
                title = excluded.title,
                rationale = excluded.rationale,
                suggested_next_action = excluded.suggested_next_action,
                priority = excluded.priority,
                updated_at = excluded.updated_at",
        )
        .bind(seed_id)
        .bind(input.diary_entry_id)
        .bind(input.digest_date.map(str::trim))
        .bind(title)
        .bind(rationale)
        .bind(next_action)
        .bind(priority)
        .bind(created_at)
        .bind(created_at)
        .execute(&self.db)
        .await?;

        self.get_goal_seed(seed_id)
            .await?
            .ok_or_else(|| DiaryError::InvalidInput("inserted goal seed missing".into()))
    }

    pub async fn get_goal_seed(&self, seed_id: &str) -> Result<Option<GoalSeed>, DiaryError> {
        let clean = validate_non_empty(seed_id, "seed_id")?;
        let row = sqlx::query(
            "SELECT seed_id, diary_entry_id, digest_date, title, rationale, suggested_next_action,
                    priority, status, adopted_goal_id, created_at, updated_at
             FROM yuna_goal_seeds WHERE seed_id = ?",
        )
        .bind(clean)
        .fetch_optional(&self.db)
        .await?;
        row.map(goal_seed_from_row)
            .transpose()
            .map_err(DiaryError::Sqlx)
    }

    /// Pending goal seeds ordered by priority descending for `yuna-autonomy::planner`.
    pub async fn list_pending_goal_seeds(&self, limit: u32) -> Result<Vec<GoalSeed>, DiaryError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let rows = sqlx::query(
            "SELECT seed_id, diary_entry_id, digest_date, title, rationale, suggested_next_action,
                    priority, status, adopted_goal_id, created_at, updated_at
             FROM yuna_goal_seeds
             WHERE status = 'pending'
             ORDER BY priority DESC, created_at ASC, seed_id ASC
             LIMIT ?",
        )
        .bind(i64::from(limit.min(50)))
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(goal_seed_from_row)
            .collect::<Result<Vec<_>, _>>()
            .map_err(DiaryError::Sqlx)
    }

    pub async fn mark_goal_seed_adopted(
        &self,
        seed_id: &str,
        adopted_goal_id: &str,
        updated_at: &str,
    ) -> Result<bool, DiaryError> {
        let clean_seed = validate_non_empty(seed_id, "seed_id")?;
        let clean_goal = validate_non_empty(adopted_goal_id, "adopted_goal_id")?;
        let ts = validate_non_empty(updated_at, "updated_at")?;
        let res = sqlx::query(
            "UPDATE yuna_goal_seeds
             SET status = 'adopted', adopted_goal_id = ?, updated_at = ?
             WHERE seed_id = ? AND status = 'pending'",
        )
        .bind(clean_goal)
        .bind(ts)
        .bind(clean_seed)
        .execute(&self.db)
        .await?;
        Ok(res.rows_affected() > 0)
    }

    pub async fn mark_goal_seed_dismissed(
        &self,
        seed_id: &str,
        updated_at: &str,
    ) -> Result<bool, DiaryError> {
        let clean_seed = validate_non_empty(seed_id, "seed_id")?;
        let ts = validate_non_empty(updated_at, "updated_at")?;
        let res = sqlx::query(
            "UPDATE yuna_goal_seeds
             SET status = 'dismissed', updated_at = ?
             WHERE seed_id = ? AND status = 'pending'",
        )
        .bind(ts)
        .bind(clean_seed)
        .execute(&self.db)
        .await?;
        Ok(res.rows_affected() > 0)
    }

    async fn read_day_episode_notes(&self, date: &str) -> Result<Vec<(i64, String)>, sqlx::Error> {
        let has_episodes: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT 1 FROM main.sqlite_schema WHERE name = 'episodic_memories' AND type = 'table')",
        )
        .fetch_one(&self.db)
        .await?;
        if !has_episodes {
            return Ok(Vec::new());
        }
        let pattern = format!("{date}%");
        let rows = sqlx::query(
            "SELECT id, content FROM main.episodic_memories
             WHERE occurred_at LIKE ? AND source != 'assistant'
             ORDER BY importance DESC, id ASC
             LIMIT 25",
        )
        .bind(pattern)
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(|r| Ok((r.try_get("id")?, r.try_get("content")?)))
            .collect()
    }
}

fn validate_non_empty<'a>(value: &'a str, field: &str) -> Result<&'a str, DiaryError> {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        return Err(DiaryError::InvalidInput(format!("{field} cannot be empty")));
    }
    Ok(trimmed)
}

fn non_empty_or<'a>(value: &'a str, fallback: &'a str) -> &'a str {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        fallback
    } else {
        trimmed
    }
}

fn compute_dominant_mood(entries: &[DiaryEntry]) -> String {
    if entries.is_empty() {
        return "neutral".to_string();
    }
    let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
    for entry in entries {
        *counts.entry(entry.mood.as_str()).or_insert(0) += 1;
    }
    counts
        .into_iter()
        .max_by(|a, b| a.1.cmp(&b.1).then_with(|| b.0.cmp(a.0)))
        .map(|(mood, _)| mood.to_string())
        .unwrap_or_else(|| "neutral".to_string())
}

fn build_digest_summary(
    digest_date: &str,
    entries: &[DiaryEntry],
    episodes: &[(i64, String)],
) -> String {
    if entries.is_empty() && episodes.is_empty() {
        return String::new();
    }
    let mut lines = Vec::new();
    lines.push(format!("Daily reflection digest ({digest_date}):"));
    for entry in entries {
        let heading = if entry.title.is_empty() {
            format!("[{}]", entry.mood)
        } else {
            format!("[{}] {}", entry.mood, entry.title)
        };
        lines.push(format!("- {heading}: {}", entry.reflection));
        for h in &entry.highlights {
            lines.push(format!("  * Highlight: {h}"));
        }
        if !entry.friction.is_empty() {
            lines.push(format!("  * Friction: {}", entry.friction));
        }
    }
    for (_, ep) in episodes.iter().take(5) {
        let clean = ep.trim();
        if !clean.is_empty() && SecretSanitizer::inspect(clean).is_ok() {
            lines.push(format!("- Episode context: {clean}"));
        }
    }
    lines.join("\n")
}

async fn extract_and_insert_seeds_tx(
    tx: &mut sqlx::Transaction<'_, sqlx::Sqlite>,
    digest_date: &str,
    entries: &[DiaryEntry],
    now_iso: &str,
) -> Result<Vec<GoalSeed>, DiaryError> {
    let mut seen_titles = HashSet::new();
    let mut inserted = Vec::new();

    for entry in entries {
        let candidates = extract_candidates_from_entry(entry);
        for (title, rationale, next_action, priority) in candidates {
            let norm = title.to_ascii_lowercase();
            if !seen_titles.insert(norm.clone()) {
                continue;
            }
            if SecretSanitizer::inspect(&title).is_err()
                || SecretSanitizer::inspect(&rationale).is_err()
            {
                continue;
            }
            let seed_id = format!("seed_{}_{}", digest_date, &fnv1a_hex(&norm)[..12]);
            let res = sqlx::query(
                "INSERT OR IGNORE INTO yuna_goal_seeds
                    (seed_id, diary_entry_id, digest_date, title, rationale, suggested_next_action,
                     priority, status, adopted_goal_id, created_at, updated_at)
                 VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)",
            )
            .bind(&seed_id)
            .bind(entry.id)
            .bind(digest_date)
            .bind(&title)
            .bind(&rationale)
            .bind(&next_action)
            .bind(priority)
            .bind(now_iso)
            .bind(now_iso)
            .execute(&mut **tx)
            .await?;

            if res.rows_affected() > 0 {
                let row = sqlx::query(
                    "SELECT seed_id, diary_entry_id, digest_date, title, rationale, suggested_next_action,
                            priority, status, adopted_goal_id, created_at, updated_at
                     FROM yuna_goal_seeds WHERE seed_id = ?",
                )
                .bind(&seed_id)
                .fetch_one(&mut **tx)
                .await?;
                inserted.push(goal_seed_from_row(row)?);
            }
        }
    }

    Ok(inserted)
}

fn extract_candidates_from_entry(entry: &DiaryEntry) -> Vec<(String, String, String, i32)> {
    let mut out = Vec::new();
    if !entry.friction.trim().is_empty() {
        let friction = entry.friction.trim();
        let title = format!("Resolve friction: {}", truncate_chars(friction, 72));
        let next_action = format!("Investigate and fix: {}", truncate_chars(friction, 96));
        out.push((
            title,
            format!("Observed friction in diary entry #{}", entry.id),
            next_action,
            75,
        ));
    }

    let intent_prefixes = [
        "todo:",
        "goal:",
        "need to ",
        "want to ",
        "should ",
        "cần ",
        "muốn ",
        "nên ",
    ];

    for raw_line in entry
        .reflection
        .lines()
        .chain(entry.highlights.iter().map(String::as_str))
    {
        let line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        let lower = line.to_lowercase();
        for prefix in intent_prefixes {
            if let Some(pos) = lower.find(prefix) {
                let candidate = line[pos..].trim();
                let clean = candidate
                    .split(['.', '!', '?', ';'])
                    .next()
                    .unwrap_or(candidate)
                    .trim();
                if clean.chars().count() >= 8 {
                    let title = truncate_chars(clean, 80);
                    out.push((
                        title.clone(),
                        format!("Extracted from diary entry #{}", entry.id),
                        title,
                        65,
                    ));
                }
                break;
            }
        }
    }

    out
}

fn truncate_chars(s: &str, max_chars: usize) -> String {
    let mut out: String = s.chars().take(max_chars).collect();
    if s.chars().count() > max_chars && max_chars > 3 {
        out = s.chars().take(max_chars - 3).collect();
        out.push_str("...");
    }
    out
}

fn fnv1a_hex(input: &str) -> String {
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for &b in input.as_bytes() {
        hash ^= u64::from(b);
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }
    format!("{hash:016x}")
}

fn diary_entry_from_row(row: sqlx::sqlite::SqliteRow) -> Result<DiaryEntry, sqlx::Error> {
    let highlights_raw: String = row.try_get("highlights_json")?;
    let tags_raw: String = row.try_get("tags_json")?;
    Ok(DiaryEntry {
        id: row.try_get("id")?,
        entry_date: row.try_get("entry_date")?,
        mood: row.try_get("mood")?,
        title: row.try_get("title")?,
        reflection: row.try_get("reflection")?,
        highlights: serde_json::from_str(&highlights_raw).unwrap_or_default(),
        friction: row.try_get("friction")?,
        tags: serde_json::from_str(&tags_raw).unwrap_or_default(),
        source: row.try_get("source")?,
        created_at: row.try_get("created_at")?,
    })
}

fn digest_from_row(row: sqlx::sqlite::SqliteRow) -> Result<DailyDigest, sqlx::Error> {
    let ids_raw: String = row.try_get("source_entry_ids_json")?;
    let count: i64 = row.try_get("entry_count")?;
    Ok(DailyDigest {
        digest_date: row.try_get("digest_date")?,
        summary: row.try_get("summary")?,
        entry_count: count.max(0) as u32,
        dominant_mood: row.try_get("dominant_mood")?,
        source_entry_ids: serde_json::from_str(&ids_raw).unwrap_or_default(),
        fingerprint: row.try_get("fingerprint")?,
        created_at: row.try_get("created_at")?,
        updated_at: row.try_get("updated_at")?,
    })
}

fn goal_seed_from_row(row: sqlx::sqlite::SqliteRow) -> Result<GoalSeed, sqlx::Error> {
    let status_str: String = row.try_get("status")?;
    Ok(GoalSeed {
        seed_id: row.try_get("seed_id")?,
        diary_entry_id: row.try_get("diary_entry_id")?,
        digest_date: row.try_get("digest_date")?,
        title: row.try_get("title")?,
        rationale: row.try_get("rationale")?,
        suggested_next_action: row.try_get("suggested_next_action")?,
        priority: row.try_get("priority")?,
        status: GoalSeedStatus::from_db(&status_str),
        adopted_goal_id: row.try_get("adopted_goal_id")?,
        created_at: row.try_get("created_at")?,
        updated_at: row.try_get("updated_at")?,
    })
}
