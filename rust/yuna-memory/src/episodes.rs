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
pub struct Episode {
    pub id: i64,
    pub content: String,
    pub category: String,
    pub source: String,
    pub importance: f64,
    pub confidence: f64,
    pub occurred_at: String,
    pub created_at: String,
}

#[derive(Debug, PartialEq)]
pub struct EpisodeMatch {
    pub episode: Episode,
    pub bm25: f64,
}

impl Episode {
    pub(crate) fn from_row(row: &SqliteRow) -> Result<Self, sqlx::Error> {
        Ok(Self {
            id: row.try_get("id")?,
            content: row.try_get("content")?,
            category: row.try_get("category")?,
            source: row.try_get("source")?,
            importance: row.try_get("importance")?,
            confidence: row.try_get("confidence")?,
            occurred_at: row.try_get("occurred_at")?,
            created_at: row.try_get("created_at")?,
        })
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct EpisodeScope<'a> {
    pub category: Option<&'a str>,
    /// ISO timestamp in the database's application time zone.
    pub as_of: Option<&'a str>,
    /// Optional bound inherited from the active Python retrieval configuration.
    pub candidate_limit: Option<u32>,
}

pub(crate) const EPISODE_COLUMNS: &str = "e.id, e.content, e.category, e.source, e.importance, e.confidence, e.occurred_at, e.created_at";

pub(crate) const EPISODE_SCOPE: &str = "(? IS NULL OR e.category = ?) AND (
        ? IS NULL OR e.category = 'plan' OR julianday(trim(e.occurred_at)) IS NULL
        OR julianday(trim(e.occurred_at)) <= julianday(?)
    )";

/// Retrieve a bounded FTS5 ranking and its existing episode provenance.
/// Whitespace-delimited input is matched as literal terms, joined with OR.
pub async fn search(
    connection: &mut SqliteConnection,
    query: &str,
    scope: EpisodeScope<'_>,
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
    let statement = format!(
        "SELECT {EPISODE_COLUMNS}, bm25(yuna_episode_search) AS relevance
         FROM main.yuna_episode_search
         JOIN main.episodic_memories AS e ON e.id = yuna_episode_search.rowid
         WHERE yuna_episode_search MATCH ? AND {EPISODE_SCOPE}
           AND (? IS NULL OR e.id IN (
               SELECT id FROM main.episodic_memories
               ORDER BY occurred_at DESC, id DESC LIMIT coalesce(?, -1)
           ))
         ORDER BY relevance, e.occurred_at DESC, e.id DESC
         LIMIT ?",
    );
    sqlx::query(&statement)
        .bind(terms.join(" OR "))
        .bind(scope.category)
        .bind(scope.category)
        .bind(scope.as_of)
        .bind(scope.as_of)
        .bind(scope.candidate_limit)
        .bind(scope.candidate_limit)
        .bind(limit.min(100))
        .try_map(|row: SqliteRow| {
            Ok(EpisodeMatch {
                episode: Episode::from_row(&row)?,
                bm25: row.try_get("relevance")?,
            })
        })
        .fetch_all(connection)
        .await
}
