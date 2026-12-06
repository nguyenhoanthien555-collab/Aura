use sqlx::{ConnectOptions, Connection, Row, sqlite::SqliteConnectOptions};
use yuna_memory::core_blocks::{
    CORE_ACTIVE_PROJECTS, CORE_RUNNING_JOKES, CORE_SELF_BELIEFS, CORE_USER_HOAN_THIEN,
    CoreMemoryError, CoreMemoryStore, SecretKind, SecretSanitizer,
};
use yuna_memory::diary::{DiaryEntryInput, DiaryError, DiaryStore, GoalSeedInput, GoalSeedStatus};
use yuna_memory::graph::{GraphError, TemporalGraphStore, UpsertRelationInput, migrate_graph};

#[tokio::test]
async fn bi_temporal_graph_migrates_legacy_db_without_touching_user_version() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("legacy_aura.db");

    // Simulate a legacy Python `data/aura.db` schema with `uq_entity_relation`
    let mut conn = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql(
        "PRAGMA user_version = 77;
         CREATE TABLE entity_nodes (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             name VARCHAR(128) NOT NULL UNIQUE,
             entity_type VARCHAR(32) NOT NULL DEFAULT 'CONCEPT',
             description TEXT NOT NULL DEFAULT '',
             properties_json TEXT NOT NULL DEFAULT '{}',
             created_at TEXT NOT NULL,
             updated_at TEXT NOT NULL
         );
         CREATE TABLE entity_relations (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             source_id INTEGER NOT NULL REFERENCES entity_nodes(id) ON DELETE CASCADE,
             relation VARCHAR(64) NOT NULL,
             target_id INTEGER NOT NULL REFERENCES entity_nodes(id) ON DELETE CASCADE,
             confidence REAL NOT NULL DEFAULT 1.0,
             source VARCHAR(32) NOT NULL DEFAULT 'user',
             created_at TEXT NOT NULL,
             CONSTRAINT uq_entity_relation UNIQUE (source_id, relation, target_id)
         );
         INSERT INTO entity_nodes VALUES
            (1, 'Hoan Thien', 'PERSON', 'Creator', '{}', '2026-10-01T08:00:00', '2026-10-01T08:00:00'),
            (2, 'Bac Xiu', 'DRINK', '', '{}', '2026-10-01T08:00:00', '2026-10-01T08:00:00');
         INSERT INTO entity_relations (id, source_id, relation, target_id, confidence, source, created_at)
         VALUES (10, 1, 'LIKES', 2, 0.9, 'user', '2026-10-01T08:00:00');",
    )
    .execute(&mut conn)
    .await
    .unwrap();

    // Idempotent migration twice
    migrate_graph(&mut conn).await.unwrap();
    migrate_graph(&mut conn).await.unwrap();

    let user_version: i64 = sqlx::query_scalar("PRAGMA user_version")
        .fetch_one(&mut conn)
        .await
        .unwrap();
    assert_eq!(user_version, 77);
    conn.close().await.unwrap();

    let store = TemporalGraphStore::open(&path).await.unwrap();
    let initial = store
        .query_active_subgraph(&["hoan thien"], 10)
        .await
        .unwrap();
    assert_eq!(initial.len(), 1);
    assert_eq!(initial[0].target, "Bac Xiu");

    // Supersede preference non-destructively
    let updated = store
        .upsert_temporal_relation(UpsertRelationInput {
            source_name: "Hoan Thien",
            relation: "likes",
            target_name: "Matcha Latte",
            confidence: 0.98,
            source: "reflection",
            valid_from: "2026-12-06T12:00:00",
            evidence_episode_id: Some(42),
            supersede_contradictions: true,
        })
        .await
        .unwrap();
    assert!(updated.created_new);
    assert_eq!(updated.invalidated_ids, vec![10]);
    assert_eq!(updated.relation.supersedes_id, Some(10));
    assert_eq!(updated.relation.evidence_episode_id, Some(42));

    // Active subgraph now shows only Matcha Latte
    let active = store
        .query_active_subgraph(&["Hoan Thien"], 10)
        .await
        .unwrap();
    assert_eq!(active.len(), 1);
    assert_eq!(active[0].target, "Matcha Latte");

    // Point-in-time historical query before 2026-12-06T12:00:00 returns Bac Xiu
    let past = store
        .query_subgraph_at(&["Hoan Thien"], "2026-11-15T10:00:00", 10)
        .await
        .unwrap();
    assert_eq!(past.len(), 1);
    assert_eq!(past[0].target, "Bac Xiu");

    // Point-in-time at 2026-12-06T12:00:00 returns Matcha Latte
    let present = store
        .query_subgraph_at(&["Hoan Thien"], "2026-12-06T12:00:00", 10)
        .await
        .unwrap();
    assert_eq!(present.len(), 1);
    assert_eq!(present[0].target, "Matcha Latte");

    // Re-asserting previously closed Bac Xiu even on legacy uq_entity_relation DB succeeds without crash
    let reasserted = store
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Hoan Thien",
            "LIKES",
            "Bac Xiu",
            "2026-12-07T09:00:00",
        ))
        .await
        .unwrap();
    assert_eq!(reasserted.relation.target_name, "Bac Xiu");
    let active_after = store
        .query_active_subgraph(&["Hoan Thien"], 10)
        .await
        .unwrap();
    assert_eq!(active_after.len(), 1);
    assert_eq!(active_after[0].target, "Bac Xiu");
}

#[tokio::test]
async fn fresh_bitemporal_graph_preserves_full_history_and_blocks_secrets() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("fresh_graph.db");
    let store = TemporalGraphStore::open(&path).await.unwrap();

    store
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Hoan Thien",
            "LIVES_IN",
            "Da Nang",
            "2025-01-01T00:00:00",
        ))
        .await
        .unwrap();
    store
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Hoan Thien",
            "LIVES_IN",
            "Ho Chi Minh City",
            "2026-01-01T00:00:00",
        ))
        .await
        .unwrap();
    store
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Hoan Thien",
            "LIVES_IN",
            "Da Nang",
            "2026-06-01T00:00:00",
        ))
        .await
        .unwrap();

    let history = store
        .get_relation_history("Hoan Thien", "LIVES_IN")
        .await
        .unwrap();
    assert_eq!(history.len(), 3);
    assert_eq!(history[0].target_name, "Da Nang");
    assert_eq!(history[0].valid_to.as_deref(), Some("2026-01-01T00:00:00"));
    assert_eq!(history[1].target_name, "Ho Chi Minh City");
    assert_eq!(history[1].valid_to.as_deref(), Some("2026-06-01T00:00:00"));
    assert_eq!(history[2].target_name, "Da Nang");
    assert!(history[2].valid_to.is_none());

    // Bi-temporal query: fact valid at 2025-06-01 AND known at 2025-06-01 returns Da Nang
    let bt_past = store
        .query_bitemporal_subgraph(
            &["Hoan Thien"],
            "2025-06-01T00:00:00",
            "2025-06-01T00:00:00",
            10,
        )
        .await
        .unwrap();
    assert_eq!(bt_past.len(), 1);
    assert_eq!(bt_past[0].target, "Da Nang");

    // Explicit non-destructive invalidation closes the current edge
    let active_id = history[2].id;
    assert!(
        store
            .invalidate_relation(active_id, "2026-12-01T00:00:00")
            .await
            .unwrap()
    );
    assert!(
        store
            .query_active_subgraph(&["Hoan Thien"], 10)
            .await
            .unwrap()
            .is_empty()
    );

    let err = store
        .upsert_temporal_relation(UpsertRelationInput::new(
            "Hoan Thien",
            "USES",
            "sk-proj-secretkey123456789",
            "2026-12-06T10:00:00",
        ))
        .await
        .unwrap_err();
    assert!(matches!(err, GraphError::SecretRejected(_)));
}

#[tokio::test]
async fn core_memory_blocks_enforce_secrets_char_budgets_and_persistence() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("core_blocks.db");

    {
        let store = CoreMemoryStore::open(&path).await.unwrap();
        let blocks = store.list_blocks().await.unwrap();
        let labels: Vec<&str> = blocks.iter().map(|b| b.label.as_str()).collect();
        assert_eq!(
            labels,
            vec![
                CORE_ACTIVE_PROJECTS,
                CORE_RUNNING_JOKES,
                CORE_SELF_BELIEFS,
                CORE_USER_HOAN_THIEN,
            ]
        );

        let b1 = store
            .append(
                CORE_USER_HOAN_THIEN,
                "Thích cà phê bạc xỉu buổi sáng.",
                "2026-12-06T10:00:00",
            )
            .await
            .unwrap();
        assert_eq!(b1.char_count, "Thích cà phê bạc xỉu buổi sáng.".chars().count());

        let b2 = store
            .replace(
                CORE_USER_HOAN_THIEN,
                "cà phê bạc xỉu",
                "matcha đá",
                "2026-12-06T10:05:00",
            )
            .await
            .unwrap();
        assert_eq!(b2.content, "Thích matcha đá buổi sáng.");

        // Secret rejection across all required categories
        for bad in [
            "OpenAI key sk-proj-abcd1234567890efgh",
            "Google key AIzaSyDummyTestKey123456",
            "password: supersecretvalue",
            "mật khẩu là 12345678",
            "OTP là 482910",
            "card 4111 1111 1111 1111",
            "card 4532-0151-1283-0366",
        ] {
            let err = store
                .append(CORE_ACTIVE_PROJECTS, bad, "2026-12-06T10:10:00")
                .await
                .unwrap_err();
            assert!(
                matches!(err, CoreMemoryError::SecretRejected(_)),
                "expected SecretRejected for '{bad}', got {err:?}"
            );
        }

        // Benign text passes
        store
            .append(
                CORE_ACTIVE_PROJECTS,
                "Đang hoàn thiện YUNA v2.2 Rust-first (số hỗ trợ 0901234567).",
                "2026-12-06T10:12:00",
            )
            .await
            .unwrap();

        // Budget enforcement (UTF-8 char count, not bytes)
        store.set_budget(CORE_RUNNING_JOKES, 20).await.unwrap();
        let err = store
            .append(
                CORE_RUNNING_JOKES,
                "Đây là một câu đùa dài vượt quá hai mươi ký tự.",
                "2026-12-06T10:15:00",
            )
            .await
            .unwrap_err();
        assert!(matches!(err, CoreMemoryError::BudgetExceeded { .. }));
        store.close().await;
    }

    // Reopen and verify persistence across restart
    let reopened = CoreMemoryStore::open(&path).await.unwrap();
    let user_block = reopened
        .get_block(CORE_USER_HOAN_THIEN)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(user_block.content, "Thích matcha đá buổi sáng.");
    let prompt = reopened.render_for_prompt().await.unwrap();
    assert!(prompt.contains("<core_user_hoan_thien"));
    assert!(prompt.contains("Thích matcha đá buổi sáng."));
}

#[test]
fn secret_sanitizer_classifies_specific_kinds() {
    assert_eq!(
        SecretSanitizer::inspect("sk-live1234567890abcd")
            .unwrap_err()
            .kind,
        SecretKind::ApiKey
    );
    assert_eq!(
        SecretSanitizer::inspect("AIzaSyAbcDef123456")
            .unwrap_err()
            .kind,
        SecretKind::ApiKey
    );
    assert_eq!(
        SecretSanitizer::inspect("OTP: 918273").unwrap_err().kind,
        SecretKind::CredentialOrOtp
    );
    assert_eq!(
        SecretSanitizer::inspect("Visa 4111-1111-1111-1111")
            .unwrap_err()
            .kind,
        SecretKind::CreditCard
    );
    assert!(SecretSanitizer::inspect("password reset UI looks great").is_ok());
    assert!(SecretSanitizer::inspect("desk-12345678901234 is tidy").is_ok());
    let redacted = SecretSanitizer::redact("Use AIzaSyAbcDef123456 with 4111-1111-1111-1111");
    assert!(redacted.contains("[REDACTED_CREDENTIAL]"));
    assert!(redacted.contains("[REDACTED_CARD]"));
}

#[tokio::test]
async fn diary_store_synthesizes_idempotent_digest_and_goal_seeds() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("diary.db");
    let store = DiaryStore::open(&path).await.unwrap();

    let e1 = store
        .record_entry(DiaryEntryInput {
            entry_date: "2026-12-06",
            mood: "curious",
            title: "Rust migration check",
            reflection: "Today went well. Need to wire memory_edit_block into yuna-agent builtins.",
            highlights: &["All SQLx graph tests turned green"],
            friction: "Slow compile when mingw is missing from PATH",
            tags: &["rust", "memory"],
            source: "inner_mind",
            created_at: "2026-12-06T21:00:00",
        })
        .await
        .unwrap();
    assert_eq!(e1.mood, "curious");

    // Secrets are rejected in diary too
    let secret_err = store
        .record_entry(DiaryEntryInput {
            entry_date: "2026-12-06",
            mood: "neutral",
            title: "leak",
            reflection: "My key is AIzaSySecretKey987654",
            highlights: &[],
            friction: "",
            tags: &[],
            source: "inner_mind",
            created_at: "2026-12-06T21:05:00",
        })
        .await
        .unwrap_err();
    assert!(matches!(secret_err, DiaryError::SecretRejected(_)));

    let first = store
        .synthesize_daily_digest("2026-12-06", "2026-12-06T23:00:00")
        .await
        .unwrap();
    assert!(!first.unchanged);
    assert_eq!(first.digest.entry_count, 1);
    assert_eq!(first.digest.dominant_mood, "curious");
    assert!(first.digest.summary.contains("Rust migration check"));
    assert!(first.extracted_seeds.len() >= 2);

    // Re-running synthesis on unchanged day is idempotent
    let second = store
        .synthesize_daily_digest("2026-12-06", "2026-12-06T23:05:00")
        .await
        .unwrap();
    assert!(second.unchanged);
    assert_eq!(first.digest.fingerprint, second.digest.fingerprint);

    // Explicit high-priority goal seed + adoption lifecycle for yuna-autonomy::planner
    store
        .record_goal_seed(GoalSeedInput {
            seed_id: "seed_custom_wave2",
            diary_entry_id: Some(e1.id),
            digest_date: Some("2026-12-06"),
            title: "Wire CoreMemoryStore into yuna-agent",
            rationale: "Wave 2 builtin integration",
            suggested_next_action: "register memory_edit_block tool",
            priority: 95,
            created_at: "2026-12-06T23:10:00",
        })
        .await
        .unwrap();

    let pending = store.list_pending_goal_seeds(10).await.unwrap();
    assert_eq!(pending[0].seed_id, "seed_custom_wave2");
    assert_eq!(pending[0].status, GoalSeedStatus::Pending);

    assert!(
        store
            .mark_goal_seed_adopted("seed_custom_wave2", "goal_wave2_01", "2026-12-06T23:15:00")
            .await
            .unwrap()
    );
    let adopted = store
        .get_goal_seed("seed_custom_wave2")
        .await
        .unwrap()
        .unwrap();
    assert_eq!(adopted.status, GoalSeedStatus::Adopted);
    assert_eq!(adopted.adopted_goal_id.as_deref(), Some("goal_wave2_01"));

    // Dismiss another seed and verify it disappears from pending list
    let remaining_pending = store.list_pending_goal_seeds(10).await.unwrap();
    let dismiss_id = remaining_pending[0].seed_id.clone();
    assert!(
        store
            .mark_goal_seed_dismissed(&dismiss_id, "2026-12-06T23:20:00")
            .await
            .unwrap()
    );
    assert_eq!(
        store.get_goal_seed(&dismiss_id).await.unwrap().unwrap().status,
        GoalSeedStatus::Dismissed
    );

    // Verify PRAGMA user_version remained 0 on newly created diary DB
    let uv: i64 = sqlx::query("PRAGMA user_version")
        .fetch_one(store.pool())
        .await
        .unwrap()
        .get(0);
    assert_eq!(uv, 0);
}
