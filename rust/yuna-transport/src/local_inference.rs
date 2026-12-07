use std::{
    env, fmt,
    future::Future,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddrV4, TcpStream},
    path::PathBuf,
    pin::Pin,
    process::Stdio,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    },
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use tokio::{
    process::{Child, Command},
    sync::Mutex as AsyncMutex,
    task::JoinHandle,
    time::sleep,
};
use tokio_util::sync::CancellationToken;

use crate::resource_manager::{ResourceBudgetError, ResourceManager};

pub const DEFAULT_LOCAL_LLM_PORT: u16 = 8088;
pub const DEFAULT_LOCAL_LLM_IDLE_TIMEOUT_SECS: u64 = 300;
pub const DEFAULT_MIN_RAM_MB: u64 = 1024;
pub const DEFAULT_MIN_VRAM_MB: u64 = 4500;
pub const DEFAULT_VRAM_RELEASE_TOLERANCE_MB: u64 = 256;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum LocalLlmState {
    #[default]
    Unloaded,
    Loading,
    Ready,
    Unloading,
    Error,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct LocalLlmConfig {
    pub port: u16,
    pub min_ram_mb: u64,
    pub min_vram_mb: u64,
    pub vram_release_tolerance_mb: u64,
    pub idle_timeout_secs: u64,
    pub startup_timeout_secs: u64,
    pub bin_override: Option<PathBuf>,
}

impl Default for LocalLlmConfig {
    fn default() -> Self {
        Self {
            port: DEFAULT_LOCAL_LLM_PORT,
            min_ram_mb: DEFAULT_MIN_RAM_MB,
            min_vram_mb: DEFAULT_MIN_VRAM_MB,
            vram_release_tolerance_mb: DEFAULT_VRAM_RELEASE_TOLERANCE_MB,
            idle_timeout_secs: DEFAULT_LOCAL_LLM_IDLE_TIMEOUT_SECS,
            startup_timeout_secs: 60,
            bin_override: None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct LocalLlmStatus {
    pub state: LocalLlmState,
    pub active_inferences: usize,
    pub idle_timeout_secs: u64,
    pub loaded_at_ms: Option<u64>,
    pub last_used_at_ms: Option<u64>,
    pub vram_released_verified: bool,
    pub last_error: Option<String>,
    pub free_ram_mb: u64,
    pub free_vram_mb: Option<u64>,
}

#[derive(Debug)]
pub enum LocalLlmError {
    Budget(ResourceBudgetError),
    BinaryNotFound(String),
    SpawnFailed(String),
    StartupTimeout(u64),
    ActiveInferences(usize),
}

impl fmt::Display for LocalLlmError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Budget(err) => write!(f, "resource budget rejected local LLM load: {err}"),
            Self::BinaryNotFound(msg) => write!(f, "local LLM binary not found: {msg}"),
            Self::SpawnFailed(msg) => write!(f, "local LLM spawn failed: {msg}"),
            Self::StartupTimeout(secs) => write!(f, "local LLM readiness timed out after {secs}s"),
            Self::ActiveInferences(n) => {
                write!(f, "cannot unload local LLM while {n} inferences are active")
            }
        }
    }
}

impl std::error::Error for LocalLlmError {}

impl From<ResourceBudgetError> for LocalLlmError {
    fn from(err: ResourceBudgetError) -> Self {
        Self::Budget(err)
    }
}

pub type BoxFuture<'a, T> = Pin<Box<dyn Future<Output = T> + Send + 'a>>;

pub trait LocalLlmHandle: Send + Sync {
    fn is_alive(&mut self) -> BoxFuture<'_, bool>;
    fn terminate(&mut self) -> BoxFuture<'_, Result<(), LocalLlmError>>;
}

pub trait LocalLlmSpawner: Send + Sync + 'static {
    fn spawn_and_wait_ready(
        &self,
        config: &LocalLlmConfig,
    ) -> BoxFuture<'_, Result<Box<dyn LocalLlmHandle>, LocalLlmError>>;
}

/// Real subprocess spawner for `yuna_llm.exe --ultra-light`.
#[derive(Debug, Default)]
pub struct SystemLocalLlmSpawner;

impl SystemLocalLlmSpawner {
    pub fn new() -> Self {
        Self
    }
}

struct ChildProcessHandle {
    child: Child,
}

impl LocalLlmHandle for ChildProcessHandle {
    fn is_alive(&mut self) -> BoxFuture<'_, bool> {
        Box::pin(async move { matches!(self.child.try_wait(), Ok(None)) })
    }

    fn terminate(&mut self) -> BoxFuture<'_, Result<(), LocalLlmError>> {
        Box::pin(async move {
            let _ = self.child.kill().await;
            let _ = self.child.wait().await;
            sleep(Duration::from_millis(150)).await;
            Ok(())
        })
    }
}

impl LocalLlmSpawner for SystemLocalLlmSpawner {
    fn spawn_and_wait_ready(
        &self,
        config: &LocalLlmConfig,
    ) -> BoxFuture<'_, Result<Box<dyn LocalLlmHandle>, LocalLlmError>> {
        let config = config.clone();
        Box::pin(async move {
            let bin = resolve_yuna_llm_binary(config.bin_override.as_ref())?;
            let mut cmd = Command::new(&bin);
            cmd.args(["--ultra-light", "--port", &config.port.to_string()])
                .env("NO_PROXY", "127.0.0.1,localhost")
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .kill_on_drop(true);
            #[cfg(windows)]
            cmd.creation_flags(CREATE_NO_WINDOW);

            let mut child = cmd
                .spawn()
                .map_err(|e| LocalLlmError::SpawnFailed(e.to_string()))?;

            let deadline = Instant::now() + Duration::from_secs(config.startup_timeout_secs.max(1));
            let port = config.port;
            loop {
                if let Ok(Some(status)) = child.try_wait() {
                    return Err(LocalLlmError::SpawnFailed(format!(
                        "yuna_llm exited prematurely with {status}"
                    )));
                }
                let healthy = tokio::task::spawn_blocking(move || probe_http_health(port))
                    .await
                    .unwrap_or(false);
                if healthy {
                    return Ok(Box::new(ChildProcessHandle { child }) as Box<dyn LocalLlmHandle>);
                }
                if Instant::now() >= deadline {
                    let _ = child.kill().await;
                    let _ = child.wait().await;
                    return Err(LocalLlmError::StartupTimeout(config.startup_timeout_secs));
                }
                sleep(Duration::from_millis(250)).await;
            }
        })
    }
}

fn resolve_yuna_llm_binary(explicit: Option<&PathBuf>) -> Result<PathBuf, LocalLlmError> {
    if let Some(path) = explicit {
        if path.is_file() {
            return Ok(path.clone());
        }
        return Err(LocalLlmError::BinaryNotFound(path.display().to_string()));
    }
    if let Some(env_bin) = env::var_os("YUNA_LOCAL_LLM_BIN") {
        let p = PathBuf::from(env_bin);
        if p.is_file() {
            return Ok(p);
        }
    }
    let exe_name = if cfg!(windows) { "yuna_llm.exe" } else { "yuna_llm" };
    if let Ok(curr) = env::current_exe()
        && let Some(dir) = curr.parent()
    {
        let sibling = dir.join(exe_name);
        if sibling.is_file() {
            return Ok(sibling);
        }
    }
    for rel in [
        format!("target/release/{exe_name}"),
        format!("target/debug/{exe_name}"),
    ] {
        let p = PathBuf::from(&rel);
        if p.is_file() {
            return Ok(p);
        }
    }
    if let Some(path_var) = env::var_os("PATH") {
        for dir in env::split_paths(&path_var) {
            let candidate = dir.join(exe_name);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }
    Err(LocalLlmError::BinaryNotFound(format!(
        "checked YUNA_LOCAL_LLM_BIN, sibling dir, target/release, target/debug, and PATH for {exe_name}"
    )))
}

fn probe_http_health(port: u16) -> bool {
    let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port);
    let Ok(mut stream) = TcpStream::connect_timeout(&addr.into(), Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(250)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(250)));
    let req = format!("GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 128];
    let Ok(n) = stream.read(&mut buf) else {
        return false;
    };
    if n == 0 {
        return false;
    }
    let head = String::from_utf8_lossy(&buf[..n]);
    head.lines()
        .next()
        .is_some_and(|line| line.starts_with("HTTP/") && line.contains(" 200"))
}

struct StatusFields {
    state: LocalLlmState,
    last_error: Option<String>,
    baseline_free_vram_mb: Option<u64>,
}

struct LocalLlmInner {
    config: LocalLlmConfig,
    resource_manager: ResourceManager,
    spawner: Arc<dyn LocalLlmSpawner>,
    active_inferences: AtomicUsize,
    loaded_at_ms: AtomicU64,
    last_used_at_ms: AtomicU64,
    vram_released_verified: AtomicBool,
    status: Mutex<StatusFields>,
    handle: AsyncMutex<Option<Box<dyn LocalLlmHandle>>>,
}

/// RAII lease guarding an active local inference so idle reaping never unloads mid-turn.
pub struct LocalInferenceLease {
    inner: Arc<LocalLlmInner>,
}

impl Drop for LocalInferenceLease {
    fn drop(&mut self) {
        self.inner
            .last_used_at_ms
            .store(now_unix_ms(), Ordering::SeqCst);
        self.inner.active_inferences.fetch_sub(1, Ordering::SeqCst);
    }
}

/// On-demand controller for local GLM-4 inference (`yuna_llm.exe --ultra-light`).
/// Starts strictly [`LocalLlmState::Unloaded`] with zero background subprocesses.
#[derive(Clone)]
pub struct OnDemandLocalLlm {
    inner: Arc<LocalLlmInner>,
}

impl OnDemandLocalLlm {
    pub fn new(
        config: LocalLlmConfig,
        resource_manager: ResourceManager,
        spawner: Arc<dyn LocalLlmSpawner>,
    ) -> Self {
        Self {
            inner: Arc::new(LocalLlmInner {
                config,
                resource_manager,
                spawner,
                active_inferences: AtomicUsize::new(0),
                loaded_at_ms: AtomicU64::new(0),
                last_used_at_ms: AtomicU64::new(0),
                vram_released_verified: AtomicBool::new(false),
                status: Mutex::new(StatusFields {
                    state: LocalLlmState::Unloaded,
                    last_error: None,
                    baseline_free_vram_mb: None,
                }),
                handle: AsyncMutex::new(None),
            }),
        }
    }

    pub fn system(config: LocalLlmConfig) -> Self {
        Self::new(
            config,
            ResourceManager::system(),
            Arc::new(SystemLocalLlmSpawner::new()),
        )
    }

    pub fn port(&self) -> u16 {
        self.inner.config.port
    }

    pub fn idle_timeout_secs(&self) -> u64 {
        self.inner.config.idle_timeout_secs
    }

    pub fn resource_manager(&self) -> &ResourceManager {
        &self.inner.resource_manager
    }

    pub fn active_inferences(&self) -> usize {
        self.inner.active_inferences.load(Ordering::SeqCst)
    }

    /// Acquires an inference lease, checking RAM/VRAM budget and spawning on demand if unloaded.
    pub async fn acquire_lease(&self) -> Result<LocalInferenceLease, LocalLlmError> {
        self.ensure_loaded_internal().await?;
        self.inner.active_inferences.fetch_add(1, Ordering::SeqCst);
        self.inner
            .last_used_at_ms
            .store(now_unix_ms(), Ordering::SeqCst);
        Ok(LocalInferenceLease {
            inner: Arc::clone(&self.inner),
        })
    }

    /// Preloads the local LLM subprocess on demand without holding an active inference lease.
    pub async fn ensure_loaded(&self) -> Result<(), LocalLlmError> {
        self.ensure_loaded_internal().await
    }

    async fn ensure_loaded_internal(&self) -> Result<(), LocalLlmError> {
        let mut handle_guard = self.inner.handle.lock().await;
        if let Some(handle) = handle_guard.as_mut() {
            if handle.is_alive().await {
                self.inner
                    .last_used_at_ms
                    .store(now_unix_ms(), Ordering::SeqCst);
                self.set_state(LocalLlmState::Ready, None);
                return Ok(());
            }
            *handle_guard = None;
        }

        let snap = match self
            .inner
            .resource_manager
            .check_budget(self.inner.config.min_ram_mb, self.inner.config.min_vram_mb)
        {
            Ok(snap) => snap,
            Err(err) => {
                let err = LocalLlmError::Budget(err);
                self.set_state(LocalLlmState::Error, Some(err.to_string()));
                return Err(err);
            }
        };

        {
            let mut st = self.inner.status.lock().expect("local_llm status lock");
            st.state = LocalLlmState::Loading;
            st.last_error = None;
            st.baseline_free_vram_mb = snap.free_vram_mb;
        }
        self.inner
            .vram_released_verified
            .store(false, Ordering::Release);

        match self.inner.spawner.spawn_and_wait_ready(&self.inner.config).await {
            Ok(new_handle) => {
                let now = now_unix_ms();
                self.inner.loaded_at_ms.store(now, Ordering::SeqCst);
                self.inner.last_used_at_ms.store(now, Ordering::SeqCst);
                *handle_guard = Some(new_handle);
                self.set_state(LocalLlmState::Ready, None);
                Ok(())
            }
            Err(err) => {
                self.set_state(LocalLlmState::Error, Some(err.to_string()));
                Err(err)
            }
        }
    }

    /// Unloads the local LLM subprocess if idle for at least `idle_timeout_secs`.
    /// Never unloads while `active_inferences > 0`.
    pub async fn unload_if_idle(&self) -> Result<bool, LocalLlmError> {
        if self.inner.active_inferences.load(Ordering::SeqCst) > 0 {
            return Ok(false);
        }
        let last_used = self.inner.last_used_at_ms.load(Ordering::SeqCst);
        if last_used == 0 {
            return Ok(false);
        }
        let timeout_ms = self.inner.config.idle_timeout_secs.saturating_mul(1_000);
        if now_unix_ms().saturating_sub(last_used) < timeout_ms {
            return Ok(false);
        }

        let mut handle_guard = self.inner.handle.lock().await;
        if self.inner.active_inferences.load(Ordering::SeqCst) > 0 {
            return Ok(false);
        }
        let last_used = self.inner.last_used_at_ms.load(Ordering::SeqCst);
        if now_unix_ms().saturating_sub(last_used) < timeout_ms {
            return Ok(false);
        }
        self.unload_locked(&mut handle_guard).await
    }

    /// Immediately unloads the local LLM subprocess unless inferences are currently active.
    pub async fn force_unload(&self) -> Result<bool, LocalLlmError> {
        let active = self.inner.active_inferences.load(Ordering::SeqCst);
        if active > 0 {
            return Err(LocalLlmError::ActiveInferences(active));
        }
        let mut handle_guard = self.inner.handle.lock().await;
        let active = self.inner.active_inferences.load(Ordering::SeqCst);
        if active > 0 {
            return Err(LocalLlmError::ActiveInferences(active));
        }
        self.unload_locked(&mut handle_guard).await
    }

    async fn unload_locked(
        &self,
        handle_guard: &mut Option<Box<dyn LocalLlmHandle>>,
    ) -> Result<bool, LocalLlmError> {
        let Some(mut handle) = handle_guard.take() else {
            self.set_state(LocalLlmState::Unloaded, None);
            return Ok(false);
        };

        self.set_state(LocalLlmState::Unloading, None);
        if let Err(err) = handle.terminate().await {
            self.set_state(LocalLlmState::Error, Some(err.to_string()));
            return Err(err);
        }

        let baseline = self
            .inner
            .status
            .lock()
            .expect("local_llm status lock")
            .baseline_free_vram_mb;
        let released = self
            .inner
            .resource_manager
            .verify_vram_released(baseline, self.inner.config.vram_release_tolerance_mb);

        self.inner
            .vram_released_verified
            .store(released, Ordering::Release);
        self.inner.loaded_at_ms.store(0, Ordering::SeqCst);
        self.set_state(LocalLlmState::Unloaded, None);
        Ok(true)
    }

    /// Spawns a background idle reaper loop that calls `unload_if_idle` until `shutdown`.
    pub fn spawn_reaper(&self, shutdown: CancellationToken) -> JoinHandle<()> {
        let controller = self.clone();
        let interval_secs = (controller.inner.config.idle_timeout_secs / 2).clamp(1, 15);
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    biased;
                    _ = shutdown.cancelled() => {
                        let _ = controller.force_unload().await;
                        break;
                    }
                    _ = sleep(Duration::from_secs(interval_secs)) => {
                        let _ = controller.unload_if_idle().await;
                    }
                }
            }
        })
    }

    pub fn status(&self) -> LocalLlmStatus {
        let hw = self.inner.resource_manager.snapshot();
        let st = self.inner.status.lock().expect("local_llm status lock");
        let loaded_at = self.inner.loaded_at_ms.load(Ordering::SeqCst);
        let last_used = self.inner.last_used_at_ms.load(Ordering::SeqCst);
        LocalLlmStatus {
            state: st.state,
            active_inferences: self.inner.active_inferences.load(Ordering::SeqCst),
            idle_timeout_secs: self.inner.config.idle_timeout_secs,
            loaded_at_ms: (loaded_at > 0).then_some(loaded_at),
            last_used_at_ms: (last_used > 0).then_some(last_used),
            vram_released_verified: self.inner.vram_released_verified.load(Ordering::Acquire),
            last_error: st.last_error.clone(),
            free_ram_mb: hw.free_ram_mb,
            free_vram_mb: hw.free_vram_mb,
        }
    }

    /// Test/diagnostic helper to simulate an older `last_used_at_ms` timestamp.
    pub fn set_last_used_for_test(&self, timestamp_ms: u64) {
        self.inner
            .last_used_at_ms
            .store(timestamp_ms, Ordering::SeqCst);
    }

    fn set_state(&self, state: LocalLlmState, err: Option<String>) {
        let mut st = self.inner.status.lock().expect("local_llm status lock");
        st.state = state;
        st.last_error = err;
    }
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}
