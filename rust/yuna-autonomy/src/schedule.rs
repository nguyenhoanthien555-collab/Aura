use sqlx::{Row, SqlitePool};
use uuid::Uuid;

use crate::outbox::{MAX_LEASE_MS, Notification, NotificationOutbox, OutboxError, enqueue_in};

const MAX_CADENCE_MS: i64 = 7 * 24 * 60 * 60 * 1000;
const SEND_HISTORY_LIMIT: u32 = 64;

pub struct ScheduledSend<'a> {
    pub sent_at: &'a str,
    pub category: &'a str,
    pub notice: Notification<'a>,
}

pub struct Schedule<'a> {
    db: &'a SqlitePool,
}

pub struct ProactiveTick {
    name: String,
    scheduled_for: i64,
    lease_token: String,
    pub lease_until: i64,
    pub attempt: i64,
}

impl ProactiveTick {
    pub fn name(&self) -> &str {
        &self.name
    }

    pub fn scheduled_for(&self) -> i64 {
        self.scheduled_for
    }
}

impl NotificationOutbox {
    pub fn proactive_schedule(&self) -> Schedule<'_> {
        Schedule { db: &self.db }
    }
}

impl Schedule<'_> {
    /// Register a periodic policy tick. Re-registering keeps its pending time
    /// and lease while updating the interval for subsequent ticks.
    pub async fn register(
        &self,
        name: &str,
        first_due: i64,
        cadence_ms: i64,
    ) -> Result<(), OutboxError> {
        validate_time(first_due)?;
        if !(1..=64).contains(&name.len()) || !(1000..=MAX_CADENCE_MS).contains(&cadence_ms) {
            return Err(OutboxError::Invalid("schedule fields"));
        }
        sqlx::query(
            "INSERT INTO proactive_schedule (name, cadence_ms, scheduled_for, available_at)
             VALUES (?, ?, ?, ?)
             ON CONFLICT(name) DO UPDATE SET cadence_ms = excluded.cadence_ms
             WHERE cadence_ms != excluded.cadence_ms",
        )
        .bind(name)
        .bind(cadence_ms)
        .bind(first_due)
        .bind(first_due)
        .execute(self.db)
        .await?;
        Ok(())
    }

    /// Atomically claim one due tick across scheduler processes.
    pub async fn claim_due(
        &self,
        now: i64,
        lease_for_ms: i64,
    ) -> Result<Option<ProactiveTick>, OutboxError> {
        validate_time(now)?;
        if !(1..=MAX_LEASE_MS).contains(&lease_for_ms) {
            return Err(OutboxError::Invalid("schedule lease"));
        }
        let lease_token = Uuid::new_v4().to_string();
        let tick = sqlx::query(
            "UPDATE proactive_schedule
             SET lease_token = ?, lease_started_at = ?, lease_until = ?, attempts = attempts + 1
             WHERE name = (
                 SELECT name FROM proactive_schedule
                 WHERE available_at <= ? AND (lease_until IS NULL OR lease_until <= ?)
                 ORDER BY available_at, name LIMIT 1
             )
             RETURNING name, scheduled_for, lease_token, lease_until, attempts",
        )
        .bind(lease_token)
        .bind(now)
        .bind(now + lease_for_ms)
        .bind(now)
        .bind(now)
        .try_map(|row: sqlx::sqlite::SqliteRow| {
            Ok(ProactiveTick {
                name: row.try_get("name")?,
                scheduled_for: row.try_get("scheduled_for")?,
                lease_token: row.try_get("lease_token")?,
                lease_until: row.try_get("lease_until")?,
                attempt: row.try_get("attempts")?,
            })
        })
        .fetch_optional(self.db)
        .await?;
        Ok(tick)
    }

    /// Finish a live tick and commit any resulting notification in the same
    /// transaction. The schedule derives its own notification key from the
    /// job and its due time. Advance from the current time to skip missed
    /// intervals after downtime.
    pub async fn complete(
        &self,
        tick: &ProactiveTick,
        now: i64,
        notice: Option<Notification<'_>>,
    ) -> Result<bool, OutboxError> {
        self.complete_tick(tick, now, notice, None).await
    }

    pub async fn complete_send(
        &self,
        tick: &ProactiveTick,
        now: i64,
        send: ScheduledSend<'_>,
    ) -> Result<bool, OutboxError> {
        if send.sent_at.is_empty()
            || send.sent_at.len() > 48
            || send.category.is_empty()
            || send.category.len() > 32
        {
            return Err(OutboxError::Invalid("proactive send history fields"));
        }
        self.complete_tick(
            tick,
            now,
            Some(send.notice),
            Some((send.sent_at, send.category)),
        )
        .await
    }

    pub async fn recent_sends(
        &self,
        schedule: &str,
    ) -> Result<Vec<(String, String, String)>, OutboxError> {
        let mut rows = sqlx::query_as(
            "SELECT sent_at, category, message FROM proactive_send_history
             WHERE schedule = ? ORDER BY id DESC LIMIT ?",
        )
        .bind(schedule)
        .bind(SEND_HISTORY_LIMIT)
        .fetch_all(self.db)
        .await?;
        rows.reverse();
        Ok(rows)
    }

    async fn complete_tick(
        &self,
        tick: &ProactiveTick,
        now: i64,
        notice: Option<Notification<'_>>,
        receipt: Option<(&str, &str)>,
    ) -> Result<bool, OutboxError> {
        validate_time(now)?;
        let mut transaction = self.db.begin().await?;
        let updated = sqlx::query(
            "UPDATE proactive_schedule
             SET scheduled_for = ? + cadence_ms, available_at = ? + cadence_ms, attempts = 0,
                 lease_token = NULL, lease_started_at = NULL, lease_until = NULL
             WHERE name = ? AND lease_token = ? AND lease_started_at <= ? AND lease_until > ?",
        )
        .bind(now)
        .bind(now)
        .bind(tick.name())
        .bind(&tick.lease_token)
        .bind(now)
        .bind(now)
        .execute(&mut *transaction)
        .await?
        .rows_affected()
            == 1;
        if let (true, Some(notice)) = (updated, notice) {
            let key = format!("tick:{}:{}", tick.name(), tick.scheduled_for());
            enqueue_in(
                &mut transaction,
                Notification {
                    idempotency_key: &key,
                    ..notice
                },
            )
            .await?;
            if let Some((sent_at, category)) = receipt {
                sqlx::query(
                    "INSERT INTO proactive_send_history (schedule, sent_at, category, message)
                     VALUES (?, ?, ?, ?)",
                )
                .bind(tick.name())
                .bind(sent_at)
                .bind(category)
                .bind(notice.message)
                .execute(&mut *transaction)
                .await?;
                sqlx::query(
                    "DELETE FROM proactive_send_history WHERE schedule = ? AND id NOT IN (
                         SELECT id FROM proactive_send_history WHERE schedule = ? ORDER BY id DESC LIMIT ?
                     )",
                )
                .bind(tick.name())
                .bind(tick.name())
                .bind(SEND_HISTORY_LIMIT)
                .execute(&mut *transaction)
                .await?;
            }
        }
        transaction.commit().await?;
        Ok(updated)
    }

    /// Retry after 1 or 2 seconds, at most the configured cadence. After
    /// the third failed attempt, move on to the next regular tick.
    pub async fn retry(&self, tick: &ProactiveTick, now: i64) -> Result<bool, OutboxError> {
        validate_time(now)?;
        let updated = sqlx::query(
            "UPDATE proactive_schedule
             SET scheduled_for = CASE WHEN attempts >= 3 THEN ? + cadence_ms ELSE scheduled_for END,
                 available_at = ? + CASE
                    WHEN attempts >= 3 THEN cadence_ms
                    WHEN attempts = 1 THEN min(cadence_ms, 1000)
                    ELSE min(cadence_ms, 2000)
                 END,
                 attempts = CASE WHEN attempts >= 3 THEN 0 ELSE attempts END,
                 lease_token = NULL, lease_started_at = NULL, lease_until = NULL
             WHERE name = ? AND lease_token = ? AND lease_started_at <= ? AND lease_until > ?",
        )
        .bind(now)
        .bind(now)
        .bind(tick.name())
        .bind(&tick.lease_token)
        .bind(now)
        .bind(now)
        .execute(self.db)
        .await?
        .rows_affected()
            == 1;
        Ok(updated)
    }
}

fn validate_time(now: i64) -> Result<(), OutboxError> {
    if !(0..=i64::MAX - MAX_CADENCE_MS).contains(&now) {
        return Err(OutboxError::Invalid("schedule time"));
    }
    Ok(())
}
