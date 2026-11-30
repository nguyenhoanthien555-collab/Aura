use sqlx::{Connection, SqliteConnection};
use yuna_memory::episodes::{EpisodeScope, migrate_search};
use yuna_memory::hybrid::{QueryEmbedding, search};

async fn fixture() -> SqliteConnection {
    let mut db = SqliteConnection::connect("sqlite::memory:").await.unwrap();
    sqlx::raw_sql(
        "CREATE TABLE episodic_memories (
             id INTEGER PRIMARY KEY, content TEXT NOT NULL, category TEXT NOT NULL,
             source TEXT NOT NULL, importance REAL NOT NULL, confidence REAL NOT NULL,
             occurred_at TEXT NOT NULL, created_at TEXT NOT NULL
         );
         INSERT INTO episodic_memories VALUES
            (1, 'rust async programming', 'project', 'user', 0.9, 0.95, '2026-11-28', '2026-11-29'),
            (2, 'rust color sample', 'project', 'inferred', 0.3, 0.5, '2026-11-27', '2026-11-29'),
            (3, 'tokio runtime', 'project', 'machine', 0.6, 0.7, '2026-11-26', '2026-11-27'),
            (4, 'rust private note', 'journal', 'user', 0.9, 0.9, '2026-11-28', '2026-11-29'),
            (5, 'rust future event', 'project', 'user', 0.9, 0.9, '2026-12-01', '2026-11-29'),
            (6, 'rust future plan', 'plan', 'user', 0.8, 0.9, '2026-12-01', '2026-11-29'),
            (7, 'stale space', 'project', 'user', 0.5, 0.5, '2026-11-28', '2026-11-29'),
            (8, 'invalid vector', 'project', 'user', 0.6, 0.6, '2026-11-28', '2026-11-29'),
            (9, 'wrong dimension', 'project', 'user', 0.6, 0.6, '2026-11-28', '2026-11-29');
         CREATE TABLE semantic_vectors (
             memory_id INTEGER NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
             version TEXT NOT NULL, dimensions INTEGER NOT NULL, vector BLOB NOT NULL
         );
         INSERT INTO semantic_vectors VALUES
            (1, 'fixture', 'two', '1', 2, x'0000803f00000000'),
            (2, 'fixture', 'two', '1', 2, x'000000000000803f'),
            (3, 'fixture', 'two', '1', 2, x'0000803f0000803e'),
            (4, 'fixture', 'two', '1', 2, x'0000803f00000000'),
            (5, 'fixture', 'two', '1', 2, x'0000803f00000000'),
            (6, 'fixture', 'two', '1', 2, x'0000803f00000000'),
            (7, 'fixture', 'two', '0', 2, x'0000803f00000000'),
            (8, 'fixture', 'two', '1', 2, x'0000c07f00000000'),
            (9, 'fixture', 'two', '1', 3, x'0000803f00000000'),
            (99, 'fixture', 'two', '1', 2, x'0000803f00000000');",
    )
    .execute(&mut db)
    .await
    .unwrap();
    migrate_search(&mut db).await.unwrap();
    db
}

const EMBEDDING: QueryEmbedding<'static> = QueryEmbedding {
    provider: "fixture",
    model: "two",
    version: "1",
    vector: &[1.0, 0.0],
    min_similarity: 0.05,
};
const PROJECTS: EpisodeScope<'static> = EpisodeScope {
    category: Some("project"),
    as_of: Some("2026-11-30T12:00:00"),
    candidate_limit: None,
};

#[tokio::test]
async fn hybrid_preserves_provenance_scope_and_live_vector_join() {
    let mut db = fixture().await;
    let hits = search(&mut db, "rust", Some(EMBEDDING), PROJECTS, 0.5, 10)
        .await
        .unwrap();
    assert_eq!(
        hits.iter().map(|hit| hit.episode.id).collect::<Vec<_>>(),
        [1, 3, 2]
    );
    assert_eq!(hits[0].episode.source, "user");
    assert_eq!(hits[0].episode.created_at, "2026-11-29");
    assert!(hits[0].bm25.is_some());
    assert_eq!(hits[0].cosine, Some(1.0));
    assert!(hits[1].bm25.is_none());
    assert!(hits[1].cosine.unwrap() > 0.9);
    assert_eq!(hits[2].episode.source, "inferred");
    assert!(hits[2].cosine.is_none());

    let plans = search(
        &mut db,
        "rust",
        Some(EMBEDDING),
        EpisodeScope {
            category: Some("plan"),
            ..PROJECTS
        },
        0.5,
        1,
    )
    .await
    .unwrap();
    assert_eq!(plans[0].episode.id, 6);

    sqlx::query("DELETE FROM episodic_memories WHERE id = 1")
        .execute(&mut db)
        .await
        .unwrap();
    let hits = search(&mut db, "rust", Some(EMBEDDING), PROJECTS, 0.5, 10)
        .await
        .unwrap();
    assert!(hits.iter().all(|hit| hit.episode.id != 1));
}

#[tokio::test]
async fn embedding_absence_or_invalid_vector_preserves_lexical_order() {
    let mut db = fixture().await;
    let expected = search(&mut db, "rust", None, PROJECTS, 0.5, 2)
        .await
        .unwrap();
    let invalid = QueryEmbedding {
        vector: &[f32::NAN, 0.0],
        ..EMBEDDING
    };
    assert_eq!(
        search(&mut db, "rust", Some(invalid), PROJECTS, 1.0, 2)
            .await
            .unwrap(),
        expected
    );
    assert_eq!(
        search(
            &mut db,
            "rust",
            Some(QueryEmbedding {
                model: "stale",
                ..EMBEDDING
            }),
            PROJECTS,
            1.0,
            2
        )
        .await
        .unwrap(),
        expected
    );
}

#[tokio::test]
#[ignore = "manual release benchmark for local SQLite retrieval"]
async fn benchmark_hybrid_snapshot() {
    use std::time::Instant;

    let mut db = fixture().await;
    sqlx::raw_sql(
        "WITH RECURSIVE fixture(id) AS (VALUES(100) UNION ALL SELECT id + 1 FROM fixture WHERE id < 492)
         INSERT INTO episodic_memories
         SELECT id, 'filler entry ' || id, 'project', 'machine', 0.1, 0.1, '2026-11-01', '2026-11-02'
         FROM fixture;
         INSERT INTO semantic_vectors
         SELECT id, 'fixture', 'two', '1', 2, x'000000000000803f'
         FROM episodic_memories WHERE id >= 100;",
    )
    .execute(&mut db)
    .await
    .unwrap();

    for (path, embedding, expected) in [
        ("lexical", None, vec![1, 2]),
        ("hybrid", Some(EMBEDDING), vec![1, 3, 2]),
    ] {
        let mut samples = Vec::new();
        for iteration in 0..130 {
            let start = Instant::now();
            let hits = search(&mut db, "rust", embedding, PROJECTS, 0.5, 10)
                .await
                .unwrap();
            let elapsed = start.elapsed().as_secs_f64() * 1000.0;
            assert_eq!(
                hits.iter().map(|hit| hit.episode.id).collect::<Vec<_>>(),
                expected
            );
            if iteration >= 10 {
                samples.push(elapsed);
            }
        }
        samples.sort_by(f64::total_cmp);
        println!(
            "{{\"mode\":\"{path}\",\"samples\":{},\"median_ms\":{:.3},\"p95_ms\":{:.3}}}",
            samples.len(),
            (samples[59] + samples[60]) / 2.0,
            samples[113],
        );
    }
}

#[tokio::test]
#[ignore = "manual release benchmark for hybrid retrieval with long episodes"]
async fn benchmark_hybrid_long_episodes() {
    use std::time::Instant;

    let mut db = fixture().await;
    sqlx::raw_sql(
        "WITH RECURSIVE fixture(id) AS (VALUES(100) UNION ALL SELECT id + 1 FROM fixture WHERE id < 492)
         INSERT INTO episodic_memories
         SELECT id, replace(hex(zeroblob(4096)), '0', 'x'), 'project', 'machine',
                0.1, 0.1, '2026-11-01', '2026-11-02'
         FROM fixture;
         INSERT INTO semantic_vectors
         SELECT id, 'fixture', 'two', '1', 2, x'0000803f00000000'
         FROM episodic_memories WHERE id >= 100;",
    )
    .execute(&mut db)
    .await
    .unwrap();

    let mut samples = Vec::new();
    for iteration in 0..130 {
        let start = Instant::now();
        let hits = search(&mut db, "absent", Some(EMBEDDING), PROJECTS, 0.5, 10)
            .await
            .unwrap();
        let elapsed = start.elapsed().as_secs_f64() * 1000.0;
        assert_eq!(
            hits.iter().map(|hit| hit.episode.id).collect::<Vec<_>>(),
            (483..=492).rev().collect::<Vec<_>>()
        );
        assert!(hits.iter().all(|hit| hit.episode.content.len() == 8192));
        if iteration >= 10 {
            samples.push(elapsed);
        }
    }
    samples.sort_by(f64::total_cmp);
    println!(
        "{{\"samples\":{},\"median_ms\":{:.3},\"p95_ms\":{:.3}}}",
        samples.len(),
        (samples[59] + samples[60]) / 2.0,
        samples[113],
    );
}
