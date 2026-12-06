use yuna_autonomy::outbox::NotificationOutbox;
use yuna_autonomy::simulated::{GOAL_STEPS, RoutineDay, RoutineError, SimulatedRoutine};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn advances_once_per_observed_day_across_restarts_and_workers() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("routine.db");
    let first = SimulatedRoutine::open(&path).await.unwrap();
    let second = SimulatedRoutine::open(&path).await.unwrap();
    assert_eq!(first.snapshot().await.unwrap(), (0, vec![]));
    assert!(first.advance(100, 0).await.unwrap());
    let (left, right) = tokio::join!(first.advance(100, 1), second.advance(100, 1));
    assert_ne!(left.unwrap(), right.unwrap());
    assert!(second.advance(100, 2).await.unwrap());
    drop((first, second));

    let reopened = SimulatedRoutine::open(&path).await.unwrap();
    assert!(!reopened.advance(100, 1).await.unwrap());
    assert!(!reopened.advance(99, 1).await.unwrap());
    assert!(reopened.advance(102, 1).await.unwrap());
    assert!(reopened.advance(103, 2).await.unwrap());
    let (steps, days) = reopened.snapshot().await.unwrap();
    assert_eq!(steps, 2);
    assert_eq!(
        days.iter().map(|day| day.day).collect::<Vec<_>>(),
        [103, 102, 100]
    );
    assert_eq!(
        days[2],
        RoutineDay {
            day: 100,
            phase: 2,
            goal_step: 1
        }
    );
    assert_eq!(days[0].goal_step, 0);

    for day in 104..=140 {
        assert!(reopened.advance(day, 1).await.unwrap());
    }
    let (steps, days) = reopened.snapshot().await.unwrap();
    assert_eq!(steps, GOAL_STEPS);
    assert_eq!(days.len(), 30);
    assert_eq!(
        days[0],
        RoutineDay {
            day: 140,
            phase: 1,
            goal_step: 0
        }
    );
    assert_eq!(days.last().unwrap().day, 111);
    assert!(matches!(
        reopened.advance(0, 1).await,
        Err(RoutineError::InvalidDayOrPhase)
    ));
    assert!(matches!(
        reopened.advance(141, 4).await,
        Err(RoutineError::InvalidDayOrPhase)
    ));
}

#[tokio::test]
async fn rejects_an_outbox_database_and_preserves_its_schema() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("outbox.db");
    NotificationOutbox::open(&path).await.unwrap().close().await;
    let original = std::fs::read(&path).unwrap();
    assert!(matches!(
        SimulatedRoutine::open(&path).await,
        Err(RoutineError::IncompatibleDatabase)
    ));
    assert_eq!(std::fs::read(&path).unwrap(), original);
}
