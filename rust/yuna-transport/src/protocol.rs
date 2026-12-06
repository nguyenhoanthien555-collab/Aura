use std::sync::Arc;

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use uuid::Uuid;

const MAX_ID_CHARS: usize = 128;

pub(crate) const MAX_MESSAGE_CHARS: usize = 8_000;
pub(crate) const MAX_INPUT_BYTES: usize = 1024 * 1024;
pub(crate) const MAX_REPLY_BYTES: usize = 128 * 1024;

#[derive(Deserialize)]
#[serde(untagged)]
enum InputMessage {
    Text(String),
    Structured { content: String },
}

#[derive(Default, Deserialize)]
pub(crate) struct ChatInput {
    message: Option<InputMessage>,
    session_id: Option<String>,
    request_id: Option<String>,
    conversation_id: Option<String>,
    persona_version: Option<String>,
    image: Option<String>,
    image_mime: Option<String>,
    #[serde(default)]
    context: Map<String, Value>,
    #[serde(default)]
    metadata: Map<String, Value>,
    #[serde(rename = "type")]
    pub kind: Option<String>,
}

#[derive(Deserialize)]
pub(crate) struct SocketQuery {
    pub session_id: Option<String>,
    pub token: Option<String>,
}

#[derive(Clone)]
pub struct Turn {
    pub text: String,
    pub session_id: String,
    pub message_id: String,
    pub request_id: String,
    pub conversation_id: String,
    pub persona_version: String,
    pub context: Map<String, Value>,
    pub history: Vec<ChatExchange>,
    pub system_prompt_override: Option<Arc<str>>,
}

#[derive(Clone)]
pub struct ChatExchange {
    pub user: String,
    pub assistant: String,
}

pub(crate) enum InvalidTurn {
    Empty,
    TooLong,
    Identifier,
}

impl InvalidTurn {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Empty => "empty_message",
            Self::TooLong => "message_too_long",
            Self::Identifier => "invalid_json",
        }
    }
}

pub(crate) fn supplied_id(value: Option<String>) -> Result<Option<String>, InvalidTurn> {
    let value = value.filter(|id| !id.is_empty());
    if value
        .as_ref()
        .is_some_and(|id| id.chars().count() > MAX_ID_CHARS)
    {
        return Err(InvalidTurn::Identifier);
    }
    Ok(value)
}

pub(crate) fn new_id() -> String {
    Uuid::new_v4().to_string()
}

fn context_id(context: &Map<String, Value>, key: &str) -> Option<String> {
    context
        .get(key)
        .and_then(Value::as_str)
        .filter(|id| !id.is_empty() && id.chars().count() <= MAX_ID_CHARS)
        .map(str::to_owned)
}

#[derive(Default, Serialize)]
pub(crate) struct ClientTurnIds {
    #[serde(skip_serializing_if = "Option::is_none")]
    request_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    conversation_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    client_msg_id: Option<String>,
}

impl ClientTurnIds {
    pub fn from_context(context: &Map<String, Value>) -> Self {
        Self {
            request_id: context_id(context, "request_id"),
            conversation_id: context_id(context, "conversation_id"),
            client_msg_id: context_id(context, "client_msg_id"),
        }
    }
}

impl ChatInput {
    pub fn rest(self) -> Result<Turn, InvalidTurn> {
        let session_id = supplied_id(self.session_id.clone())?.unwrap_or_else(new_id);
        let message_id = supplied_id(
            self.context
                .get("message_id")
                .and_then(Value::as_str)
                .map(str::to_owned),
        )?
        .unwrap_or_else(new_id);
        self.prepare(session_id, message_id, false)
    }

    pub fn ws(self, session_id: String, message_id: String) -> Result<Turn, InvalidTurn> {
        self.prepare(session_id, message_id, true)
    }

    fn prepare(
        mut self,
        session_id: String,
        message_id: String,
        trim_message: bool,
    ) -> Result<Turn, InvalidTurn> {
        let text = match self.message.take() {
            Some(InputMessage::Text(text) | InputMessage::Structured { content: text }) => text,
            None => return Err(InvalidTurn::Empty),
        };
        let text = if trim_message {
            text.trim().to_owned()
        } else {
            text
        };
        if text.is_empty() {
            return Err(InvalidTurn::Empty);
        }
        if text.chars().count() > MAX_MESSAGE_CHARS {
            return Err(InvalidTurn::TooLong);
        }

        if let Some(image) = self.image.filter(|image| !image.is_empty()) {
            self.context.insert("image".into(), image.into());
            self.context.insert(
                "image_mime".into(),
                self.image_mime
                    .filter(|mime| !mime.is_empty())
                    .unwrap_or_else(|| "image/jpeg".into())
                    .into(),
            );
        }
        if !trim_message {
            self.context
                .entry("session_id")
                .or_insert_with(|| session_id.clone().into());
            self.context
                .entry("message_id")
                .or_insert_with(|| message_id.clone().into());
            for key in ["client", "device", "platform"] {
                if let Some(value) = self.metadata.remove(key) {
                    self.context.entry(key).or_insert(value);
                }
            }
        }
        let request_id = supplied_id(self.request_id)?
            .or_else(|| context_id(&self.context, "request_id"))
            .unwrap_or_else(|| {
                if trim_message {
                    message_id.clone()
                } else {
                    new_id()
                }
            });
        let conversation_id = supplied_id(self.conversation_id)?
            .or_else(|| context_id(&self.context, "conversation_id"))
            .unwrap_or_else(|| session_id.clone());
        let persona_version = self
            .persona_version
            .filter(|version| !version.is_empty())
            .unwrap_or_else(|| "yuna-v1".into());
        Ok(Turn {
            text,
            session_id,
            message_id,
            request_id,
            conversation_id,
            persona_version,
            context: self.context,
            history: Vec::new(),
            system_prompt_override: None,
        })
    }
}

#[derive(Serialize)]
pub(crate) struct Frame<'a> {
    pub session_id: &'a str,
    pub message_id: &'a str,
    #[serde(flatten)]
    pub event: Event<'a>,
    #[serde(flatten)]
    client_ids: ClientTurnIds,
}

#[derive(Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub(crate) enum Event<'a> {
    Started,
    Chunk {
        chunk: &'a str,
        index: usize,
    },
    Complete {
        elapsed_seconds: f64,
        first_chunk_seconds: Option<f64>,
        total_chunks: usize,
        text: &'a str,
        provider: &'a str,
    },
    Error {
        error: &'static str,
        #[serde(skip_serializing_if = "Option::is_none")]
        elapsed_seconds: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        chunks_sent: Option<usize>,
        #[serde(skip_serializing_if = "Option::is_none")]
        message: Option<&'static str>,
    },
    Interrupted {
        message: &'static str,
    },
}

impl<'a> Frame<'a> {
    pub fn new(session_id: &'a str, message_id: &'a str, event: Event<'a>) -> Self {
        Self {
            session_id,
            message_id,
            event,
            client_ids: ClientTurnIds::default(),
        }
    }

    pub fn with_client_ids(mut self, ids: ClientTurnIds) -> Self {
        self.client_ids = ids;
        self
    }

    pub fn invalid(session_id: &'a str, message_id: &'a str, code: &'static str) -> Self {
        Self::new(
            session_id,
            message_id,
            Event::Error {
                error: code,
                elapsed_seconds: None,
                chunks_sent: None,
                message: None,
            },
        )
    }
}
