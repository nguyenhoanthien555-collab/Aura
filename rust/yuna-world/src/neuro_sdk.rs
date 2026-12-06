//! Full `VedalAI/neuro-sdk` WebSocket JSON protocol state machine and schema validator.
//!
//! Implements all inbound commands (`startup`, `context`, `actions/register`,
//! `actions/unregister`, `actions/force`, `action/result`) and outbound commands
//! (`action`, `actions/reregister_all`) with strict state transitions, JSON Schema
//! validation, and clean kill-switch cancellation.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;
use uuid::Uuid;

const MAX_ACTION_NAME_LEN: usize = 64;
const MAX_SCHEMA_DEPTH: usize = 32;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum NeuroError {
    #[error("invalid JSON payload: {0}")]
    InvalidJson(String),
    #[error("unknown or unsupported neuro-sdk command: {0}")]
    UnknownCommand(String),
    #[error("session has not received `startup` yet")]
    NotStarted,
    #[error("invalid game name: must be non-empty")]
    InvalidGameName,
    #[error("game mismatch: session is bound to `{expected}`, got `{actual}`")]
    GameMismatch { expected: String, actual: String },
    #[error("missing `data` object for command `{0}`")]
    MissingData(&'static str),
    #[error("invalid `{command}` payload: {reason}")]
    InvalidPayload {
        command: &'static str,
        reason: String,
    },
    #[error("invalid action name `{0}`: must be 1..=64 ASCII [a-z0-9_-] chars")]
    InvalidActionName(String),
    #[error("invalid JSON schema for action `{action}`: {reason}")]
    InvalidSchema { action: String, reason: String },
    #[error("action `{0}` is not registered")]
    ActionNotRegistered(String),
    #[error("a forced action request is already pending")]
    ForceAlreadyPending,
    #[error("action `{0}` is not allowed by the active `actions/force` constraint")]
    ActionNotInForceSet(String),
    #[error("action data failed schema validation: {0}")]
    SchemaValidationFailed(String),
    #[error("unknown pending action id `{0}`")]
    UnknownActionId(String),
    #[error("session was cancelled by kill-switch")]
    Cancelled,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ForcePriority {
    #[default]
    Low,
    Medium,
    High,
    Critical,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NeuroSessionState {
    AwaitingStartup,
    Ready,
    Cancelled,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct NeuroAction {
    pub name: String,
    pub description: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub schema: Option<Value>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ContextPayload {
    pub message: String,
    pub silent: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct RegisterActionsPayload {
    pub actions: Vec<NeuroAction>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct UnregisterActionsPayload {
    pub action_names: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ForceActionsPayload {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub state: Option<String>,
    pub query: String,
    #[serde(default)]
    pub ephemeral_context: bool,
    pub action_names: Vec<String>,
    #[serde(default)]
    pub priority: ForcePriority,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ActionResultPayload {
    pub id: String,
    pub success: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct InboundEnvelope {
    pub command: String,
    pub game: String,
    #[serde(default)]
    pub data: Option<Value>,
}

#[derive(Clone, Debug, PartialEq)]
pub enum InboundCommand {
    Startup {
        game: String,
    },
    Context {
        game: String,
        payload: ContextPayload,
    },
    ActionsRegister {
        game: String,
        payload: RegisterActionsPayload,
    },
    ActionsUnregister {
        game: String,
        payload: UnregisterActionsPayload,
    },
    ActionsForce {
        game: String,
        payload: ForceActionsPayload,
    },
    ActionResult {
        game: String,
        payload: ActionResultPayload,
    },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OutboundActionData {
    pub id: String,
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub data: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "command")]
pub enum OutboundMessage {
    #[serde(rename = "action")]
    Action { data: OutboundActionData },
    #[serde(rename = "actions/reregister_all")]
    ReregisterAll,
}

impl OutboundMessage {
    pub fn to_json_string(&self) -> Result<String, NeuroError> {
        serde_json::to_string(self).map_err(|err| NeuroError::InvalidJson(err.to_string()))
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct PendingAction {
    pub id: String,
    pub name: String,
    pub args: Option<Value>,
    pub from_force: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ForcedActionRequest {
    pub state: Option<String>,
    pub query: String,
    pub ephemeral_context: bool,
    pub action_names: BTreeSet<String>,
    pub priority: ForcePriority,
}

#[derive(Clone, Debug, PartialEq)]
pub enum NeuroEvent {
    Started {
        game: String,
    },
    ContextReceived {
        game: String,
        message: String,
        silent: bool,
    },
    ActionsRegistered {
        game: String,
        names: Vec<String>,
    },
    ActionsUnregistered {
        game: String,
        removed: Vec<String>,
    },
    ForceRequested {
        game: String,
        request: ForcedActionRequest,
    },
    ActionResultReceived {
        game: String,
        id: String,
        action_name: String,
        success: bool,
        message: Option<String>,
        retry_force_required: bool,
    },
    SessionCancelled,
}

/// Stateful `VedalAI/neuro-sdk` protocol handler for a single connected game session.
#[derive(Debug)]
pub struct NeuroSession {
    state: NeuroSessionState,
    game: Option<String>,
    registered_actions: BTreeMap<String, NeuroAction>,
    pending_actions: BTreeMap<String, PendingAction>,
    pending_force: Option<ForcedActionRequest>,
}

impl Default for NeuroSession {
    fn default() -> Self {
        Self::new()
    }
}

impl NeuroSession {
    pub fn new() -> Self {
        Self {
            state: NeuroSessionState::AwaitingStartup,
            game: None,
            registered_actions: BTreeMap::new(),
            pending_actions: BTreeMap::new(),
            pending_force: None,
        }
    }

    pub fn state(&self) -> NeuroSessionState {
        self.state
    }

    pub fn game(&self) -> Option<&str> {
        self.game.as_deref()
    }

    pub fn registered_actions(&self) -> &BTreeMap<String, NeuroAction> {
        &self.registered_actions
    }

    pub fn pending_actions(&self) -> &BTreeMap<String, PendingAction> {
        &self.pending_actions
    }

    pub fn pending_force(&self) -> Option<&ForcedActionRequest> {
        self.pending_force.as_ref()
    }

    /// Immediately abort any pending forced-action or in-flight action tracking (Kill-Switch).
    pub fn cancel(&mut self) -> NeuroEvent {
        self.state = NeuroSessionState::Cancelled;
        self.pending_actions.clear();
        self.pending_force = None;
        NeuroEvent::SessionCancelled
    }

    pub fn handle_json(&mut self, raw_json: &str) -> Result<Vec<NeuroEvent>, NeuroError> {
        let envelope: InboundEnvelope =
            serde_json::from_str(raw_json).map_err(|e| NeuroError::InvalidJson(e.to_string()))?;
        let command = parse_inbound_envelope(envelope)?;
        self.handle_command(command)
    }

    pub fn handle_command(&mut self, command: InboundCommand) -> Result<Vec<NeuroEvent>, NeuroError> {
        if self.state == NeuroSessionState::Cancelled {
            return Err(NeuroError::Cancelled);
        }

        match command {
            InboundCommand::Startup { game } => {
                validate_game_name(&game)?;
                self.game = Some(game.clone());
                self.registered_actions.clear();
                self.pending_actions.clear();
                self.pending_force = None;
                self.state = NeuroSessionState::Ready;
                Ok(vec![NeuroEvent::Started { game }])
            }
            InboundCommand::Context { game, payload } => {
                let active_game = self.ensure_ready_and_game(&game)?;
                if payload.message.trim().is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "context",
                        reason: "`message` must be non-empty".into(),
                    });
                }
                Ok(vec![NeuroEvent::ContextReceived {
                    game: active_game,
                    message: payload.message,
                    silent: payload.silent,
                }])
            }
            InboundCommand::ActionsRegister { game, payload } => {
                let active_game = self.ensure_ready_and_game(&game)?;
                if payload.actions.is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "actions/register",
                        reason: "`actions` must contain at least one action".into(),
                    });
                }
                let mut seen = BTreeSet::new();
                for action in &payload.actions {
                    validate_action_name(&action.name)?;
                    if !seen.insert(action.name.as_str()) {
                        return Err(NeuroError::InvalidPayload {
                            command: "actions/register",
                            reason: format!("duplicate action `{}` in batch", action.name),
                        });
                    }
                    if action.description.trim().is_empty() {
                        return Err(NeuroError::InvalidPayload {
                            command: "actions/register",
                            reason: format!(
                                "action `{}` description must be non-empty",
                                action.name
                            ),
                        });
                    }
                    if let Some(schema) = &action.schema {
                        validate_action_schema(&action.name, schema)?;
                    }
                }
                let mut names = Vec::with_capacity(payload.actions.len());
                for action in payload.actions {
                    names.push(action.name.clone());
                    self.registered_actions.insert(action.name.clone(), action);
                }
                Ok(vec![NeuroEvent::ActionsRegistered {
                    game: active_game,
                    names,
                }])
            }
            InboundCommand::ActionsUnregister { game, payload } => {
                let active_game = self.ensure_ready_and_game(&game)?;
                if payload.action_names.is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "actions/unregister",
                        reason: "`action_names` must be non-empty".into(),
                    });
                }
                let mut removed = Vec::new();
                for name in &payload.action_names {
                    if name.trim().is_empty() {
                        return Err(NeuroError::InvalidPayload {
                            command: "actions/unregister",
                            reason: "action name entries must be non-empty".into(),
                        });
                    }
                    if self.registered_actions.remove(name).is_some() {
                        removed.push(name.clone());
                    }
                    if let Some(force) = &mut self.pending_force {
                        force.action_names.remove(name);
                    }
                }
                if self
                    .pending_force
                    .as_ref()
                    .is_some_and(|force| force.action_names.is_empty())
                {
                    self.pending_force = None;
                }
                Ok(vec![NeuroEvent::ActionsUnregistered {
                    game: active_game,
                    removed,
                }])
            }
            InboundCommand::ActionsForce { game, payload } => {
                let active_game = self.ensure_ready_and_game(&game)?;
                if self.pending_force.is_some() {
                    return Err(NeuroError::ForceAlreadyPending);
                }
                if payload.query.trim().is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "actions/force",
                        reason: "`query` must be non-empty".into(),
                    });
                }
                if payload.action_names.is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "actions/force",
                        reason: "`action_names` must be non-empty".into(),
                    });
                }
                let mut action_names = BTreeSet::new();
                for name in payload.action_names {
                    if !self.registered_actions.contains_key(&name) {
                        return Err(NeuroError::ActionNotRegistered(name));
                    }
                    action_names.insert(name);
                }
                let request = ForcedActionRequest {
                    state: payload.state,
                    query: payload.query,
                    ephemeral_context: payload.ephemeral_context,
                    action_names,
                    priority: payload.priority,
                };
                self.pending_force = Some(request.clone());
                Ok(vec![NeuroEvent::ForceRequested {
                    game: active_game,
                    request,
                }])
            }
            InboundCommand::ActionResult { game, payload } => {
                let active_game = self.ensure_ready_and_game(&game)?;
                if payload.id.trim().is_empty() {
                    return Err(NeuroError::InvalidPayload {
                        command: "action/result",
                        reason: "`id` must be non-empty".into(),
                    });
                }
                let pending = self
                    .pending_actions
                    .remove(&payload.id)
                    .ok_or_else(|| NeuroError::UnknownActionId(payload.id.clone()))?;

                let retry_force_required = if payload.success {
                    if pending.from_force
                        || self
                            .pending_force
                            .as_ref()
                            .is_some_and(|f| f.action_names.contains(&pending.name))
                    {
                        self.pending_force = None;
                    }
                    false
                } else {
                    self.pending_force
                        .as_ref()
                        .is_some_and(|f| f.action_names.contains(&pending.name))
                };

                Ok(vec![NeuroEvent::ActionResultReceived {
                    game: active_game,
                    id: payload.id,
                    action_name: pending.name,
                    success: payload.success,
                    message: payload.message,
                    retry_force_required,
                }])
            }
        }
    }

    /// Validate and emit an outbound `action` command with a fresh UUID v4 `id`.
    pub fn dispatch_action(
        &mut self,
        name: &str,
        args: Option<&Value>,
    ) -> Result<OutboundMessage, NeuroError> {
        let id = Uuid::new_v4().to_string();
        self.dispatch_action_with_id(id, name, args)
    }

    /// Validate and emit an outbound `action` command with an explicit caller-supplied `id`.
    pub fn dispatch_action_with_id(
        &mut self,
        id: impl Into<String>,
        name: &str,
        args: Option<&Value>,
    ) -> Result<OutboundMessage, NeuroError> {
        match self.state {
            NeuroSessionState::AwaitingStartup => return Err(NeuroError::NotStarted),
            NeuroSessionState::Cancelled => return Err(NeuroError::Cancelled),
            NeuroSessionState::Ready => {}
        }

        let id = id.into();
        if id.trim().is_empty() {
            return Err(NeuroError::InvalidPayload {
                command: "action",
                reason: "outbound `id` must be non-empty".into(),
            });
        }

        let action = self
            .registered_actions
            .get(name)
            .ok_or_else(|| NeuroError::ActionNotRegistered(name.to_string()))?;

        let from_force = match &self.pending_force {
            Some(force) => {
                if !force.action_names.contains(name) {
                    return Err(NeuroError::ActionNotInForceSet(name.to_string()));
                }
                true
            }
            None => false,
        };

        let serialized_data = match (&action.schema, args) {
            (Some(schema), Some(val)) if !val.is_null() => {
                validate_instance_against_schema(schema, val, "$", 0)?;
                Some(
                    serde_json::to_string(val)
                        .map_err(|e| NeuroError::InvalidJson(e.to_string()))?,
                )
            }
            (Some(_), _) => {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "action `{name}` requires `data` matching its schema"
                )));
            }
            (None, None) => None,
            (None, Some(Value::Null)) => None,
            (None, Some(Value::Object(map))) if map.is_empty() => None,
            (None, Some(_)) => {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "action `{name}` has no schema and does not accept `data`"
                )));
            }
        };

        self.pending_actions.insert(
            id.clone(),
            PendingAction {
                id: id.clone(),
                name: name.to_string(),
                args: args.cloned(),
                from_force,
            },
        );

        Ok(OutboundMessage::Action {
            data: OutboundActionData {
                id,
                name: name.to_string(),
                data: serialized_data,
            },
        })
    }

    fn ensure_ready_and_game(&self, incoming_game: &str) -> Result<String, NeuroError> {
        if self.state == NeuroSessionState::AwaitingStartup {
            return Err(NeuroError::NotStarted);
        }
        validate_game_name(incoming_game)?;
        let expected = self.game.as_deref().ok_or(NeuroError::NotStarted)?;
        if expected != incoming_game {
            return Err(NeuroError::GameMismatch {
                expected: expected.to_string(),
                actual: incoming_game.to_string(),
            });
        }
        Ok(expected.to_string())
    }
}

pub fn parse_inbound_envelope(envelope: InboundEnvelope) -> Result<InboundCommand, NeuroError> {
    let InboundEnvelope {
        command,
        game,
        data,
    } = envelope;

    match command.as_str() {
        "startup" => Ok(InboundCommand::Startup { game }),
        "context" => {
            let val = data.ok_or(NeuroError::MissingData("context"))?;
            let payload: ContextPayload =
                serde_json::from_value(val).map_err(|e| NeuroError::InvalidPayload {
                    command: "context",
                    reason: e.to_string(),
                })?;
            Ok(InboundCommand::Context { game, payload })
        }
        "actions/register" => {
            let val = data.ok_or(NeuroError::MissingData("actions/register"))?;
            let payload: RegisterActionsPayload =
                serde_json::from_value(val).map_err(|e| NeuroError::InvalidPayload {
                    command: "actions/register",
                    reason: e.to_string(),
                })?;
            Ok(InboundCommand::ActionsRegister { game, payload })
        }
        "actions/unregister" => {
            let val = data.ok_or(NeuroError::MissingData("actions/unregister"))?;
            let payload: UnregisterActionsPayload =
                serde_json::from_value(val).map_err(|e| NeuroError::InvalidPayload {
                    command: "actions/unregister",
                    reason: e.to_string(),
                })?;
            Ok(InboundCommand::ActionsUnregister { game, payload })
        }
        "actions/force" => {
            let val = data.ok_or(NeuroError::MissingData("actions/force"))?;
            let payload: ForceActionsPayload =
                serde_json::from_value(val).map_err(|e| NeuroError::InvalidPayload {
                    command: "actions/force",
                    reason: e.to_string(),
                })?;
            Ok(InboundCommand::ActionsForce { game, payload })
        }
        "action/result" => {
            let val = data.ok_or(NeuroError::MissingData("action/result"))?;
            let payload: ActionResultPayload =
                serde_json::from_value(val).map_err(|e| NeuroError::InvalidPayload {
                    command: "action/result",
                    reason: e.to_string(),
                })?;
            Ok(InboundCommand::ActionResult { game, payload })
        }
        other => Err(NeuroError::UnknownCommand(other.to_string())),
    }
}

fn validate_game_name(game: &str) -> Result<(), NeuroError> {
    if game.trim().is_empty() {
        return Err(NeuroError::InvalidGameName);
    }
    Ok(())
}

pub fn validate_action_name(name: &str) -> Result<(), NeuroError> {
    let valid = !name.is_empty()
        && name.len() <= MAX_ACTION_NAME_LEN
        && name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-');
    if !valid {
        return Err(NeuroError::InvalidActionName(name.to_string()));
    }
    Ok(())
}

pub fn validate_action_schema(action: &str, schema: &Value) -> Result<(), NeuroError> {
    validate_schema_node(action, schema, 0)
}

fn validate_schema_node(action: &str, schema: &Value, depth: usize) -> Result<(), NeuroError> {
    if depth > MAX_SCHEMA_DEPTH {
        return Err(NeuroError::InvalidSchema {
            action: action.to_string(),
            reason: "schema nesting exceeds maximum depth".into(),
        });
    }
    let obj = schema.as_object().ok_or_else(|| NeuroError::InvalidSchema {
        action: action.to_string(),
        reason: "schema must be a JSON object".into(),
    })?;

    if let Some(ty) = obj.get("type") {
        let valid_type_str = |s: &str| {
            matches!(
                s,
                "object" | "array" | "string" | "integer" | "number" | "boolean" | "null"
            )
        };
        match ty {
            Value::String(s) if valid_type_str(s) => {}
            Value::Array(arr)
                if !arr.is_empty()
                    && arr.iter().all(|v| v.as_str().is_some_and(valid_type_str)) => {}
            _ => {
                return Err(NeuroError::InvalidSchema {
                    action: action.to_string(),
                    reason: format!("invalid `type` keyword: {ty}"),
                });
            }
        }
    }

    if let Some(props) = obj.get("properties") {
        let map = props.as_object().ok_or_else(|| NeuroError::InvalidSchema {
            action: action.to_string(),
            reason: "`properties` must be an object".into(),
        })?;
        for child in map.values() {
            validate_schema_node(action, child, depth + 1)?;
        }
    }

    if let Some(req) = obj.get("required") {
        let arr = req.as_array().ok_or_else(|| NeuroError::InvalidSchema {
            action: action.to_string(),
            reason: "`required` must be an array of strings".into(),
        })?;
        if !arr.iter().all(|v| v.is_string()) {
            return Err(NeuroError::InvalidSchema {
                action: action.to_string(),
                reason: "`required` entries must all be strings".into(),
            });
        }
    }

    if let Some(additional) = obj.get("additionalProperties")
        && !additional.is_boolean()
    {
        validate_schema_node(action, additional, depth + 1)?;
    }

    if let Some(items) = obj.get("items") {
        match items {
            Value::Object(_) => validate_schema_node(action, items, depth + 1)?,
            Value::Array(arr) => {
                for item in arr {
                    validate_schema_node(action, item, depth + 1)?;
                }
            }
            _ => {
                return Err(NeuroError::InvalidSchema {
                    action: action.to_string(),
                    reason: "`items` must be a schema object or array of schemas".into(),
                });
            }
        }
    }

    Ok(())
}

pub fn validate_instance_against_schema(
    schema: &Value,
    instance: &Value,
    path: &str,
    depth: usize,
) -> Result<(), NeuroError> {
    if depth > MAX_SCHEMA_DEPTH {
        return Err(NeuroError::SchemaValidationFailed(format!(
            "{path}: exceeds max validation depth"
        )));
    }
    let obj = schema.as_object().ok_or_else(|| {
        NeuroError::SchemaValidationFailed(format!("{path}: schema must be a JSON object"))
    })?;

    if let Some(ty) = obj.get("type") {
        let matches = match ty {
            Value::String(s) => value_matches_type(instance, s),
            Value::Array(arr) => arr
                .iter()
                .any(|v| v.as_str().is_some_and(|s| value_matches_type(instance, s))),
            _ => false,
        };
        if !matches {
            return Err(NeuroError::SchemaValidationFailed(format!(
                "{path}: expected type {ty}, got {instance}"
            )));
        }
    }

    if let Some(enum_vals) = obj.get("enum").and_then(|v| v.as_array())
        && !enum_vals.contains(instance)
    {
        return Err(NeuroError::SchemaValidationFailed(format!(
            "{path}: value {instance} not in enum"
        )));
    }

    if let Some(const_val) = obj.get("const")
        && instance != const_val
    {
        return Err(NeuroError::SchemaValidationFailed(format!(
            "{path}: expected const {const_val}, got {instance}"
        )));
    }

    match instance {
        Value::Object(map) => {
            if let Some(req) = obj.get("required").and_then(|v| v.as_array()) {
                for key in req {
                    if let Some(k) = key.as_str()
                        && !map.contains_key(k)
                    {
                        return Err(NeuroError::SchemaValidationFailed(format!(
                            "{path}: missing required property `{k}`"
                        )));
                    }
                }
            }
            let props = obj.get("properties").and_then(|v| v.as_object());
            for (k, v) in map {
                let child_path = format!("{path}.{k}");
                if let Some(prop_schema) = props.and_then(|p| p.get(k)) {
                    validate_instance_against_schema(prop_schema, v, &child_path, depth + 1)?;
                } else if let Some(additional) = obj.get("additionalProperties") {
                    match additional {
                        Value::Bool(false) => {
                            return Err(NeuroError::SchemaValidationFailed(format!(
                                "{child_path}: additional property not allowed"
                            )));
                        }
                        Value::Bool(true) => {}
                        schema_val => {
                            validate_instance_against_schema(
                                schema_val,
                                v,
                                &child_path,
                                depth + 1,
                            )?;
                        }
                    }
                }
            }
        }
        Value::Array(arr) => {
            if let Some(min_items) = obj.get("minItems").and_then(|v| v.as_u64())
                && (arr.len() as u64) < min_items
            {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "{path}: array length {} < minItems {min_items}",
                    arr.len()
                )));
            }
            if let Some(max_items) = obj.get("maxItems").and_then(|v| v.as_u64())
                && (arr.len() as u64) > max_items
            {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "{path}: array length {} > maxItems {max_items}",
                    arr.len()
                )));
            }
            if let Some(items_schema) = obj.get("items") {
                match items_schema {
                    Value::Object(_) => {
                        for (idx, item) in arr.iter().enumerate() {
                            validate_instance_against_schema(
                                items_schema,
                                item,
                                &format!("{path}[{idx}]"),
                                depth + 1,
                            )?;
                        }
                    }
                    Value::Array(tuple_schemas) => {
                        for (idx, (item, s)) in arr.iter().zip(tuple_schemas.iter()).enumerate() {
                            validate_instance_against_schema(
                                s,
                                item,
                                &format!("{path}[{idx}]"),
                                depth + 1,
                            )?;
                        }
                    }
                    _ => {}
                }
            }
        }
        Value::String(s) => {
            let char_len = s.chars().count() as u64;
            if let Some(min_len) = obj.get("minLength").and_then(|v| v.as_u64())
                && char_len < min_len
            {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "{path}: string length {char_len} < minLength {min_len}"
                )));
            }
            if let Some(max_len) = obj.get("maxLength").and_then(|v| v.as_u64())
                && char_len > max_len
            {
                return Err(NeuroError::SchemaValidationFailed(format!(
                    "{path}: string length {char_len} > maxLength {max_len}"
                )));
            }
        }
        Value::Number(n) => {
            if let Some(val) = n.as_f64() {
                if let Some(min) = obj.get("minimum").and_then(|v| v.as_f64())
                    && val < min
                {
                    return Err(NeuroError::SchemaValidationFailed(format!(
                        "{path}: number {val} < minimum {min}"
                    )));
                }
                if let Some(max) = obj.get("maximum").and_then(|v| v.as_f64())
                    && val > max
                {
                    return Err(NeuroError::SchemaValidationFailed(format!(
                        "{path}: number {val} > maximum {max}"
                    )));
                }
                if let Some(emin) = obj.get("exclusiveMinimum").and_then(|v| v.as_f64())
                    && val <= emin
                {
                    return Err(NeuroError::SchemaValidationFailed(format!(
                        "{path}: number {val} <= exclusiveMinimum {emin}"
                    )));
                }
                if let Some(emax) = obj.get("exclusiveMaximum").and_then(|v| v.as_f64())
                    && val >= emax
                {
                    return Err(NeuroError::SchemaValidationFailed(format!(
                        "{path}: number {val} >= exclusiveMaximum {emax}"
                    )));
                }
            }
        }
        _ => {}
    }

    Ok(())
}

fn value_matches_type(value: &Value, expected: &str) -> bool {
    match expected {
        "object" => value.is_object(),
        "array" => value.is_array(),
        "string" => value.is_string(),
        "integer" => value.as_i64().is_some() || value.as_u64().is_some(),
        "number" => value.is_number(),
        "boolean" => value.is_boolean(),
        "null" => value.is_null(),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn rejects_commands_before_startup_and_mismatched_game() {
        let mut session = NeuroSession::new();
        assert_eq!(session.state(), NeuroSessionState::AwaitingStartup);

        let err = session
            .handle_json(r#"{"command":"context","game":"Chess","data":{"message":"hi","silent":true}}"#)
            .unwrap_err();
        assert_eq!(err, NeuroError::NotStarted);

        let events = session
            .handle_json(r#"{"command":"startup","game":"Chess"}"#)
            .unwrap();
        assert_eq!(
            events,
            vec![NeuroEvent::Started {
                game: "Chess".into()
            }]
        );
        assert_eq!(session.state(), NeuroSessionState::Ready);

        let mismatch = session
            .handle_json(r#"{"command":"context","game":"Checkers","data":{"message":"hi","silent":false}}"#)
            .unwrap_err();
        assert_eq!(
            mismatch,
            NeuroError::GameMismatch {
                expected: "Chess".into(),
                actual: "Checkers".into(),
            }
        );
    }

    #[test]
    fn full_protocol_lifecycle_force_validation_retry_and_unregister() {
        let mut session = NeuroSession::new();
        session
            .handle_json(r#"{"command":"startup","game":"BuckshotDuel"}"#)
            .unwrap();

        let ctx_events = session
            .handle_json(
                r#"{"command":"context","game":"BuckshotDuel","data":{"message":"Round 1 starts","silent":true}}"#,
            )
            .unwrap();
        assert_eq!(
            ctx_events,
            vec![NeuroEvent::ContextReceived {
                game: "BuckshotDuel".into(),
                message: "Round 1 starts".into(),
                silent: true,
            }]
        );

        session
            .handle_json(
                &json!({
                    "command": "actions/register",
                    "game": "BuckshotDuel",
                    "data": {
                        "actions": [
                            {
                                "name": "play_move",
                                "description": "Choose strike, guard, or heal",
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "move": { "type": "string", "enum": ["strike", "guard", "heal"] },
                                        "power": { "type": "integer", "minimum": 1, "maximum": 10 }
                                    },
                                    "required": ["move"],
                                    "additionalProperties": false
                                }
                            },
                            {
                                "name": "inspect_table",
                                "description": "Look at remaining shells"
                            }
                        ]
                    }
                })
                .to_string(),
            )
            .unwrap();
        assert_eq!(session.registered_actions().len(), 2);

        let force_events = session
            .handle_json(
                &json!({
                    "command": "actions/force",
                    "game": "BuckshotDuel",
                    "data": {
                        "state": "Player HP: 3, Bot HP: 2",
                        "query": "Choose your turn action",
                        "ephemeral_context": true,
                        "action_names": ["play_move"],
                        "priority": "high"
                    }
                })
                .to_string(),
            )
            .unwrap();
        assert!(matches!(
            force_events.as_slice(),
            [NeuroEvent::ForceRequested {
                request: ForcedActionRequest {
                    priority: ForcePriority::High,
                    ephemeral_context: true,
                    ..
                },
                ..
            }]
        ));

        // Dispatching an action outside the forced set fails.
        assert_eq!(
            session.dispatch_action_with_id("act-0", "inspect_table", None),
            Err(NeuroError::ActionNotInForceSet("inspect_table".into()))
        );

        // Schema violations are rejected before dispatching.
        assert!(matches!(
            session.dispatch_action_with_id(
                "act-bad",
                "play_move",
                Some(&json!({"move": "invalid", "extra": 1}))
            ),
            Err(NeuroError::SchemaValidationFailed(_))
        ));

        // Valid dispatch serializes `data` as JSON-encoded string per neuro-sdk.
        let outbound = session
            .dispatch_action_with_id(
                "act-1",
                "play_move",
                Some(&json!({"move": "strike", "power": 8})),
            )
            .unwrap();
        let raw_out: Value = serde_json::from_str(&outbound.to_json_string().unwrap()).unwrap();
        assert_eq!(raw_out["command"], "action");
        assert_eq!(raw_out["data"]["id"], "act-1");
        assert_eq!(raw_out["data"]["name"], "play_move");
        let inner: Value = serde_json::from_str(raw_out["data"]["data"].as_str().unwrap()).unwrap();
        assert_eq!(inner, json!({"move": "strike", "power": 8}));

        // Failed action/result keeps the force active for retry!
        let fail_res = session
            .handle_json(
                &json!({
                    "command": "action/result",
                    "game": "BuckshotDuel",
                    "data": {
                        "id": "act-1",
                        "success": false,
                        "message": "Target shielded; try another move"
                    }
                })
                .to_string(),
            )
            .unwrap();
        assert!(matches!(
            fail_res.as_slice(),
            [NeuroEvent::ActionResultReceived {
                success: false,
                retry_force_required: true,
                ..
            }]
        ));
        assert!(session.pending_force().is_some());

        // Retry succeeds and clears pending force.
        session
            .dispatch_action_with_id("act-2", "play_move", Some(&json!({"move": "heal"})))
            .unwrap();
        let ok_res = session
            .handle_json(
                &json!({
                    "command": "action/result",
                    "game": "BuckshotDuel",
                    "data": {
                        "id": "act-2",
                        "success": true,
                        "message": "Healed +1 HP"
                    }
                })
                .to_string(),
            )
            .unwrap();
        assert!(matches!(
            ok_res.as_slice(),
            [NeuroEvent::ActionResultReceived {
                success: true,
                retry_force_required: false,
                ..
            }]
        ));
        assert!(session.pending_force().is_none());

        // Unregister removes action cleanly.
        let unreg = session
            .handle_json(
                &json!({
                    "command": "actions/unregister",
                    "game": "BuckshotDuel",
                    "data": { "action_names": ["inspect_table"] }
                })
                .to_string(),
            )
            .unwrap();
        assert_eq!(
            unreg,
            vec![NeuroEvent::ActionsUnregistered {
                game: "BuckshotDuel".into(),
                removed: vec!["inspect_table".into()],
            }]
        );
        assert_eq!(session.registered_actions().len(), 1);
    }

    #[test]
    fn startup_resets_previous_actions_and_cancel_stops_session() {
        let mut session = NeuroSession::new();
        session
            .handle_json(r#"{"command":"startup","game":"GameA"}"#)
            .unwrap();
        session
            .handle_json(
                &json!({
                    "command": "actions/register",
                    "game": "GameA",
                    "data": { "actions": [{ "name": "ping", "description": "Ping" }] }
                })
                .to_string(),
            )
            .unwrap();
        assert_eq!(session.registered_actions().len(), 1);

        // Second startup wipes prior actions cleanly.
        session
            .handle_json(r#"{"command":"startup","game":"GameB"}"#)
            .unwrap();
        assert!(session.registered_actions().is_empty());
        assert_eq!(session.game(), Some("GameB"));

        assert_eq!(session.cancel(), NeuroEvent::SessionCancelled);
        assert_eq!(session.state(), NeuroSessionState::Cancelled);
        assert_eq!(
            session.dispatch_action_with_id("id", "ping", None),
            Err(NeuroError::Cancelled)
        );
    }
}
