use sqlx::sqlite::SqliteConnectOptions;
use sqlx::{ConnectOptions, Connection};
use yuna_autonomy::outbox::{Notification, NotificationOutbox, OutboxError};
use yuna_autonomy::schedule::ScheduledSend;

const NOTICE: Notification<'static> = Notification {
    idempotency_key: "",
    device_id: "phone",
    message: "Synthetic scheduled reminder",
    reason: "fixture",
    priority: "normal",
    source: "proactive",
    confidence: 0.9,
    created_at: 201,
    expires_at: 20_000,
};

#[tokio::test]
async fn committed_policy_history_survives_reopen_and_failed_send_rolls_back() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let store = NotificationOutbox::open(&path).await.unwrap();
    let schedule = store.proactive_schedule();
    schedule.register("proactive", 200, 1_000).await.unwrap();
    let tick = schedule.claim_due(200, 100).await.unwrap().unwrap();
    let make_send = |notice| ScheduledSend {
        sent_at: "2026-11-30T14:00:00",
        category: "greeting",
        notice,
    };
    let invalid = Notification {
        message: "",
        ..NOTICE
    };
    assert!(
        schedule
            .complete_send(&tick, 202, make_send(invalid))
            .await
            .is_err()
    );
    assert!(schedule.recent_sends("proactive").await.unwrap().is_empty());
    assert!(store.claim("phone", 202, 100, 10).await.unwrap().is_empty());
    assert!(
        schedule
            .complete_send(&tick, 203, make_send(NOTICE))
            .await
            .unwrap()
    );
    assert!(
        !schedule
            .complete_send(&tick, 204, make_send(NOTICE))
            .await
            .unwrap()
    );
    store.close().await;

    let reopened = NotificationOutbox::open(&path).await.unwrap();
    let receipts = reopened
        .proactive_schedule()
        .recent_sends("proactive")
        .await
        .unwrap();
    assert_eq!(
        receipts,
        [(
            "2026-11-30T14:00:00".into(),
            "greeting".into(),
            NOTICE.message.into()
        )]
    );
    let rows = reopened.claim("phone", 204, 100, 10).await.unwrap();
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].message, NOTICE.message);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn one_worker_recovers_a_due_tick_and_atomically_completes_one_notification() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let first = NotificationOutbox::open(&path).await.unwrap();
    let second = NotificationOutbox::open(&path).await.unwrap();
    let first_schedule = first.proactive_schedule();
    let second_schedule = second.proactive_schedule();
    first_schedule
        .register("proactive", 100, 1000)
        .await
        .unwrap();
    assert!(first_schedule.claim_due(99, 100).await.unwrap().is_none());
    let (a, b) = tokio::join!(
        first_schedule.claim_due(100, 100),
        second_schedule.claim_due(100, 100)
    );
    let (a, b) = (a.unwrap(), b.unwrap());
    assert_ne!(a.is_some(), b.is_some());
    let stale = a.or(b).unwrap();
    assert_eq!(stale.scheduled_for(), 100);
    assert_eq!(stale.attempt, 1);
    first.close().await;
    second.close().await;

    let reopened = NotificationOutbox::open(&path).await.unwrap();
    let schedule = reopened.proactive_schedule();
    schedule.register("proactive", 3000, 1000).await.unwrap();
    assert!(schedule.claim_due(199, 100).await.unwrap().is_none());
    let recovered = schedule.claim_due(200, 100).await.unwrap().unwrap();
    assert_eq!(recovered.name(), "proactive");
    assert_eq!(recovered.scheduled_for(), 100);
    assert_eq!(recovered.attempt, 2);
    assert_eq!(recovered.lease_until, 300);
    assert!(!schedule.retry(&stale, 201).await.unwrap());
    assert!(!schedule.complete(&stale, 201, Some(NOTICE)).await.unwrap());
    assert!(
        reopened
            .claim("phone", 201, 100, 1)
            .await
            .unwrap()
            .is_empty()
    );

    let invalid = Notification {
        message: "",
        ..NOTICE
    };
    assert!(matches!(
        schedule.complete(&recovered, 201, Some(invalid)).await,
        Err(OutboxError::Invalid(_))
    ));
    assert!(
        schedule
            .complete(&recovered, 201, Some(NOTICE))
            .await
            .unwrap()
    );
    assert!(
        !schedule
            .complete(&recovered, 202, Some(NOTICE))
            .await
            .unwrap()
    );

    let batch = reopened.claim("phone", 202, 100, 10).await.unwrap();
    assert_eq!(batch.len(), 1);
    assert_eq!(batch[0].message, NOTICE.message);
    assert!(schedule.claim_due(1200, 100).await.unwrap().is_none());
    let next = schedule.claim_due(1201, 100).await.unwrap().unwrap();
    assert_eq!(next.scheduled_for(), 1201);
    assert_eq!(next.attempt, 1);
}

#[tokio::test]
async fn failure_backs_off_then_skips_one_tick_and_restart_does_not_accumulate_catchup() {
    let directory = tempfile::tempdir().unwrap();
    let store = NotificationOutbox::open(&directory.path().join("outbox.db"))
        .await
        .unwrap();
    let schedule = store.proactive_schedule();
    schedule.register("proactive", 100, 10_000).await.unwrap();
    let first = schedule.claim_due(100, 500).await.unwrap().unwrap();
    assert!(schedule.retry(&first, 150).await.unwrap());
    assert!(!schedule.retry(&first, 160).await.unwrap());
    assert!(schedule.claim_due(1149, 500).await.unwrap().is_none());
    let second = schedule.claim_due(1150, 500).await.unwrap().unwrap();
    assert_eq!(second.scheduled_for(), 100);
    assert_eq!(second.attempt, 2);
    assert!(schedule.retry(&second, 1200).await.unwrap());
    assert!(schedule.claim_due(3199, 500).await.unwrap().is_none());
    let third = schedule.claim_due(3200, 500).await.unwrap().unwrap();
    assert_eq!(third.attempt, 3);
    assert!(schedule.retry(&third, 3250).await.unwrap());
    assert!(schedule.claim_due(13_249, 500).await.unwrap().is_none());

    let overdue = schedule.claim_due(70_000, 500).await.unwrap().unwrap();
    assert_eq!(overdue.scheduled_for(), 13_250);
    assert_eq!(overdue.attempt, 1);
    assert!(schedule.complete(&overdue, 70_001, None).await.unwrap());
    assert!(schedule.claim_due(70_002, 500).await.unwrap().is_none());
    assert!(
        store
            .claim("phone", 70_002, 500, 1)
            .await
            .unwrap()
            .is_empty()
    );
}

#[tokio::test]
async fn version_one_database_upgrades_in_place_and_retains_pending_notification() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    let options = SqliteConnectOptions::new()
        .filename(&path)
        .create_if_missing(true);
    let mut legacy = options.connect().await.unwrap();
    sqlx::raw_sql(include_str!("../src/outbox.sql"))
        .execute(&mut legacy)
        .await
        .unwrap();
    sqlx::query(
        "INSERT INTO notifications (notification_id, idempotency_key, device_id, message, reason,
                                    priority, source, confidence, created_at, expires_at, retain_until)
         VALUES ('original-id', 'first', 'phone', 'original', '', 'normal', 'proactive', 1, 100, 200, 300)",
    )
    .execute(&mut legacy)
    .await
    .unwrap();
    legacy.close().await.unwrap();

    let reopened = NotificationOutbox::open(&path).await.unwrap();
    let batch = reopened.claim("phone", 150, 100, 10).await.unwrap();
    assert_eq!(batch.len(), 1);
    assert_eq!(batch[0].id, "original-id");
    assert_eq!(batch[0].message, "original");
    reopened
        .proactive_schedule()
        .register("proactive", 200, 1000)
        .await
        .unwrap();
    reopened.close().await;

    let mut read = options.read_only(true).connect().await.unwrap();
    let version: i64 = sqlx::query_scalar("PRAGMA main.user_version")
        .fetch_one(&mut read)
        .await
        .unwrap();
    assert_eq!(version, 3);
}
