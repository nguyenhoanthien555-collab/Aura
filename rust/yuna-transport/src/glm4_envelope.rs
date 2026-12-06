use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

/// Controls when [`crate::local_provider::LocalProvider`] enforces the GBNF
/// JSON-Schema Union Envelope (`decision: "reply" | "call_tool"`).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum EnvelopeMode {
    /// Standard OpenAI chat streaming without `response_format` injection.
    #[default]
    Disabled,
    /// Automatically activates GBNF envelope mode when `llama-server` falls
    /// back to `Chat format: Generic` (or cannot emit native `tool_calls`).
    AutoOnGeneric,
    /// Always enforces the GBNF JSON-Schema envelope.
    Always,
}

/// Configuration for GLM-4 GBNF envelope enforcement.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EnvelopeConfig {
    pub mode: EnvelopeMode,
    pub allowed_tools: Vec<String>,
    pub disable_thinking: bool,
}

impl Default for EnvelopeConfig {
    fn default() -> Self {
        Self {
            mode: EnvelopeMode::Disabled,
            allowed_tools: Vec::new(),
            disable_thinking: true,
        }
    }
}

/// Deterministic decision returned by a model constrained to the GLM-4 GBNF
/// JSON-Schema Union Envelope.
///
/// Field names (`decision`, `reply`, `tool`, `tool_args`) are intentionally
/// ordered alphabetically (`"decision" < "reply"` and
/// `"decision" < "tool" < "tool_args"`) so llama.cpp's GBNF compiler emits
/// the decision and tool name BEFORE tool arguments.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum Glm4Envelope {
    Reply {
        #[serde(alias = "content")]
        reply: String,
    },
    CallTool {
        #[serde(alias = "tool_name")]
        tool: String,
        #[serde(default, alias = "arguments")]
        tool_args: Map<String, Value>,
    },
}

/// Errors returned while decoding or validating a [`Glm4Envelope`].
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum EnvelopeError {
    EmptyResponse,
    InvalidJson(String),
    EmptyReply,
    EmptyToolName,
    DisallowedTool(String),
}

impl std::fmt::Display for EnvelopeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::EmptyResponse => write!(f, "empty model response"),
            Self::InvalidJson(err) => write!(f, "invalid envelope JSON: {err}"),
            Self::EmptyReply => write!(f, "reply decision had empty content"),
            Self::EmptyToolName => write!(f, "call_tool decision had empty tool name"),
            Self::DisallowedTool(name) => write!(f, "tool '{name}' is not in allowed_tools"),
        }
    }
}

impl std::error::Error for EnvelopeError {}

/// Builds the GBNF-compatible JSON Schema representing the union of
/// `decision: "reply"` and `decision: "call_tool"`.
pub fn union_json_schema(allowed_tools: &[String]) -> Value {
    let tool_name_schema = if allowed_tools.is_empty() {
        json!({ "type": "string", "minLength": 1 })
    } else {
        json!({ "type": "string", "enum": allowed_tools })
    };

    json!({
        "type": "object",
        "oneOf": [
            {
                "type": "object",
                "properties": {
                    "decision": { "type": "string", "enum": ["reply"] },
                    "reply": { "type": "string", "minLength": 1 }
                },
                "required": ["decision", "reply"],
                "additionalProperties": false
            },
            {
                "type": "object",
                "properties": {
                    "decision": { "type": "string", "enum": ["call_tool"] },
                    "tool": tool_name_schema,
                    "tool_args": {
                        "type": "object",
                        "additionalProperties": {
                            "type": ["string", "number", "boolean", "null"]
                        },
                        "maxProperties": 6
                    }
                },
                "required": ["decision", "tool", "tool_args"],
                "additionalProperties": false
            }
        ]
    })
}

/// Builds the `response_format` JSON object for `/v1/chat/completions` when
/// both `reply` and `call_tool` decisions are allowed.
pub fn response_format(allowed_tools: &[String]) -> Value {
    json!({
        "type": "json_schema",
        "json_schema": {
            "name": "yuna_glm4_envelope",
            "strict": true,
            "schema": union_json_schema(allowed_tools),
        }
    })
}

/// Builds a strict reply-only `response_format` JSON object for standard chat
/// turns where tool calling is not requested.
pub fn reply_only_response_format() -> Value {
    json!({
        "type": "json_schema",
        "json_schema": {
            "name": "yuna_glm4_reply",
            "strict": true,
            "schema": {
                "type": "object",
                "properties": {
                    "decision": { "type": "string", "enum": ["reply"] },
                    "reply": { "type": "string", "minLength": 1 }
                },
                "required": ["decision", "reply"],
                "additionalProperties": false
            }
        }
    })
}

/// System prompt guidance describing the GBNF union envelope for GLM-4.
pub fn system_instructions(allowed_tools: &[String]) -> String {
    if allowed_tools.is_empty() {
        return "Respond strictly with JSON matching {\"decision\":\"reply\",\"reply\":\"...\"} or {\"decision\":\"call_tool\",\"tool\":\"...\",\"tool_args\":{...}}.".to_owned();
    }
    let tools = allowed_tools.join(", ");
    format!(
        "Respond strictly with JSON matching either {{\"decision\":\"reply\",\"reply\":\"...\"}} or {{\"decision\":\"call_tool\",\"tool\":\"<tool>\",\"tool_args\":{{...}}}}. Allowed tools: {tools}."
    )
}

/// Removes any `<think>...</think>` reasoning spans (and unclosed trailing
/// `<think>...` if present) so hidden reasoning never leaks to the user.
pub fn strip_think_blocks(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    let mut rest = raw;
    while let Some(open_idx) = find_ascii_case_insensitive(rest, "<think>") {
        out.push_str(&rest[..open_idx]);
        let after_open = &rest[open_idx + "<think>".len()..];
        if let Some(close_idx) = find_ascii_case_insensitive(after_open, "</think>") {
            rest = &after_open[close_idx + "</think>".len()..];
        } else {
            rest = "";
            break;
        }
    }
    out.push_str(rest);
    out.trim().to_owned()
}

fn find_ascii_case_insensitive(haystack: &str, needle: &str) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    haystack.char_indices().map(|(idx, _)| idx).find(|&idx| {
        haystack
            .get(idx..idx + needle.len())
            .is_some_and(|slice| slice.eq_ignore_ascii_case(needle))
    })
}

/// Unwraps optional markdown ```json ... ``` fences around a JSON payload.
pub fn strip_markdown_json_fence(raw: &str) -> &str {
    let trimmed = raw.trim();
    if let Some(inner) = trimmed.strip_prefix("```") {
        let after_lang = inner
            .strip_prefix("json")
            .or_else(|| inner.strip_prefix("JSON"))
            .unwrap_or(inner);
        let after_newline = after_lang.trim_start_matches(['\r', '\n', ' ', '\t']);
        if let Some(body) = after_newline.strip_suffix("```") {
            return body.trim();
        }
    }
    trimmed
}

/// Decodes and validates a [`Glm4Envelope`] from raw model output.
pub fn parse_envelope(raw: &str, allowed_tools: &[String]) -> Result<Glm4Envelope, EnvelopeError> {
    let cleaned = strip_think_blocks(raw);
    let unwrapped = strip_markdown_json_fence(&cleaned);
    if unwrapped.is_empty() {
        return Err(EnvelopeError::EmptyResponse);
    }
    let parsed: Glm4Envelope = serde_json::from_str(unwrapped)
        .map_err(|err| EnvelopeError::InvalidJson(err.to_string()))?;
    match parsed {
        Glm4Envelope::Reply { reply } => {
            let reply = strip_think_blocks(&reply);
            if reply.is_empty() {
                return Err(EnvelopeError::EmptyReply);
            }
            Ok(Glm4Envelope::Reply { reply })
        }
        Glm4Envelope::CallTool { tool, tool_args } => {
            let tool = tool.trim().to_owned();
            if tool.is_empty() {
                return Err(EnvelopeError::EmptyToolName);
            }
            if !allowed_tools.is_empty() && !allowed_tools.iter().any(|allowed| allowed == &tool) {
                return Err(EnvelopeError::DisallowedTool(tool));
            }
            Ok(Glm4Envelope::CallTool { tool, tool_args })
        }
    }
}

/// Inspects `llama-server` startup logs or `/props` JSON to determine whether
/// `llama-server` fell back to `Chat format: Generic`.
pub fn is_generic_chat_format(props_or_log: &str) -> bool {
    if let Ok(json) = serde_json::from_str::<Value>(props_or_log) {
        if let Some(fmt) = json.get("chat_format").and_then(Value::as_str) {
            return fmt.eq_ignore_ascii_case("generic");
        }
        if let Some(caps) = json
            .get("default_generation_settings")
            .and_then(|v| v.get("chat_format"))
            .and_then(Value::as_str)
        {
            return caps.eq_ignore_ascii_case("generic");
        }
        if json
            .get("chat_template_caps")
            .and_then(|v| v.get("supports_tool_calls"))
            .and_then(Value::as_bool)
            == Some(false)
        {
            return true;
        }
    }
    props_or_log
        .lines()
        .any(|line| line.to_ascii_lowercase().contains("chat format: generic"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn schema_encodes_union_and_restricts_allowed_tools() {
        let tools = vec!["system_information".to_owned(), "memory_search".to_owned()];
        let format = response_format(&tools);
        assert_eq!(format["type"], "json_schema");
        assert_eq!(format["json_schema"]["strict"], true);
        let variants = format["json_schema"]["schema"]["oneOf"].as_array().unwrap();
        assert_eq!(variants.len(), 2);
        assert_eq!(
            variants[0]["properties"]["decision"]["enum"],
            json!(["reply"])
        );
        assert_eq!(
            variants[1]["properties"]["decision"]["enum"],
            json!(["call_tool"])
        );
        assert_eq!(
            variants[1]["properties"]["tool"]["enum"],
            json!(["system_information", "memory_search"])
        );
    }

    #[test]
    fn parse_envelope_decodes_reply_and_strips_think_leaks() {
        let raw = "<think>internal plan</think>\n```json\n{\"decision\":\"reply\",\"reply\":\"Chào cậu, tớ đây!\"}\n```";
        let env = parse_envelope(raw, &[]).unwrap();
        assert_eq!(
            env,
            Glm4Envelope::Reply {
                reply: "Chào cậu, tớ đây!".to_owned()
            }
        );
    }

    #[test]
    fn parse_envelope_decodes_call_tool_and_enforces_allowlist() {
        let tools = vec!["memory_search".to_owned()];
        let valid = r#"{"decision":"call_tool","tool":"memory_search","tool_args":{"query":"anime","limit":3}}"#;
        let parsed = parse_envelope(valid, &tools).unwrap();
        match parsed {
            Glm4Envelope::CallTool { tool, tool_args } => {
                assert_eq!(tool, "memory_search");
                assert_eq!(tool_args["query"], "anime");
                assert_eq!(tool_args["limit"], 3);
            }
            Glm4Envelope::Reply { .. } => panic!("expected call_tool"),
        }

        let disallowed = r#"{"decision":"call_tool","tool":"shell_exec","tool_args":{}}"#;
        assert_eq!(
            parse_envelope(disallowed, &tools),
            Err(EnvelopeError::DisallowedTool("shell_exec".to_owned()))
        );
    }

    #[test]
    fn parse_envelope_rejects_empty_reply_or_unclosed_think_only() {
        assert_eq!(
            parse_envelope("<think>only reasoning", &[]),
            Err(EnvelopeError::EmptyResponse)
        );
        assert_eq!(
            parse_envelope(r#"{"decision":"reply","reply":"<think>nope</think>"}"#, &[]),
            Err(EnvelopeError::EmptyReply)
        );
    }

    #[test]
    fn detects_generic_chat_format_from_logs_and_props() {
        assert!(is_generic_chat_format(
            "srv init: Chat format: Generic\nsrv listening"
        ));
        assert!(is_generic_chat_format(r#"{"chat_format":"Generic"}"#));
        assert!(is_generic_chat_format(
            r#"{"chat_template_caps":{"supports_tool_calls":false}}"#
        ));
        assert!(!is_generic_chat_format("srv init: Chat format: GLM-4.5"));
        assert!(!is_generic_chat_format(
            r#"{"chat_template_caps":{"supports_tool_calls":true}}"#
        ));
    }
}
