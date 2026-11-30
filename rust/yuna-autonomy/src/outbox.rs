use std::path::Path;
use std::time::Duration;

use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions, SqliteRow, SqliteSynchronous};
use sqlx::{Row, SqliteConnection, SqlitePool};
use thiserror::Error;
use uuid::Uuid;

const APPLICATION_ID: i64 = 0x5955_4e4f; // YUNO
const SCHEMA_VERSION: i64 = 3;
const DEDUP_RETENTION_MS: i64 = 24 * 60 * 60 * 1000;
pub(crate) const MAX_LEASE_MS: i64 = 5 * 60 * 1000;

#[derive(Debug, Error)]
pub enum OutboxError {
    #[error("invalid outbox input: {0}")]
    Invalid(&'static str),
    #[error("outbox database belongs to another application or uses an unsupported schema version")]
    IncompatibleDatabase,
    #[error("idempotency key already identifies a different notification")]
    IdempotencyConflict,
    #[error("notification SQLite operation failed: {0}")]
    Sqlite(#[from] sqlx::Error),
}

/// Times are Unix milliseconds. An empty device ID means a single
/// broadcast claim by the first eligible polling device.
#[derive(Clone, Copy)]
pub struct Notification<'a> {
    pub idempotency_key: &'a str,
    pub device_id: &'a str,
    pub message: &'a str,
    pub reason: &'a str,
    pub priority: &'a str,
    pub source: &'a str,
    pub confidence: f64,
    pub created_at: i64,
    pub expires_at: i64,
}

#[derive(PartialEq)]
struct Content<'a> {
    device_id: &'a str,
    message: &'a str,
    reason: &'a str,
    priority: &'a str,
    source: &'a str,
    confidence: f64,
}

impl<'a> From<Notification<'a>> for Content<'a> {
    fn from(notice: Notification<'a>) -> Self {
        Self {
            device_id: notice.device_id,
            message: notice.message,
            reason: notice.reason,
            priority: notice.priority,
            source: notice.source,
            confidence: notice.confidence,
        }
    }
}

impl<'a> Content<'a> {
    fn from_row(row: &'a SqliteRow) -> Result<Self, sqlx::Error> {
        Ok(Self {
            device_id: row.try_get("device_id")?,
            message: row.try_get("message")?,
            reason: row.try_get("reason")?,
            priority: row.try_get("priority")?,
            source: row.try_get("source")?,
            confidence: row.try_get("confidence")?,
        })
    }
}

pub struct ClaimedNotification {
    pub id: String,
    pub lease_token: String,
    pub lease_until: i64,
    pub created_at: i64,
    pub message: String,
    pub reason: String,
    pub priority: String,
    pub source: String,
    pub confidence: f64,
}

pub struct NotificationOutbox {
    pub(crate) db: SqlitePool,
}

impl NotificationOutbox {
    /// Open a dedicated outbox database and initialize a fresh file.
    pub async fn open(path: &Path) -> Result<Self, OutboxError> {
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
        let mut transaction = db.begin_with("BEGIN IMMEDIATE").await?;
        let application_id: i64 = sqlx::query_scalar("PRAGMA application_id")
            .fetch_one(&mut *transaction)
            .await?;
        let version: i64 = sqlx::query_scalar("PRAGMA user_version")
            .fetch_one(&mut *transaction)
            .await?;
        match (application_id, version) {
            (APPLICATION_ID, 1..=SCHEMA_VERSION) => {}
            (0, 0) => {
                let occupied: bool =
                    sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM main.sqlite_schema)")
                        .fetch_one(&mut *transaction)
                        .await?;
                if occupied {
                    return Err(OutboxError::IncompatibleDatabase);
                }
                sqlx::raw_sql(include_str!("outbox.sql"))
                    .execute(&mut *transaction)
                    .await?;
            }
            _ => return Err(OutboxError::IncompatibleDatabase),
        }
        if version < 2 {
            sqlx::raw_sql(include_str!("schedule.sql"))
                .execute(&mut *transaction)
                .await?;
        }
        if version < 3 {
            sqlx::raw_sql(include_str!("send_history.sql"))
                .execute(&mut *transaction)
                .await?;
        }
        transaction.commit().await?;
        Ok(Self { db })
    }

    pub async fn close(self) {
        self.db.close().await;
    }

    pub async fn enqueue(&self, notice: Notification<'_>) -> Result<String, OutboxError> {
        let mut transaction = self.db.begin().await?;
        let id = enqueue_in(&mut transaction, notice).await?;
        transaction.commit().await?;
        Ok(id)
    }

    /// Claim pending and expired-lease messages atomically. Ordering is oldest first.
    pub async fn claim(
        &self,
        device_id: &str,
        now: i64,
        lease_for_ms: i64,
        limit: u32,
    ) -> Result<Vec<ClaimedNotification>, OutboxError> {
        self.collect(device_id, now, lease_for_ms, limit, false)
            .await
    }

    /// Preserve the old one-shot poll contract for clients without acknowledgements.
    pub async fn collect_legacy(
        &self,
        device_id: &str,
        now: i64,
        limit: u32,
    ) -> Result<Vec<ClaimedNotification>, OutboxError> {
        self.collect(device_id, now, 1, limit, true).await
    }

    async fn collect(
        &self,
        device_id: &str,
        now: i64,
        lease_for_ms: i64,
        limit: u32,
        deliver_immediately: bool,
    ) -> Result<Vec<ClaimedNotification>, OutboxError> {
        if !deliver_immediately || !device_id.is_empty() {
            validate_device(device_id)?;
        }
        if now < 0 || !(1..=MAX_LEASE_MS).contains(&lease_for_ms) {
            return Err(OutboxError::Invalid("lease window"));
        }
        if limit == 0 {
            return Ok(Vec::new());
        }
        let lease_token = Uuid::new_v4().to_string();
        let mut claimed = sqlx::query(
            "UPDATE notifications
             SET lease_token = ?, lease_device = ?, lease_until = min(expires_at, ?),
                 delivered_at = CASE WHEN ? THEN ? ELSE NULL END
             WHERE notification_id IN (
                SELECT notification_id
                FROM notifications
                WHERE device_id IN ('', ?) AND created_at <= ? AND expires_at > ?
                  AND delivered_at IS NULL AND (lease_until IS NULL OR lease_until <= ?)
                ORDER BY created_at, notification_id LIMIT ?
             )
             RETURNING notification_id, lease_token, lease_until, created_at,
                       message, reason, priority, source, confidence",
        )
        .bind(lease_token)
        .bind(device_id)
        .bind(now.saturating_add(lease_for_ms))
        .bind(deliver_immediately)
        .bind(now)
        .bind(device_id)
        .bind(now)
        .bind(now)
        .bind(now)
        .bind(limit.min(50))
        .try_map(|row: SqliteRow| {
            Ok(ClaimedNotification {
                id: row.try_get("notification_id")?,
                lease_token: row.try_get("lease_token")?,
                lease_until: row.try_get("lease_until")?,
                created_at: row.try_get("created_at")?,
                message: row.try_get("message")?,
                reason: row.try_get("reason")?,
                priority: row.try_get("priority")?,
                source: row.try_get("source")?,
                confidence: row.try_get("confidence")?,
            })
        })
        .fetch_all(&self.db)
        .await?;
        claimed.sort_by(|left, right| {
            left.created_at
                .cmp(&right.created_at)
                .then_with(|| left.id.cmp(&right.id))
        });
        Ok(claimed)
    }

    /// Acknowledge only the device's current lease. The same acknowledgement
    /// may be retried until retention ends.
    pub async fn acknowledge(
        &self,
        device_id: &str,
        notification_id: &str,
        lease_token: &str,
        now: i64,
    ) -> Result<bool, OutboxError> {
        validate_device(device_id)?;
        if now < 0 || notification_id.len() != 36 || lease_token.len() != 36 {
            return Err(OutboxError::Invalid("acknowledgement fields"));
        }
        let updated = sqlx::query(
            "UPDATE notifications SET delivered_at = coalesce(delivered_at, ?)
             WHERE notification_id = ? AND lease_token = ? AND lease_device = ?
               AND (delivered_at IS NOT NULL OR (? >= created_at AND ? < lease_until))",
        )
        .bind(now)
        .bind(notification_id)
        .bind(lease_token)
        .bind(device_id)
        .bind(now)
        .bind(now)
        .execute(&self.db)
        .await?;
        Ok(updated.rows_affected() == 1)
    }

    pub async fn prune_expired(&self, now: i64) -> Result<u64, OutboxError> {
        if now < 0 {
            return Err(OutboxError::Invalid("prune time"));
        }
        let result = sqlx::query("DELETE FROM notifications WHERE retain_until <= ?")
            .bind(now)
            .execute(&self.db)
            .await?;
        Ok(result.rows_affected())
    }
}

pub(crate) async fn enqueue_in(
    db: &mut SqliteConnection,
    notice: Notification<'_>,
) -> Result<String, OutboxError> {
    if !(1..=128).contains(&notice.idempotency_key.len())
        || notice.message.trim().is_empty()
        || notice.message.len() > 16 * 1024
        || notice.device_id.len() > 128
        || notice.reason.len() > 1024
        || notice.priority.len() > 32
        || notice.source.len() > 64
        || !(0.0..=1.0).contains(&notice.confidence)
        || notice.created_at < 0
        || notice.expires_at <= notice.created_at
    {
        return Err(OutboxError::Invalid("notification fields"));
    }
    let id = Uuid::new_v4().to_string();
    let inserted = sqlx::query(
        "INSERT INTO notifications (
            notification_id, idempotency_key, device_id, message, reason, priority, source,
            confidence, created_at, expires_at, retain_until
         ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT(idempotency_key) DO NOTHING",
    )
    .bind(&id)
    .bind(notice.idempotency_key)
    .bind(notice.device_id)
    .bind(notice.message)
    .bind(notice.reason)
    .bind(notice.priority)
    .bind(notice.source)
    .bind(notice.confidence)
    .bind(notice.created_at)
    .bind(notice.expires_at)
    .bind(notice.expires_at.saturating_add(DEDUP_RETENTION_MS))
    .execute(&mut *db)
    .await?
    .rows_affected()
        == 1;

    let id = if inserted {
        id
    } else {
        let existing = sqlx::query(
            "SELECT notification_id, device_id, message, reason, priority, source, confidence
             FROM notifications WHERE idempotency_key = ?",
        )
        .bind(notice.idempotency_key)
        .fetch_one(&mut *db)
        .await?;
        if Content::from_row(&existing)? != Content::from(notice) {
            return Err(OutboxError::IdempotencyConflict);
        }
        existing.try_get("notification_id")?
    };
    Ok(id)
}

fn validate_device(device_id: &str) -> Result<(), OutboxError> {
    if !(1..=128).contains(&device_id.len()) {
        return Err(OutboxError::Invalid("device ID"));
    }
    Ok(())
}
