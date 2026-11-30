use sqlx::sqlite::SqliteConnectOptions;
use sqlx::{ConnectOptions, Connection};
use yuna_memory::transcript::LegacyTranscript;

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
}
