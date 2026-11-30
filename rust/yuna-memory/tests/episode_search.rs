use sqlx::{Connection, SqliteConnection};
use yuna_memory::episodes::{EpisodeScope, migrate_search, search};

#[tokio::test]
async fn migration_preserves_episodes_and_search_tracks_legacy_writes() {
    let mut db = SqliteConnection::connect("sqlite::memory:").await.unwrap();
    sqlx::raw_sql(
        "PRAGMA user_version=114;
         CREATE TABLE episodic_memories (
             id INTEGER PRIMARY KEY, content TEXT NOT NULL, category TEXT NOT NULL,
             source TEXT NOT NULL, importance REAL NOT NULL, confidence REAL NOT NULL,
             occurred_at TEXT NOT NULL, created_at TEXT NOT NULL
         );
         INSERT INTO episodic_memories VALUES
           (2, 'Học viết Rust', 'project', 'user', 0.8, 0.9, '2026-11-28', '2026-11-29'),
           (11, 'Học viết Rust', 'journal', 'inferred', 0.4, 0.7, '2026-11-30', '2026-11-30');",
    )
    .execute(&mut db)
    .await
    .unwrap();

    type LegacyEpisode = (i64, String, String, String, f64, f64, String, String);
    let before: Vec<LegacyEpisode> = sqlx::query_as("SELECT * FROM episodic_memories ORDER BY id")
        .fetch_all(&mut db)
        .await
        .unwrap();
    migrate_search(&mut db).await.unwrap();
    migrate_search(&mut db).await.unwrap();
    let after: Vec<_> = sqlx::query_as("SELECT * FROM episodic_memories ORDER BY id")
        .fetch_all(&mut db)
        .await
        .unwrap();
    assert_eq!(before, after);
    let version: i64 = sqlx::query_scalar("PRAGMA user_version")
        .fetch_one(&mut db)
        .await
        .unwrap();
    assert_eq!(version, 114);

    let all = search(&mut db, "hoc", EpisodeScope::default(), 100)
        .await
        .unwrap();
    assert_eq!(
        all.iter().map(|row| row.episode.id).collect::<Vec<_>>(),
        [11, 2]
    );
    let project = search(
        &mut db,
        "\"hoc\"\0 viết",
        EpisodeScope {
            category: Some("project"),
            ..EpisodeScope::default()
        },
        1,
    )
    .await
    .unwrap();
    assert_eq!(project[0].episode.id, 2);
    assert_eq!(project[0].episode.source, "user");
    assert_eq!(project[0].episode.importance, 0.8);
    assert_eq!(project[0].episode.confidence, 0.9);
    assert_eq!(project[0].episode.occurred_at, "2026-11-28");
    assert!(
        search(&mut db, "\" - *", EpisodeScope::default(), 10)
            .await
            .unwrap()
            .is_empty()
    );
    assert!(
        search(&mut db, "Rust", EpisodeScope::default(), 0)
            .await
            .unwrap()
            .is_empty()
    );

    sqlx::raw_sql(
        "INSERT INTO episodic_memories VALUES
             (13, 'hiking', 'journal', 'machine', 0.5, 0.6, '2026-11-10', '2026-11-11');
         UPDATE episodic_memories SET content = 'sea kayak', rowid = 12 WHERE id = 11;
         DELETE FROM episodic_memories WHERE id = 2;",
    )
    .execute(&mut db)
    .await
    .unwrap();

    assert!(
        search(&mut db, "Rust", EpisodeScope::default(), 10)
            .await
            .unwrap()
            .is_empty()
    );
    assert_eq!(
        search(&mut db, "kayak", EpisodeScope::default(), 10)
            .await
            .unwrap()[0]
            .episode
            .id,
        12
    );
    assert_eq!(
        search(&mut db, "hiking", EpisodeScope::default(), 10)
            .await
            .unwrap()[0]
            .episode
            .source,
        "machine"
    );
    sqlx::query(
        "INSERT INTO yuna_episode_search(yuna_episode_search, rank) VALUES ('integrity-check', 1)",
    )
    .execute(&mut db)
    .await
    .unwrap();
}

#[tokio::test]
async fn incompatible_legacy_schema_rolls_back_index_and_triggers() {
    let mut db = SqliteConnection::connect("sqlite::memory:").await.unwrap();
    sqlx::raw_sql(
        "CREATE TABLE episodic_memories (id INTEGER PRIMARY KEY, original TEXT);
         INSERT INTO episodic_memories VALUES (3, 'preserved');",
    )
    .execute(&mut db)
    .await
    .unwrap();

    assert!(migrate_search(&mut db).await.is_err());
    let index_objects: i64 = sqlx::query_scalar(
        "SELECT count(*) FROM sqlite_schema WHERE name GLOB 'yuna_episode_search*'",
    )
    .fetch_one(&mut db)
    .await
    .unwrap();
    assert_eq!(index_objects, 0);
    let content: String = sqlx::query_scalar("SELECT original FROM episodic_memories WHERE id = 3")
        .fetch_one(&mut db)
        .await
        .unwrap();
    assert_eq!(content, "preserved");
}
