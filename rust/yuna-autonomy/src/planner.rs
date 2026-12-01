use std::path::Path;

use sqlx::{Row, SqlitePool};

use crate::open_local_database;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GoalStatus {
    Active,
    Blocked,
    Completed,
    Deferred,
}

impl GoalStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Active => "active",
            Self::Blocked => "blocked",
            Self::Completed => "completed",
            Self::Deferred => "deferred",
        }
    }

    pub fn from_db(value: &str) -> Self {
        match value {
            "blocked" => Self::Blocked,
            "completed" => Self::Completed,
            "deferred" => Self::Deferred,
            _ => Self::Active,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct GoalRecord {
    pub goal_id: String,
    pub title: String,
    pub priority: i32,
    pub status: GoalStatus,
    pub progress_pct: u8,
    pub next_action: String,
    pub checkpoint_json: String,
    pub updated_at: i64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ReflectionRecord {
    pub id: i64,
    pub goal_id: String,
    pub outcome: String,
    pub friction: String,
    pub adjustment: String,
    pub created_at: i64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PlannedAction {
    pub goal_id: String,
    pub title: String,
    pub priority: i32,
    pub next_action: String,
    pub checkpoint_json: String,
    pub recent_adjustments: Vec<String>,
}

/// Durable goal continuity, next-action planner, and reflection store.
/// Survives restarts and carries forward active goals without silent reset.
pub struct AutonomyPlanner {
    db: SqlitePool,
}

impl AutonomyPlanner {
    pub async fn open(path: &Path) -> Result<Self, sqlx::Error> {
        let db = open_local_database(path).await?;
        let planner = Self { db };
        planner.init_schema().await?;
        Ok(planner)
    }

    async fn init_schema(&self) -> Result<(), sqlx::Error> {
        sqlx::query(
            "CREATE TABLE IF NOT EXISTS autonomy_goals (
                goal_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 50,
                status TEXT NOT NULL DEFAULT 'active',
                progress_pct INTEGER NOT NULL DEFAULT 0,
                next_action TEXT NOT NULL DEFAULT '',
                checkpoint_json TEXT NOT NULL DEFAULT '{}',
                updated_at INTEGER NOT NULL
            )",
        )
        .execute(&self.db)
        .await?;

        sqlx::query(
            "CREATE TABLE IF NOT EXISTS autonomy_reflections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id TEXT NOT NULL,
                outcome TEXT NOT NULL,
                friction TEXT NOT NULL DEFAULT '',
                adjustment TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            )",
        )
        .execute(&self.db)
        .await?;
        Ok(())
    }

    pub async fn upsert_goal(&self, goal: &GoalRecord) -> Result<(), sqlx::Error> {
        sqlx::query(
            "INSERT INTO autonomy_goals
                (goal_id, title, priority, status, progress_pct, next_action, checkpoint_json, updated_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?)
             ON CONFLICT(goal_id) DO UPDATE SET
                title = excluded.title,
                priority = excluded.priority,
                status = excluded.status,
                progress_pct = excluded.progress_pct,
                next_action = excluded.next_action,
                checkpoint_json = excluded.checkpoint_json,
                updated_at = excluded.updated_at",
        )
        .bind(&goal.goal_id)
        .bind(&goal.title)
        .bind(goal.priority)
        .bind(goal.status.as_str())
        .bind(i64::from(goal.progress_pct.min(100)))
        .bind(&goal.next_action)
        .bind(&goal.checkpoint_json)
        .bind(goal.updated_at)
        .execute(&self.db)
        .await?;
        Ok(())
    }

    pub async fn advance_checkpoint(
        &self,
        goal_id: &str,
        progress_pct: u8,
        next_action: &str,
        checkpoint_json: &str,
        status: GoalStatus,
        now_unix: i64,
    ) -> Result<bool, sqlx::Error> {
        let updated = sqlx::query(
            "UPDATE autonomy_goals
             SET progress_pct = ?, next_action = ?, checkpoint_json = ?, status = ?, updated_at = ?
             WHERE goal_id = ?",
        )
        .bind(i64::from(progress_pct.min(100)))
        .bind(next_action)
        .bind(checkpoint_json)
        .bind(status.as_str())
        .bind(now_unix)
        .bind(goal_id)
        .execute(&self.db)
        .await?;
        Ok(updated.rows_affected() == 1)
    }

    pub async fn list_active_goals(&self, limit: u32) -> Result<Vec<GoalRecord>, sqlx::Error> {
        let rows = sqlx::query(
            "SELECT goal_id, title, priority, status, progress_pct, next_action, checkpoint_json, updated_at
             FROM autonomy_goals
             WHERE status = 'active'
             ORDER BY priority DESC, updated_at ASC
             LIMIT ?",
        )
        .bind(i64::from(limit.clamp(1, 50)))
        .fetch_all(&self.db)
        .await?;
        rows.into_iter().map(goal_from_row).collect()
    }

    pub async fn record_reflection(
        &self,
        goal_id: &str,
        outcome: &str,
        friction: &str,
        adjustment: &str,
        now_unix: i64,
    ) -> Result<i64, sqlx::Error> {
        let row = sqlx::query(
            "INSERT INTO autonomy_reflections (goal_id, outcome, friction, adjustment, created_at)
             VALUES (?, ?, ?, ?, ?)
             RETURNING id",
        )
        .bind(goal_id)
        .bind(outcome)
        .bind(friction)
        .bind(adjustment)
        .bind(now_unix)
        .fetch_one(&self.db)
        .await?;
        row.try_get("id")
    }

    pub async fn recent_reflections(
        &self,
        goal_id: &str,
        limit: u32,
    ) -> Result<Vec<ReflectionRecord>, sqlx::Error> {
        let rows = sqlx::query(
            "SELECT id, goal_id, outcome, friction, adjustment, created_at
             FROM autonomy_reflections
             WHERE goal_id = ?
             ORDER BY created_at DESC, id DESC
             LIMIT ?",
        )
        .bind(goal_id)
        .bind(i64::from(limit.clamp(1, 20)))
        .fetch_all(&self.db)
        .await?;
        rows.into_iter()
            .map(|r| {
                Ok(ReflectionRecord {
                    id: r.try_get("id")?,
                    goal_id: r.try_get("goal_id")?,
                    outcome: r.try_get("outcome")?,
                    friction: r.try_get("friction")?,
                    adjustment: r.try_get("adjustment")?,
                    created_at: r.try_get("created_at")?,
                })
            })
            .collect()
    }

    /// Select the highest-priority active goal with its persisted checkpoint and
    /// recent reflection adjustments for the next autonomous tick.
    pub async fn plan_next_tick(&self) -> Result<Option<PlannedAction>, sqlx::Error> {
        let Some(goal) = self.list_active_goals(1).await?.into_iter().next() else {
            return Ok(None);
        };
        let reflections = self.recent_reflections(&goal.goal_id, 3).await?;
        let adjustments = reflections
            .into_iter()
            .map(|r| r.adjustment)
            .filter(|a| !a.trim().is_empty())
            .collect();
        Ok(Some(PlannedAction {
            goal_id: goal.goal_id,
            title: goal.title,
            priority: goal.priority,
            next_action: goal.next_action,
            checkpoint_json: goal.checkpoint_json,
            recent_adjustments: adjustments,
        }))
    }
}

fn goal_from_row(row: sqlx::sqlite::SqliteRow) -> Result<GoalRecord, sqlx::Error> {
    Ok(GoalRecord {
        goal_id: row.try_get("goal_id")?,
        title: row.try_get("title")?,
        priority: row.try_get("priority")?,
        status: GoalStatus::from_db(row.try_get::<&str, _>("status")?),
        progress_pct: row.try_get::<i64, _>("progress_pct")?.clamp(0, 100) as u8,
        next_action: row.try_get("next_action")?,
        checkpoint_json: row.try_get("checkpoint_json")?,
        updated_at: row.try_get("updated_at")?,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn goal_continuity_and_reflections_survive_restarts_and_multi_tick_soak() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("autonomy_planner.db");

        let p1 = AutonomyPlanner::open(&path).await.unwrap();
        p1.upsert_goal(&GoalRecord {
            goal_id: "g-rust".into(),
            title: "Ship Yuna Rust-first".into(),
            priority: 90,
            status: GoalStatus::Active,
            progress_pct: 10,
            next_action: "verify_agent".into(),
            checkpoint_json: r#"{"stage":1}"#.into(),
            updated_at: 100,
        })
        .await
        .unwrap();
        p1.upsert_goal(&GoalRecord {
            goal_id: "g-low".into(),
            title: "Background tidy".into(),
            priority: 20,
            status: GoalStatus::Active,
            progress_pct: 0,
            next_action: "sweep".into(),
            checkpoint_json: "{}".into(),
            updated_at: 101,
        })
        .await
        .unwrap();
        p1.record_reflection(
            "g-rust",
            "partial",
            "regex recompile bottleneck",
            "cache static regexes with LazyLock",
            105,
        )
        .await
        .unwrap();
        drop(p1);

        // Reopen across simulated restart and run 50 soak ticks
        let p2 = AutonomyPlanner::open(&path).await.unwrap();
        let planned = p2.plan_next_tick().await.unwrap().expect("active goal");
        assert_eq!(planned.goal_id, "g-rust");
        assert_eq!(planned.recent_adjustments, vec!["cache static regexes with LazyLock"]);

        for tick in 1..=50 {
            let pct = (10 + tick).min(100) as u8;
            let status = if tick == 50 {
                GoalStatus::Completed
            } else {
                GoalStatus::Active
            };
            assert!(
                p2.advance_checkpoint(
                    "g-rust",
                    pct,
                    &format!("step-{tick}"),
                    &format!(r#"{{"tick":{tick}}}"#),
                    status,
                    105 + i64::from(tick),
                )
                .await
                .unwrap()
            );
        }
        // After g-rust completes, next tick automatically transitions to g-low!
        let next = p2.plan_next_tick().await.unwrap().expect("next goal");
        assert_eq!(next.goal_id, "g-low");
    }
}
