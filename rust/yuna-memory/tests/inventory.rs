use sqlx::ConnectOptions;
use sqlx::sqlite::{SqliteConnectOptions, SqliteJournalMode};

#[tokio::test]
async fn inspect_reads_committed_wal_snapshot_and_counts_logical_tables() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("legacy # memory.db");
    let mut writer = SqliteConnectOptions::new()
        .filename(&path)
        .journal_mode(SqliteJournalMode::Wal)
        .foreign_keys(false)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql(
        r#"PRAGMA application_id = 448;
           PRAGMA user_version = 7;
           CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT);
           INSERT INTO messages (content) VALUES ('synthetic-message');
           CREATE TABLE "future""entries" (message_id INTEGER REFERENCES messages(id));
           INSERT INTO "future""entries" VALUES (42);
           CREATE VIRTUAL TABLE search USING fts5(content);
           INSERT INTO search VALUES ('synthetic-search-entry');
           CREATE VIEW transcript AS SELECT * FROM messages;
           BEGIN;
           INSERT INTO messages (content) VALUES ('uncommitted');"#,
    )
    .execute(&mut writer)
    .await
    .unwrap();

    let report = yuna_memory::inspect(&path).await.unwrap();
    assert_eq!(report.application_id, 448);
    assert_eq!(report.user_version, 7);
    assert_eq!(report.journal_mode, "wal");
    assert!(report.integrity_ok);
    assert_eq!(report.foreign_key_violations, 1);
    assert_eq!(report.object_counts["view"], 1);
    assert_eq!(
        report.table_rows,
        [
            ("future\"entries".into(), 1),
            ("messages".into(), 1),
            ("search".into(), 1)
        ]
        .into()
    );
    let json = serde_json::to_string(&report).unwrap();
    assert!(!json.contains("synthetic"));
    assert!(!json.contains("uncommitted"));
    sqlx::query("ROLLBACK").execute(&mut writer).await.unwrap();
}

#[tokio::test]
async fn missing_database_is_not_created() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("missing.db");
    assert!(yuna_memory::inspect(&path).await.is_err());
    assert!(!path.exists());
}
