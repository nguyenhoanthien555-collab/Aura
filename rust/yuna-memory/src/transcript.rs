use std::path::Path;

use sqlx::sqlite::{SqlitePoolOptions, SqliteRow};
use sqlx::{Row, SqlitePool};

use crate::read_only_options;

const DEFAULT_SESSION: &str = "default";
const MAX_RECENT_ROWS: u32 = 128;

#[derive(Debug, PartialEq, Eq)]
pub struct Message {
    pub id: i64,
    pub role: String,
    pub content: String,
    pub timestamp: String,
}

pub struct LegacyTranscript {
    db: SqlitePool,
}

impl LegacyTranscript {
    pub async fn open(path: &Path) -> Result<Self, sqlx::Error> {
        let db = SqlitePoolOptions::new()
            .max_connections(2)
            .connect_with(read_only_options(path))
            .await?;
        sqlx::query("SELECT id, role, content, timestamp FROM main.messages LIMIT 0")
            .execute(&db)
            .await?;
        Ok(Self { db })
    }

    /// Match the existing MemoryManager ordering and session filter. Rows
    /// created before session IDs belong exclusively to the default session.
    pub async fn get_recent(
        &self,
        session_id: &str,
        limit: u32,
    ) -> Result<Vec<Message>, sqlx::Error> {
        let limit = limit.min(MAX_RECENT_ROWS);
        if limit == 0 {
            return Ok(Vec::new());
        }
        let mut snapshot = self.db.begin().await?;
        let session_column: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT 1 FROM pragma_table_info('messages', 'main') WHERE lower(name) = 'session_id')",
        )
        .fetch_one(&mut *snapshot)
        .await?;
        let query = if session_column {
            sqlx::query(
                "SELECT id, role, content, timestamp FROM main.messages
                 WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            )
            .bind(session_id)
            .bind(limit)
        } else if session_id == DEFAULT_SESSION {
            sqlx::query(
                "SELECT id, role, content, timestamp FROM main.messages ORDER BY id DESC LIMIT ?",
            )
            .bind(limit)
        } else {
            return Ok(Vec::new());
        };
        let entries = query
            .try_map(|row: SqliteRow| {
                Ok(Message {
                    id: row.try_get("id")?,
                    role: row.try_get("role")?,
                    content: row.try_get("content")?,
                    timestamp: row.try_get("timestamp")?,
                })
            })
            .fetch_all(&mut *snapshot)
            .await?;
        snapshot.commit().await?;
        Ok(entries)
    }

    pub async fn close(&self) {
        self.db.close().await;
    }
}
