use sqlx::sqlite::SqliteConnectOptions;
use sqlx::{ConnectOptions, Connection};
use yuna_memory::transcript::{LegacyTranscript, TranscriptWriter};

#[tokio::test]
async fn transcript_filters_sessions_and_returns_newest_rows_first() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("memory.db");
    let mut db = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, timestamp TEXT);
         INSERT INTO messages VALUES
            (1, 'alpha', 'user', 'first', '2026-11-30T01:03:00'),
            (2, 'beta', 'assistant', 'private', '2026-11-30T01:02:00'),
            (3, 'alpha', 'assistant', 'last', 'legacy timestamp'),
            (4, NULL, 'user', 'unknown session', '2026-11-30T01:00:00');",
    )
    .execute(&mut db)
    .await
    .unwrap();
    db.close().await.unwrap();
    let before = std::fs::read(&path).unwrap();
    let transcript = LegacyTranscript::open(&path).await.unwrap();
    let messages = transcript.get_recent("alpha", 2).await.unwrap();
    assert_eq!(
        messages
            .iter()
            .map(|message| message.id)
            .collect::<Vec<_>>(),
        [3, 1]
    );
    assert_eq!(messages[0].role, "assistant");
    assert_eq!(messages[0].content, "last");
    assert_eq!(messages[0].timestamp, "legacy timestamp");
    assert_eq!(transcript.get_recent("beta", 1).await.unwrap()[0].id, 2);
    assert!(
        transcript
            .get_recent("default", 5)
            .await
            .unwrap()
            .is_empty()
    );
    assert!(
        transcript
            .get_recent("alpha's other session", 128)
            .await
            .unwrap()
            .is_empty()
    );
    assert!(transcript.get_recent("alpha", 0).await.unwrap().is_empty());
    transcript.close().await;
    assert_eq!(std::fs::read(path).unwrap(), before);
}

#[tokio::test]
async fn pre_session_schema_is_compatible_only_for_the_default_session() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("pre-session.db");
    let mut db = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT, content TEXT, timestamp TEXT);
         INSERT INTO messages VALUES (11, 'user', 'old row', '2026-11-30');",
    )
    .execute(&mut db)
    .await
    .unwrap();
    let transcript = LegacyTranscript::open(&path).await.unwrap();
    assert_eq!(
        transcript.get_recent("default", 5).await.unwrap()[0].content,
        "old row"
    );
    assert!(transcript.get_recent("other", 5).await.unwrap().is_empty());
    transcript.close().await;
    let original = std::fs::read(&path).unwrap();
    assert!(TranscriptWriter::open(&path).await.is_err());
    assert_eq!(std::fs::read(&path).unwrap(), original);
}

#[tokio::test]
async fn transcript_writer_preserves_existing_rows_and_commits_complete_exchanges() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("memory.db");
    assert!(TranscriptWriter::open(&path).await.is_err());
    assert!(!path.exists());
    let mut connection = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql(
        "PRAGMA journal_mode = WAL;
         CREATE TABLE messages (
            id INTEGER PRIMARY KEY,
            session_id VARCHAR(128) NOT NULL,
            role VARCHAR(20) NOT NULL,
            content TEXT NOT NULL CHECK (role <> 'assistant' OR content <> 'fixture reject'),
            timestamp VARCHAR NOT NULL
         );
         INSERT INTO messages VALUES (9, 'sample', 'assistant', 'old reply', 'legacy timestamp');",
    )
    .execute(&mut connection)
    .await
    .unwrap();
    connection.close().await.unwrap();

    let writer = TranscriptWriter::open(&path).await.unwrap();
    assert!(
        writer
            .append_exchange("sample", "lost prompt", "fixture reject")
            .await
            .is_err()
    );
    writer
        .append_exchange("sample", "Chào", "Tớ đây")
        .await
        .unwrap();
    writer
        .append_exchange("separate", "Other session", "Other reply")
        .await
        .unwrap();
    writer.close().await;

    let reader = LegacyTranscript::open(&path).await.unwrap();
    let rows = reader.get_recent("sample", 10).await.unwrap();
    assert_eq!(rows.len(), 3);
    assert_eq!(
        (rows[0].id, rows[0].role.as_str(), rows[0].content.as_str()),
        (11, "assistant", "Tớ đây")
    );
    assert_eq!(
        (rows[1].id, rows[1].role.as_str(), rows[1].content.as_str()),
        (10, "user", "Chào")
    );
    assert_eq!(rows[0].timestamp, rows[1].timestamp);
    assert_eq!(rows[0].timestamp.len(), 19);
    assert_eq!(rows[0].timestamp.as_bytes()[10], b'T');
    assert_eq!(rows[2].id, 9);
    assert_eq!(rows[2].timestamp, "legacy timestamp");
    assert_eq!(reader.get_recent("separate", 10).await.unwrap().len(), 2);
    reader.close().await;
}
