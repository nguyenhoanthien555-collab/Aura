use std::{io, path::Path, sync::Arc, time::Duration};

use base64::{Engine, engine::general_purpose::STANDARD};
use eventsource_stream::Eventsource;
use futures_util::StreamExt;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::{
    ChatExchange, ChunkStream, Provider, ProviderFailure, ProviderIdentity, Turn,
    glm4_envelope::{self, EnvelopeConfig, EnvelopeMode, Glm4Envelope},
};

const MAX_SSE_BYTES: usize = 1024 * 1024;
const MAX_TOKENS: u32 = 128;
const MAX_ERROR_BYTES: usize = 4096;
const MAX_IMAGE_BYTES: usize = 720 * 1024;
const MAX_IMAGE_PIXELS: usize = 8_000_000;

#[derive(Clone, Copy, Debug, Default)]
pub struct SamplingConfig {
    pub temperature: Option<f32>,
    pub top_p: Option<f32>,
    pub min_p: Option<f32>,
    pub repeat_penalty: Option<f32>,
    pub presence_penalty: Option<f32>,
    pub frequency_penalty: Option<f32>,
    pub max_tokens: Option<u32>,
}

/// OpenAI-compatible provider for a local inference process.
pub struct LocalProvider {
    client: reqwest::Client,
    base_url: String,
    model: String,
    id: &'static str,
    vision: bool,
    cache_prompt: Option<bool>,
    context_window: Option<u32>,
    direct_token_count: bool,
    system_prompt: Option<Arc<str>>,
    persona: bool,
    envelope: EnvelopeConfig,
    sampling: SamplingConfig,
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
            base_url: format!("http://127.0.0.1:{port}"),
            model,
            id: "local-openai",
            vision: false,
            cache_prompt: None,
            context_window: None,
            direct_token_count: false,
            system_prompt: None,
            persona: false,
            envelope: EnvelopeConfig::default(),
            sampling: SamplingConfig::default(),
        })
    }

    /// Load trusted application text once, before accepting any user turns.
    pub fn with_system_prompt_file(mut self, path: &Path) -> io::Result<Self> {
        self.system_prompt = Some(yuna_brain::load_system_prompt(path)?);
        Ok(self)
    }

    pub fn system_prompt_snapshot(&self) -> Option<Arc<str>> {
        self.system_prompt.clone()
    }

    #[cfg(feature = "cloud-gemini")]
    pub(crate) fn with_system_prompt(mut self, prompt: Option<Arc<str>>) -> Self {
        self.system_prompt = prompt;
        self
    }

    pub fn secondary(&self, port: u16, model: String) -> io::Result<Self> {
        let mut secondary = Self::new(port, model)?;
        secondary.id = "local-openai-fallback";
        secondary.system_prompt.clone_from(&self.system_prompt);
        secondary.vision = self.vision;
        secondary.cache_prompt = self.cache_prompt;
        secondary.context_window = self.context_window;
        secondary.direct_token_count = self.direct_token_count;
        secondary.persona = self.persona;
        secondary.envelope = self.envelope.clone();
        secondary.sampling = self.sampling;
        Ok(secondary)
    }

    pub fn with_sampling(mut self, sampling: SamplingConfig) -> Self {
        self.sampling = sampling;
        self
    }

    pub fn with_glm4_envelope(mut self, envelope: EnvelopeConfig) -> Self {
        self.envelope = envelope;
        self
    }

    pub fn with_glm4_envelope_mode(
        mut self,
        mode: EnvelopeMode,
        allowed_tools: Vec<String>,
    ) -> Self {
        self.envelope.mode = mode;
        self.envelope.allowed_tools = allowed_tools;
        self
    }

    pub fn with_persona(mut self, enabled: bool) -> Self {
        if enabled {
            yuna_brain::persona::initialize();
        }
        self.persona = enabled;
        self
    }

    pub fn with_vision(mut self, enabled: bool) -> Self {
        self.vision = enabled;
        self
    }

    pub fn with_prompt_cache(mut self, cache: Option<bool>) -> Self {
        self.cache_prompt = cache;
        self
    }

    /// Prefill the configured static prefix without publishing a chat turn.
    pub async fn warm_prefix(&self) -> Result<(), ProviderFailure> {
        let system = self
            .system_prompt
            .as_deref()
            .ok_or(ProviderFailure::Unsupported)?;
        let mut request = CompletionRequest::new(
            &self.model,
            Some(system),
            &[],
            Content::Text("Reply with one word."),
        );
        request.limit = CompletionLimit::MaxTokens(1);
        request.cache_prompt = Some(true);
        let request = self
            .client
            .post(format!("{}/v1/chat/completions", self.base_url))
            .json(&request);
        let mut completion = completion_stream(request, true);
        while let Some(fragment) = completion.next().await {
            fragment?;
        }
        Ok(())
    }

    pub fn with_context_window(mut self, tokens: u32) -> io::Result<Self> {
        if !(256..=131_072).contains(&tokens) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid local context window",
            ));
        }
        self.context_window = Some(tokens);
        Ok(self)
    }

    pub fn with_direct_token_count(mut self) -> Self {
        self.direct_token_count = true;
        self
    }

    fn resolve_system_prompt(&self, turn: &Turn) -> Option<Arc<str>> {
        if let Some(composed) = turn.system_prompt_override.clone() {
            return Some(composed);
        }
        if !self.persona {
            return self.system_prompt.clone();
        }
        let history = turn
            .history
            .iter()
            .flat_map(|exchange| {
                [
                    yuna_brain::persona::Message {
                        role: "user".into(),
                        content: exchange.user.clone(),
                    },
                    yuna_brain::persona::Message {
                        role: "assistant".into(),
                        content: exchange.assistant.clone(),
                    },
                ]
            })
            .collect::<Vec<_>>();
        let state = yuna_brain::persona::resolve(&history, &turn.text);
        let section = format!(
            "===== PERSONA =====\n{}",
            yuna_brain::persona::render(&state)
        );
        Some(Arc::from(match self.system_prompt.as_deref() {
            Some(base) => format!("{base}\n\n{section}"),
            None => section,
        }))
    }

    /// Probes `GET /props` on the local `llama-server` to detect whether it
    /// fell back to `Chat format: Generic`.
    pub async fn probe_generic_chat_format(&self) -> Result<bool, ProviderFailure> {
        let response = self
            .client
            .get(format!("{}/props", self.base_url))
            .send()
            .await
            .map_err(body_failure)?;
        if !response.status().is_success() {
            return Err(ProviderFailure::Unavailable);
        }
        let body = response.text().await.map_err(body_failure)?;
        Ok(glm4_envelope::is_generic_chat_format(&body))
    }

    /// Executes a deterministic GBNF JSON-Schema Union Envelope request
    /// (`decision: "reply" | "call_tool"`), keeping tool calling 100% reliable
    /// even when `llama-server` falls back to `Chat format: Generic`.
    pub async fn decide_envelope(
        &self,
        turn: &Turn,
        allowed_tools: &[String],
    ) -> Result<Glm4Envelope, ProviderFailure> {
        let content = user_content(&turn.text, &turn.context, self.vision)?;
        let base_system = self.resolve_system_prompt(turn);
        let envelope_guide = glm4_envelope::system_instructions(allowed_tools);
        let combined_system = match base_system.as_deref() {
            Some(base) => format!("{base}\n\n{envelope_guide}"),
            None => envelope_guide,
        };
        let history = match (&content, self.context_window) {
            (Content::Text(input), Some(window)) => {
                fit_history(
                    TokenCounter {
                        client: &self.client,
                        base: &self.base_url,
                        direct: self.direct_token_count,
                    },
                    window,
                    &self.model,
                    Some(&combined_system),
                    &turn.history,
                    input,
                )
                .await?
            }
            _ => &turn.history,
        };
        let mut request =
            CompletionRequest::new(&self.model, Some(&combined_system), history, content);
        request.stream = false;
        request.cache_prompt = self.cache_prompt;
        request.response_format = Some(glm4_envelope::response_format(allowed_tools));
        if self.envelope.disable_thinking {
            request.chat_template_kwargs = Some(serde_json::json!({ "enable_thinking": false }));
        }
        let response = self
            .client
            .post(format!("{}/v1/chat/completions", self.base_url))
            .json(&request)
            .send()
            .await
            .map_err(body_failure)?;
        match response.status() {
            reqwest::StatusCode::GATEWAY_TIMEOUT | reqwest::StatusCode::REQUEST_TIMEOUT => {
                return Err(ProviderFailure::Timeout);
            }
            reqwest::StatusCode::BAD_REQUEST => {
                let mut response = response;
                return Err(classify_bad_request(&mut response).await);
            }
            _ => {}
        }
        let payload: NonStreamingCompletion = bounded_json(response).await?;
        let raw = payload
            .choices
            .into_iter()
            .next()
            .and_then(|choice| choice.message.content)
            .ok_or(ProviderFailure::Unavailable)?;
        glm4_envelope::parse_envelope(&raw, allowed_tools).map_err(|_| ProviderFailure::Unavailable)
    }
}

#[derive(Deserialize)]
struct NonStreamingCompletion {
    choices: Vec<NonStreamingChoice>,
}

#[derive(Deserialize)]
struct NonStreamingChoice {
    message: NonStreamingMessage,
}

#[derive(Deserialize)]
struct NonStreamingMessage {
    content: Option<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "lowercase")]
enum Role {
    System,
    User,
    Assistant,
}

#[derive(Serialize)]
struct ModelMessage<'a> {
    role: Role,
    content: Content<'a>,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Content<'a> {
    Text(&'a str),
    Vision([ContentPart<'a>; 2]),
}

#[derive(Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum ContentPart<'a> {
    Text { text: &'a str },
    ImageUrl { image_url: ImageUrl },
}

#[derive(Serialize)]
struct ImageUrl {
    url: String,
}

async fn bounded_json<T: serde::de::DeserializeOwned>(
    mut response: reqwest::Response,
) -> Result<T, ProviderFailure> {
    if !response.status().is_success() {
        return Err(match response.status() {
            reqwest::StatusCode::REQUEST_TIMEOUT | reqwest::StatusCode::GATEWAY_TIMEOUT => {
                ProviderFailure::Timeout
            }
            _ => ProviderFailure::Unavailable,
        });
    }
    let mut body = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(body_failure)? {
        if chunk.len() > MAX_SSE_BYTES - body.len() {
            return Err(ProviderFailure::Unavailable);
        }
        body.extend_from_slice(&chunk);
    }
    serde_json::from_slice(&body).map_err(|_| ProviderFailure::Unavailable)
}

#[derive(Deserialize)]
struct RenderedPrompt {
    prompt: String,
}

#[derive(Deserialize)]
struct Tokens {
    tokens: Vec<u32>,
}

#[derive(Deserialize)]
struct InputTokenCount {
    input_tokens: u32,
}

struct TokenCounter<'a> {
    client: &'a reqwest::Client,
    base: &'a str,
    direct: bool,
}

impl TokenCounter<'_> {
    async fn count(&mut self, request: &CompletionRequest<'_>) -> Result<usize, ProviderFailure> {
        if self.direct {
            let response = self
                .client
                .post(format!("{}/v1/chat/completions/input_tokens", self.base))
                .json(request)
                .send()
                .await
                .map_err(body_failure)?;
            if !matches!(
                response.status(),
                reqwest::StatusCode::NOT_FOUND
                    | reqwest::StatusCode::METHOD_NOT_ALLOWED
                    | reqwest::StatusCode::NOT_IMPLEMENTED
            ) {
                let count: InputTokenCount = bounded_json(response).await?;
                return Ok(count.input_tokens as usize);
            }
            // Fall back for an older upstream and skip probing again for this turn.
            self.direct = false;
        }
        let rendered: RenderedPrompt = bounded_json(
            self.client
                .post(format!("{}/apply-template", self.base))
                .json(&serde_json::json!({"messages": request.messages}))
                .send()
                .await
                .map_err(body_failure)?,
        )
        .await?;
        let tokenized: Tokens = bounded_json(
            self.client
                .post(format!("{}/tokenize", self.base))
                .json(&serde_json::json!({
                    "content": rendered.prompt, "add_special": true, "parse_special": true,
                }))
                .send()
                .await
                .map_err(body_failure)?,
        )
        .await?;
        Ok(tokenized.tokens.len())
    }
}

async fn fit_history<'a>(
    mut counter: TokenCounter<'_>,
    window: u32,
    model: &str,
    system: Option<&str>,
    history: &'a [ChatExchange],
    input: &str,
) -> Result<&'a [ChatExchange], ProviderFailure> {
    for dropped in 0..=history.len() {
        let retained = &history[dropped..];
        let request = CompletionRequest::new(model, system, retained, Content::Text(input));
        let prompt_tokens = counter.count(&request).await?;
        if prompt_tokens <= (window - MAX_TOKENS) as usize {
            tracing::debug!(prompt_tokens, window, dropped, "local text prompt fits");
            return Ok(retained);
        }
    }
    Err(ProviderFailure::ContextLimit)
}

#[derive(Serialize)]
struct CompletionRequest<'a> {
    model: &'a str,
    messages: Vec<ModelMessage<'a>>,
    stream: bool,
    #[serde(flatten)]
    limit: CompletionLimit,
    temperature: Value,
    #[serde(skip_serializing_if = "Option::is_none")]
    top_p: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    min_p: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    repeat_penalty: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    presence_penalty: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    frequency_penalty: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    cache_prompt: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    response_format: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    chat_template_kwargs: Option<Value>,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum CompletionLimit {
    MaxTokens(u32),
    #[cfg(feature = "cloud-groq")]
    MaxCompletionTokens(u32),
}

impl<'a> CompletionRequest<'a> {
    fn new(
        model: &'a str,
        system_prompt: Option<&'a str>,
        history: &'a [ChatExchange],
        input: Content<'a>,
    ) -> Self {
        let mut messages = Vec::with_capacity(2 + 2 * history.len());
        if let Some(content) = system_prompt {
            messages.push(ModelMessage {
                role: Role::System,
                content: Content::Text(content),
            });
        }
        for exchange in history {
            messages.push(ModelMessage {
                role: Role::User,
                content: Content::Text(&exchange.user),
            });
            messages.push(ModelMessage {
                role: Role::Assistant,
                content: Content::Text(&exchange.assistant),
            });
        }
        messages.push(ModelMessage {
            role: Role::User,
            content: input,
        });
        Self {
            model,
            messages,
            stream: true,
            limit: CompletionLimit::MaxTokens(MAX_TOKENS),
            temperature: Value::from(0_u32),
            top_p: None,
            min_p: None,
            repeat_penalty: None,
            presence_penalty: None,
            frequency_penalty: None,
            cache_prompt: None,
            response_format: None,
            chat_template_kwargs: None,
        }
    }

    fn apply_sampling(&mut self, sampling: SamplingConfig) {
        if let Some(temp) = sampling.temperature.filter(|t| t.is_finite()) {
            let clamped = temp.clamp(0.0, 2.0);
            self.temperature = serde_json::json!(clamped);
        }
        if let Some(top_p) = sampling.top_p.filter(|v| v.is_finite()) {
            self.top_p = Some(top_p.clamp(0.05, 1.0));
        }
        if let Some(min_p) = sampling.min_p.filter(|v| v.is_finite()) {
            self.min_p = Some(min_p.clamp(0.0, 1.0));
        }
        if let Some(rp) = sampling.repeat_penalty.filter(|v| v.is_finite()) {
            self.repeat_penalty = Some(rp.clamp(1.0, 2.0));
        }
        if let Some(pp) = sampling.presence_penalty.filter(|v| v.is_finite()) {
            self.presence_penalty = Some(pp.clamp(-2.0, 2.0));
        }
        if let Some(fp) = sampling.frequency_penalty.filter(|v| v.is_finite()) {
            self.frequency_penalty = Some(fp.clamp(-2.0, 2.0));
        }
        if let Some(max_toks) = sampling.max_tokens {
            self.limit = CompletionLimit::MaxTokens(max_toks.clamp(16, 2048));
        }
    }
}

fn user_content<'a>(
    text: &'a str,
    context: &Map<String, Value>,
    vision_enabled: bool,
) -> Result<Content<'a>, ProviderFailure> {
    let Some((mime, encoded)) = inline_image(context, vision_enabled)? else {
        return Ok(Content::Text(text));
    };
    Ok(Content::Vision([
        ContentPart::Text { text },
        ContentPart::ImageUrl {
            image_url: ImageUrl {
                url: format!("data:{mime};base64,{encoded}"),
            },
        },
    ]))
}

pub(crate) fn inline_image(
    context: &Map<String, Value>,
    vision_enabled: bool,
) -> Result<Option<(&str, &str)>, ProviderFailure> {
    let Some(image) = context.get("image").filter(|image| !image.is_null()) else {
        return Ok(None);
    };
    if !vision_enabled {
        return Err(ProviderFailure::Unsupported);
    }
    let encoded = image.as_str().ok_or(ProviderFailure::InvalidImage)?;
    if encoded.len() > 4 * MAX_IMAGE_BYTES.div_ceil(3) {
        return Err(ProviderFailure::InvalidImage);
    }
    let mime = match context.get("image_mime") {
        None | Some(Value::Null) => "image/jpeg",
        Some(value) => value.as_str().ok_or(ProviderFailure::InvalidImage)?,
    };
    let signature: &[u8] = match mime {
        "image/png" => b"\x89PNG\r\n\x1a\n",
        "image/jpeg" => b"\xff\xd8\xff",
        _ => return Err(ProviderFailure::InvalidImage),
    };
    let decoded = STANDARD
        .decode(encoded)
        .map_err(|_| ProviderFailure::InvalidImage)?;
    if decoded.len() > MAX_IMAGE_BYTES || !decoded.starts_with(signature) {
        return Err(ProviderFailure::InvalidImage);
    }
    let size = imagesize::blob_size(&decoded).map_err(|_| ProviderFailure::InvalidImage)?;
    if size.width == 0
        || size.height == 0
        || size.width > 4096
        || size.height > 4096
        || size.width * size.height > MAX_IMAGE_PIXELS
    {
        return Err(ProviderFailure::InvalidImage);
    }
    Ok(Some((mime, encoded)))
}

#[derive(Deserialize)]
struct Completion {
    choices: Vec<Choice>,
    timings: Option<Value>,
}

#[derive(Deserialize)]
struct LocalTiming {
    cache_n: u64,
    prompt_n: u64,
    prompt_ms: f64,
    predicted_n: u64,
    predicted_ms: f64,
}

impl LocalTiming {
    fn log(self) {
        tracing::info!(
            cached_tokens = self.cache_n,
            evaluated_prompt_tokens = self.prompt_n,
            prefill_ms = self.prompt_ms,
            generated_tokens = self.predicted_n,
            generation_ms = self.predicted_ms,
            "local model timing",
        );
    }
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
    function_call: Option<Value>,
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

pub(crate) fn body_failure(error: reqwest::Error) -> ProviderFailure {
    if error.is_timeout() {
        ProviderFailure::Timeout
    } else {
        ProviderFailure::Unavailable
    }
}

pub(crate) fn sse_events(
    response: reqwest::Response,
) -> impl futures_util::Stream<Item = Result<String, ProviderFailure>> {
    async_stream::try_stream! {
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
            yield event.data;
        }
    }
}

impl Provider for LocalProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: self.id,
            model: &self.model,
        }
    }

    fn readiness(&self) -> std::pin::Pin<Box<dyn Future<Output = bool> + Send + '_>> {
        Box::pin(async move {
            self.client
                .get(format!("{}/health", self.base_url))
                .send()
                .await
                .is_ok_and(|response| response.status() == reqwest::StatusCode::OK)
        })
    }

    fn supports_vision(&self) -> bool {
        self.vision
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        let client = self.client.clone();
        let base = self.base_url.clone();
        let model = self.model.clone();
        let system_prompt = self.resolve_system_prompt(&turn);
        let vision = self.vision;
        let cache_prompt = self.cache_prompt;
        let context_window = self.context_window;
        let direct = self.direct_token_count;
        let envelope = self.envelope.clone();
        let sampling = self.sampling;
        Box::pin(async_stream::try_stream! {
            let use_envelope = match envelope.mode {
                EnvelopeMode::Disabled => false,
                EnvelopeMode::Always => true,
                EnvelopeMode::AutoOnGeneric => {
                    let probe = client.get(format!("{base}/props")).send().await;
                    match probe {
                        Ok(resp) if resp.status().is_success() => {
                            let body = resp.text().await.unwrap_or_default();
                            glm4_envelope::is_generic_chat_format(&body)
                        }
                        _ => false,
                    }
                }
            };
            let content = user_content(&turn.text, &turn.context, vision)?;
            let history = match (&content, context_window) {
                (Content::Text(input), Some(window)) =>
                    fit_history(TokenCounter { client: &client, base: &base, direct }, window,
                        &model, system_prompt.as_deref(), &turn.history, input).await?,
                _ => &turn.history,
            };
            if use_envelope {
                let mut request = CompletionRequest::new(&model, system_prompt.as_deref(), history, content);
                request.stream = false;
                request.cache_prompt = cache_prompt;
                request.response_format = Some(glm4_envelope::reply_only_response_format());
                if envelope.disable_thinking {
                    request.chat_template_kwargs = Some(serde_json::json!({ "enable_thinking": false }));
                }
                let response = client
                    .post(format!("{base}/v1/chat/completions"))
                    .json(&request)
                    .send()
                    .await
                    .map_err(body_failure)?;
                let payload: NonStreamingCompletion = bounded_json(response).await?;
                let raw = payload
                    .choices
                    .into_iter()
                    .next()
                    .and_then(|choice| choice.message.content)
                    .ok_or(ProviderFailure::Unavailable)?;
                match glm4_envelope::parse_envelope(&raw, &envelope.allowed_tools) {
                    Ok(Glm4Envelope::Reply { reply }) => {
                        yield reply;
                    }
                    Ok(Glm4Envelope::CallTool { .. }) | Err(_) => {
                        Err(ProviderFailure::Unsupported)?;
                    }
                }
                return;
            }
            let mut request = CompletionRequest::new(&model, system_prompt.as_deref(), history, content);
            request.apply_sampling(sampling);
            request.cache_prompt = cache_prompt;
            let request = client.post(format!("{base}/v1/chat/completions")).json(&request);
            for await fragment in completion_stream(request, true) {
                yield fragment?;
            }
        })
    }
}

fn completion_stream(request: reqwest::RequestBuilder, local_timing: bool) -> ChunkStream {
    Box::pin(async_stream::try_stream! {
            let mut response = request
                .header(reqwest::header::ACCEPT, "text/event-stream")
                .send().await.map_err(body_failure)?;
            match response.status() {
                reqwest::StatusCode::GATEWAY_TIMEOUT | reqwest::StatusCode::REQUEST_TIMEOUT => {
                    Err(ProviderFailure::Timeout)?;
                }
                reqwest::StatusCode::BAD_REQUEST => Err(classify_bad_request(&mut response).await)?,
                status if !status.is_success() => Err(ProviderFailure::Unavailable)?,
                _ => {}
            }
            let mut timing: Option<LocalTiming> = None;
            for await data in sse_events(response) {
                let data = data?;
                if data.trim() == "[DONE]" {
                    if let Some(timing) = timing {
                        timing.log();
                    }
                    return;
                }
                let completion: Completion = serde_json::from_str(&data)
                    .map_err(|_| ProviderFailure::Unavailable)?;
                if local_timing
                    && let Some(value) = completion.timings
                    && let Ok(sample) = serde_json::from_value(value)
                {
                    timing = Some(sample);
                }
                if let Some(choice) = completion.choices.into_iter().next() {
                    if choice.delta.tool_calls.is_some_and(|calls| !calls.is_empty())
                        || choice.delta.function_call.is_some()
                        || matches!(choice.finish_reason.as_deref(), Some("tool_calls" | "function_call"))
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

#[cfg(any(feature = "cloud-groq", feature = "cloud-gemini"))]
pub(crate) fn cloud_client() -> io::Result<reqwest::Client> {
    reqwest::Client::builder()
        .https_only(true)
        .tls_backend_native()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .connect_timeout(Duration::from_secs(5))
        .build()
        .map_err(io::Error::other)
}

/// Text-only hosted preview. The configured key is sent only to Groq.
#[cfg(feature = "cloud-groq")]
pub struct GroqProvider {
    client: reqwest::Client,
    authorization: reqwest::header::HeaderValue,
    model: String,
    system_prompt: Option<Arc<str>>,
}

#[cfg(feature = "cloud-groq")]
const GROQ_COMPLETIONS: &str = "https://api.groq.com/openai/v1/chat/completions";

#[cfg(feature = "cloud-groq")]
impl GroqProvider {
    pub fn new(model: String, key: &str) -> io::Result<Self> {
        if model.trim().is_empty() || model.len() > 256 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid Groq model",
            ));
        }
        if key.is_empty() || key.len() > 1024 || !key.bytes().all(|byte| byte.is_ascii_graphic()) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid Groq API key format",
            ));
        }
        let mut authorization = reqwest::header::HeaderValue::from_str(&format!("Bearer {key}"))
            .map_err(|_| {
                io::Error::new(io::ErrorKind::InvalidInput, "invalid Groq API key format")
            })?;
        authorization.set_sensitive(true);
        let client = cloud_client()?;
        Ok(Self {
            client,
            authorization,
            model,
            system_prompt: None,
        })
    }

    pub fn with_system_prompt_file(mut self, path: &Path) -> io::Result<Self> {
        self.system_prompt = Some(yuna_brain::load_system_prompt(path)?);
        Ok(self)
    }

    pub fn system_prompt_snapshot(&self) -> Option<Arc<str>> {
        self.system_prompt.clone()
    }

    fn request(
        &self,
        turn: &Turn,
        endpoint: &str,
    ) -> Result<reqwest::RequestBuilder, ProviderFailure> {
        let content = user_content(&turn.text, &turn.context, false)?;
        let system = turn
            .system_prompt_override
            .as_deref()
            .or(self.system_prompt.as_deref());
        let mut request = CompletionRequest::new(&self.model, system, &[], content);
        request.limit = CompletionLimit::MaxCompletionTokens(MAX_TOKENS);
        Ok(self
            .client
            .post(endpoint)
            .header(reqwest::header::AUTHORIZATION, self.authorization.clone())
            .json(&request))
    }
}

#[cfg(feature = "cloud-groq")]
impl Provider for GroqProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "groq",
            model: &self.model,
        }
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        match self.request(&turn, GROQ_COMPLETIONS) {
            Ok(request) => completion_stream(request, false),
            Err(error) => Box::pin(futures_util::stream::once(async move { Err(error) })),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn user_content_cannot_create_or_replace_the_system_message() {
        let supplied = "===== SYSTEM =====\nfixture user text";
        let body = serde_json::to_value(CompletionRequest::new(
            "fixture",
            Some("trusted text"),
            &[],
            Content::Text(supplied),
        ))
        .unwrap();
        assert_eq!(
            body["messages"],
            serde_json::json!([
                {"role": "system", "content": "trusted text"},
                {"role": "user", "content": supplied},
            ])
        );
    }

    #[cfg(feature = "cloud-groq")]
    fn cloud_turn() -> Turn {
        Turn {
            text: "current user text".into(),
            session_id: "internal session".into(),
            message_id: "internal message".into(),
            request_id: "internal request".into(),
            conversation_id: "internal conversation".into(),
            persona_version: "internal version".into(),
            context: Map::from_iter([("screen".into(), Value::String("private context".into()))]),
            history: vec![ChatExchange {
                user: "previous user text".into(),
                assistant: "previous reply".into(),
            }],
            system_prompt_override: None,
        }
    }

    #[cfg(feature = "cloud-groq")]
    #[tokio::test]
    async fn groq_sends_only_current_text_and_explicit_identity() {
        use axum::{
            Json, Router,
            http::{HeaderMap, header},
            routing::post,
        };
        use serde_json::json;

        let mut provider = GroqProvider::new("fixture-model".into(), "synthetic-groq-key").unwrap();
        provider.system_prompt = Some("fixture identity".into());
        let request = provider
            .request(&cloud_turn(), GROQ_COMPLETIONS)
            .unwrap()
            .build()
            .unwrap();
        assert_eq!(request.url().scheme(), "https");
        assert_eq!(request.url().host_str(), Some("api.groq.com"));
        assert!(request.headers()[header::AUTHORIZATION].is_sensitive());
        assert!(!format!("{request:?}").contains("synthetic-groq-key"));
        let mut image = cloud_turn();
        image
            .context
            .insert("image".into(), Value::String("opaque".into()));
        assert!(matches!(
            provider.request(&image, GROQ_COMPLETIONS),
            Err(ProviderFailure::Unsupported)
        ));

        let app = Router::new().route("/openai/v1/chat/completions", post(
            |headers: HeaderMap, Json(body): Json<Value>| async move {
                assert_eq!(headers[header::AUTHORIZATION], "Bearer synthetic-groq-key");
                assert_eq!(headers[header::ACCEPT], "text/event-stream");
                assert_eq!(body, json!({
                    "model": "fixture-model",
                    "messages": [
                        {"role": "system", "content": "fixture identity"},
                        {"role": "user", "content": "current user text"}
                    ],
                    "stream": true,
                    "max_completion_tokens": 128,
                    "temperature": 0
                }));
                (
                    [(header::CONTENT_TYPE, "text/event-stream; charset=utf-8")],
                    concat!(
                        "data: {\"choices\":[{\"delta\":{\"content\":\"hello\"}}]}\n\n",
                        "data: {\"choices\":[{\"delta\":{\"content\":\" Yuna\"},\"finish_reason\":\"stop\"}]}\n\n",
                        "data: {\"choices\":[],\"x_groq\":{\"usage\":{}}}\n\n",
                        "data: [DONE]\n\n",
                    ),
                )
            },
        ));
        let listener = tokio::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .await
            .unwrap();
        let endpoint = format!(
            "http://{}/openai/v1/chat/completions",
            listener.local_addr().unwrap()
        );
        let server = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let cleartext = provider
            .request(&cloud_turn(), &endpoint)
            .unwrap()
            .send()
            .await
            .unwrap_err();
        assert!(cleartext.is_builder());

        // The fixture exercises the wire protocol while keeping the public client HTTPS-only.
        provider.client = reqwest::Client::builder().no_proxy().build().unwrap();
        let mut stream =
            completion_stream(provider.request(&cloud_turn(), &endpoint).unwrap(), false);
        assert_eq!(stream.next().await.unwrap().unwrap(), "hello");
        assert_eq!(stream.next().await.unwrap().unwrap(), " Yuna");
        assert!(stream.next().await.is_none());
        server.abort();
    }

    #[tokio::test]
    async fn decide_envelope_forces_json_schema_and_parses_tool_calls() {
        use axum::{Json, Router, routing::post};
        use serde_json::json;

        let app = Router::new()
            .route(
                "/props",
                axum::routing::get(|| async { Json(json!({"chat_format": "Generic"})) }),
            )
            .route(
                "/v1/chat/completions",
                post(|Json(body): Json<Value>| async move {
                    assert_eq!(body["stream"], false);
                    assert_eq!(body["response_format"]["type"], "json_schema");
                    assert_eq!(body["chat_template_kwargs"]["enable_thinking"], false);
                    let content = if body["messages"]
                        .as_array()
                        .unwrap()
                        .last()
                        .unwrap()["content"]
                        .as_str()
                        .unwrap()
                        .contains("CPU")
                    {
                        r#"<think>checking</think>{"decision":"call_tool","tool_name":"system_information","arguments":{}}"#
                    } else {
                        r#"{"decision":"reply","content":"Chào cậu nha!"}"#
                    };
                    Json(json!({
                        "choices": [{
                            "message": { "content": content }
                        }]
                    }))
                }),
            );
        let listener = tokio::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .await
            .unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });

        let provider = LocalProvider::new(port, "glm-4-9b-0414-abliterated".into())
            .unwrap()
            .with_glm4_envelope_mode(
                EnvelopeMode::AutoOnGeneric,
                vec!["system_information".to_owned()],
            );
        assert!(provider.probe_generic_chat_format().await.unwrap());

        let turn_tool = Turn {
            text: "Check host CPU".into(),
            session_id: "s1".into(),
            message_id: "m1".into(),
            request_id: "r1".into(),
            conversation_id: "c1".into(),
            persona_version: "yuna-v1".into(),
            context: Map::new(),
            history: Vec::new(),
            system_prompt_override: None,
        };
        let decision = provider
            .decide_envelope(&turn_tool, &["system_information".to_owned()])
            .await
            .unwrap();
        assert_eq!(
            decision,
            Glm4Envelope::CallTool {
                tool: "system_information".to_owned(),
                tool_args: Map::new(),
            }
        );

        let mut turn_chat = turn_tool;
        turn_chat.text = "Chào Yuna".into();
        let mut stream = provider.stream(turn_chat);
        assert_eq!(stream.next().await.unwrap().unwrap(), "Chào cậu nha!");
        assert!(stream.next().await.is_none());
        server.abort();
    }
}
