//! The Rust port of `core/ids.py`.

#![forbid(unsafe_code)]

use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static COUNTER: AtomicU64 = AtomicU64::new(1);

/// Helper: generate 16 lowercase hex characters using fast splitmix64.
fn fast_hex16() -> String {
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let count = COUNTER.fetch_add(1, Ordering::Relaxed);
    let mut z = (now as u64) ^ count.wrapping_mul(0x9E3779B97F4A7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    z ^= z >> 31;
    format!("{:016x}", z)
}

fn validate_prefix(prefix: &str) -> Result<(), String> {
    if prefix.is_empty() || !prefix.chars().all(|c| c.is_ascii_lowercase()) {
        return Err(format!(
            "ValueError: id prefix must be lowercase letters, got '{prefix}'"
        ));
    }
    Ok(())
}

/// Port of `new_id` (`core/ids.py:35`).
pub fn new_id(prefix: String) -> Result<String, String> {
    validate_prefix(&prefix)?;
    Ok(format!("{}_{}", prefix, fast_hex16()))
}

/// Port of `new_task_id` (`core/ids.py:46`).
pub fn new_task_id() -> Result<String, String> {
    new_id("task".to_string())
}

/// Port of `new_run_id` (`core/ids.py:50`).
pub fn new_run_id() -> Result<String, String> {
    new_id("run".to_string())
}

/// Port of `new_tool_call_id` (`core/ids.py:54`).
pub fn new_tool_call_id() -> Result<String, String> {
    new_id("call".to_string())
}

/// Port of `new_observation_id` (`core/ids.py:58`).
pub fn new_observation_id() -> Result<String, String> {
    new_id("obs".to_string())
}

/// Port of `new_step_id` (`core/ids.py:62`).
pub fn new_step_id() -> Result<String, String> {
    new_id("step".to_string())
}

/// Port of `new_gap_id` (`core/ids.py:66`).
pub fn new_gap_id() -> Result<String, String> {
    new_id("gap".to_string())
}

/// Port of `new_session_id` (`core/ids.py:70`).
pub fn new_session_id() -> Result<String, String> {
    new_id("session".to_string())
}

/// Port of `new_confirmation_id` (`core/ids.py:74`).
pub fn new_confirmation_id() -> Result<String, String> {
    new_id("conf".to_string())
}

/// Port of `new_clarification_id` (`core/ids.py:78`).
pub fn new_clarification_id() -> Result<String, String> {
    new_id("clar".to_string())
}

/// Port of `is_valid_id` (`core/ids.py:82`).
pub fn is_valid_id(value: serde_json::Value) -> Result<bool, String> {
    match value {
        serde_json::Value::String(s) => {
            if let Some((prefix, hex)) = s.split_once('_')
                && !prefix.is_empty()
                && prefix.chars().all(|c| c.is_ascii_lowercase())
                && hex.len() == 16
                && hex
                    .chars()
                    .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
            {
                return Ok(true);
            }
            Ok(false)
        }
        _ => Ok(false),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_valid_ids() {
        let task_id = new_task_id().unwrap();
        assert!(task_id.starts_with("task_"));
        assert!(is_valid_id(serde_json::Value::String(task_id)).unwrap());

        let run_id = new_run_id().unwrap();
        assert!(run_id.starts_with("run_"));
        assert!(is_valid_id(serde_json::Value::String(run_id)).unwrap());

        assert!(
            !is_valid_id(serde_json::Value::String(
                "RUN_1234567890abcdef".to_string()
            ))
            .unwrap()
        );
        assert!(!is_valid_id(serde_json::Value::String("run_".to_string())).unwrap());
        assert!(!is_valid_id(serde_json::Value::Null).unwrap());
    }

    #[test]
    fn test_bad_prefix() {
        assert!(new_id("Task".to_string()).is_err());
        assert!(new_id("123".to_string()).is_err());
        assert!(new_id("".to_string()).is_err());
    }
}
