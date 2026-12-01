use sqlx::ConnectOptions;
use sqlx::sqlite::SqliteConnectOptions;
use yuna_autonomy::outbox::{Notification, NotificationOutbox, OutboxError};

const NOTICE: Notification<'static> = Notification {
    idempotency_key: "decision-001",
    device_id: "owner-phone",
    message: "Synthetic reminder",
    reason: "fixture",
    priority: "normal",
    source: "proactive",
    confidence: 0.9,
    created_at: 100,
    expires_at: 900,
};

#[tokio::test]
async fn restart_recovers_the_expired_lease_and_stable_notification_id() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let outbox = NotificationOutbox::open(&path).await.unwrap();
    let id = outbox.enqueue(NOTICE).await.unwrap();
    assert!(
        outbox
            .claim("other-phone", 102, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );
    let mut first = outbox.claim("owner-phone", 102, 100, 1).await.unwrap();
    let first = first.pop().unwrap();
    assert_eq!(first.id, id);
    assert_eq!(first.lease_until, 202);
    outbox.close().await;

    let outbox = NotificationOutbox::open(&path).await.unwrap();
    assert!(
        outbox
            .claim("owner-phone", 201, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );
    assert!(
        !outbox
            .acknowledge("owner-phone", &id, &first.lease_token, 202)
            .await
            .unwrap()
    );
    let mut recovered = outbox.claim("owner-phone", 202, 100, 1).await.unwrap();
    let recovered = recovered.pop().unwrap();
    assert_eq!(recovered.id, first.id);
    assert_ne!(recovered.lease_token, first.lease_token);
    assert_eq!(recovered.message, NOTICE.message);
    assert_eq!(recovered.reason, NOTICE.reason);
    assert_eq!(recovered.priority, NOTICE.priority);
    assert_eq!(recovered.source, NOTICE.source);
    assert_eq!(recovered.confidence, NOTICE.confidence);
    assert!(
        !outbox
            .acknowledge("other-phone", &id, &recovered.lease_token, 203)
            .await
            .unwrap()
    );
    assert!(
        !outbox
            .acknowledge("owner-phone", &id, &first.lease_token, 203)
            .await
            .unwrap()
    );
    assert!(
        outbox
            .acknowledge("owner-phone", &id, &recovered.lease_token, 203)
            .await
            .unwrap()
    );
    outbox.close().await;

    let outbox = NotificationOutbox::open(&path).await.unwrap();
    assert!(
        outbox
            .acknowledge("owner-phone", &id, &recovered.lease_token, 303)
            .await
            .unwrap()
    );
    assert!(
        outbox
            .claim("owner-phone", 304, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent_process_connection_pools_claim_a_broadcast_once() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let (first, second) = tokio::join!(
        NotificationOutbox::open(&path),
        NotificationOutbox::open(&path),
    );
    let (first, second) = (first.unwrap(), second.unwrap());
    let notice = Notification {
        device_id: "",
        ..NOTICE
    };
    let (one, two) = tokio::join!(first.enqueue(notice), second.enqueue(notice));
    let id = one.unwrap();
    assert_eq!(two.unwrap(), id);

    let (one, two) = tokio::join!(
        first.claim("phone-a", 150, 250, 10),
        second.claim("phone-b", 150, 250, 10),
    );
    let (one, two) = (one.unwrap(), two.unwrap());
    assert_eq!(one.len() + two.len(), 1);
    assert_eq!(one.into_iter().chain(two).next().unwrap().id, id);
}

#[tokio::test]
async fn expired_payload_is_never_claimed_and_replay_respects_retention() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let outbox = NotificationOutbox::open(&path).await.unwrap();
    let id = outbox.enqueue(NOTICE).await.unwrap();
    assert!(matches!(
        outbox
            .enqueue(Notification {
                message: "Different notice",
                ..NOTICE
            })
            .await,
        Err(OutboxError::IdempotencyConflict)
    ));
    assert!(
        outbox
            .claim("owner-phone", 99, 500, 1)
            .await
            .unwrap()
            .is_empty()
    );
    let mut claimed = outbox.claim("owner-phone", 899, 500, 1).await.unwrap();
    assert_eq!(claimed.pop().unwrap().lease_until, NOTICE.expires_at);
    assert!(
        outbox
            .claim("owner-phone", 900, 500, 1)
            .await
            .unwrap()
            .is_empty()
    );
    assert_eq!(outbox.prune_expired(900).await.unwrap(), 0);

    let replay = Notification {
        created_at: 1_000,
        expires_at: 1_200,
        ..NOTICE
    };
    assert_eq!(outbox.enqueue(replay).await.unwrap(), id);
    assert!(
        outbox
            .claim("owner-phone", 1_001, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );
    assert_eq!(
        outbox
            .prune_expired(24 * 60 * 60 * 1000 + 900)
            .await
            .unwrap(),
        1
    );
}

#[tokio::test]
async fn opening_an_unrelated_database_preserves_its_file() {
    use sqlx::Connection;

    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("existing.db");
    let mut unrelated = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true)
        .connect()
        .await
        .unwrap();
    sqlx::raw_sql("CREATE TABLE legacy (id INTEGER); INSERT INTO legacy VALUES (113);")
        .execute(&mut unrelated)
        .await
        .unwrap();
    unrelated.close().await.unwrap();
    let before = std::fs::read(&path).unwrap();
    assert!(matches!(
        NotificationOutbox::open(&path).await,
        Err(OutboxError::IncompatibleDatabase)
    ));
    assert_eq!(std::fs::read(path).unwrap(), before);
}

#[tokio::test]
async fn claim_orders_oldest_first_and_respects_batch_limit() {
    let directory = tempfile::tempdir().unwrap();
    let outbox = NotificationOutbox::open(&directory.path().join("outbox.db"))
        .await
        .unwrap();
    for created_at in (100..155).rev() {
        let key = format!("decision-{created_at}");
        outbox
            .enqueue(Notification {
                idempotency_key: &key,
                created_at,
                ..NOTICE
            })
            .await
            .unwrap();
    }
    let batch = outbox
        .claim("owner-phone", 180, 100, u32::MAX)
        .await
        .unwrap();
    assert_eq!(
        batch.iter().map(|item| item.created_at).collect::<Vec<_>>(),
        (100..150).collect::<Vec<_>>(),
    );
    assert_eq!(
        outbox
            .claim("owner-phone", 180, 100, 3)
            .await
            .unwrap()
            .len(),
        3
    );
}

#[tokio::test]
async fn committed_notification_recovers_after_process_exit() {
    use std::process::Command;

    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let child = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "exit_with_committed_lease", "--ignored"])
        .env("YUNA_TEST_OUTBOX_PATH", &path)
        .output()
        .unwrap();
    assert_eq!(child.status.code(), Some(77), "{child:?}");

    let outbox = NotificationOutbox::open(&path).await.unwrap();
    let id = outbox.enqueue(NOTICE).await.unwrap();
    assert!(
        outbox
            .claim("owner-phone", 201, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );
    let mut reclaimed = outbox.claim("owner-phone", 202, 100, 1).await.unwrap();
    let reclaimed = reclaimed.pop().unwrap();
    assert_eq!(reclaimed.id, id);
    assert_eq!(reclaimed.message, NOTICE.message);
}

#[tokio::test]
#[ignore = "child subprocess for process-exit recovery test"]
async fn exit_with_committed_lease() {
    let Some(path) = std::env::var_os("YUNA_TEST_OUTBOX_PATH") else {
        return;
    };
    let outbox = NotificationOutbox::open(std::path::Path::new(&path))
        .await
        .unwrap();
    outbox.enqueue(NOTICE).await.unwrap();
    assert_eq!(
        outbox
            .claim("owner-phone", 102, 100, 1)
            .await
            .unwrap()
            .len(),
        1
    );
    std::process::exit(77);
}

#[tokio::test]
#[ignore = "manual release benchmark on a temporary SQLite file"]
async fn benchmark_durable_round_trip() {
    use std::time::Instant;

    let directory = tempfile::tempdir().unwrap();
    let outbox = NotificationOutbox::open(&directory.path().join("outbox.db"))
        .await
        .unwrap();
    let mut samples = Vec::new();
    for iteration in 0..110 {
        let key = format!("bench-{iteration}");
        let start = Instant::now();
        let id = outbox
            .enqueue(Notification {
                idempotency_key: &key,
                ..NOTICE
            })
            .await
            .unwrap();
        let mut items = outbox.claim("owner-phone", 150, 100, 1).await.unwrap();
        let item = items.pop().unwrap();
        assert_eq!(item.id, id);
        assert!(
            outbox
                .acknowledge("owner-phone", &id, &item.lease_token, 151)
                .await
                .unwrap()
        );
        if iteration >= 10 {
            samples.push(start.elapsed().as_secs_f64() * 1000.0);
        }
    }
    samples.sort_by(f64::total_cmp);
    println!(
        "{{\"samples\":{},\"median_ms\":{:.3},\"p95_ms\":{:.3}}}",
        samples.len(),
        (samples[49] + samples[50]) / 2.0,
        samples[94],
    );
}
