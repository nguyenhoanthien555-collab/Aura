use std::{collections::HashMap, path::Path, time::Duration};

use serde::{Deserialize, Serialize};
use sqlx::{
    Row, SqlitePool,
    sqlite::{SqliteConnectOptions, SqlitePoolOptions, SqliteSynchronous},
};

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct EpisodeInput {
    pub content: String,
    pub category: String,
    pub source: String,
    pub importance: f64,
    pub confidence: f64,
    pub occurred_at: String,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize)]
pub struct ConsolidationPolicy {
    pub decay_after_days: f64,
    pub decay_factor: f64,
    pub core_importance_floor: f64,
    pub prune_importance_below: f64,
    pub prune_confidence_below: f64,
    pub max_prune_per_run: u32,
}

impl Default for ConsolidationPolicy {
    fn default() -> Self {
        Self {
            decay_after_days: 14.0,
            decay_factor: 0.90,
            core_importance_floor: 0.70,
            prune_importance_below: 0.30,
            prune_confidence_below: 0.25,
            max_prune_per_run: 100,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Deserialize, Serialize)]
pub struct ConsolidationReport {
    pub deduplicated: u64,
    pub decayed: u64,
    pub pruned: u64,
    pub remaining: u64,
}

pub struct MemoryMaintenance {
    db: SqlitePool,
}

impl MemoryMaintenance {
    pub async fn open(path: &Path) -> Result<Self, sqlx::Error> {
        let db = SqlitePoolOptions::new()
            .max_connections(2)
            .connect_with(
                SqliteConnectOptions::new()
                    .filename(path)
                    .create_if_missing(false)
                    .synchronous(SqliteSynchronous::Full)
                    .busy_timeout(Duration::from_secs(3)),
            )
            .await?;
        Ok(Self { db })
    }

    /// Atomically insert a new episodic memory row while honoring existing
    /// legacy `episodic_memories` schema and FTS5 sync triggers.
    pub async fn remember_episode(&self, input: &EpisodeInput) -> Result<i64, sqlx::Error> {
        let content = input.content.trim();
        let importance = input.importance.clamp(0.0, 1.0);
        let confidence = input.confidence.clamp(0.0, 1.0);
        let row = sqlx::query(
            "INSERT INTO main.episodic_memories
                (content, category, source, importance, confidence, occurred_at, created_at)
             VALUES (?, ?, ?, ?, ?, ?, ?)
             RETURNING id",
        )
        .bind(content)
        .bind(input.category.trim())
        .bind(input.source.trim())
        .bind(importance)
        .bind(confidence)
        .bind(input.occurred_at.trim())
        .bind(input.occurred_at.trim())
        .fetch_one(&self.db)
        .await?;
        row.try_get("id")
    }

    /// Run atomic deduplication, confidence decay for stale non-core memories,
    /// and bounded noise pruning inside one SQLite transaction.
    pub async fn consolidate_and_decay(
        &self,
        as_of_iso: &str,
        policy: ConsolidationPolicy,
    ) -> Result<ConsolidationReport, sqlx::Error> {
        let mut tx = self.db.begin().await?;
        let mut report = ConsolidationReport::default();

        // 1. Deduplicate exact normalized (category, content) pairs, keeping highest provenance.
        let rows = sqlx::query(
            "SELECT id, content, category, importance, confidence, occurred_at
             FROM main.episodic_memories
             ORDER BY importance DESC, confidence DESC, occurred_at DESC, id DESC",
        )
        .fetch_all(&mut *tx)
        .await?;

        let mut seen: HashMap<(String, String), i64> = HashMap::new();
        let mut duplicate_ids = Vec::new();
        for row in rows {
            let id: i64 = row.try_get("id")?;
            let content: String = row.try_get("content")?;
            let category: String = row.try_get("category")?;
            let key = (
                category.trim().to_lowercase(),
                content.trim().to_lowercase(),
            );
            if let std::collections::hash_map::Entry::Vacant(entry) = seen.entry(key) {
                entry.insert(id);
            } else {
                duplicate_ids.push(id);
            }
        }
        for dup_id in duplicate_ids {
            sqlx::query("DELETE FROM main.episodic_memories WHERE id = ?")
                .bind(dup_id)
                .execute(&mut *tx)
                .await?;
            report.deduplicated += 1;
        }

        // 2. Decay confidence on stale, non-core episodes (preserving core memories >= floor).
        let decay_factor = policy.decay_factor.clamp(0.1, 0.999);
        let decayed = sqlx::query(
            "UPDATE main.episodic_memories
             SET confidence = MAX(0.05, confidence * ?)
             WHERE importance < ?
               AND julianday(trim(occurred_at)) IS NOT NULL
               AND julianday(?) IS NOT NULL
               AND (julianday(?) - julianday(trim(occurred_at))) >= ?",
        )
        .bind(decay_factor)
        .bind(policy.core_importance_floor)
        .bind(as_of_iso)
        .bind(as_of_iso)
        .bind(policy.decay_after_days.max(1.0))
        .execute(&mut *tx)
        .await?;
        report.decayed = decayed.rows_affected();

        // 3. Bounded pruning of decayed low-value noise (never touches core/pinned rows).
        let prune_ids: Vec<i64> = sqlx::query_scalar(
            "SELECT id FROM main.episodic_memories
             WHERE importance < ? AND confidence < ?
             ORDER BY importance ASC, confidence ASC, occurred_at ASC
             LIMIT ?",
        )
        .bind(policy.prune_importance_below)
        .bind(policy.prune_confidence_below)
        .bind(i64::from(policy.max_prune_per_run))
        .fetch_all(&mut *tx)
        .await?;

        for id in prune_ids {
            sqlx::query("DELETE FROM main.episodic_memories WHERE id = ?")
                .bind(id)
                .execute(&mut *tx)
                .await?;
            report.pruned += 1;
        }

        let remaining: i64 = sqlx::query_scalar("SELECT count(*) FROM main.episodic_memories")
            .fetch_one(&mut *tx)
            .await?;
        report.remaining = remaining as u64;
        tx.commit().await?;
        Ok(report)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::episodes::{EpisodeScope, migrate_search, search};
    use sqlx::{ConnectOptions, Connection};

    #[tokio::test]
    async fn remember_deduplicate_decay_and_preserve_core_memories_with_fts5_sync() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("mem.db");
        let mut conn = SqliteConnectOptions::new()
            .filename(&path)
            .create_if_missing(true)
            .connect()
            .await
            .unwrap();
        sqlx::query(
            "CREATE TABLE episodic_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                importance REAL NOT NULL,
                confidence REAL NOT NULL,
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )",
        )
        .execute(&mut conn)
        .await
        .unwrap();
        migrate_search(&mut conn).await.unwrap();
        conn.close().await.unwrap();

        let maint = MemoryMaintenance::open(&path).await.unwrap();
        // Core memory (high importance, old) -> MUST survive untouched.
        maint
            .remember_episode(&EpisodeInput {
                content: "Owner uses Katana 15 laptop".into(),
                category: "fact".into(),
                source: "user".into(),
                importance: 0.9,
                confidence: 0.95,
                occurred_at: "2026-01-01T10:00:00".into(),
            })
            .await
            .unwrap();
        // Exact duplicate -> MUST be deduplicated.
        maint
            .remember_episode(&EpisodeInput {
                content: "  owner uses katana 15 laptop ".into(),
                category: "fact".into(),
                source: "inferred".into(),
                importance: 0.4,
                confidence: 0.5,
                occurred_at: "2026-01-02T10:00:00".into(),
            })
            .await
            .unwrap();
        // Stale low-importance noise -> decays & gets pruned.
        maint
            .remember_episode(&EpisodeInput {
                content: "transient weather chatter".into(),
                category: "chat".into(),
                source: "inferred".into(),
                importance: 0.15,
                confidence: 0.20,
                occurred_at: "2026-01-01T10:00:00".into(),
            })
            .await
            .unwrap();

        let report = maint
            .consolidate_and_decay("2026-12-01T19:00:00", ConsolidationPolicy::default())
            .await
            .unwrap();
        assert_eq!(report.deduplicated, 1);
        assert_eq!(report.decayed, 1);
        assert_eq!(report.pruned, 1);
        assert_eq!(report.remaining, 1);

        // Verify FTS5 index stayed in sync: core memory found, pruned memory absent.
        let mut check = SqliteConnectOptions::new().filename(&path).connect().await.unwrap();
        let hits = search(&mut check, "Katana", EpisodeScope::default(), 5)
            .await
            .unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].episode.importance, 0.9);
        let gone = search(&mut check, "chatter", EpisodeScope::default(), 5)
            .await
            .unwrap();
        assert!(gone.is_empty());
    }
}
