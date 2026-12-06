use std::{collections::BTreeSet, time::Duration};

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

use crate::autonomy_dial::{AutonomyLevel, KillSwitch};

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
    #[serde(default)]
    pub autonomy_level: AutonomyLevel,
    #[serde(skip)]
    pub kill_switch: Option<KillSwitch>,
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
            autonomy_level: AutonomyLevel::L1,
            kill_switch: None,
        }
    }
}

/// Outcome of evaluating Kill-Switch, `AutonomyLevel` (`L0..L4`), and all 5 `ToolPolicy` gates.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub enum PolicyGateDecision {
    Allow,
    ConfirmationRequired { code: &'static str, reason: String },
    Denied { code: &'static str, reason: String },
}

impl ToolPolicy {
    pub fn with_autonomy_level(mut self, level: AutonomyLevel) -> Self {
        self.autonomy_level = level;
        self
    }

    pub fn with_kill_switch(mut self, kill_switch: KillSwitch) -> Self {
        self.kill_switch = Some(kill_switch);
        self
    }

    pub fn is_killed(&self) -> bool {
        self.kill_switch
            .as_ref()
            .is_some_and(KillSwitch::is_triggered)
    }

    pub fn timeout(&self) -> Duration {
        Duration::from_secs(self.timeout_secs.clamp(1, 300))
    }

    pub fn is_allowed(&self, tool_name: &str) -> bool {
        if self.is_killed() {
            return false;
        }
        self.allow_all || self.allowed.contains(tool_name)
    }

    pub fn is_auto_approved(&self, risk: ToolRisk) -> bool {
        if self.is_killed() {
            return false;
        }
        self.auto_approve.contains(&risk)
    }

    /// Evaluate Kill-Switch + all 5 mandatory policy gates + `AutonomyLevel` (`L0..L4`).
    #[allow(clippy::too_many_arguments)]
    pub fn evaluate_gates(
        &self,
        tool_name: &str,
        registered: bool,
        risk: ToolRisk,
        side_effect: SideEffect,
        args: &Value,
        has_valid_approval: bool,
        autonomous: bool,
    ) -> PolicyGateDecision {
        // Gate 0: Global Kill-Switch always wins.
        if self.is_killed() {
            let reason = self
                .kill_switch
                .as_ref()
                .map(|ks| ks.snapshot().reason)
                .filter(|r| !r.is_empty())
                .unwrap_or_else(|| "Kill-Switch is active.".into());
            return PolicyGateDecision::Denied {
                code: "kill_switch_active",
                reason,
            };
        }

        // Gate 1: Tools enabled at all.
        if !self.enabled {
            return PolicyGateDecision::Denied {
                code: "tools_disabled",
                reason: "Tools are disabled by policy.".into(),
            };
        }

        // Gate 2: Registered.
        if !registered {
            return PolicyGateDecision::Denied {
                code: "tool_not_found",
                reason: format!("Requested tool '{tool_name}' is not registered."),
            };
        }

        // Gate 3: Allowlist (+ AutonomyLevel dial gate for autonomous invocations).
        if !self.is_allowed(tool_name) {
            return PolicyGateDecision::Denied {
                code: "not_allowed",
                reason: format!("Tool '{tool_name}' is not permitted by allowlist."),
            };
        }

        if autonomous && !self.autonomy_level.permits_autonomous_tool(risk, side_effect) {
            return PolicyGateDecision::Denied {
                code: "autonomy_level_blocked",
                reason: format!(
                    "Autonomy level {} does not permit {:?} ({:?}) autonomous tool execution.",
                    self.autonomy_level.as_str(),
                    risk,
                    side_effect
                ),
            };
        }

        // Gate 5 (schema check before approval prompt so bad args fail immediately).
        if let Err(reason) = validate_arguments(args) {
            return PolicyGateDecision::Denied {
                code: "invalid_arguments",
                reason: reason.into(),
            };
        }

        // Gate 4: Risk auto-approval / AutonomyLevel auto-approval OR scoped fingerprint grant.
        let auto_ok = if autonomous {
            self.is_auto_approved(risk)
                && self
                    .autonomy_level
                    .can_auto_execute_autonomous(risk, side_effect)
        } else {
            self.is_auto_approved(risk)
        };

        if auto_ok || has_valid_approval {
            PolicyGateDecision::Allow
        } else {
            PolicyGateDecision::ConfirmationRequired {
                code: "confirmation_required",
                reason: "Explicit scoped confirmation required for this tool invocation.".into(),
            }
        }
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

    #[test]
    fn policy_gates_enforce_kill_switch_and_autonomy_levels() {
        let ks = KillSwitch::new();
        let mut policy = ToolPolicy {
            enabled: true,
            allow_all: true,
            ..ToolPolicy::default()
        }
        .with_kill_switch(ks.clone());
        let args = json!({"query": "status"});

        // L1 permits Safe+ReadOnly autonomously, blocks Mutating or Sensitive.
        assert_eq!(
            policy.evaluate_gates("read_info", true, ToolRisk::Safe, SideEffect::ReadOnly, &args, false, true),
            PolicyGateDecision::Allow
        );
        assert!(matches!(
            policy.evaluate_gates("write_note", true, ToolRisk::Safe, SideEffect::Mutating, &args, false, true),
            PolicyGateDecision::Denied { code: "autonomy_level_blocked", .. }
        ));

        // L2 permits proposing Sensitive, requiring confirmation without scoped grant.
        policy.autonomy_level = AutonomyLevel::L2;
        assert!(matches!(
            policy.evaluate_gates("edit_note", true, ToolRisk::Sensitive, SideEffect::Mutating, &args, false, true),
            PolicyGateDecision::ConfirmationRequired { code: "confirmation_required", .. }
        ));
        assert_eq!(
            policy.evaluate_gates("edit_note", true, ToolRisk::Sensitive, SideEffect::Mutating, &args, true, true),
            PolicyGateDecision::Allow
        );

        // L0 blocks autonomous execution altogether.
        policy.autonomy_level = AutonomyLevel::L0;
        assert!(matches!(
            policy.evaluate_gates("read_info", true, ToolRisk::Safe, SideEffect::ReadOnly, &args, true, true),
            PolicyGateDecision::Denied { code: "autonomy_level_blocked", .. }
        ));

        // Kill-Switch immediately denies everything, including user-directed calls.
        policy.autonomy_level = AutonomyLevel::L4;
        ks.trigger("hotkey:Ctrl+Shift+Y");
        assert!(!policy.is_allowed("read_info"));
        assert!(!policy.is_auto_approved(ToolRisk::Safe));
        assert!(matches!(
            policy.evaluate_gates("read_info", true, ToolRisk::Safe, SideEffect::ReadOnly, &args, true, false),
            PolicyGateDecision::Denied { code: "kill_switch_active", .. }
        ));
    }
}
