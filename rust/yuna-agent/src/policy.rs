use std::{collections::BTreeSet, time::Duration};

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

pub const MAX_ARGUMENT_DEPTH: usize = 3;
pub const MAX_ARGUMENT_BYTES: usize = 32 * 1024;
pub const MAX_OUTPUT_CHARS: usize = 4_000;
pub const DEFAULT_TOOL_TIMEOUT: Duration = Duration::from_secs(30);

const SENSITIVE_ARG_KEYS: &[&str] = &[
    "password",
    "secret",
    "token",
    "key",
    "auth",
    "credential",
    "private_key",
    "access_token",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum ToolRisk {
    Safe,
    Sensitive,
    Dangerous,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SideEffect {
    ReadOnly,
    Mutating,
    External,
    Unknown,
}

/// Closed-by-default tool permission policy matching `tools/executor.py::ToolPolicy`.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ToolPolicy {
    pub enabled: bool,
    pub allowed: BTreeSet<String>,
    pub allow_all: bool,
    pub auto_approve: BTreeSet<ToolRisk>,
    pub timeout_secs: u64,
}

impl Default for ToolPolicy {
    fn default() -> Self {
        let mut auto_approve = BTreeSet::new();
        auto_approve.insert(ToolRisk::Safe);
        Self {
            enabled: false,
            allowed: BTreeSet::new(),
            allow_all: false,
            auto_approve,
            timeout_secs: DEFAULT_TOOL_TIMEOUT.as_secs(),
        }
    }
}

impl ToolPolicy {
    pub fn timeout(&self) -> Duration {
        Duration::from_secs(self.timeout_secs.clamp(1, 300))
    }

    pub fn is_allowed(&self, tool_name: &str) -> bool {
        self.allow_all || self.allowed.contains(tool_name)
    }

    pub fn is_auto_approved(&self, risk: ToolRisk) -> bool {
        self.auto_approve.contains(&risk)
    }
}

/// Recursively redact sensitive parameters before persistence or logging.
pub fn redact_arguments(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            let mut out = Map::with_capacity(map.len());
            for (k, v) in map {
                let lowered = k.to_lowercase();
                if SENSITIVE_ARG_KEYS.iter().any(|needle| lowered.contains(needle)) {
                    out.insert(k.clone(), Value::String("[REDACTED]".into()));
                } else {
                    out.insert(k.clone(), redact_arguments(v));
                }
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(redact_arguments).collect()),
        other => other.clone(),
    }
}

/// Canonical JSON serialization with sorted keys for deterministic fingerprints.
fn canonicalize(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            let mut sorted: Vec<(&String, &Value)> = map.iter().collect();
            sorted.sort_by(|a, b| a.0.cmp(b.0));
            let mut out = Map::with_capacity(map.len());
            for (k, v) in sorted {
                out.insert(k.clone(), canonicalize(v));
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(canonicalize).collect()),
        other => other.clone(),
    }
}

/// Deterministic SHA-256 invocation fingerprint binding a confirmation to exact tool + args.
pub fn invocation_fingerprint(tool_name: &str, args: &Value) -> String {
    let payload = serde_json::json!({
        "tool": tool_name,
        "arguments": canonicalize(args),
    });
    let bytes = serde_json::to_vec(&payload).unwrap_or_default();
    let digest = Sha256::digest(&bytes);
    let mut hex = String::with_capacity(64);
    for byte in digest {
        hex.push_str(&format!("{byte:02x}"));
    }
    hex
}

pub fn validate_arguments(args: &Value) -> Result<(), &'static str> {
    if !args.is_object() {
        return Err("arguments must be a JSON object");
    }
    let encoded_len = serde_json::to_vec(args).map(|b| b.len()).unwrap_or(usize::MAX);
    if encoded_len > MAX_ARGUMENT_BYTES {
        return Err("arguments exceed maximum byte limit");
    }
    check_depth(args, 0)
}

fn check_depth(value: &Value, depth: usize) -> Result<(), &'static str> {
    if depth > MAX_ARGUMENT_DEPTH {
        return Err("arguments exceed maximum nesting depth");
    }
    match value {
        Value::Object(map) => {
            for v in map.values() {
                check_depth(v, depth + 1)?;
            }
        }
        Value::Array(items) => {
            for v in items {
                check_depth(v, depth + 1)?;
            }
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn fingerprint_is_key_order_independent_and_redaction_is_recursive() {
        let a = json!({"b": 2, "a": 1});
        let b = json!({"a": 1, "b": 2});
        assert_eq!(
            invocation_fingerprint("demo", &a),
            invocation_fingerprint("demo", &b)
        );
        assert_ne!(
            invocation_fingerprint("demo", &a),
            invocation_fingerprint("other", &a)
        );

        let redacted = redact_arguments(&json!({
            "user": "thien",
            "api_key": "secret123",
            "nested": {"access_token": "abc", "safe": 42}
        }));
        assert_eq!(redacted["api_key"], "[REDACTED]");
        assert_eq!(redacted["nested"]["access_token"], "[REDACTED]");
        assert_eq!(redacted["nested"]["safe"], 42);
    }
}
