pub mod arbiter;
pub mod chat_queue;
pub mod inner_mind;
pub mod outbox;
pub mod planner;
pub mod schedule;
pub mod simulated;

#[cfg(feature = "python")]
mod python;

async fn open_local_database(path: &std::path::Path) -> Result<sqlx::SqlitePool, sqlx::Error> {
    use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions, SqliteSynchronous};

    SqlitePoolOptions::new()
        .max_connections(4)
        .connect_with(
            SqliteConnectOptions::new()
                .filename(path)
                .create_if_missing(true)
                .synchronous(SqliteSynchronous::Full)
                .busy_timeout(std::time::Duration::from_secs(3)),
        )
        .await
}
