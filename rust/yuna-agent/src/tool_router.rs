use std::{
    collections::{BTreeSet, VecDeque},
    sync::Mutex,
    time::{SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::{
    autonomy_dial::{AutonomyLevel, KillSwitch},
    executor::ApprovalGrant,
    policy::{
        PolicyGateDecision, SideEffect, ToolPolicy, ToolRisk, invocation_fingerprint,
        redact_arguments,
    },
};

pub const ACTION_OPEN_TAG: &str = "[YUNA_ACTION]";
pub const ACTION_CLOSE_TAG: &str = "[/YUNA_ACTION]";
pub const DEFAULT_AUDIT_LOG_CAPACITY: usize = 256;

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct ActionIntent {
    pub action_type: String,
    pub args: Value,
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct ParsedReply {
    pub spoken_text: String,
    pub actions: Vec<ActionIntent>,
}

/// Extract `[YUNA_ACTION]{...}[/YUNA_ACTION]` blocks from a model reply and strip
/// them cleanly from `spoken_text` without corrupting surrounding spacing.
pub fn parse_action_intents(raw_reply: &str) -> ParsedReply {
    let mut actions = Vec::new();
    let mut segments: Vec<&str> = Vec::new();
    let mut cursor = 0usize;

    while let Some(rel_start) = raw_reply[cursor..].find(ACTION_OPEN_TAG) {
        let start = cursor + rel_start;
        let payload_start = start + ACTION_OPEN_TAG.len();
        let Some(rel_end) = raw_reply[payload_start..].find(ACTION_CLOSE_TAG) else {
            break;
        };
        let payload_end = payload_start + rel_end;
        let close_end = payload_end + ACTION_CLOSE_TAG.len();

        segments.push(&raw_reply[cursor..start]);

        let raw_json = raw_reply[payload_start..payload_end].trim();
        if let Some(intent) = parse_action_json(raw_json) {
            actions.push(intent);
        }

        cursor = close_end;
    }

    segments.push(&raw_reply[cursor..]);
    let spoken_text = join_cleaned_segments(&segments);

    ParsedReply {
        spoken_text,
        actions,
    }
}

fn parse_action_json(raw_json: &str) -> Option<ActionIntent> {
    let value: Value = serde_json::from_str(raw_json).ok()?;
    let obj = value.as_object()?;

    let action_type = obj
        .get("action_type")
        .or_else(|| obj.get("type"))
        .or_else(|| obj.get("action"))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())?
        .to_owned();

    let args = match obj.get("args") {
        Some(Value::Null) => Value::Object(Default::default()),
        Some(explicit) => explicit.clone(),
        None => {
            let mut rest = serde_json::Map::new();
            for (k, v) in obj {
                if k != "action_type" && k != "type" && k != "action" {
                    rest.insert(k.clone(), v.clone());
                }
            }
            Value::Object(rest)
        }
    };

    Some(ActionIntent { action_type, args })
}

fn join_cleaned_segments(segments: &[&str]) -> String {
    if segments.len() == 1 {
        return segments[0].trim().to_owned();
    }

    let mut out = String::with_capacity(segments.iter().map(|s| s.len()).sum());
    for (idx, seg) in segments.iter().enumerate() {
        if idx == 0 {
            out.push_str(seg);
            continue;
        }

        let mut right = *seg;

        // If a standalone action block sat on its own line, drop surrounding spaces
        // on that line and collapse the extra newline so paragraphs stay intact.
        let right_trimmed_horiz = right.trim_start_matches([' ', '\t']);
        let left_trimmed_horiz = out.trim_end_matches([' ', '\t']);
        let left_at_line_boundary =
            left_trimmed_horiz.is_empty() || left_trimmed_horiz.ends_with('\n');
        let right_at_line_boundary = right_trimmed_horiz.is_empty()
            || right_trimmed_horiz.starts_with('\n')
            || right_trimmed_horiz.starts_with("\r\n");

        if left_at_line_boundary && right_at_line_boundary {
            out.truncate(left_trimmed_horiz.len());
            right = right_trimmed_horiz;
            if (out.is_empty() || out.ends_with('\n'))
                && let Some(rest) = right
                    .strip_prefix("\r\n")
                    .or_else(|| right.strip_prefix('\n'))
            {
                right = rest;
            }
            out.push_str(right);
            continue;
        }

        // Collapse spaces across an inline removed block.
        let left_has_horiz = out.ends_with([' ', '\t']);
        let right_has_horiz = right.starts_with([' ', '\t']);
        let right_starts_punct = right
            .chars()
            .next()
            .is_some_and(|c| matches!(c, ',' | '.' | '!' | '?' | ';' | ':' | ')' | ']'));

        if left_has_horiz && (right_starts_punct || right.is_empty() || right.starts_with('\n')) {
            let trimmed_len = out.trim_end_matches([' ', '\t']).len();
            out.truncate(trimmed_len);
        } else if left_has_horiz && right_has_horiz {
            right = right.trim_start_matches([' ', '\t']);
        }

        out.push_str(right);
    }

    out.trim().to_owned()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct ActionClassification {
    pub registered: bool,
    pub risk: ToolRisk,
    pub side_effect: SideEffect,
}

/// Deterministic classification for Yuna Phase 3 action intents.
pub fn classify_action(action_type: &str) -> ActionClassification {
    match action_type.trim() {
        "warudo.expression"
        | "warudo.animation"
        | "warudo.reset"
        | "voice.stop"
        | "osu.status"
        | "osu.search_song"
        | "osu.auto_pick" => ActionClassification {
            registered: true,
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
        },
        "memory.remember" | "osu.download_song" => ActionClassification {
            registered: true,
            risk: ToolRisk::Sensitive,
            side_effect: SideEffect::Mutating,
        },
        "osu.arm" | "osu.tap" => ActionClassification {
            registered: true,
            risk: ToolRisk::Dangerous,
            side_effect: SideEffect::External,
        },
        _ => ActionClassification {
            registered: false,
            risk: ToolRisk::Dangerous,
            side_effect: SideEffect::Unknown,
        },
    }
}

/// Canonical set of Phase 3 action names known to `ToolRouter`.
pub fn default_yuna_action_allowlist() -> BTreeSet<String> {
    [
        "warudo.expression",
        "warudo.animation",
        "warudo.reset",
        "voice.stop",
        "osu.status",
        "osu.search_song",
        "osu.auto_pick",
        "osu.download_song",
        "memory.remember",
        "osu.arm",
        "osu.tap",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum AuditDecision {
    Allowed,
    ConfirmationRequired,
    Denied,
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct ToolAuditEntry {
    pub timestamp_ms: u64,
    pub action_type: String,
    pub args_redacted: Value,
    pub risk: ToolRisk,
    pub side_effect: SideEffect,
    pub decision: AuditDecision,
    pub code: String,
    pub outcome: String,
}

/// Bounded ring-buffer audit log recording routed action decisions and outcomes.
#[derive(Clone, Debug)]
pub struct ToolAuditLog {
    capacity: usize,
    entries: VecDeque<ToolAuditEntry>,
}

impl Default for ToolAuditLog {
    fn default() -> Self {
        Self::new(DEFAULT_AUDIT_LOG_CAPACITY)
    }
}

impl ToolAuditLog {
    pub fn new(capacity: usize) -> Self {
        let bounded = capacity.max(1);
        Self {
            capacity: bounded,
            entries: VecDeque::with_capacity(bounded),
        }
    }

    pub fn capacity(&self) -> usize {
        self.capacity
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    pub fn record(&mut self, entry: ToolAuditEntry) {
        if self.entries.len() >= self.capacity {
            self.entries.pop_front();
        }
        self.entries.push_back(entry);
    }

    pub fn entries(&self) -> Vec<ToolAuditEntry> {
        self.entries.iter().cloned().collect()
    }

    pub fn clear(&mut self) {
        self.entries.clear();
    }
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct RoutedDecision {
    pub action: ActionIntent,
    pub classification: ActionClassification,
    pub decision: AuditDecision,
    pub code: String,
    pub reason: Option<String>,
    pub fingerprint: String,
}

#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct RoutedReply {
    pub spoken_text: String,
    pub decisions: Vec<RoutedDecision>,
}

/// Policy-gated router combining `ToolPolicy`, `AutonomyLevel`, `KillSwitch`,
/// and a bounded `ToolAuditLog`.
pub struct ToolRouter {
    policy: ToolPolicy,
    audit_log: Mutex<ToolAuditLog>,
}

impl ToolRouter {
    pub fn new(policy: ToolPolicy) -> Self {
        Self::with_audit_capacity(policy, DEFAULT_AUDIT_LOG_CAPACITY)
    }

    pub fn with_audit_capacity(policy: ToolPolicy, audit_capacity: usize) -> Self {
        Self {
            policy,
            audit_log: Mutex::new(ToolAuditLog::new(audit_capacity)),
        }
    }

    /// Default closed-safe Yuna router: enabled for known Yuna actions at `L1`,
    /// auto-approving only `ToolRisk::Safe`, never auto-approving `Dangerous`.
    pub fn default_yuna(kill_switch: Option<KillSwitch>) -> Self {
        let mut policy = ToolPolicy {
            enabled: true,
            allowed: default_yuna_action_allowlist(),
            allow_all: false,
            ..ToolPolicy::default()
        };
        policy.auto_approve.clear();
        policy.auto_approve.insert(ToolRisk::Safe);
        if let Some(ks) = kill_switch {
            policy = policy.with_kill_switch(ks);
        }
        Self::new(policy)
    }

    pub fn policy(&self) -> &ToolPolicy {
        &self.policy
    }

    pub fn policy_mut(&mut self) -> &mut ToolPolicy {
        &mut self.policy
    }

    pub fn set_autonomy_level(&mut self, level: AutonomyLevel) {
        self.policy.autonomy_level = level;
    }

    pub fn kill_switch(&self) -> Option<&KillSwitch> {
        self.policy.kill_switch.as_ref()
    }

    pub fn audit_entries(&self) -> Vec<ToolAuditEntry> {
        self.audit_log
            .lock()
            .expect("tool audit log lock")
            .entries()
    }

    pub fn audit_len(&self) -> usize {
        self.audit_log.lock().expect("tool audit log lock").len()
    }

    /// Evaluate a single `ActionIntent` against KillSwitch, AutonomyLevel, and ToolPolicy,
    /// recording the decision in `ToolAuditLog`.
    pub fn evaluate_intent(
        &self,
        intent: &ActionIntent,
        approval: Option<&ApprovalGrant>,
        autonomous: bool,
    ) -> RoutedDecision {
        let (routed, entry) = self.evaluate_internal(intent, approval, autonomous, None);
        self.audit_log
            .lock()
            .expect("tool audit log lock")
            .record(entry);
        routed
    }

    /// Evaluate an `ActionIntent` and, if allowed, invoke `executor` and record its outcome.
    pub fn execute_with<F, T, E>(
        &self,
        intent: &ActionIntent,
        approval: Option<&ApprovalGrant>,
        autonomous: bool,
        executor: F,
    ) -> (RoutedDecision, Option<Result<T, E>>)
    where
        F: FnOnce(&ActionIntent) -> Result<T, E>,
        E: std::fmt::Display,
    {
        let (routed, mut entry) = self.evaluate_internal(intent, approval, autonomous, None);
        if routed.decision != AuditDecision::Allowed {
            self.audit_log
                .lock()
                .expect("tool audit log lock")
                .record(entry);
            return (routed, None);
        }

        let exec_res = executor(intent);
        entry.outcome = match &exec_res {
            Ok(_) => "executed:ok".to_owned(),
            Err(err) => format!("executed:error:{err}"),
        };
        self.audit_log
            .lock()
            .expect("tool audit log lock")
            .record(entry);
        (routed, Some(exec_res))
    }

    /// Parse `[YUNA_ACTION]` tags from `raw_reply` and evaluate every extracted intent.
    pub fn route_reply(
        &self,
        raw_reply: &str,
        approval: Option<&ApprovalGrant>,
        autonomous: bool,
    ) -> RoutedReply {
        let parsed = parse_action_intents(raw_reply);
        let decisions = parsed
            .actions
            .iter()
            .map(|intent| self.evaluate_intent(intent, approval, autonomous))
            .collect();
        RoutedReply {
            spoken_text: parsed.spoken_text,
            decisions,
        }
    }

    fn evaluate_internal(
        &self,
        intent: &ActionIntent,
        approval: Option<&ApprovalGrant>,
        autonomous: bool,
        explicit_outcome: Option<String>,
    ) -> (RoutedDecision, ToolAuditEntry) {
        let classification = classify_action(&intent.action_type);
        let fingerprint = invocation_fingerprint(&intent.action_type, &intent.args);
        let has_valid_approval = approval.is_some_and(|grant| grant.fingerprint == fingerprint);

        // Dangerous actions (`osu.arm`, `osu.tap`, etc.) must never be auto-approved
        // regardless of caller policy overrides; an explicit scoped ApprovalGrant is mandatory.
        let gate_decision = if classification.risk == ToolRisk::Dangerous {
            let mut effective_policy = self.policy.clone();
            effective_policy.auto_approve.remove(&ToolRisk::Dangerous);
            effective_policy.evaluate_gates(
                &intent.action_type,
                classification.registered,
                classification.risk,
                classification.side_effect,
                &intent.args,
                has_valid_approval,
                autonomous,
            )
        } else {
            self.policy.evaluate_gates(
                &intent.action_type,
                classification.registered,
                classification.risk,
                classification.side_effect,
                &intent.args,
                has_valid_approval,
                autonomous,
            )
        };

        let (decision, code, reason, default_outcome) = match gate_decision {
            PolicyGateDecision::Allow => (
                AuditDecision::Allowed,
                "allowed".to_owned(),
                None,
                "policy:allowed".to_owned(),
            ),
            PolicyGateDecision::ConfirmationRequired { code, reason } => (
                AuditDecision::ConfirmationRequired,
                code.to_owned(),
                Some(reason.clone()),
                format!("policy:confirmation_required:{code}"),
            ),
            PolicyGateDecision::Denied { code, reason } => (
                AuditDecision::Denied,
                code.to_owned(),
                Some(reason.clone()),
                format!("policy:denied:{code}"),
            ),
        };

        let entry = ToolAuditEntry {
            timestamp_ms: now_unix_ms(),
            action_type: intent.action_type.clone(),
            args_redacted: redact_arguments(&intent.args),
            risk: classification.risk,
            side_effect: classification.side_effect,
            decision,
            code: code.clone(),
            outcome: explicit_outcome.unwrap_or(default_outcome),
        };

        let routed = RoutedDecision {
            action: intent.clone(),
            classification,
            decision,
            code,
            reason,
            fingerprint,
        };

        (routed, entry)
    }
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_action_intents_and_cleans_spoken_text_whitespace() {
        let raw = "Chào cậu! [YUNA_ACTION]{\"action_type\":\"warudo.expression\",\"args\":{\"preset\":\"happy\",\"intensity\":0.8}}[/YUNA_ACTION] Hôm nay cùng chơi nhé [YUNA_ACTION]{\"type\":\"osu.status\"}[/YUNA_ACTION]!\n[YUNA_ACTION]\n{\"action_type\":\"memory.remember\",\"args\":{\"fact\":\"likes coffee\"}}\n[/YUNA_ACTION]\nTớ sẵn sàng rồi.";
        let parsed = parse_action_intents(raw);

        assert_eq!(
            parsed.spoken_text,
            "Chào cậu! Hôm nay cùng chơi nhé!\nTớ sẵn sàng rồi."
        );
        assert_eq!(parsed.actions.len(), 3);
        assert_eq!(parsed.actions[0].action_type, "warudo.expression");
        assert_eq!(
            parsed.actions[0].args,
            json!({"preset": "happy", "intensity": 0.8})
        );
        assert_eq!(parsed.actions[1].action_type, "osu.status");
        assert_eq!(parsed.actions[1].args, json!({}));
        assert_eq!(parsed.actions[2].action_type, "memory.remember");
        assert_eq!(parsed.actions[2].args, json!({"fact": "likes coffee"}));
    }

    #[test]
    fn strips_malformed_action_blocks_without_panicking() {
        let raw = "Hi there [YUNA_ACTION]{not valid json}[/YUNA_ACTION] buddy!";
        let parsed = parse_action_intents(raw);
        assert_eq!(parsed.spoken_text, "Hi there buddy!");
        assert!(parsed.actions.is_empty());
    }

    #[test]
    fn kill_switch_immediately_denies_all_actions_and_logs_audit() {
        let ks = KillSwitch::new();
        let mut router = ToolRouter::default_yuna(Some(ks.clone()));
        router.set_autonomy_level(AutonomyLevel::L4);

        let safe_intent = ActionIntent {
            action_type: "warudo.expression".into(),
            args: json!({"preset": "happy"}),
        };
        let allowed = router.evaluate_intent(&safe_intent, None, true);
        assert_eq!(allowed.decision, AuditDecision::Allowed);

        ks.trigger("hotkey:Ctrl+Shift+Y");
        let denied = router.evaluate_intent(&safe_intent, None, false);
        assert_eq!(denied.decision, AuditDecision::Denied);
        assert_eq!(denied.code, "kill_switch_active");

        let entries = router.audit_entries();
        assert_eq!(entries.len(), 2);
        assert_eq!(entries[0].decision, AuditDecision::Allowed);
        assert_eq!(entries[1].decision, AuditDecision::Denied);
        assert_eq!(entries[1].code, "kill_switch_active");
    }

    #[test]
    fn enforces_autonomy_levels_l0_through_l4_and_never_auto_approves_dangerous() {
        let ks = KillSwitch::new();
        let mut policy = ToolPolicy {
            enabled: true,
            allowed: default_yuna_action_allowlist(),
            allow_all: false,
            // Even if Sensitive + Dangerous were added, Dangerous must never auto-approve.
            auto_approve: BTreeSet::from([ToolRisk::Safe, ToolRisk::Sensitive, ToolRisk::Dangerous]),
            timeout_secs: 15,
            autonomy_level: AutonomyLevel::L0,
            kill_switch: Some(ks),
        };
        let mut router = ToolRouter::new(policy.clone());

        let safe = ActionIntent {
            action_type: "warudo.animation".into(),
            args: json!({"name": "wave"}),
        };
        let sensitive = ActionIntent {
            action_type: "memory.remember".into(),
            args: json!({"fact": "prefers green tea", "api_key": "secret-val"}),
        };
        let dangerous_arm = ActionIntent {
            action_type: "osu.arm".into(),
            args: json!({"armed": true}),
        };
        let dangerous_tap = ActionIntent {
            action_type: "osu.tap".into(),
            args: json!({"key": "Z"}),
        };

        // L0 blocks all autonomous tool calls.
        assert_eq!(
            router.evaluate_intent(&safe, None, true).decision,
            AuditDecision::Denied
        );

        // L1 allows Safe ReadOnly, blocks Sensitive Mutating and Dangerous External.
        router.set_autonomy_level(AutonomyLevel::L1);
        assert_eq!(
            router.evaluate_intent(&safe, None, true).decision,
            AuditDecision::Allowed
        );
        assert_eq!(
            router.evaluate_intent(&sensitive, None, true).decision,
            AuditDecision::Denied
        );
        assert_eq!(
            router.evaluate_intent(&dangerous_arm, None, true).decision,
            AuditDecision::Denied
        );

        // L2 allows Safe, requires confirmation for Sensitive, denies Dangerous autonomously.
        router.set_autonomy_level(AutonomyLevel::L2);
        assert_eq!(
            router.evaluate_intent(&safe, None, true).decision,
            AuditDecision::Allowed
        );
        assert_eq!(
            router.evaluate_intent(&sensitive, None, true).decision,
            AuditDecision::ConfirmationRequired
        );
        assert_eq!(
            router.evaluate_intent(&dangerous_tap, None, true).decision,
            AuditDecision::Denied
        );

        // L3 allows Sensitive when auto_approve includes Sensitive, still denies Dangerous autonomously.
        router.set_autonomy_level(AutonomyLevel::L3);
        assert_eq!(
            router.evaluate_intent(&sensitive, None, true).decision,
            AuditDecision::Allowed
        );
        assert_eq!(
            router.evaluate_intent(&dangerous_arm, None, true).decision,
            AuditDecision::Denied
        );

        // L4 still NEVER auto-approves Dangerous without an explicit scoped ApprovalGrant.
        router.set_autonomy_level(AutonomyLevel::L4);
        let l4_no_grant = router.evaluate_intent(&dangerous_tap, None, true);
        assert_eq!(l4_no_grant.decision, AuditDecision::ConfirmationRequired);

        // Even non-autonomous call under default policy refuses auto-approval of osu.arm/osu.tap.
        policy.auto_approve = BTreeSet::from([ToolRisk::Safe]);
        let default_router = ToolRouter::default_yuna(None);
        let default_tap = default_router.evaluate_intent(&dangerous_tap, None, false);
        assert_eq!(default_tap.decision, AuditDecision::ConfirmationRequired);

        // Matching scoped fingerprint grant permits explicit dangerous invocation.
        let grant = ApprovalGrant {
            approval_id: "apr-1".into(),
            fingerprint: l4_no_grant.fingerprint,
        };
        assert_eq!(
            router.evaluate_intent(&dangerous_tap, Some(&grant), true).decision,
            AuditDecision::Allowed
        );

        // Verify sensitive argument redaction in audit log.
        let entries = router.audit_entries();
        let mem_entry = entries
            .iter()
            .find(|e| e.action_type == "memory.remember")
            .unwrap();
        assert_eq!(mem_entry.args_redacted["api_key"], "[REDACTED]");
    }

    #[test]
    fn audit_log_behaves_as_bounded_ring_buffer_and_records_execution_outcome() {
        let router = ToolRouter::with_audit_capacity(
            ToolRouter::default_yuna(None).policy().clone(),
            2,
        );

        for i in 0..3 {
            let intent = ActionIntent {
                action_type: "osu.status".into(),
                args: json!({"seq": i}),
            };
            let (decision, outcome) =
                router.execute_with(&intent, None, true, |_| Ok::<_, &str>("idle"));
            assert_eq!(decision.decision, AuditDecision::Allowed);
            assert_eq!(outcome, Some(Ok("idle")));
        }

        let entries = router.audit_entries();
        assert_eq!(entries.len(), 2);
        assert_eq!(entries[0].args_redacted["seq"], 1);
        assert_eq!(entries[1].args_redacted["seq"], 2);
        assert_eq!(entries[1].outcome, "executed:ok");
    }
}
