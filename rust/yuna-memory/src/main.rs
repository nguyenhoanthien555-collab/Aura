use std::path::Path;
use std::process::ExitCode;

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let Some(path) = args.next().filter(|_| args.next().is_none()) else {
        eprintln!("Usage: yuna-memory <existing SQLite database>");
        return ExitCode::from(2);
    };
    let report = match yuna_memory::inspect(Path::new(&path)).await {
        Ok(report) => report,
        Err(error) => {
            eprintln!("SQLite inventory failed: {error}");
            return ExitCode::FAILURE;
        }
    };
    match serde_json::to_string_pretty(&report) {
        Ok(output) => println!("{output}"),
        Err(error) => {
            eprintln!("Could not encode inventory: {error}");
            return ExitCode::FAILURE;
        }
    }
    ExitCode::from(u8::from(
        !report.integrity_ok || report.foreign_key_violations != 0,
    ))
}
