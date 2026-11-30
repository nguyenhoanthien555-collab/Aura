use sqlx::SqlitePool;
use std::path::Path;
use thiserror::Error;

const MAX_DAY: i32 = 3_652_059;
pub const GOAL_STEPS: i32 = 3;
const APPLICATION_ID: i64 = 0x5955_4e53; // YUNS
const SCHEMA_VERSION: i64 = 1;

#[derive(Debug, Error)]
pub enum RoutineError {
    #[error("invalid simulated routine day or phase")]
    InvalidDayOrPhase,
    #[error(
        "simulated routine database belongs to another application or uses an unsupported schema"
    )]
    IncompatibleDatabase,
    #[error("simulated routine SQLite operation failed: {0}")]
    Sqlite(#[from] sqlx::Error),
}

#[derive(Debug, PartialEq, Eq)]
pub struct RoutineDay {
    pub day: i32,
    pub phase: i32,
    pub goal_step: i32,
}

pub struct SimulatedRoutine {
    db: SqlitePool,
}

impl SimulatedRoutine {
    pub async fn open(path: &Path) -> Result<Self, RoutineError> {
        let db = crate::open_local_database(path).await?;
        let mut transaction = db.begin_with("BEGIN IMMEDIATE").await?;
        let application_id: i64 = sqlx::query_scalar("PRAGMA application_id")
            .fetch_one(&mut *transaction)
            .await?;
        let version: i64 = sqlx::query_scalar("PRAGMA user_version")
            .fetch_one(&mut *transaction)
            .await?;
        match (application_id, version) {
            (APPLICATION_ID, SCHEMA_VERSION) => {}
            (0, 0) => {
                let occupied: bool =
                    sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM main.sqlite_schema)")
                        .fetch_one(&mut *transaction)
                        .await?;
                if occupied {
                    return Err(RoutineError::IncompatibleDatabase);
                }
                sqlx::raw_sql(include_str!("simulated.sql"))
                    .execute(&mut *transaction)
                    .await?;
            }
            _ => return Err(RoutineError::IncompatibleDatabase),
        }
        transaction.commit().await?;
        Ok(Self { db })
    }

    /// Advance at most one simulated activity step on each observed day.
    /// Missed days are left unrecorded and old clocks cannot replay a step.
    pub async fn advance(&self, day: i32, phase: i32) -> Result<bool, RoutineError> {
        if !(1..=MAX_DAY).contains(&day) || !(0..=3).contains(&phase) {
            return Err(RoutineError::InvalidDayOrPhase);
        }
        let mut transaction = self.db.begin_with("BEGIN IMMEDIATE").await?;
        let latest: Option<(i32, i32, i32)> = sqlx::query_as(
            "SELECT day, phase, goal_step FROM simulated_routine_days ORDER BY day DESC LIMIT 1",
        )
        .fetch_optional(&mut *transaction)
        .await?;
        if latest.is_some_and(|(previous_day, previous_phase, _)| {
            day < previous_day || (day == previous_day && phase <= previous_phase)
        }) {
            return Ok(false);
        }
        let mut step = latest
            .filter(|(previous, _, _)| *previous == day)
            .map_or(0, |(_, _, step)| step);
        if phase == 1 {
            step = sqlx::query_scalar(
                "UPDATE simulated_personal_goal SET steps = steps + 1
                 WHERE id = 1 AND steps < ? RETURNING steps",
            )
            .bind(GOAL_STEPS)
            .fetch_optional(&mut *transaction)
            .await?
            .unwrap_or(0);
        }
        sqlx::query(
            "INSERT INTO simulated_routine_days (day, phase, goal_step) VALUES (?, ?, ?)
             ON CONFLICT(day) DO UPDATE SET phase=excluded.phase, goal_step=excluded.goal_step",
        )
        .bind(day)
        .bind(phase)
        .bind(step)
        .execute(&mut *transaction)
        .await?;
        sqlx::query(
            "DELETE FROM simulated_routine_days WHERE day NOT IN (
               SELECT day FROM simulated_routine_days ORDER BY day DESC LIMIT 30
             )",
        )
        .execute(&mut *transaction)
        .await?;
        transaction.commit().await?;
        Ok(true)
    }

    pub async fn snapshot(&self) -> Result<(i32, Vec<RoutineDay>), RoutineError> {
        let mut transaction = self.db.begin().await?;
        let steps = sqlx::query_scalar("SELECT steps FROM simulated_personal_goal WHERE id = 1")
            .fetch_one(&mut *transaction)
            .await?;
        let days = sqlx::query_as::<_, (i32, i32, i32)>(
            "SELECT day, phase, goal_step FROM simulated_routine_days ORDER BY day DESC",
        )
        .fetch_all(&mut *transaction)
        .await?;
        transaction.commit().await?;
        Ok((
            steps,
            days.into_iter()
                .map(|(day, phase, goal_step)| RoutineDay {
                    day,
                    phase,
                    goal_step,
                })
                .collect(),
        ))
    }
}
