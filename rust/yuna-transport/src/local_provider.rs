use std::{io, time::Duration};

use eventsource_stream::Eventsource;
use futures_util::StreamExt;
use serde::Deserialize;
use serde_json::{Value, json};

use crate::{ChunkStream, Provider, ProviderFailure, ProviderIdentity, Turn};

const MAX_SSE_BYTES: usize = 1024 * 1024;
const MAX_TOKENS: u32 = 128;
const MAX_ERROR_BYTES: usize = 4096;

/// Text-only OpenAI-compatible provider for a local inference process.
pub struct LocalProvider {
    client: reqwest::Client,
    endpoint: String,
    model: String,
}

impl LocalProvider {
    pub fn new(port: u16, model: String) -> io::Result<Self> {
        if port == 0 || model.trim().is_empty() || model.len() > 256 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid local provider port or model",
            ));
        }
        let client = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(3))
            .build()
            .map_err(io::Error::other)?;
        Ok(Self {
            client,
            endpoint: format!("http://127.0.0.1:{port}/v1/chat/completions"),
            model,
        })
    }
}

#[derive(Deserialize)]
struct Completion {
    choices: Vec<Choice>,
}

#[derive(Deserialize)]
struct Choice {
    delta: Delta,
    finish_reason: Option<String>,
}

#[derive(Deserialize)]
struct Delta {
    content: Option<String>,
    tool_calls: Option<Vec<Value>>,
}

#[derive(Deserialize)]
struct ErrorEnvelope {
    error: ErrorDetail,
}

#[derive(Deserialize)]
struct ErrorDetail {
    #[serde(rename = "type")]
    kind: Option<String>,
    code: Option<Value>,
}

async fn classify_bad_request(response: &mut reqwest::Response) -> ProviderFailure {
    let mut body = Vec::new();
    loop {
        match response.chunk().await {
            Ok(Some(bytes)) if bytes.len() <= MAX_ERROR_BYTES - body.len() => {
                body.extend_from_slice(&bytes);
            }
            Ok(None) => break,
            _ => return ProviderFailure::Unavailable,
        }
    }
    if let Ok(envelope) = serde_json::from_slice::<ErrorEnvelope>(&body)
        && (envelope.error.kind.as_deref() == Some("exceed_context_size_error")
            || envelope.error.code.as_ref().and_then(Value::as_str)
                == Some("context_length_exceeded"))
    {
        return ProviderFailure::ContextLimit;
    }
    ProviderFailure::Unavailable
}

fn body_failure(error: reqwest::Error) -> ProviderFailure {
    if error.is_timeout() {
        ProviderFailure::Timeout
    } else {
        ProviderFailure::Unavailable
    }
}

impl Provider for LocalProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "local-openai",
            model: &self.model,
        }
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        let client = self.client.clone();
        let endpoint = self.endpoint.clone();
        let model = self.model.clone();
        Box::pin(async_stream::try_stream! {
            if turn.context.get("image").is_some_and(|image| !image.is_null()) {
                Err(ProviderFailure::Unsupported)?;
            }
            let mut response = client.post(endpoint)
                .header(reqwest::header::ACCEPT, "text/event-stream")
                .json(&json!({
                    "model": model,
                    "messages": [{"role": "user", "content": turn.text}],
                    "stream": true,
                    "max_tokens": MAX_TOKENS,
                    "temperature": 0,
                }))
                .send().await.map_err(body_failure)?;
            match response.status() {
                reqwest::StatusCode::GATEWAY_TIMEOUT | reqwest::StatusCode::REQUEST_TIMEOUT => {
                    Err(ProviderFailure::Timeout)?;
                }
                reqwest::StatusCode::BAD_REQUEST => Err(classify_bad_request(&mut response).await)?,
                status if !status.is_success() => Err(ProviderFailure::Unavailable)?,
                _ => {}
            }
            let mime = response.headers().get(reqwest::header::CONTENT_TYPE)
                .and_then(|header| header.to_str().ok())
                .and_then(|header| header.split(';').next());
            if !mime.is_some_and(|mime| mime.trim().eq_ignore_ascii_case("text/event-stream")) {
                Err(ProviderFailure::Unavailable)?;
            }
            let mut bytes = 0;
            let source = response.bytes_stream().map(move |chunk| {
                let chunk = chunk.map_err(body_failure)?;
                bytes += chunk.len();
                if bytes > MAX_SSE_BYTES {
                    return Err(ProviderFailure::Unavailable);
                }
                Ok(chunk)
            });
            let mut events = source.eventsource();
            while let Some(event) = events.next().await {
                let event = event.map_err(|error| match error {
                    eventsource_stream::EventStreamError::Transport(error) => error,
                    _ => ProviderFailure::Unavailable,
                })?;
                if event.data.trim() == "[DONE]" {
                    return;
                }
                let completion: Completion = serde_json::from_str(&event.data)
                    .map_err(|_| ProviderFailure::Unavailable)?;
                if let Some(choice) = completion.choices.into_iter().next() {
                    if choice.delta.tool_calls.is_some_and(|calls| !calls.is_empty())
                        || choice.finish_reason.as_deref() == Some("tool_calls")
                    {
                        Err(ProviderFailure::Unsupported)?;
                    }
                    if let Some(content) = choice.delta.content.filter(|text| !text.is_empty()) {
                        yield content;
                    }
                }
            }
            // An EOF without the terminator could be a lost model connection.
            Err(ProviderFailure::Unavailable)?;
        })
    }
}
