use std::{
    path::Path,
    sync::Arc,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{
    Row, SqlitePool,
    sqlite::{SqliteConnectOptions, SqlitePoolOptions, SqliteSynchronous},
};
use uuid::Uuid;

use crate::{
    executor::{ApprovalGrant, Evidence, ToolExecutor, ToolStatus},
    policy::{invocation_fingerprint, redact_arguments},
};

const DEFAULT_APPROVAL_TTL_SECS: i64 = 300;
const MAX_TASK_STEPS: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TaskStatus {
    Pending,
    Running,
    PausedConfirmation,
    Completed,
    Failed,
    Unknown,
    Cancelled,
}

impl TaskStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Pending => "PENDING",
            Self::Running => "RUNNING",
            Self::PausedConfirmation => "PAUSED_CONFIRMATION",
            Self::Completed => "COMPLETED",
            Self::Failed => "FAILED",
            Self::Unknown => "UNKNOWN",
            Self::Cancelled => "CANCELLED",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "RUNNING" => Self::Running,
            "PAUSED_CONFIRMATION" => Self::PausedConfirmation,
            "COMPLETED" => Self::Completed,
            "FAILED" => Self::Failed,
            "UNKNOWN" => Self::Unknown,
            "CANCELLED" => Self::Cancelled,
            _ => Self::Pending,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum StepStatus {
    Pending,
    Running,
    PausedConfirmation,
    Completed,
    Failed,
    Unknown,
    Skipped,
    Cancelled,
}

impl StepStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Pending => "PENDING",
            Self::Running => "RUNNING",
            Self::PausedConfirmation => "PAUSED_CONFIRMATION",
            Self::Completed => "COMPLETED",
            Self::Failed => "FAILED",
            Self::Unknown => "UNKNOWN",
            Self::Skipped => "SKIPPED",
            Self::Cancelled => "CANCELLED",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "RUNNING" => Self::Running,
            "PAUSED_CONFIRMATION" => Self::PausedConfirmation,
            "COMPLETED" => Self::Completed,
            "FAILED" => Self::Failed,
            "UNKNOWN" => Self::Unknown,
            "SKIPPED" => Self::Skipped,
            "CANCELLED" => Self::Cancelled,
            _ => Self::Pending,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct StepInput {
    pub name: String,
    pub tool: String,
    #[serde(default)]
    pub arguments: Value,
    #[serde(default)]
    pub depends_on: Vec<usize>,
    #[serde(default = "default_max_attempts")]
    pub max_attempts: u32,
}

fn default_max_attempts() -> u32 {
    2
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct PendingApproval {
    pub approval_id: String,
    pub task_id: String,
    pub step_id: String,
    pub tool: String,
    pub fingerprint: String,
    pub expires_at: i64,
    pub consumed: bool,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct DurableStep {
    pub step_id: String,
    pub task_id: String,
    pub step_index: usize,
    pub name: String,
    pub tool: String,
    pub arguments_redacted: Value,
    pub fingerprint: String,
    pub depends_on: Vec<usize>,
    pub max_attempts: u32,
    pub attempt: u32,
    pub status: StepStatus,
    pub output: Value,
    pub error: Option<String>,
    pub evidence: Vec<Evidence>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct DurableTask {
    pub task_id: String,
    pub session_id: String,
    pub goal: String,
    pub status: TaskStatus,
    pub steps: Vec<DurableStep>,
    pub pending_approvals: Vec<PendingApproval>,
}

pub struct TaskRuntime {
    db: SqlitePool,
    executor: Arc<ToolExecutor>,
}

impl TaskRuntime {
    pub async fn open(path: &Path, executor: Arc<ToolExecutor>) -> Result<Self, sqlx::Error> {
        let db = SqlitePoolOptions::new()
            .max_connections(4)
            .connect_with(
                SqliteConnectOptions::new()
                    .filename(path)
                    .create_if_missing(true)
                    .synchronous(SqliteSynchronous::Full)
                    .busy_timeout(Duration::from_secs(3)),
            )
            .await?;
        let runtime = Self { db, executor };
        runtime.init_schema().await?;
        Ok(runtime)
    }

    pub fn executor(&self) -> &ToolExecutor {
        &self.executor
    }

    async fn init_schema(&self) -> Result<(), sqlx::Error> {
        sqlx::query(
            "CREATE TABLE IF NOT EXISTS agent_tasks (
                task_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                goal TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )",
        )
        .execute(&self.db)
        .await?;

        sqlx::query(
            "CREATE TABLE IF NOT EXISTS agent_steps (
                step_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                step_index INTEGER NOT NULL,
                name TEXT NOT NULL,
                tool TEXT NOT NULL,
                arguments_json TEXT NOT NULL,
                arguments_redacted_json TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                depends_on_json TEXT NOT NULL,
                max_attempts INTEGER NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                output_json TEXT NOT NULL DEFAULT 'null',
                error_text TEXT,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                FOREIGN KEY (task_id) REFERENCES agent_tasks(task_id)
            )",
        )
        .execute(&self.db)
        .await?;

        sqlx::query(
            "CREATE TABLE IF NOT EXISTS agent_approvals (
                approval_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                tool TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                consumed INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )",
        )
        .execute(&self.db)
        .await?;
        Ok(())
    }

    pub async fn create_task(
        &self,
        session_id: &str,
        goal: &str,
        steps: Vec<StepInput>,
    ) -> Result<DurableTask, String> {
        if steps.is_empty() || steps.len() > MAX_TASK_STEPS {
            return Err(format!("task must have between 1 and {MAX_TASK_STEPS} steps"));
        }
        let task_id = format!("task_{}", Uuid::new_v4().simple());
        let now = unix_now();
        let mut tx = self.db.begin().await.map_err(|e| e.to_string())?;
        sqlx::query(
            "INSERT INTO agent_tasks (task_id, session_id, goal, status, created_at, updated_at)
             VALUES (?, ?, ?, ?, ?, ?)",
        )
        .bind(&task_id)
        .bind(session_id)
        .bind(goal)
        .bind(TaskStatus::Pending.as_str())
        .bind(now)
        .bind(now)
        .execute(&mut *tx)
        .await
        .map_err(|e| e.to_string())?;

        for (index, step) in steps.into_iter().enumerate() {
            let step_id = format!("step_{}_{}", index, Uuid::new_v4().simple());
            let args = if step.arguments.is_null() {
                serde_json::json!({})
            } else {
                step.arguments
            };
            let redacted = redact_arguments(&args);
            let fingerprint = invocation_fingerprint(&step.tool, &args);
            let args_json = serde_json::to_string(&args).map_err(|e| e.to_string())?;
            let redacted_json = serde_json::to_string(&redacted).map_err(|e| e.to_string())?;
            let deps_json = serde_json::to_string(&step.depends_on).map_err(|e| e.to_string())?;
            sqlx::query(
                "INSERT INTO agent_steps (
                    step_id, task_id, step_index, name, tool,
                    arguments_json, arguments_redacted_json, fingerprint,
                    depends_on_json, max_attempts, attempt, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            )
            .bind(&step_id)
            .bind(&task_id)
            .bind(index as i64)
            .bind(&step.name)
            .bind(&step.tool)
            .bind(&args_json)
            .bind(&redacted_json)
            .bind(&fingerprint)
            .bind(&deps_json)
            .bind(i64::from(step.max_attempts.clamp(1, 5)))
            .bind(StepStatus::Pending.as_str())
            .execute(&mut *tx)
            .await
            .map_err(|e| e.to_string())?;
        }
        tx.commit().await.map_err(|e| e.to_string())?;
        self.get_task(&task_id).await
    }

    pub async fn get_task(&self, task_id: &str) -> Result<DurableTask, String> {
        let row = sqlx::query(
            "SELECT task_id, session_id, goal, status FROM agent_tasks WHERE task_id = ?",
        )
        .bind(task_id)
        .fetch_optional(&self.db)
        .await
        .map_err(|e| e.to_string())?
        .ok_or_else(|| "task not found".to_owned())?;

        let step_rows = sqlx::query(
            "SELECT step_id, task_id, step_index, name, tool, arguments_redacted_json,
                    fingerprint, depends_on_json, max_attempts, attempt, status,
                    output_json, error_text, evidence_json
             FROM agent_steps WHERE task_id = ? ORDER BY step_index ASC",
        )
        .bind(task_id)
        .fetch_all(&self.db)
        .await
        .map_err(|e| e.to_string())?;

        let mut steps = Vec::with_capacity(step_rows.len());
        for s in step_rows {
            let redacted: Value = serde_json::from_str(s.get::<&str, _>("arguments_redacted_json"))
                .unwrap_or(Value::Null);
            let deps: Vec<usize> =
                serde_json::from_str(s.get::<&str, _>("depends_on_json")).unwrap_or_default();
            let output: Value =
                serde_json::from_str(s.get::<&str, _>("output_json")).unwrap_or(Value::Null);
            let evidence: Vec<Evidence> =
                serde_json::from_str(s.get::<&str, _>("evidence_json")).unwrap_or_default();
            steps.push(DurableStep {
                step_id: s.get("step_id"),
                task_id: s.get("task_id"),
                step_index: s.get::<i64, _>("step_index") as usize,
                name: s.get("name"),
                tool: s.get("tool"),
                arguments_redacted: redacted,
                fingerprint: s.get("fingerprint"),
                depends_on: deps,
                max_attempts: s.get::<i64, _>("max_attempts") as u32,
                attempt: s.get::<i64, _>("attempt") as u32,
                status: StepStatus::from_db(s.get::<&str, _>("status")),
                output,
                error: s.get("error_text"),
                evidence,
            });
        }

        let approval_rows = sqlx::query(
            "SELECT approval_id, task_id, step_id, tool, fingerprint, expires_at, consumed
             FROM agent_approvals WHERE task_id = ? AND consumed = 0 ORDER BY created_at ASC",
        )
        .bind(task_id)
        .fetch_all(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        let pending_approvals = approval_rows
            .into_iter()
            .map(|a| PendingApproval {
                approval_id: a.get("approval_id"),
                task_id: a.get("task_id"),
                step_id: a.get("step_id"),
                tool: a.get("tool"),
                fingerprint: a.get("fingerprint"),
                expires_at: a.get("expires_at"),
                consumed: a.get::<i64, _>("consumed") != 0,
            })
            .collect();

        Ok(DurableTask {
            task_id: row.get("task_id"),
            session_id: row.get("session_id"),
            goal: row.get("goal"),
            status: TaskStatus::from_db(row.get::<&str, _>("status")),
            steps,
            pending_approvals,
        })
    }

    /// Run pending steps sequentially until completion, failure, or confirmation pause.
    pub async fn run_task(&self, task_id: &str) -> Result<DurableTask, String> {
        self.run_task_with_grant(task_id, None).await
    }

    async fn run_task_with_grant(
        &self,
        task_id: &str,
        mut scoped_grant: Option<(String, ApprovalGrant)>,
    ) -> Result<DurableTask, String> {
        let task = self.get_task(task_id).await?;
        if matches!(
            task.status,
            TaskStatus::Completed | TaskStatus::Cancelled | TaskStatus::Failed | TaskStatus::Unknown
        ) {
            return Ok(task);
        }
        self.set_task_status(task_id, TaskStatus::Running).await?;

        let raw_steps = sqlx::query(
            "SELECT step_id, step_index, tool, arguments_json, fingerprint, depends_on_json,
                    max_attempts, attempt, status
             FROM agent_steps WHERE task_id = ? ORDER BY step_index ASC",
        )
        .bind(task_id)
        .fetch_all(&self.db)
        .await
        .map_err(|e| e.to_string())?;

        let mut completed_indices = std::collections::BTreeSet::new();
        for row in &raw_steps {
            if StepStatus::from_db(row.get::<&str, _>("status")) == StepStatus::Completed {
                completed_indices.insert(row.get::<i64, _>("step_index") as usize);
            }
        }

        for row in raw_steps {
            let status = StepStatus::from_db(row.get::<&str, _>("status"));
            let step_id: String = row.get("step_id");
            let step_index = row.get::<i64, _>("step_index") as usize;
            if status == StepStatus::Completed || status == StepStatus::Skipped {
                continue;
            }
            let deps: Vec<usize> =
                serde_json::from_str(row.get::<&str, _>("depends_on_json")).unwrap_or_default();
            if deps.iter().any(|dep| !completed_indices.contains(dep)) {
                self.update_step(
                    &step_id,
                    StepStatus::Skipped,
                    row.get::<i64, _>("attempt") as u32,
                    &Value::Null,
                    Some("Prerequisite step did not complete"),
                    &[],
                )
                .await?;
                self.set_task_status(task_id, TaskStatus::Failed).await?;
                return self.get_task(task_id).await;
            }

            let tool: String = row.get("tool");
            let args: Value =
                serde_json::from_str(row.get::<&str, _>("arguments_json")).unwrap_or(Value::Null);
            let fingerprint: String = row.get("fingerprint");
            let max_attempts = (row.get::<i64, _>("max_attempts") as u32).max(1);
            let mut attempt = row.get::<i64, _>("attempt") as u32;

            // Consume the single-step scoped grant ONLY for its matching step_id.
            let step_grant = match &scoped_grant {
                Some((target_step, _)) if target_step == &step_id => {
                    scoped_grant.take().map(|(_, g)| g)
                }
                _ => None,
            };

            loop {
                attempt += 1;
                self.update_step(&step_id, StepStatus::Running, attempt, &Value::Null, None, &[])
                    .await?;
                let result = self
                    .executor
                    .execute(&tool, args.clone(), step_grant.as_ref())
                    .await;
                match result.status {
                    ToolStatus::Succeeded => {
                        self.update_step(
                            &step_id,
                            StepStatus::Completed,
                            attempt,
                            &result.output,
                            None,
                            &result.evidence,
                        )
                        .await?;
                        completed_indices.insert(step_index);
                        break;
                    }
                    ToolStatus::ConfirmationRequired => {
                        self.ensure_pending_approval(task_id, &step_id, &tool, &fingerprint)
                            .await?;
                        self.update_step(
                            &step_id,
                            StepStatus::PausedConfirmation,
                            attempt.saturating_sub(1),
                            &Value::Null,
                            result.error.as_deref(),
                            &result.evidence,
                        )
                        .await?;
                        self.set_task_status(task_id, TaskStatus::PausedConfirmation)
                            .await?;
                        return self.get_task(task_id).await;
                    }
                    ToolStatus::TimedOut if !result.retryable => {
                        // Ambiguous side-effect timeout -> fail closed as UNKNOWN, never auto-retry.
                        self.update_step(
                            &step_id,
                            StepStatus::Unknown,
                            attempt,
                            &result.output,
                            result.error.as_deref(),
                            &result.evidence,
                        )
                        .await?;
                        self.set_task_status(task_id, TaskStatus::Unknown).await?;
                        return self.get_task(task_id).await;
                    }
                    _ if result.retryable && attempt < max_attempts => {
                        tokio::time::sleep(Duration::from_millis(25 * u64::from(attempt))).await;
                        continue;
                    }
                    _ => {
                        self.update_step(
                            &step_id,
                            StepStatus::Failed,
                            attempt,
                            &result.output,
                            result.error.as_deref(),
                            &result.evidence,
                        )
                        .await?;
                        self.set_task_status(task_id, TaskStatus::Failed).await?;
                        return self.get_task(task_id).await;
                    }
                }
            }
        }

        self.set_task_status(task_id, TaskStatus::Completed).await?;
        self.get_task(task_id).await
    }

    /// Atomically consume a scoped one-use approval bound to exact (task_id, step_id, fingerprint)
    /// and resume the task for that invocation only.
    pub async fn approve_and_resume(
        &self,
        task_id: &str,
        step_id: &str,
        approval_id: &str,
        fingerprint: &str,
    ) -> Result<DurableTask, String> {
        let now = unix_now();
        let mut tx = self.db.begin().await.map_err(|e| e.to_string())?;
        let updated = sqlx::query(
            "UPDATE agent_approvals
             SET consumed = 1
             WHERE approval_id = ? AND task_id = ? AND step_id = ?
               AND fingerprint = ? AND consumed = 0 AND expires_at >= ?",
        )
        .bind(approval_id)
        .bind(task_id)
        .bind(step_id)
        .bind(fingerprint)
        .bind(now)
        .execute(&mut *tx)
        .await
        .map_err(|e| e.to_string())?;
        if updated.rows_affected() != 1 {
            return Err("invalid, expired, mismatched, or already-consumed approval".into());
        }
        tx.commit().await.map_err(|e| e.to_string())?;

        let grant = ApprovalGrant {
            approval_id: approval_id.to_owned(),
            fingerprint: fingerprint.to_owned(),
        };
        self.run_task_with_grant(task_id, Some((step_id.to_owned(), grant)))
            .await
    }

    /// Startup recovery: safe pending/interrupted tasks may resume; sensitive/dangerous
    /// unconfirmed steps stay PAUSED_CONFIRMATION (server restart NEVER mints consent).
    pub async fn recover_on_startup(&self) -> Result<Vec<DurableTask>, String> {
        let rows = sqlx::query(
            "SELECT task_id FROM agent_tasks WHERE status IN ('PENDING', 'RUNNING') ORDER BY created_at ASC",
        )
        .fetch_all(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        let mut recovered = Vec::new();
        for row in rows {
            let task_id: String = row.get("task_id");
            // Reset interrupted RUNNING steps back to PENDING so policy gates re-evaluate cleanly.
            sqlx::query(
                "UPDATE agent_steps SET status = 'PENDING' WHERE task_id = ? AND status = 'RUNNING'",
            )
            .bind(&task_id)
            .execute(&self.db)
            .await
            .map_err(|e| e.to_string())?;
            recovered.push(self.run_task(&task_id).await?);
        }
        Ok(recovered)
    }

    pub async fn cancel_task(&self, task_id: &str) -> Result<DurableTask, String> {
        self.set_task_status(task_id, TaskStatus::Cancelled).await?;
        sqlx::query(
            "UPDATE agent_steps SET status = 'CANCELLED'
             WHERE task_id = ? AND status IN ('PENDING', 'RUNNING', 'PAUSED_CONFIRMATION')",
        )
        .bind(task_id)
        .execute(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        self.get_task(task_id).await
    }

    async fn ensure_pending_approval(
        &self,
        task_id: &str,
        step_id: &str,
        tool: &str,
        fingerprint: &str,
    ) -> Result<(), String> {
        let existing: Option<String> = sqlx::query_scalar(
            "SELECT approval_id FROM agent_approvals
             WHERE task_id = ? AND step_id = ? AND fingerprint = ? AND consumed = 0 AND expires_at >= ?",
        )
        .bind(task_id)
        .bind(step_id)
        .bind(fingerprint)
        .bind(unix_now())
        .fetch_optional(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        if existing.is_some() {
            return Ok(());
        }
        let approval_id = format!("appr_{}", Uuid::new_v4().simple());
        let now = unix_now();
        sqlx::query(
            "INSERT INTO agent_approvals (
                approval_id, task_id, step_id, tool, fingerprint, expires_at, consumed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
        )
        .bind(&approval_id)
        .bind(task_id)
        .bind(step_id)
        .bind(tool)
        .bind(fingerprint)
        .bind(now + DEFAULT_APPROVAL_TTL_SECS)
        .bind(now)
        .execute(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    async fn set_task_status(&self, task_id: &str, status: TaskStatus) -> Result<(), String> {
        sqlx::query("UPDATE agent_tasks SET status = ?, updated_at = ? WHERE task_id = ?")
            .bind(status.as_str())
            .bind(unix_now())
            .bind(task_id)
            .execute(&self.db)
            .await
            .map_err(|e| e.to_string())?;
        Ok(())
    }

    async fn update_step(
        &self,
        step_id: &str,
        status: StepStatus,
        attempt: u32,
        output: &Value,
        error: Option<&str>,
        evidence: &[Evidence],
    ) -> Result<(), String> {
        let output_json = serde_json::to_string(output).unwrap_or_else(|_| "null".into());
        let evidence_json = serde_json::to_string(evidence).unwrap_or_else(|_| "[]".into());
        sqlx::query(
            "UPDATE agent_steps
             SET status = ?, attempt = ?, output_json = ?, error_text = ?, evidence_json = ?
             WHERE step_id = ?",
        )
        .bind(status.as_str())
        .bind(i64::from(attempt))
        .bind(&output_json)
        .bind(error)
        .bind(&evidence_json)
        .bind(step_id)
        .execute(&self.db)
        .await
        .map_err(|e| e.to_string())?;
        Ok(())
    }
}

fn unix_now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs() as i64
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{builtins::register_default_tools, executor::ToolRegistry, policy::ToolPolicy};
    use serde_json::json;

    #[tokio::test]
    async fn scoped_approval_postcondition_verification_and_restart_consent_preservation() {
        let dir = tempfile::tempdir().unwrap();
        let db_path = dir.path().join("agent.db");
        let workspace = dir.path().join("ws");
        std::fs::create_dir_all(&workspace).unwrap();

        let make_runtime = || {
            let mut reg = ToolRegistry::new();
            register_default_tools(&mut reg, Some(workspace.clone()), None);
            let mut policy = ToolPolicy {
                enabled: true,
                ..ToolPolicy::default()
            };
            policy.allowed.insert("system_information".into());
            policy.allowed.insert("workspace_write_note".into());
            policy.allowed.insert("workspace_read_file".into());
            Arc::new(ToolExecutor::new(reg, policy))
        };

        let rt1 = TaskRuntime::open(&db_path, make_runtime()).await.unwrap();
        let task = rt1
            .create_task(
                "sess-1",
                "Inspect system then write & verify a note",
                vec![
                    StepInput {
                        name: "check_host".into(),
                        tool: "system_information".into(),
                        arguments: json!({}),
                        depends_on: vec![],
                        max_attempts: 2,
                    },
                    StepInput {
                        name: "write_note".into(),
                        tool: "workspace_write_note".into(),
                        arguments: json!({"path": "notes/test.txt", "content": "hello yuna"}),
                        depends_on: vec![0],
                        max_attempts: 2,
                    },
                    StepInput {
                        name: "read_back".into(),
                        tool: "workspace_read_file".into(),
                        arguments: json!({"path": "notes/test.txt"}),
                        depends_on: vec![1],
                        max_attempts: 2,
                    },
                ],
            )
            .await
            .unwrap();

        // First run: step 0 (Safe) completes, step 1 (Sensitive) pauses for scoped confirmation.
        let paused = rt1.run_task(&task.task_id).await.unwrap();
        assert_eq!(paused.status, TaskStatus::PausedConfirmation);
        assert_eq!(paused.steps[0].status, StepStatus::Completed);
        assert_eq!(paused.steps[1].status, StepStatus::PausedConfirmation);
        assert_eq!(paused.pending_approvals.len(), 1);
        let appr = paused.pending_approvals[0].clone();
        drop(rt1);

        // Simulate abrupt server restart: startup recovery MUST NOT auto-approve step 1.
        let rt2 = TaskRuntime::open(&db_path, make_runtime()).await.unwrap();
        let recovered = rt2.recover_on_startup().await.unwrap();
        assert!(recovered.is_empty());
        let still_paused = rt2.get_task(&task.task_id).await.unwrap();
        assert_eq!(still_paused.status, TaskStatus::PausedConfirmation);

        // Wrong fingerprint is rejected.
        assert!(
            rt2.approve_and_resume(&task.task_id, &appr.step_id, &appr.approval_id, "wrong")
                .await
                .is_err()
        );

        // Exact scoped approval consumes one-use record, verifies postcondition, and finishes step 2.
        let done = rt2
            .approve_and_resume(
                &task.task_id,
                &appr.step_id,
                &appr.approval_id,
                &appr.fingerprint,
            )
            .await
            .unwrap();
        assert_eq!(done.status, TaskStatus::Completed);
        assert_eq!(done.steps[1].status, StepStatus::Completed);
        assert_eq!(done.steps[2].status, StepStatus::Completed);
        assert_eq!(done.steps[2].output["content"], "hello yuna");

        // Replaying the consumed approval fails closed.
        assert!(
            rt2.approve_and_resume(
                &task.task_id,
                &appr.step_id,
                &appr.approval_id,
                &appr.fingerprint,
            )
            .await
            .is_err()
        );
    }
}
