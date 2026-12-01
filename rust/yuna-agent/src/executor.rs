use std::{
    collections::BTreeMap,
    future::Future,
    pin::Pin,
    sync::Arc,
};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::time::timeout;

use crate::policy::{
    MAX_OUTPUT_CHARS, SideEffect, ToolPolicy, ToolRisk, invocation_fingerprint, validate_arguments,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ToolStatus {
    Succeeded,
    Failed,
    Denied,
    ConfirmationRequired,
    TimedOut,
    Unverified,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceKind {
    Postcondition,
    Observation,
    Approval,
    Error,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Evidence {
    pub kind: EvidenceKind,
    pub verified: bool,
    pub summary: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ToolSpec {
    pub name: String,
    pub description: String,
    pub risk: ToolRisk,
    pub side_effect: SideEffect,
    pub idempotent: bool,
    pub verification_required: bool,
}

/// Scoped one-use approval granted for a single exact invocation fingerprint.
/// Never shared globally across concurrent executions.
#[derive(Clone, Debug)]
pub struct ApprovalGrant {
    pub approval_id: String,
    pub fingerprint: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ToolOutput {
    pub value: Value,
    pub evidence: Vec<Evidence>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ToolResult {
    pub tool: String,
    pub status: ToolStatus,
    pub code: String,
    pub output: Value,
    pub error: Option<String>,
    pub evidence: Vec<Evidence>,
    pub fingerprint: String,
    pub retryable: bool,
}

pub type ToolFuture = Pin<Box<dyn Future<Output = Result<ToolOutput, ToolExecError>> + Send>>;

#[derive(Clone, Debug)]
pub struct ToolExecError {
    pub message: String,
    pub retryable: bool,
}

pub trait ToolHandler: Send + Sync + 'static {
    fn spec(&self) -> ToolSpec;
    fn execute(&self, args: Value) -> ToolFuture;
}

#[derive(Default)]
pub struct ToolRegistry {
    tools: BTreeMap<String, Arc<dyn ToolHandler>>,
}

impl ToolRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register(&mut self, handler: Arc<dyn ToolHandler>) {
        let name = handler.spec().name;
        self.tools.insert(name, handler);
    }

    pub fn get(&self, name: &str) -> Option<Arc<dyn ToolHandler>> {
        self.tools.get(name).cloned()
    }

    pub fn specs(&self) -> Vec<ToolSpec> {
        self.tools.values().map(|h| h.spec()).collect()
    }
}

pub struct ToolExecutor {
    registry: ToolRegistry,
    policy: ToolPolicy,
}

impl ToolExecutor {
    pub fn new(registry: ToolRegistry, policy: ToolPolicy) -> Self {
        Self { registry, policy }
    }

    pub fn policy(&self) -> &ToolPolicy {
        &self.policy
    }

    pub fn allowed_specs(&self) -> Vec<ToolSpec> {
        if !self.policy.enabled {
            return Vec::new();
        }
        self.registry
            .specs()
            .into_iter()
            .filter(|spec| self.policy.is_allowed(&spec.name))
            .collect()
    }

    pub fn render_catalogue(&self) -> String {
        self.allowed_specs()
            .into_iter()
            .map(|spec| {
                format!(
                    "- {} (risk={:?}, side_effect={:?}): {}",
                    spec.name, spec.risk, spec.side_effect, spec.description
                )
            })
            .collect::<Vec<_>>()
            .join("\n")
    }

    pub fn tool_spec(&self, name: &str) -> Option<ToolSpec> {
        self.registry.get(name).map(|h| h.spec())
    }

    /// Execute one tool invocation through all five mandatory security gates.
    pub async fn execute(
        &self,
        tool_name: &str,
        args: Value,
        approval: Option<&ApprovalGrant>,
    ) -> ToolResult {
        let fingerprint = invocation_fingerprint(tool_name, &args);

        // Gate 1: Tools enabled at all
        if !self.policy.enabled {
            return denied(tool_name, "tools_disabled", "Tools are disabled by policy.", fingerprint);
        }

        // Gate 2: Registered
        let Some(handler) = self.registry.get(tool_name) else {
            return denied(tool_name, "tool_not_found", "Requested tool is not registered.", fingerprint);
        };
        let spec = handler.spec();

        // Gate 3: Allowlist
        if !self.policy.is_allowed(&spec.name) {
            return denied(tool_name, "not_allowed", "Tool is not permitted by allowlist.", fingerprint);
        }

        // Gate 5 (schema check before approval prompt so bad args fail immediately)
        if let Err(reason) = validate_arguments(&args) {
            return ToolResult {
                tool: spec.name,
                status: ToolStatus::Failed,
                code: "invalid_arguments".into(),
                output: Value::Null,
                error: Some(reason.into()),
                evidence: Vec::new(),
                fingerprint,
                retryable: false,
            };
        }

        // Gate 4: Risk auto-approval OR scoped exact-fingerprint grant
        let mut evidence = Vec::new();
        if !self.policy.is_auto_approved(spec.risk) {
            match approval {
                Some(grant) if grant.fingerprint == fingerprint => {
                    evidence.push(Evidence {
                        kind: EvidenceKind::Approval,
                        verified: true,
                        summary: format!("Scoped approval {} verified", grant.approval_id),
                    });
                }
                _ => {
                    return ToolResult {
                        tool: spec.name,
                        status: ToolStatus::ConfirmationRequired,
                        code: "confirmation_required".into(),
                        output: Value::Null,
                        error: Some(
                            "Explicit scoped confirmation required for this tool invocation.".into(),
                        ),
                        evidence,
                        fingerprint,
                        retryable: false,
                    };
                }
            }
        }

        // Bounded execution
        match timeout(self.policy.timeout(), handler.execute(args)).await {
            Ok(Ok(mut out)) => {
                evidence.append(&mut out.evidence);
                if spec.verification_required
                    && !evidence
                        .iter()
                        .any(|item| item.kind == EvidenceKind::Postcondition && item.verified)
                {
                    return ToolResult {
                        tool: spec.name,
                        status: ToolStatus::Unverified,
                        code: "unverified".into(),
                        output: bound_output(out.value),
                        error: Some(
                            "Tool execution lacked verified postcondition evidence.".into(),
                        ),
                        evidence,
                        fingerprint,
                        retryable: false,
                    };
                }
                ToolResult {
                    tool: spec.name,
                    status: ToolStatus::Succeeded,
                    code: "ok".into(),
                    output: bound_output(out.value),
                    error: None,
                    evidence,
                    fingerprint,
                    retryable: false,
                }
            }
            Ok(Err(err)) => {
                evidence.push(Evidence {
                    kind: EvidenceKind::Error,
                    verified: false,
                    summary: err.message.clone(),
                });
                ToolResult {
                    tool: spec.name,
                    status: ToolStatus::Failed,
                    code: "tool_error".into(),
                    output: Value::Null,
                    error: Some(err.message),
                    evidence,
                    fingerprint,
                    retryable: err.retryable && (spec.idempotent || spec.side_effect == SideEffect::ReadOnly),
                }
            }
            Err(_) => {
                evidence.push(Evidence {
                    kind: EvidenceKind::Error,
                    verified: false,
                    summary: "Tool invocation exceeded deadline.".into(),
                });
                ToolResult {
                    tool: spec.name,
                    status: ToolStatus::TimedOut,
                    code: "timeout".into(),
                    output: Value::Null,
                    error: Some("Tool timed out.".into()),
                    evidence,
                    fingerprint,
                    // Never retry non-idempotent mutations after an ambiguous timeout.
                    retryable: spec.idempotent || spec.side_effect == SideEffect::ReadOnly,
                }
            }
        }
    }
}

fn denied(tool: &str, code: &str, msg: &str, fingerprint: String) -> ToolResult {
    ToolResult {
        tool: tool.to_owned(),
        status: ToolStatus::Denied,
        code: code.to_owned(),
        output: Value::Null,
        error: Some(msg.to_owned()),
        evidence: Vec::new(),
        fingerprint,
        retryable: false,
    }
}

fn bound_output(value: Value) -> Value {
    let serialized = serde_json::to_string(&value).unwrap_or_default();
    if serialized.chars().count() <= MAX_OUTPUT_CHARS {
        return value;
    }
    let truncated: String = serialized.chars().take(MAX_OUTPUT_CHARS).collect();
    json!({
        "truncated": true,
        "preview": truncated,
    })
}
