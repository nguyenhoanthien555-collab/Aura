use std::borrow::Cow;

use sqlx::migrate::{MigrateError, Migration, MigrationType, Migrator};
use sqlx::sqlite::SqliteRow;
use sqlx::{Row, SqliteConnection};

/// Run the additive index migration with SQLx's schema ledger.
/// Callers must hold exclusive ownership of the database copy.
pub async fn migrate_search(copy: &mut SqliteConnection) -> Result<(), MigrateError> {
    let migrations = Migrator {
        migrations: Cow::Owned(vec![Migration::new(
            1,
            "episodic FTS5 index".into(),
            MigrationType::Simple,
            include_str!("../migrations/0001_episode_search.sql").into(),
            false,
        )]),
        ..Migrator::DEFAULT
    };
    migrations.run_direct(copy).await
}

#[derive(Debug, PartialEq)]
pub struct EpisodeMatch {
    pub id: i64,
    pub content: String,
    pub category: String,
    pub source: String,
    pub importance: f64,
    pub confidence: f64,
    pub occurred_at: String,
    pub bm25: f64,
}

/// Retrieve a bounded FTS5 ranking and its existing episode provenance.
/// Whitespace-delimited input is matched as literal terms, joined with OR.
pub async fn search(
    connection: &mut SqliteConnection,
    query: &str,
    category: Option<&str>,
    limit: u32,
) -> Result<Vec<EpisodeMatch>, sqlx::Error> {
    let terms: Vec<String> = query
        .split(|character: char| character.is_whitespace() || character.is_control())
        .filter(|term| term.chars().any(char::is_alphanumeric))
        .take(24)
        .map(|term| {
            let bounded: String = term.chars().take(80).collect();
            format!("\"{}\"", bounded.replace('"', "\"\""))
        })
        .collect();
    if terms.is_empty() || limit == 0 {
        return Ok(Vec::new());
    }
    sqlx::query(
        "SELECT e.id, e.content, e.category, e.source, e.importance,
                e.confidence, e.occurred_at, bm25(yuna_episode_search) AS relevance
         FROM yuna_episode_search
         JOIN episodic_memories AS e ON e.id = yuna_episode_search.rowid
         WHERE yuna_episode_search MATCH ? AND (? IS NULL OR e.category = ?)
         ORDER BY relevance, e.occurred_at DESC, e.id DESC
         LIMIT ?",
    )
    .bind(terms.join(" OR "))
    .bind(category)
    .bind(category)
    .bind(limit.min(100))
    .try_map(|row: SqliteRow| {
        Ok(EpisodeMatch {
            id: row.try_get("id")?,
            content: row.try_get("content")?,
            category: row.try_get("category")?,
            source: row.try_get("source")?,
            importance: row.try_get("importance")?,
            confidence: row.try_get("confidence")?,
            occurred_at: row.try_get("occurred_at")?,
            bm25: row.try_get("relevance")?,
        })
    })
    .fetch_all(connection)
    .await
}
