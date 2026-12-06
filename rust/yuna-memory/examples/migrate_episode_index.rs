use std::path::Path;
use std::process::ExitCode;
use std::time::Duration;

use sqlx::sqlite::SqliteConnectOptions;
use sqlx::{ConnectOptions, Connection};

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let Some(path) = args.next().filter(|_| args.next().is_none()) else {
        eprintln!("Usage: migrate_episode_index <disposable database copy>");
        return ExitCode::from(2);
    };
    match migrate(Path::new(&path)).await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("Episode index rehearsal failed: {error}");
            ExitCode::FAILURE
        }
    }
}

async fn migrate(path: &Path) -> Result<(), Box<dyn std::error::Error>> {
    let report = yuna_memory::inspect(path).await?;
    if !report.integrity_ok || report.foreign_key_violations != 0 {
        return Err("database copy did not pass integrity checks".into());
    }
    if !report.table_rows.contains_key("episodic_memories") {
        return Err("the legacy episodic_memories table is missing".into());
    }
    let mut copy = SqliteConnectOptions::new()
        .filename(path)
        .busy_timeout(Duration::from_secs(2))
        .connect()
        .await?;
    yuna_memory::episodes::migrate_search(&mut copy).await?;
    copy.close().await?;
    Ok(())
}
