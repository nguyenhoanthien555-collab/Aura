pub mod consolidation;
pub mod core_blocks;
pub mod diary;
pub mod episodes;
pub mod graph;
pub mod hybrid;
pub mod manager;
pub mod transcript;

#[cfg(feature = "python")]
mod python;

pub use manager::{
    ConversationTurn, EpisodeRecord, MemoryContextPacket, MemoryManager, MemoryManagerError,
    MemoryStats, SessionSummary, WorkingEntry, WorkingSnapshot,
};

use std::collections::BTreeMap;
use std::path::Path;
use std::time::Duration;

use serde::Serialize;
use sqlx::sqlite::{
    SqliteConnectOptions, SqliteJournalMode, SqlitePoolOptions, SqliteSynchronous,
};
use sqlx::{ConnectOptions, Connection, SqlitePool};

fn read_only_options(path: &Path) -> SqliteConnectOptions {
    SqliteConnectOptions::new()
        .filename(path)
        .read_only(true)
        .pragma("query_only", "ON")
        .pragma("trusted_schema", "OFF")
        .busy_timeout(Duration::from_secs(2))
}

pub(crate) async fn open_rw_pool(
    path: &Path,
    create_if_missing: bool,
    max_connections: u32,
) -> Result<SqlitePool, sqlx::Error> {
    SqlitePoolOptions::new()
        .max_connections(max_connections)
        .connect_with(
            SqliteConnectOptions::new()
                .filename(path)
                .create_if_missing(create_if_missing)
                .journal_mode(SqliteJournalMode::Wal)
                .foreign_keys(true)
                .pragma("trusted_schema", "OFF")
                .synchronous(SqliteSynchronous::Normal)
                .busy_timeout(Duration::from_secs(5)),
        )
        .await
}

#[derive(Debug, Serialize)]
pub struct MemoryInventory {
    pub application_id: i64,
    pub user_version: i64,
    pub journal_mode: String,
    pub integrity_ok: bool,
    pub foreign_key_violations: i64,
    pub object_counts: BTreeMap<String, i64>,
    pub table_rows: BTreeMap<String, i64>,
}

/// Inspect one consistent snapshot of an existing database with a read-only
/// connection. The report contains schema names and counts only.
pub async fn inspect(path: &Path) -> Result<MemoryInventory, sqlx::Error> {
    let mut connection = read_only_options(path).connect().await?;
    let mut snapshot = connection.begin().await?;

    let application_id = sqlx::query_scalar("PRAGMA main.application_id")
        .fetch_one(&mut *snapshot)
        .await?;
    let user_version = sqlx::query_scalar("PRAGMA main.user_version")
        .fetch_one(&mut *snapshot)
        .await?;
    let journal_mode = sqlx::query_scalar("PRAGMA main.journal_mode")
        .fetch_one(&mut *snapshot)
        .await?;
    let integrity: String = sqlx::query_scalar("PRAGMA main.integrity_check(1)")
        .fetch_one(&mut *snapshot)
        .await?;
    let foreign_key_violations =
        sqlx::query_scalar("SELECT count(*) FROM pragma_foreign_key_check")
            .fetch_one(&mut *snapshot)
            .await?;
    let object_counts =
        sqlx::query_as("SELECT type, count(*) FROM main.sqlite_schema GROUP BY type")
            .fetch_all(&mut *snapshot)
            .await?
            .into_iter()
            .collect();
    let table_names: Vec<String> = sqlx::query_scalar(
        "SELECT name FROM pragma_table_list
         WHERE schema = 'main' AND type IN ('table', 'virtual') AND name NOT GLOB 'sqlite_*'",
    )
    .fetch_all(&mut *snapshot)
    .await?;

    let mut table_rows = BTreeMap::new();
    for table in table_names {
        let identifier = table.replace('"', "\"\"");
        let statement = format!("SELECT count(*) FROM main.\"{identifier}\"");
        let rows = sqlx::query_scalar(&statement)
            .fetch_one(&mut *snapshot)
            .await?;
        table_rows.insert(table, rows);
    }

    snapshot.commit().await?;
    connection.close().await?;
    Ok(MemoryInventory {
        application_id,
        user_version,
        journal_mode,
        integrity_ok: integrity == "ok",
        foreign_key_violations,
        object_counts,
        table_rows,
    })
}
