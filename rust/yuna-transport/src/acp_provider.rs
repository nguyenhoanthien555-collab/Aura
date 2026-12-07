use std::{
    future::Future,
    path::Path,
    pin::Pin,
    sync::Arc,
};

use base64::{Engine as _, engine::general_purpose::STANDARD as BASE64_STD};
use serde_json::{Map, Value};
use tokio::sync::mpsc;
use yuna_acp::{
    AcpError, AcpMetricsSnapshot, AgyBridgeConfig, ContentBlock, SessionManager, SessionSummary,
};

use crate::{
    ChunkStream, Provider, ProviderFailure, ProviderIdentity, Turn,
    local_provider::inline_image,
};

pub const DEFAULT_ACP_MODEL: &str = "gemini-4-hydrogen-low";
const MAX_DATA_URL_IMAGE_BYTES: usize = 4 * 1024 * 1024;

/// Transport [`Provider`] backed by Antigravity CLI (`agy acp --stdio`) via [`SessionManager`].
pub struct AgyAcpProvider {
    config: AgyBridgeConfig,
    initial_model: String,
    session_manager: Arc<SessionManager>,
}

impl AgyAcpProvider {
    pub async fn open(config: AgyBridgeConfig, db_path: impl AsRef<Path>) -> Result<Self, AcpError> {
        let manager = Arc::new(SessionManager::open(config.clone(), db_path).await?);
        Ok(Self::from_session_manager(config, manager))
    }

    pub fn from_session_manager(config: AgyBridgeConfig, session_manager: Arc<SessionManager>) -> Self {
        let initial_model = config
            .model_id
            .clone()
            .filter(|m| !m.trim().is_empty())
            .unwrap_or_else(|| DEFAULT_ACP_MODEL.to_owned());
        Self {
            config,
            initial_model,
            session_manager,
        }
    }

    pub fn config(&self) -> &AgyBridgeConfig {
        &self.config
    }

    pub fn session_manager(&self) -> &Arc<SessionManager> {
        &self.session_manager
    }

    pub async fn active_session_id(&self) -> Option<String> {
        self.session_manager.active_session_id().await
    }

    pub async fn cancel_active_turn(&self) -> Result<(), AcpError> {
        self.session_manager.cancel_active_turn().await
    }

    pub fn metrics_snapshot(&self) -> AcpMetricsSnapshot {
        self.session_manager.metrics_snapshot()
    }

    pub async fn list_sessions(&self) -> Result<Vec<SessionSummary>, AcpError> {
        self.session_manager.list_yuna_sessions().await
    }

    pub async fn resume_session(&self, session_id: Option<&str>) -> Result<String, AcpError> {
        match session_id.map(str::trim).filter(|s| !s.is_empty()) {
            Some(sid) => self.session_manager.load_session(sid).await,
            None => self.session_manager.resume_or_create().await,
        }
    }

    pub async fn reset_session(&self) -> Result<String, AcpError> {
        self.session_manager.reset_session().await
    }

    pub async fn set_model(&self, model_id: &str) -> Result<(), AcpError> {
        let trimmed = model_id.trim();
        if trimmed.is_empty() {
            return Err(AcpError::InvalidConfig("model_id cannot be empty".to_owned()));
        }
        self.session_manager.set_model(trimmed).await
    }

    pub async fn shutdown(&self) -> Result<(), AcpError> {
        self.session_manager.shutdown().await
    }
}

impl Provider for AgyAcpProvider {
    fn identity(&self) -> ProviderIdentity<'_> {
        ProviderIdentity {
            id: "antigravity-acp",
            model: &self.initial_model,
        }
    }

    fn readiness(&self) -> Pin<Box<dyn Future<Output = bool> + Send + '_>> {
        Box::pin(async move {
            if self.session_manager.metrics_snapshot().connected {
                return true;
            }
            match self.config.resolve_cli_path() {
                Ok(path) => {
                    if self.config.use_agy_subcommand {
                        path.is_file()
                    } else {
                        true
                    }
                }
                Err(_) => false,
            }
        })
    }

    fn supports_vision(&self) -> bool {
        true
    }

    fn stream(&self, turn: Turn) -> ChunkStream {
        let manager = Arc::clone(&self.session_manager);
        Box::pin(async_stream::stream! {
            let blocks = match build_prompt_blocks(&turn) {
                Ok(blocks) => blocks,
                Err(failure) => {
                    yield Err(failure);
                    return;
                }
            };

            let (chunk_tx, mut chunk_rx) = mpsc::unbounded_channel::<String>();
            let mut cancel_guard = CancelOnDrop::armed(Arc::clone(&manager));
            let mut prompt_fut = Box::pin(manager.prompt_stream(blocks, chunk_tx));

            let prompt_result = loop {
                tokio::select! {
                    biased;
                    maybe_chunk = chunk_rx.recv() => {
                        if let Some(chunk) = maybe_chunk {
                            if !chunk.is_empty() {
                                yield Ok(chunk);
                            }
                        } else {
                            let res = prompt_fut.await;
                            cancel_guard.disarm();
                            break res;
                        }
                    }
                    res = &mut prompt_fut => {
                        cancel_guard.disarm();
                        break res;
                    }
                }
            };

            while let Some(chunk) = chunk_rx.recv().await {
                if !chunk.is_empty() {
                    yield Ok(chunk);
                }
            }

            if let Err(err) = prompt_result {
                yield Err(map_acp_error(err));
            }
        })
    }
}

struct CancelOnDrop {
    manager: Arc<SessionManager>,
    armed: bool,
}

impl CancelOnDrop {
    fn armed(manager: Arc<SessionManager>) -> Self {
        Self {
            manager,
            armed: true,
        }
    }

    fn disarm(&mut self) {
        self.armed = false;
    }
}

impl Drop for CancelOnDrop {
    fn drop(&mut self) {
        if self.armed {
            let manager = Arc::clone(&self.manager);
            if let Ok(handle) = tokio::runtime::Handle::try_current() {
                handle.spawn(async move {
                    let _ = manager.cancel_active_turn().await;
                });
            }
        }
    }
}

fn build_prompt_blocks(turn: &Turn) -> Result<Vec<ContentBlock>, ProviderFailure> {
    let prompt_text = format_turn_prompt(turn);
    let mut blocks = vec![ContentBlock::text(prompt_text)];
    if let Some((mime_type, data)) = extract_turn_image(&turn.context)? {
        blocks.push(ContentBlock::image(data, mime_type));
    }
    Ok(blocks)
}

fn format_turn_prompt(turn: &Turn) -> String {
    let mut sections: Vec<String> = Vec::new();
    if let Some(sys) = turn
        .system_prompt_override
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        sections.push(format!("[SYSTEM INSTRUCTION]\n{sys}"));
    }

    // Pass recent Turn.history cleanly if present and not already included by ConversationManager.
    if !turn.history.is_empty() && !turn.text.contains("[MEMORY CONTEXT]") {
        let mut hist_lines = Vec::with_capacity(turn.history.len() * 2);
        for ex in &turn.history {
            if !ex.user.trim().is_empty() {
                hist_lines.push(format!("User: {}", ex.user.trim()));
            }
            if !ex.assistant.trim().is_empty() {
                hist_lines.push(format!("Yuna: {}", ex.assistant.trim()));
            }
        }
        if !hist_lines.is_empty() {
            sections.push(format!("[CONVERSATION HISTORY]\n{}", hist_lines.join("\n")));
        }
    }

    sections.push(turn.text.clone());
    sections.join("\n\n")
}

fn extract_turn_image(context: &Map<String, Value>) -> Result<Option<(String, String)>, ProviderFailure> {
    if let Some(Value::String(raw)) = context.get("image")
        && let Some((mime, b64)) = parse_data_url(raw)?
    {
        return Ok(Some((mime, b64)));
    }
    Ok(inline_image(context, true)?.map(|(mime, b64)| (mime.to_owned(), b64.to_owned())))
}

fn parse_data_url(raw: &str) -> Result<Option<(String, String)>, ProviderFailure> {
    let trimmed = raw.trim();
    let Some(rest) = trimmed.strip_prefix("data:") else {
        return Ok(None);
    };
    let Some((meta, data)) = rest.split_once(',') else {
        return Err(ProviderFailure::InvalidImage);
    };
    let Some(mime) = meta.strip_suffix(";base64") else {
        return Err(ProviderFailure::InvalidImage);
    };
    if !matches!(mime, "image/png" | "image/jpeg" | "image/webp") {
        return Err(ProviderFailure::InvalidImage);
    }
    let decoded = BASE64_STD
        .decode(data.trim())
        .map_err(|_| ProviderFailure::InvalidImage)?;
    if decoded.is_empty() || decoded.len() > MAX_DATA_URL_IMAGE_BYTES {
        return Err(ProviderFailure::InvalidImage);
    }
    Ok(Some((mime.to_owned(), data.trim().to_owned())))
}

fn map_acp_error(err: AcpError) -> ProviderFailure {
    match err {
        AcpError::Timeout(_) => ProviderFailure::Timeout,
        AcpError::WorkspaceMismatch(_) | AcpError::InvalidConfig(_) => ProviderFailure::Blocked,
        AcpError::CliNotFound(_)
        | AcpError::Io(_)
        | AcpError::Json(_)
        | AcpError::Sqlx(_)
        | AcpError::Rpc { .. }
        | AcpError::ProcessExited(_)
        | AcpError::Protocol(_) => ProviderFailure::Unavailable,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ChatExchange;

    #[test]
    fn formats_prompt_with_history_and_extracts_data_url_image() {
        let mut ctx = Map::new();
        let png_b64 = BASE64_STD.encode(b"\x89PNG\r\n\x1a\nfake-png-payload");
        ctx.insert(
            "image".into(),
            Value::String(format!("data:image/png;base64,{png_b64}")),
        );

        let turn = Turn {
            text: "Xem ảnh này giúp em nhé".into(),
            session_id: "s-1".into(),
            message_id: "m-1".into(),
            request_id: "r-1".into(),
            conversation_id: "c-1".into(),
            persona_version: "yuna-v1".into(),
            context: ctx,
            history: vec![ChatExchange {
                user: "Chào em".into(),
                assistant: "Chào anh!".into(),
            }],
            system_prompt_override: None,
        };

        let blocks = build_prompt_blocks(&turn).expect("valid blocks");
        assert_eq!(blocks.len(), 2);
        let text = blocks[0].as_text().expect("text block");
        assert!(text.contains("[CONVERSATION HISTORY]"));
        assert!(text.contains("Chào anh!"));
        assert!(text.ends_with("Xem ảnh này giúp em nhé"));

        match &blocks[1] {
            ContentBlock::Image { data, mime_type, .. } => {
                assert_eq!(mime_type, "image/png");
                assert_eq!(data, &png_b64);
            }
            _ => panic!("expected image block"),
        }
    }
}
