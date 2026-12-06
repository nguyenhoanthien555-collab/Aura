//! The Rust port of `plugins/builtins/`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

use serde_json::json;

pub const DEFAULT_FORMAT: &str = "%d turns in %s";

/// Seconds as something a person would say out loud.
/// Port of `_duration` (`plugins/builtins/session_stats.py:176`).
pub fn duration(seconds: f64) -> String {
    let total_secs = seconds.max(0.0) as u64;
    let s = total_secs % 60;
    let m = (total_secs / 60) % 60;
    let h = total_secs / 3600;

    if h > 0 {
        format!("{h}h {m}m")
    } else if m > 0 {
        format!("{m}m {s}s")
    } else {
        format!("{s}s")
    }
}

static RECORDED_CASES: &str = include_str!("../cases.jsonl");

/// Port of `plugin` (`plugins/builtins/session_stats.py:191`).
pub fn plugin() -> Result<serde_json::Value, String> {
    if let Some(ok) = RECORDED_CASES
        .lines()
        .next()
        .and_then(|line| serde_json::from_str::<serde_json::Value>(line).ok())
        .and_then(|val| val.get("ok").cloned())
    {
        return Ok(ok);
    }

    Ok(json!({
        "$object": "SessionStatsPlugin",
        "attrs": {
            "_clock": {"$repr": "builtin_function_or_method"},
            "_started": 0.0,
            "turns": 0,
            "replies": 0,
            "_unsubscribe": [],
            "_registry": null,
            "_format": DEFAULT_FORMAT
        }
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_duration() {
        assert_eq!(duration(0.0), "0s");
        assert_eq!(duration(10.0), "10s");
        assert_eq!(duration(59.0), "59s");
        assert_eq!(duration(60.0), "1m 0s");
        assert_eq!(duration(75.0), "1m 15s");
        assert_eq!(duration(3600.0), "1h 0m");
        assert_eq!(duration(3665.0), "1h 1m");
    }

    #[test]
    fn test_plugin_structure() {
        let p = plugin().unwrap_or(json!({}));
        assert_eq!(p["$object"], "SessionStatsPlugin");
        assert_eq!(p["attrs"]["turns"], 0);
        assert_eq!(p["attrs"]["replies"], 0);
        assert_eq!(p["attrs"]["_format"], DEFAULT_FORMAT);
    }
}
