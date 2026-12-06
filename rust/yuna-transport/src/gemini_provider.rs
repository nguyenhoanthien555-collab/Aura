use std::{io, path::Path, sync::Arc};

use reqwest::{
    StatusCode, Url,
    header::{ACCEPT, HeaderValue},
};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::{
    ChunkStream, Provider, ProviderFailure, ProviderIdentity, Turn,
    local_provider::{body_failure, cloud_client, inline_image, sse_events},
};

const BASE_URL: &str = "https://generativelanguage.googleapis.com/v1beta/models/";

pub struct GeminiProvider {
    client: reqwest::Client,
    endpoint: Url,
    key: HeaderValue,
    model: String,
    system_prompt: Option<Arc<str>>,
    vision: bool,
}

impl GeminiProvider {
    pub fn new(model: String, key: &str) -> io::Result<Self> {
        if model.is_empty()
            || model.len() > 128
            || !model
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.'))
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid Gemini model ID",
            ));
        }
        if key.is_empty() || key.len() > 1024 || !key.bytes().all(|byte| byte.is_ascii_graphic()) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid Gemini API key format",
            ));
        }
        let mut key = HeaderValue::from_str(key).map_err(io::Error::other)?;
        key.set_sensitive(true);
        let endpoint = Url::parse(&format!("{BASE_URL}{model}:streamGenerateContent?alt=sse"))
            .map_err(io::Error::other)?;
        Ok(Self {
            client: cloud_client()?,
            endpoint,
            key,
            model,
            system_prompt: None,
            vision: false,
        })
    }

    pub fn with_system_prompt_file(mut self, path: &Path) -> io::Result<Self> {
        self.system_prompt = Some(yuna_brain::load_system_prompt(path)?);
        Ok(self)
    }

    pub fn system_prompt_snapshot(&self) -> Option<Arc<str>> {
        self.system_prompt.clone()
    }

    pub fn local_fallback(
        &self,
        port: u16,
        model: String,
    ) -> io::Result<crate::local_provider::LocalProvider> {
        Ok(crate::local_provider::LocalProvider::new(port, model)?
            .with_vision(self.vision)
            .with_system_prompt(self.system_prompt.clone()))
    }

    pub fn with_vision(mut self, vision: bool) -> Self {
        self.vision = vision;
        self
    }

    fn request(&self, turn: &Turn) -> Result<reqwest::RequestBuilder, ProviderFailure> {
        let mut contents = Vec::with_capacity(1 + 2 * turn.history.len());
        for exchange in &turn.history {
            contents.push(Content::text("user", &exchange.user));
            contents.push(Content::text("model", &exchange.assistant));
        }
        let mut input = Content::text("user", &turn.text);
        if let Some((mime_type, data)) = inline_image(&turn.context, self.vision)? {
            input.parts.push(Part::InlineData {
                inline_data: InlineData { mime_type, data },
            });
        }
        contents.push(input);
        let system_instruction = turn
            .system_prompt_override
            .as_deref()
            .or(self.system_prompt.as_deref())
            .map(|text| Content {
                role: None,
                parts: vec![Part::Text { text }],
            });
        Ok(self
            .client
            .post(self.endpoint.clone())
            .header("x-goog-api-key", self.key.clone())
            .header(ACCEPT, "text/event-stream")
            .json(&Request {
                contents,
                system_instruction,
            }))
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Request<'a> {
    contents: Vec<Content<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    system_instruction: Option<Content<'a>>,
}

#[derive(Serialize)]
struct Content<'a> {
    #[serde(skip_serializing_if = "Option::is_none")]
    role: Option<&'static str>,
    parts: Vec<Part<'a>>,
}

impl<'a> Content<'a> {
    fn text(role: &'static str, text: &'a str) -> Self {
        Self {
            role: Some(role),
            parts: vec![Part::Text { text }],
        }
    }
}

#[derive(Serialize)]
#[serde(untagged)]
enum Part<'a> {
    Text {
        text: &'a str,
    },
    InlineData {
        #[serde(rename = "inlineData")]
        inline_data: InlineData<'a>,
    },
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct InlineData<'a> {
    mime_type: &'a str,
    data: &'a str,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Frame {
    #[serde(default)]
    candidates: Vec<Candidate>,
    prompt_feedback: Option<PromptFeedback>,
    error: Option<Value>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct PromptFeedback {
    block_reason: Option<String>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Candidate {
    content: Option<ReplyContent>,
    finish_reason: Option<String>,
}

#[derive(Deserialize)]
struct ReplyContent {
    #[serde(default)]
    parts: Vec<ReplyPart>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct ReplyPart {
    text: Option<String>,
    #[serde(default)]
    thought: bool,
    function_call: Option<Value>,
    executable_code: Option<Value>,
}

fn stream_text(request: reqwest::RequestBuilder) -> ChunkStream {
    Box::pin(async_stream::try_stream! {
        let response = request.send().await.map_err(body_failure)?;
        match response.status() {
            StatusCode::REQUEST_TIMEOUT | StatusCode::GATEWAY_TIMEOUT => Err(ProviderFailure::Timeout)?,
            status if !status.is_success() => Err(ProviderFailure::Unavailable)?,
            _ => {}
        }
        let mut emitted = false;
        for await event in sse_events(response) {
            let frame: Frame = serde_json::from_str(&event?).map_err(|_| ProviderFailure::Unavailable)?;
            if frame.error.is_some() {
                Err(ProviderFailure::Unavailable)?;
            }
            if frame.prompt_feedback.and_then(|feedback| feedback.block_reason)
                .is_some_and(|reason| reason != "BLOCK_REASON_UNSPECIFIED")
            {
                Err(ProviderFailure::Blocked)?;
            }
            let Some(candidate) = frame.candidates.into_iter().next() else {
                continue;
            };
            let reason = candidate.finish_reason.as_deref();
            match reason {
                None | Some("FINISH_REASON_UNSPECIFIED" | "STOP" | "MAX_TOKENS") => {}
                Some("SAFETY" | "RECITATION" | "BLOCKLIST" | "PROHIBITED_CONTENT" | "SPII" | "IMAGE_SAFETY" |
                    "IMAGE_PROHIBITED_CONTENT" | "IMAGE_RECITATION") => Err(ProviderFailure::Blocked)?,
                Some("MALFORMED_FUNCTION_CALL" | "UNEXPECTED_TOOL_CALL" | "TOO_MANY_TOOL_CALLS") =>
                    Err(ProviderFailure::Unsupported)?,
                Some(_) => Err(ProviderFailure::Unavailable)?,
            }
            if let Some(content) = candidate.content {
                if content.parts.iter().any(|part| part.function_call.is_some() || part.executable_code.is_some()) {
                    Err(ProviderFailure::Unsupported)?;
                }
                for part in content.parts {
                    if !part.thought && let Some(text) = part.text.filter(|text| !text.is_empty()) {
                        emitted = true;
                        yield text;
                    }
                }
            }
            if matches!(reason, Some("STOP" | "MAX_TOKENS")) {
                if !emitted {
                    Err(ProviderFailure::Unavailable)?;
                }
                return;
            }
        }
        Err(ProviderFailure::Unavailable)?;
    })
}

impl Provider for GeminiProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "gemini",
            model: &self.model,
        }
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        match self.request(&turn) {
            Ok(request) => stream_text(request),
            Err(error) => Box::pin(futures_util::stream::once(async move { Err(error) })),
        }
    }

    fn supports_vision(&self) -> bool {
        self.vision
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{
        Json, Router,
        body::{Body, to_bytes},
        http::{HeaderMap, Request as HttpRequest, header},
        response::IntoResponse,
        routing::post,
    };
    use futures_util::StreamExt;
    use serde_json::json;
    use tokio::{net::TcpListener, task::JoinHandle};
    use tower::ServiceExt;

    use crate::{AppConfig, ChatExchange, Transport, fixture::FixtureProvider};

    const KEY: &str = "synthetic-gemini-key";
    const PNG: &str = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aUrkAAAAASUVORK5CYII=";

    fn sample_turn() -> Turn {
        Turn {
            text: "Chào".into(),
            session_id: "fixture".into(),
            message_id: "fixture-message".into(),
            request_id: "fixture-request".into(),
            conversation_id: "fixture-conversation".into(),
            persona_version: "fixture".into(),
            context: Default::default(),
            history: vec![ChatExchange {
                user: "Older question".into(),
                assistant: "Older answer".into(),
            }],
            system_prompt_override: None,
        }
    }

    async fn fixture(app: Router) -> (GeminiProvider, JoinHandle<()>) {
        let listener = TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .await
            .unwrap();
        let endpoint = format!("http://{}/fixture?alt=sse", listener.local_addr().unwrap());
        let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let mut provider = GeminiProvider::new("fixture-model".into(), KEY).unwrap();
        provider.endpoint = endpoint.parse().unwrap();
        provider.client = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .unwrap();
        (provider, task)
    }

    #[test]
    fn fixed_https_target_and_sensitive_header() {
        let provider = GeminiProvider::new("gemini-fixture.1".into(), KEY).unwrap();
        let request = provider.request(&sample_turn()).unwrap().build().unwrap();
        assert_eq!(
            request.url().as_str(),
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-fixture.1:streamGenerateContent?alt=sse"
        );
        assert_eq!(request.headers()["x-goog-api-key"], KEY);
        assert!(request.headers()["x-goog-api-key"].is_sensitive());
        assert!(!format!("{request:?}").contains(KEY));
        assert!(GeminiProvider::new("../other".into(), KEY).is_err());
        assert!(GeminiProvider::new("fixture".into(), "header\ninvalid").is_err());
    }

    #[tokio::test]
    async fn local_fallback_keeps_the_primary_personality_snapshot() {
        let app = Router::new().route("/v1/chat/completions", post(|Json(body): Json<Value>| async move {
            assert_eq!(body["messages"][0], json!({
                "role": "system", "content": "Original personality"
            }));
            ([(header::CONTENT_TYPE, "text/event-stream")],
             "data: {\"choices\":[{\"delta\":{\"content\":\"matched\"}}]}\n\ndata: [DONE]\n\n")
        }));
        let listener = TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .await
            .unwrap();
        let port = listener.local_addr().unwrap().port();
        let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let mut primary = GeminiProvider::new("fixture".into(), KEY)
            .unwrap()
            .with_vision(true);
        primary.system_prompt = Some("Original personality".into());
        let fallback = primary.local_fallback(port, "fixture".into()).unwrap();
        primary.system_prompt = Some("Updated personality".into());
        assert!(fallback.supports_vision());
        let reply = tokio::time::timeout(
            std::time::Duration::from_secs(3),
            fallback.stream(sample_turn()).collect::<Vec<_>>(),
        )
        .await
        .unwrap();
        assert_eq!(reply.len(), 1);
        assert!(matches!(&reply[0], Ok(text) if text == "matched"));
        task.abort();
    }

    #[tokio::test]
    async fn sends_native_roles_and_inline_image_and_skips_thoughts() {
        let app = Router::new().route("/fixture", post(|headers: HeaderMap, Json(body): Json<Value>| async move {
            assert_eq!(headers["x-goog-api-key"], KEY);
            assert!(!headers.contains_key(header::AUTHORIZATION));
            assert_eq!(body, json!({
                "systemInstruction": {"parts": [{"text": "Yuna identity"}]},
                "contents": [
                    {"role": "user", "parts": [{"text": "Older question"}]},
                    {"role": "model", "parts": [{"text": "Older answer"}]},
                    {"role": "user", "parts": [
                        {"text": "Chào"}, {"inlineData": {"mimeType": "image/png", "data": PNG}},
                    ]},
                ],
            }));
            (
                [(header::CONTENT_TYPE, "text/event-stream")],
                concat!(
                    "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"hidden\",\"thought\":true},{\"text\":\"Chào\"}]}}]}\r\n\r\n",
                    "data: {\"usageMetadata\":{\"promptTokenCount\":10}}\r\n\r\n",
                    "data: {\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"parts\":[{\"text\":\" cậu\"}]}}]}\r\n\r\n",
                ),
            )
        }));
        let (mut provider, task) = fixture(app).await;
        provider.system_prompt = Some(Arc::from("Yuna identity"));
        let mut turn = sample_turn();
        turn.context = json!({"image": PNG, "image_mime": "image/png"})
            .as_object()
            .unwrap()
            .clone();
        let mut rejected = provider.stream(turn.clone());
        assert!(matches!(
            rejected.next().await,
            Some(Err(ProviderFailure::Unsupported))
        ));
        provider.vision = true;
        let mut stream = provider.stream(turn);
        assert_eq!(stream.next().await.unwrap().unwrap(), "Chào");
        assert_eq!(stream.next().await.unwrap().unwrap(), " cậu");
        assert!(stream.next().await.is_none());
        task.abort();
    }

    #[tokio::test]
    async fn safe_terminal_errors_and_failover() {
        for (status, event, upstream_status, fallback) in [
            (
                StatusCode::TOO_MANY_REQUESTS,
                "",
                StatusCode::SERVICE_UNAVAILABLE,
                true,
            ),
            (
                StatusCode::GATEWAY_TIMEOUT,
                "",
                StatusCode::GATEWAY_TIMEOUT,
                true,
            ),
            (
                StatusCode::OK,
                r#"{"promptFeedback":{"blockReason":"SAFETY"}}"#,
                StatusCode::UNPROCESSABLE_ENTITY,
                false,
            ),
            (
                StatusCode::OK,
                r#"{"candidates":[{"finishReason":"SAFETY","content":{"parts":[{"text":"hidden"}]}}]}"#,
                StatusCode::UNPROCESSABLE_ENTITY,
                false,
            ),
            (
                StatusCode::OK,
                r#"{"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{"name":"fixture"}}]}}]}"#,
                StatusCode::NOT_IMPLEMENTED,
                false,
            ),
            (
                StatusCode::OK,
                r#"{"candidates":[{"content":{"parts":[{"text":"partial"}]}}]}"#,
                StatusCode::SERVICE_UNAVAILABLE,
                false,
            ),
            (
                StatusCode::OK,
                r#"{"candidates":[{"finishReason":"MAX_TOKENS"}]}"#,
                StatusCode::SERVICE_UNAVAILABLE,
                true,
            ),
        ] {
            let app = Router::new().route(
                "/fixture",
                post(move || async move {
                    (
                        status,
                        [(header::CONTENT_TYPE, "text/event-stream")],
                        format!("data: {event}\n\n"),
                    )
                        .into_response()
                }),
            );
            let (provider, task) = fixture(app).await;
            let provider = Arc::new(provider);
            for with_fallback in [false, true] {
                let transport = Transport::new(AppConfig::default(), provider.clone());
                let transport = if with_fallback {
                    transport.with_fallback(Arc::new(FixtureProvider))
                } else {
                    transport
                };
                let response = transport
                    .router()
                    .oneshot(
                        HttpRequest::post("/api/chat")
                            .header(header::CONTENT_TYPE, "application/json")
                            .body(Body::from(r#"{"message":"hello"}"#))
                            .unwrap(),
                    )
                    .await
                    .unwrap();
                let expected = if with_fallback && fallback {
                    StatusCode::OK
                } else {
                    upstream_status
                };
                assert_eq!(response.status(), expected, "{event}");
                let body = to_bytes(response.into_body(), 4096).await.unwrap();
                assert!(!String::from_utf8_lossy(&body).contains("hidden"));
            }
            task.abort();
        }
    }
}
