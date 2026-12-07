use std::{
    collections::HashMap,
    env, io,
    path::PathBuf,
    process::Stdio,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicI64, Ordering},
    },
    time::{Duration, Instant},
};

use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::Value;
use thiserror::Error;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader, BufWriter},
    process::{Child, ChildStdin, Command},
    sync::{Mutex as AsyncMutex, mpsc, oneshot},
    task::JoinHandle,
    time::timeout,
};
use tracing::{debug, trace, warn};

use crate::{
    acp_protocol::{
        IncomingJsonRpc, InitializeParams, InitializeResult, JSONRPC_PERMISSION_DENIED_CODE,
        JsonRpcError, JsonRpcId, JsonRpcNotification, JsonRpcRequest, JsonRpcResponse,
        SessionCancelParams, SessionCloseParams, SessionListParams, SessionListResult,
        SessionLoadParams, SessionLoadResult, SessionNewParams, SessionNewResult,
        SessionPromptParams, SessionPromptResult, SessionResumeParams, SessionResumeResult,
        SessionSetModelParams, SessionUpdateNotification, ContentBlock,
    },
    observability::AcpMetrics,
    win_job::{self, JobObject},
};

const DEFAULT_REQUEST_TIMEOUT: Duration = Duration::from_secs(60);
const DEFAULT_PROMPT_TIMEOUT: Duration = Duration::from_secs(180);
const SHUTDOWN_GRACE_PERIOD: Duration = Duration::from_millis(500);

#[derive(Debug, Error)]
pub enum AcpError {
    #[error("ACP CLI executable not found: {0}")]
    CliNotFound(String),
    #[error("invalid ACP configuration: {0}")]
    InvalidConfig(String),
    #[error("ACP I/O error: {0}")]
    Io(#[from] io::Error),
    #[error("ACP JSON serialization error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("ACP SQLite store error: {0}")]
    Sqlx(#[from] sqlx::Error),
    #[error("ACP JSON-RPC error ({code}): {message}")]
    Rpc {
        code: i64,
        message: String,
        data: Option<Value>,
    },
    #[error("ACP operation timed out waiting for {0}")]
    Timeout(&'static str),
    #[error("ACP subprocess exited: {0}")]
    ProcessExited(String),
    #[error("ACP protocol violation: {0}")]
    Protocol(String),
    #[error("ACP session path rejected: {0}")]
    WorkspaceMismatch(String),
}

impl From<JsonRpcError> for AcpError {
    fn from(err: JsonRpcError) -> Self {
        Self::Rpc {
            code: err.code,
            message: err.message,
            data: err.data,
        }
    }
}

#[derive(Debug, Clone)]
pub struct AgyBridgeConfig {
    pub cli_path: Option<PathBuf>,
    pub workspace_dir: PathBuf,
    pub model_id: Option<String>,
    pub sandbox: bool,
    pub disable_telemetry: bool,
    pub extra_args: Vec<String>,
    /// When `true` (default), spawns `<cli> acp --stdio [--sandbox] [--disable-telemetry] ...`.
    /// Set to `false` only when targeting a direct mock ACP stdio executable/script.
    pub use_agy_subcommand: bool,
    pub request_timeout: Duration,
    pub prompt_timeout: Duration,
    pub env: Vec<(String, String)>,
}

impl AgyBridgeConfig {
    pub fn new(workspace_dir: impl Into<PathBuf>) -> Self {
        Self {
            cli_path: None,
            workspace_dir: workspace_dir.into(),
            model_id: None,
            sandbox: true,
            disable_telemetry: true,
            extra_args: Vec::new(),
            use_agy_subcommand: true,
            request_timeout: DEFAULT_REQUEST_TIMEOUT,
            prompt_timeout: DEFAULT_PROMPT_TIMEOUT,
            env: Vec::new(),
        }
    }

    pub fn custom_command(
        program: impl Into<PathBuf>,
        args: Vec<String>,
        workspace_dir: impl Into<PathBuf>,
    ) -> Self {
        Self {
            cli_path: Some(program.into()),
            workspace_dir: workspace_dir.into(),
            model_id: None,
            sandbox: true,
            disable_telemetry: true,
            extra_args: args,
            use_agy_subcommand: false,
            request_timeout: DEFAULT_REQUEST_TIMEOUT,
            prompt_timeout: DEFAULT_PROMPT_TIMEOUT,
            env: Vec::new(),
        }
    }

    pub fn resolve_cli_path(&self) -> Result<PathBuf, AcpError> {
        if let Some(path) = &self.cli_path {
            return Ok(path.clone());
        }
        resolve_agy_cli_path()
    }

    pub fn build_args(&self) -> Result<Vec<String>, AcpError> {
        for arg in &self.extra_args {
            let trimmed = arg.trim();
            if trimmed == "--dangerously-skip-permissions"
                || trimmed.starts_with("--dangerously-skip-permissions=")
            {
                return Err(AcpError::InvalidConfig(
                    "--dangerously-skip-permissions is forbidden by Yuna ACP policy".to_owned(),
                ));
            }
        }

        let mut args = Vec::new();
        if self.use_agy_subcommand {
            args.push("acp".to_owned());
            args.push("--stdio".to_owned());
            if self.sandbox {
                args.push("--sandbox".to_owned());
            }
            if self.disable_telemetry {
                args.push("--disable-telemetry".to_owned());
            }
        }
        args.extend(self.extra_args.iter().cloned());
        Ok(args)
    }
}

/// Resolves the `agy` executable via `AGY_CLI_PATH` -> `PATH` -> `%LOCALAPPDATA%\agy\bin\agy.exe`.
pub fn resolve_agy_cli_path() -> Result<PathBuf, AcpError> {
    if let Ok(explicit) = env::var("AGY_CLI_PATH") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return Ok(PathBuf::from(trimmed));
        }
    }

    let binary_name = if cfg!(windows) { "agy.exe" } else { "agy" };
    if let Some(path_var) = env::var_os("PATH") {
        for dir in env::split_paths(&path_var) {
            let candidate = dir.join(binary_name);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }

    #[cfg(windows)]
    if let Ok(local_app_data) = env::var("LOCALAPPDATA") {
        let candidate = PathBuf::from(local_app_data)
            .join("agy")
            .join("bin")
            .join("agy.exe");
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    Err(AcpError::CliNotFound(
        "checked AGY_CLI_PATH, PATH, and %LOCALAPPDATA%\\agy\\bin\\agy.exe".to_owned(),
    ))
}

struct ActiveTurnStream {
    chunk_tx: mpsc::UnboundedSender<String>,
    started_at: Instant,
    ttft_recorded: bool,
}

type PendingRequestsMap = HashMap<JsonRpcId, oneshot::Sender<Result<Value, AcpError>>>;
type ActiveStreamsMap = HashMap<String, ActiveTurnStream>;

struct PendingRequestGuard {
    id: JsonRpcId,
    pending: Arc<Mutex<PendingRequestsMap>>,
    armed: bool,
}

impl PendingRequestGuard {
    fn new(id: JsonRpcId, pending: Arc<Mutex<PendingRequestsMap>>) -> Self {
        Self {
            id,
            pending,
            armed: true,
        }
    }

    fn disarm(&mut self) {
        self.armed = false;
    }
}

impl Drop for PendingRequestGuard {
    fn drop(&mut self) {
        if self.armed
            && let Ok(mut guard) = self.pending.lock()
        {
            guard.remove(&self.id);
        }
    }
}

struct ActiveStreamGuard {
    session_id: String,
    streams: Arc<Mutex<ActiveStreamsMap>>,
}

impl Drop for ActiveStreamGuard {
    fn drop(&mut self) {
        if let Ok(mut guard) = self.streams.lock() {
            guard.remove(&self.session_id);
        }
    }
}

pub struct AgyBridge {
    config: AgyBridgeConfig,
    metrics: Arc<AcpMetrics>,
    next_id: AtomicI64,
    alive: Arc<AtomicBool>,
    writer: Arc<AsyncMutex<Option<BufWriter<ChildStdin>>>>,
    pending_requests: Arc<Mutex<PendingRequestsMap>>,
    active_streams: Arc<Mutex<ActiveStreamsMap>>,
    child: Arc<AsyncMutex<Option<Child>>>,
    _job: JobObject,
    reader_tasks: AsyncMutex<Vec<JoinHandle<()>>>,
}

impl AgyBridge {
    pub async fn spawn(config: AgyBridgeConfig) -> Result<Self, AcpError> {
        Self::spawn_with_metrics(config, Arc::new(AcpMetrics::new())).await
    }

    pub async fn spawn_with_metrics(
        config: AgyBridgeConfig,
        metrics: Arc<AcpMetrics>,
    ) -> Result<Self, AcpError> {
        let cli_path = config.resolve_cli_path()?;
        let args = config.build_args()?;

        let mut cmd = Command::new(&cli_path);
        cmd.args(&args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .kill_on_drop(true);

        if config.workspace_dir.exists() {
            cmd.current_dir(&config.workspace_dir);
        }
        for (k, v) in &config.env {
            cmd.env(k, v);
        }
        win_job::configure_background_command(&mut cmd);

        let mut child = cmd.spawn()?;
        let job = win_job::attach_kill_on_close(&child)?;

        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| AcpError::Protocol("missing child stdin pipe".to_owned()))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| AcpError::Protocol("missing child stdout pipe".to_owned()))?;
        let stderr = child
            .stderr
            .take()
            .ok_or_else(|| AcpError::Protocol("missing child stderr pipe".to_owned()))?;

        metrics.set_workspace_dir(Some(config.workspace_dir.to_string_lossy().into_owned()));
        if let Some(model) = &config.model_id {
            metrics.set_model_id(Some(model.clone()));
        }

        let alive = Arc::new(AtomicBool::new(true));
        let writer = Arc::new(AsyncMutex::new(Some(BufWriter::new(stdin))));
        let pending_requests: Arc<Mutex<PendingRequestsMap>> = Arc::new(Mutex::new(HashMap::new()));
        let active_streams: Arc<Mutex<ActiveStreamsMap>> = Arc::new(Mutex::new(HashMap::new()));

        let stdout_task = tokio::spawn(run_stdout_reader(
            stdout,
            Arc::clone(&writer),
            Arc::clone(&pending_requests),
            Arc::clone(&active_streams),
            Arc::clone(&alive),
            Arc::clone(&metrics),
        ));
        let stderr_task = tokio::spawn(run_stderr_reader(stderr));

        Ok(Self {
            config,
            metrics,
            next_id: AtomicI64::new(1),
            alive,
            writer,
            pending_requests,
            active_streams,
            child: Arc::new(AsyncMutex::new(Some(child))),
            _job: job,
            reader_tasks: AsyncMutex::new(vec![stdout_task, stderr_task]),
        })
    }

    pub fn config(&self) -> &AgyBridgeConfig {
        &self.config
    }

    pub fn metrics(&self) -> &Arc<AcpMetrics> {
        &self.metrics
    }

    pub fn is_alive(&self) -> bool {
        self.alive.load(Ordering::Acquire)
    }

    pub async fn check_alive(&self) -> bool {
        if !self.is_alive() {
            return false;
        }
        let mut child_guard = self.child.lock().await;
        if let Some(child) = child_guard.as_mut() {
            match child.try_wait() {
                Ok(None) => true,
                Ok(Some(_)) | Err(_) => {
                    self.alive.store(false, Ordering::Release);
                    self.metrics.set_connected(false);
                    false
                }
            }
        } else {
            self.alive.store(false, Ordering::Release);
            self.metrics.set_connected(false);
            false
        }
    }

    pub async fn initialize(&self) -> Result<InitializeResult, AcpError> {
        let params = InitializeParams::default();
        let res: InitializeResult = self
            .send_request("initialize", Some(&params), self.config.request_timeout)
            .await?;
        self.metrics.set_connected(true);
        self.metrics.clear_error();
        Ok(res)
    }

    pub async fn session_new(&self, cwd: &str) -> Result<SessionNewResult, AcpError> {
        let params = SessionNewParams::new(cwd);
        self.send_request("session/new", Some(&params), self.config.request_timeout)
            .await
    }

    pub async fn session_load(
        &self,
        session_id: &str,
        cwd: &str,
    ) -> Result<SessionLoadResult, AcpError> {
        let params = SessionLoadParams::new(session_id, cwd);
        self.send_request("session/load", Some(&params), self.config.request_timeout)
            .await
    }

    pub async fn session_resume(
        &self,
        session_id: &str,
        cwd: &str,
    ) -> Result<SessionResumeResult, AcpError> {
        let params = SessionResumeParams::new(session_id, cwd);
        self.send_request("session/resume", Some(&params), self.config.request_timeout)
            .await
    }

    pub async fn session_list(
        &self,
        cwd: Option<&str>,
        cursor: Option<&str>,
    ) -> Result<SessionListResult, AcpError> {
        let params = SessionListParams {
            cwd: cwd.map(ToOwned::to_owned),
            cursor: cursor.map(ToOwned::to_owned),
        };
        self.send_request("session/list", Some(&params), self.config.request_timeout)
            .await
    }

    pub async fn session_close(&self, session_id: &str) -> Result<(), AcpError> {
        let params = SessionCloseParams {
            session_id: session_id.to_owned(),
        };
        let _: Value = self
            .send_request("session/close", Some(&params), self.config.request_timeout)
            .await?;
        Ok(())
    }

    pub async fn session_cancel(&self, session_id: &str) -> Result<(), AcpError> {
        let params = SessionCancelParams {
            session_id: session_id.to_owned(),
        };
        self.send_notification("session/cancel", Some(&params)).await
    }

    pub async fn session_set_model(&self, session_id: &str, model_id: &str) -> Result<(), AcpError> {
        let params = SessionSetModelParams {
            session_id: session_id.to_owned(),
            model_id: model_id.to_owned(),
        };
        let _: Value = self
            .send_request(
                "session/set_model",
                Some(&params),
                self.config.request_timeout,
            )
            .await?;
        self.metrics.set_model_id(Some(model_id.to_owned()));
        Ok(())
    }

    pub async fn session_prompt_stream(
        &self,
        session_id: &str,
        prompt: Vec<ContentBlock>,
        chunk_tx: mpsc::UnboundedSender<String>,
    ) -> Result<SessionPromptResult, AcpError> {
        let started_at = Instant::now();
        self.metrics.record_turn_started();

        {
            let mut streams = self
                .active_streams
                .lock()
                .map_err(|_| AcpError::Protocol("active_streams mutex poisoned".to_owned()))?;
            streams.insert(
                session_id.to_owned(),
                ActiveTurnStream {
                    chunk_tx,
                    started_at,
                    ttft_recorded: false,
                },
            );
        }
        let _stream_guard = ActiveStreamGuard {
            session_id: session_id.to_owned(),
            streams: Arc::clone(&self.active_streams),
        };

        let params = SessionPromptParams {
            session_id: session_id.to_owned(),
            prompt,
        };
        let outcome: Result<SessionPromptResult, AcpError> = self
            .send_request("session/prompt", Some(&params), self.config.prompt_timeout)
            .await;

        let elapsed_ms = started_at.elapsed().as_millis() as u64;
        match &outcome {
            Ok(result) => {
                if result.stop_reason.as_deref() == Some("cancelled") {
                    self.metrics.record_turn_cancelled(elapsed_ms);
                } else {
                    self.metrics
                        .record_turn_completed(elapsed_ms, result.usage.as_ref());
                }
            }
            Err(err) => {
                self.metrics.record_turn_failed(elapsed_ms, err.to_string());
            }
        }
        outcome
    }

    pub async fn shutdown(&self) -> Result<(), AcpError> {
        self.alive.store(false, Ordering::Release);
        self.metrics.set_connected(false);

        {
            let mut writer_guard = self.writer.lock().await;
            if let Some(mut stdin) = writer_guard.take() {
                let _ = stdin.shutdown().await;
            }
        }

        drain_pending_with_error(&self.pending_requests, "bridge shutdown");
        clear_active_streams(&self.active_streams);

        {
            let mut child_guard = self.child.lock().await;
            if let Some(mut child) = child_guard.take() {
                let wait_res = timeout(SHUTDOWN_GRACE_PERIOD, child.wait()).await;
                if wait_res.is_err() {
                    let _ = child.kill().await;
                    let _ = child.wait().await;
                }
            }
        }

        let mut tasks = self.reader_tasks.lock().await;
        for handle in tasks.drain(..) {
            handle.abort();
        }
        Ok(())
    }

    async fn send_request<P: Serialize, R: DeserializeOwned>(
        &self,
        method: &'static str,
        params: Option<&P>,
        wait_timeout: Duration,
    ) -> Result<R, AcpError> {
        if !self.is_alive() {
            return Err(AcpError::ProcessExited(
                "subprocess is not running".to_owned(),
            ));
        }

        let id = JsonRpcId::Number(self.next_id.fetch_add(1, Ordering::Relaxed));
        let params_val = params.map(serde_json::to_value).transpose()?;
        let req = JsonRpcRequest::new(id.clone(), method, params_val);

        let (tx, rx) = oneshot::channel();
        {
            let mut pending = self
                .pending_requests
                .lock()
                .map_err(|_| AcpError::Protocol("pending_requests mutex poisoned".to_owned()))?;
            pending.insert(id.clone(), tx);
        }
        let mut pending_guard = PendingRequestGuard::new(id, Arc::clone(&self.pending_requests));

        write_json_line(&self.writer, &req).await?;

        let response = match timeout(wait_timeout, rx).await {
            Ok(Ok(res)) => {
                pending_guard.disarm();
                res
            }
            Ok(Err(_)) => {
                pending_guard.disarm();
                return Err(AcpError::ProcessExited(
                    "ACP stdout reader terminated before responding".to_owned(),
                ));
            }
            Err(_) => {
                return Err(AcpError::Timeout(method));
            }
        };

        let value = response?;
        let parsed: R = serde_json::from_value(value)?;
        Ok(parsed)
    }

    async fn send_notification<P: Serialize>(
        &self,
        method: &str,
        params: Option<&P>,
    ) -> Result<(), AcpError> {
        if !self.is_alive() {
            return Err(AcpError::ProcessExited(
                "subprocess is not running".to_owned(),
            ));
        }
        let params_val = params.map(serde_json::to_value).transpose()?;
        let notif = JsonRpcNotification::new(method, params_val);
        write_json_line(&self.writer, &notif).await
    }
}

async fn write_json_line<T: Serialize>(
    writer: &AsyncMutex<Option<BufWriter<ChildStdin>>>,
    payload: &T,
) -> Result<(), AcpError> {
    let mut encoded = serde_json::to_vec(payload)?;
    encoded.push(b'\n');

    let mut guard = writer.lock().await;
    let stdin = guard
        .as_mut()
        .ok_or_else(|| AcpError::ProcessExited("child stdin already closed".to_owned()))?;
    stdin.write_all(&encoded).await?;
    stdin.flush().await?;
    Ok(())
}

async fn run_stdout_reader(
    stdout: tokio::process::ChildStdout,
    writer: Arc<AsyncMutex<Option<BufWriter<ChildStdin>>>>,
    pending_requests: Arc<Mutex<PendingRequestsMap>>,
    active_streams: Arc<Mutex<ActiveStreamsMap>>,
    alive: Arc<AtomicBool>,
    metrics: Arc<AcpMetrics>,
) {
    let mut lines = BufReader::new(stdout).lines();
    let exit_reason = loop {
        match lines.next_line().await {
            Ok(Some(raw_line)) => {
                let line = raw_line.trim();
                if line.is_empty() {
                    continue;
                }
                match IncomingJsonRpc::parse_line(line) {
                    Ok(IncomingJsonRpc::Request(req)) => {
                        metrics.record_permission_denial();
                        warn!(
                            method = %req.method,
                            id = %req.id,
                            "hard-denied server-initiated ACP request"
                        );
                        let denial = JsonRpcResponse::err(
                            Some(req.id),
                            JsonRpcError::new(
                                JSONRPC_PERMISSION_DENIED_CODE,
                                format!("permission denied by Yuna ACP policy: {}", req.method),
                            ),
                        );
                        if let Err(err) = write_json_line(&writer, &denial).await {
                            debug!(error = %err, "failed to write hard-denial response");
                        }
                    }
                    Ok(IncomingJsonRpc::Response(resp)) => {
                        let Some(id) = resp.id else {
                            debug!("ignoring JSON-RPC response without id");
                            continue;
                        };
                        let waiter = pending_requests
                            .lock()
                            .ok()
                            .and_then(|mut map| map.remove(&id));
                        if let Some(tx) = waiter {
                            let outcome = if let Some(err) = resp.error {
                                Err(AcpError::from(err))
                            } else {
                                Ok(resp.result.unwrap_or(Value::Null))
                            };
                            let _ = tx.send(outcome);
                        } else {
                            trace!(id = %id, "received response for unknown or timed-out request");
                        }
                    }
                    Ok(IncomingJsonRpc::Notification(notif)) => {
                        if notif.method == "session/update" {
                            handle_session_update(notif.params, &active_streams, &metrics);
                        } else {
                            trace!(method = %notif.method, "ignoring non-update ACP notification");
                        }
                    }
                    Err(err) => {
                        debug!(error = %err, line = %line, "ignoring non-JSON stdout line from ACP server");
                    }
                }
            }
            Ok(None) => break "ACP stdout reached EOF".to_owned(),
            Err(err) => break format!("ACP stdout read error: {err}"),
        }
    };

    alive.store(false, Ordering::Release);
    metrics.set_connected(false);
    metrics.record_error(exit_reason.clone());
    drain_pending_with_error(&pending_requests, &exit_reason);
    clear_active_streams(&active_streams);
}

fn handle_session_update(
    params: Option<Value>,
    active_streams: &Mutex<ActiveStreamsMap>,
    metrics: &AcpMetrics,
) {
    let Some(params_val) = params else {
        return;
    };
    let parsed: SessionUpdateNotification = match serde_json::from_value(params_val) {
        Ok(p) => p,
        Err(err) => {
            trace!(error = %err, "unrecognized session/update payload");
            return;
        }
    };

    if let Some(chunk) = parsed.update.as_agent_text_chunk()
        && !chunk.is_empty()
        && let Ok(mut streams) = active_streams.lock()
        && let Some(active) = streams.get_mut(&parsed.session_id)
    {
        if !active.ttft_recorded {
            active.ttft_recorded = true;
            metrics.record_ttft(active.started_at.elapsed().as_millis() as u64);
        }
        let _ = active.chunk_tx.send(chunk.to_owned());
    }
}

async fn run_stderr_reader(stderr: tokio::process::ChildStderr) {
    let mut lines = BufReader::new(stderr).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        let trimmed = line.trim();
        if !trimmed.is_empty() {
            debug!(target: "yuna_acp::stderr", "{trimmed}");
        }
    }
}

fn drain_pending_with_error(pending: &Mutex<PendingRequestsMap>, reason: &str) {
    if let Ok(mut map) = pending.lock() {
        for (_, tx) in map.drain() {
            let _ = tx.send(Err(AcpError::ProcessExited(reason.to_owned())));
        }
    }
}

fn clear_active_streams(streams: &Mutex<ActiveStreamsMap>) {
    if let Ok(mut map) = streams.lock() {
        map.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_dangerously_skip_permissions_flag() {
        let mut cfg = AgyBridgeConfig::new("D:\\YUNA\\Yuna-VTuber");
        cfg.extra_args.push("--dangerously-skip-permissions".to_owned());
        let err = cfg.build_args().expect_err("must reject unsafe flag");
        assert!(matches!(err, AcpError::InvalidConfig(_)));
    }

    #[test]
    fn builds_sandboxed_telemetry_disabled_agy_args() {
        let cfg = AgyBridgeConfig::new("D:\\YUNA\\Yuna-VTuber");
        let args = cfg.build_args().expect("valid args");
        assert_eq!(
            args,
            vec!["acp", "--stdio", "--sandbox", "--disable-telemetry"]
        );
    }
}
