use std::{
    path::Path,
    sync::Arc,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use sqlx::{
    Row, SqlitePool,
    sqlite::{SqliteConnectOptions, SqliteJournalMode, SqlitePoolOptions, SqliteSynchronous},
};
use tokio::sync::{Mutex as AsyncMutex, RwLock, mpsc};
use tracing::{info, warn};

use crate::{
    acp_protocol::{ContentBlock, SessionPromptResult, SessionSummary},
    agy_bridge::{AcpError, AgyBridge, AgyBridgeConfig},
    observability::{AcpMetrics, AcpMetricsSnapshot},
};

const MAX_SESSION_LIST_PAGES: usize = 20;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AcpSessionRecord {
    pub session_id: String,
    pub workspace_path: String,
    pub model_id: Option<String>,
    pub title: Option<String>,
    pub active: bool,
    pub created_at_ms: i64,
    pub last_used_at_ms: i64,
    pub turn_count: i64,
}

/// Normalizes Windows (and POSIX) workspace paths so `session/list` filtering safely isolates
/// Yuna's dedicated workspace from any user coding workspaces.
///
/// - Strips a leading `/` or `\` before a Windows drive letter (`/D:/YUNA` -> `D:/YUNA`).
/// - Strips optional `\\?\` / `//?/` extended-length prefixes.
/// - Normalizes `/` vs `\` and ASCII case for Windows paths.
/// - Trims trailing separators (preserving drive root like `d:\` or POSIX root `/`).
pub fn normalize_windows_path(raw: &str) -> String {
    let mut s = raw.trim().replace('/', "\\");

    if let Some(rest) = s.strip_prefix("\\\\?\\") {
        s = rest.to_owned();
    }

    if s.starts_with('\\') {
        let bytes = s.as_bytes();
        if bytes.len() >= 3 && bytes[1].is_ascii_alphabetic() && bytes[2] == b':' {
            s.remove(0);
        }
    }

    let is_unc = s.starts_with("\\\\");
    let mut collapsed = String::with_capacity(s.len());
    let mut prev_slash = false;
    for (idx, ch) in s.chars().enumerate() {
        if ch == '\\' {
            if (is_unc && idx < 2) || !prev_slash {
                collapsed.push('\\');
            }
            prev_slash = true;
        } else {
            collapsed.push(ch);
            prev_slash = false;
        }
    }

    let is_windows_drive = collapsed.len() >= 2
        && collapsed.as_bytes()[0].is_ascii_alphabetic()
        && collapsed.as_bytes()[1] == b':';

    if is_windows_drive || is_unc {
        while collapsed.ends_with('\\') {
            let keep_drive_root = is_windows_drive && collapsed.len() == 3;
            if keep_drive_root {
                break;
            }
            collapsed.pop();
        }
        collapsed.to_ascii_lowercase()
    } else {
        let mut posix = collapsed.replace('\\', "/");
        while posix.len() > 1 && posix.ends_with('/') {
            posix.pop();
        }
        posix
    }
}

pub fn paths_match_workspace(a: &str, b: &str) -> bool {
    normalize_windows_path(a) == normalize_windows_path(b)
}

#[derive(Clone)]
pub struct AcpSessionStore {
    pool: SqlitePool,
}

impl AcpSessionStore {
    pub async fn open(db_path: impl AsRef<Path>) -> Result<Self, AcpError> {
        let path = db_path.as_ref();
        if let Some(parent) = path.parent()
            && !parent.as_os_str().is_empty()
        {
            std::fs::create_dir_all(parent)?;
        }

        let options = SqliteConnectOptions::new()
            .filename(path)
            .create_if_missing(true)
            .journal_mode(SqliteJournalMode::Wal)
            .synchronous(SqliteSynchronous::Normal)
            .foreign_keys(true)
            .pragma("trusted_schema", "OFF")
            .busy_timeout(Duration::from_secs(5));

        let pool = SqlitePoolOptions::new()
            .max_connections(4)
            .connect_with(options)
            .await?;

        let store = Self { pool };
        store.ensure_schema().await?;
        Ok(store)
    }

    async fn ensure_schema(&self) -> Result<(), AcpError> {
        sqlx::query(
            "CREATE TABLE IF NOT EXISTS yuna_acp_sessions (
                session_id TEXT PRIMARY KEY,
                workspace_path TEXT NOT NULL,
                model_id TEXT,
                title TEXT,
                active INTEGER NOT NULL,
                created_at_ms INTEGER NOT NULL,
                last_used_at_ms INTEGER NOT NULL,
                turn_count INTEGER NOT NULL DEFAULT 0
            );",
        )
        .execute(&self.pool)
        .await?;

        sqlx::query(
            "CREATE INDEX IF NOT EXISTS idx_yuna_acp_sessions_workspace_active
             ON yuna_acp_sessions (workspace_path, active, last_used_at_ms DESC);",
        )
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    pub async fn upsert_session(
        &self,
        session_id: &str,
        workspace_path: &str,
        model_id: Option<&str>,
        title: Option<&str>,
        active: bool,
    ) -> Result<(), AcpError> {
        let now = now_ms();
        let normalized_ws = normalize_windows_path(workspace_path);
        let active_int: i64 = i64::from(active);

        sqlx::query(
            "INSERT INTO yuna_acp_sessions (
                session_id, workspace_path, model_id, title, active, created_at_ms, last_used_at_ms, turn_count
            ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?6, 0)
            ON CONFLICT(session_id) DO UPDATE SET
                workspace_path = excluded.workspace_path,
                model_id = COALESCE(excluded.model_id, yuna_acp_sessions.model_id),
                title = COALESCE(excluded.title, yuna_acp_sessions.title),
                active = excluded.active,
                last_used_at_ms = excluded.last_used_at_ms;",
        )
        .bind(session_id)
        .bind(normalized_ws)
        .bind(model_id)
        .bind(title)
        .bind(active_int)
        .bind(now)
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    pub async fn get_session(&self, session_id: &str) -> Result<Option<AcpSessionRecord>, AcpError> {
        let row = sqlx::query(
            "SELECT session_id, workspace_path, model_id, title, active, created_at_ms, last_used_at_ms, turn_count
             FROM yuna_acp_sessions
             WHERE session_id = ?1;",
        )
        .bind(session_id)
        .fetch_optional(&self.pool)
        .await?;
        Ok(row.map(row_to_record))
    }

    pub async fn get_active_session(
        &self,
        workspace_path: &str,
    ) -> Result<Option<AcpSessionRecord>, AcpError> {
        let normalized_ws = normalize_windows_path(workspace_path);
        let row = sqlx::query(
            "SELECT session_id, workspace_path, model_id, title, active, created_at_ms, last_used_at_ms, turn_count
             FROM yuna_acp_sessions
             WHERE workspace_path = ?1 AND active = 1
             ORDER BY last_used_at_ms DESC
             LIMIT 1;",
        )
        .bind(normalized_ws)
        .fetch_optional(&self.pool)
        .await?;
        Ok(row.map(row_to_record))
    }

    pub async fn list_sessions(
        &self,
        workspace_path: Option<&str>,
    ) -> Result<Vec<AcpSessionRecord>, AcpError> {
        let rows = if let Some(ws) = workspace_path {
            let normalized_ws = normalize_windows_path(ws);
            sqlx::query(
                "SELECT session_id, workspace_path, model_id, title, active, created_at_ms, last_used_at_ms, turn_count
                 FROM yuna_acp_sessions
                 WHERE workspace_path = ?1
                 ORDER BY last_used_at_ms DESC;",
            )
            .bind(normalized_ws)
            .fetch_all(&self.pool)
            .await?
        } else {
            sqlx::query(
                "SELECT session_id, workspace_path, model_id, title, active, created_at_ms, last_used_at_ms, turn_count
                 FROM yuna_acp_sessions
                 ORDER BY last_used_at_ms DESC;",
            )
            .fetch_all(&self.pool)
            .await?
        };
        Ok(rows.into_iter().map(row_to_record).collect())
    }

    pub async fn set_active(&self, session_id: &str, active: bool) -> Result<(), AcpError> {
        sqlx::query(
            "UPDATE yuna_acp_sessions SET active = ?1, last_used_at_ms = ?2 WHERE session_id = ?3;",
        )
        .bind(i64::from(active))
        .bind(now_ms())
        .bind(session_id)
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    pub async fn deactivate_workspace_sessions(&self, workspace_path: &str) -> Result<(), AcpError> {
        let normalized_ws = normalize_windows_path(workspace_path);
        sqlx::query("UPDATE yuna_acp_sessions SET active = 0 WHERE workspace_path = ?1;")
            .bind(normalized_ws)
            .execute(&self.pool)
            .await?;
        Ok(())
    }

    pub async fn update_model(&self, session_id: &str, model_id: &str) -> Result<(), AcpError> {
        sqlx::query(
            "UPDATE yuna_acp_sessions SET model_id = ?1, last_used_at_ms = ?2 WHERE session_id = ?3;",
        )
        .bind(model_id)
        .bind(now_ms())
        .bind(session_id)
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    pub async fn touch_turn(&self, session_id: &str) -> Result<(), AcpError> {
        sqlx::query(
            "UPDATE yuna_acp_sessions
             SET turn_count = turn_count + 1, last_used_at_ms = ?1
             WHERE session_id = ?2;",
        )
        .bind(now_ms())
        .bind(session_id)
        .execute(&self.pool)
        .await?;
        Ok(())
    }
}

fn row_to_record(row: sqlx::sqlite::SqliteRow) -> AcpSessionRecord {
    AcpSessionRecord {
        session_id: row.get("session_id"),
        workspace_path: row.get("workspace_path"),
        model_id: row.get("model_id"),
        title: row.get("title"),
        active: row.get::<i64, _>("active") != 0,
        created_at_ms: row.get("created_at_ms"),
        last_used_at_ms: row.get("last_used_at_ms"),
        turn_count: row.get("turn_count"),
    }
}

fn now_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

pub struct SessionManager {
    config: AgyBridgeConfig,
    store: AcpSessionStore,
    metrics: Arc<AcpMetrics>,
    bridge: RwLock<Option<Arc<AgyBridge>>>,
    active_session_id: RwLock<Option<String>>,
    desired_model_id: RwLock<Option<String>>,
    lifecycle_lock: AsyncMutex<()>,
}

impl SessionManager {
    pub fn new(config: AgyBridgeConfig, store: AcpSessionStore) -> Self {
        let metrics = Arc::new(AcpMetrics::new());
        metrics.set_workspace_dir(Some(config.workspace_dir.to_string_lossy().into_owned()));
        if let Some(model) = &config.model_id {
            metrics.set_model_id(Some(model.clone()));
        }
        let initial_model = config.model_id.clone();
        Self {
            config,
            store,
            metrics,
            bridge: RwLock::new(None),
            active_session_id: RwLock::new(None),
            desired_model_id: RwLock::new(initial_model),
            lifecycle_lock: AsyncMutex::new(()),
        }
    }

    pub async fn open(config: AgyBridgeConfig, db_path: impl AsRef<Path>) -> Result<Self, AcpError> {
        let store = AcpSessionStore::open(db_path).await?;
        Ok(Self::new(config, store))
    }

    pub fn store(&self) -> &AcpSessionStore {
        &self.store
    }

    pub fn metrics(&self) -> &Arc<AcpMetrics> {
        &self.metrics
    }

    pub fn metrics_snapshot(&self) -> AcpMetricsSnapshot {
        self.metrics.snapshot()
    }

    pub async fn active_session_id(&self) -> Option<String> {
        self.active_session_id.read().await.clone()
    }

    pub async fn ensure_active_session(&self) -> Result<String, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        if let Some(sid) = self.active_session_id.read().await.clone() {
            return Ok(sid);
        }
        self.resume_or_create_locked(&bridge).await
    }

    pub async fn resume_or_create(&self) -> Result<String, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        self.resume_or_create_locked(&bridge).await
    }

    pub async fn load_session(&self, session_id: &str) -> Result<String, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        let workspace_str = self.workspace_dir_str();

        // Guard against loading a user coding session from another workspace.
        let server_sessions = self.list_all_server_sessions(&bridge).await?;
        if let Some(found) = server_sessions.iter().find(|s| s.session_id == session_id)
            && let Some(cwd) = &found.cwd
            && !paths_match_workspace(cwd, &workspace_str)
        {
            return Err(AcpError::WorkspaceMismatch(format!(
                "refusing to load session {session_id} belonging to non-Yuna workspace {cwd}"
            )));
        }

        let _res = bridge.session_load(session_id, &workspace_str).await?;
        self.store
            .deactivate_workspace_sessions(&workspace_str)
            .await?;
        let model = self.effective_model().await;
        self.store
            .upsert_session(session_id, &workspace_str, model.as_deref(), None, true)
            .await?;
        if let Some(model_id) = &model
            && let Err(err) = bridge.session_set_model(session_id, model_id).await
        {
            warn!(session_id = %session_id, error = %err, "failed to apply model after session/load");
        }
        self.set_active_session_state(Some(session_id.to_owned()))
            .await;
        Ok(session_id.to_owned())
    }

    pub async fn list_yuna_sessions(&self) -> Result<Vec<SessionSummary>, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        let workspace_str = self.workspace_dir_str();
        let all = self.list_all_server_sessions(&bridge).await?;

        let mut filtered = Vec::new();
        for item in all {
            match &item.cwd {
                Some(cwd) if paths_match_workspace(cwd, &workspace_str) => filtered.push(item),
                None => {
                    if let Some(rec) = self.store.get_session(&item.session_id).await?
                        && paths_match_workspace(&rec.workspace_path, &workspace_str)
                    {
                        filtered.push(item);
                    }
                }
                Some(_) => {}
            }
        }
        Ok(filtered)
    }

    pub async fn close_session(&self, session_id: &str) -> Result<(), AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        if let Some(bridge) = self.current_alive_bridge().await {
            bridge.session_close(session_id).await?;
        }
        self.store.set_active(session_id, false).await?;
        if self.active_session_id.read().await.as_deref() == Some(session_id) {
            self.set_active_session_state(None).await;
        }
        Ok(())
    }

    pub async fn reset_session(&self) -> Result<String, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        let workspace_str = self.workspace_dir_str();

        if let Some(old_sid) = self.active_session_id.read().await.clone() {
            if let Err(err) = bridge.session_close(&old_sid).await {
                warn!(session_id = %old_sid, error = %err, "ignoring session/close failure during reset");
            }
            self.store.set_active(&old_sid, false).await?;
        }
        self.store
            .deactivate_workspace_sessions(&workspace_str)
            .await?;
        self.create_and_activate_locked(&bridge).await
    }

    pub async fn set_model(&self, model_id: &str) -> Result<(), AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        let bridge = self.ensure_connected_locked().await?;
        let sid = match self.active_session_id.read().await.clone() {
            Some(sid) => sid,
            None => self.resume_or_create_locked(&bridge).await?,
        };
        bridge.session_set_model(&sid, model_id).await?;
        *self.desired_model_id.write().await = Some(model_id.to_owned());
        self.store.update_model(&sid, model_id).await?;
        self.metrics.set_model_id(Some(model_id.to_owned()));
        Ok(())
    }

    pub async fn prompt_stream(
        &self,
        prompt: Vec<ContentBlock>,
        chunk_tx: mpsc::UnboundedSender<String>,
    ) -> Result<SessionPromptResult, AcpError> {
        let session_id = self.ensure_active_session().await?;
        let bridge = {
            let guard = self.bridge.read().await;
            guard.clone().ok_or_else(|| {
                AcpError::ProcessExited("ACP bridge disappeared before prompt".to_owned())
            })?
        };
        let result = bridge
            .session_prompt_stream(&session_id, prompt, chunk_tx)
            .await?;
        self.store.touch_turn(&session_id).await?;
        Ok(result)
    }

    pub async fn cancel_active_turn(&self) -> Result<(), AcpError> {
        let sid = self.active_session_id.read().await.clone();
        let bridge = self.current_alive_bridge().await;
        if let (Some(sid), Some(bridge)) = (sid, bridge) {
            bridge.session_cancel(&sid).await?;
        }
        Ok(())
    }

    pub async fn reconnect(&self) -> Result<String, AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        self.reconnect_locked().await
    }

    pub async fn shutdown(&self) -> Result<(), AcpError> {
        let _guard = self.lifecycle_lock.lock().await;
        if let Some(bridge) = self.bridge.write().await.take() {
            bridge.shutdown().await?;
        }
        self.set_active_session_state(None).await;
        Ok(())
    }

    async fn current_alive_bridge(&self) -> Option<Arc<AgyBridge>> {
        let maybe = self.bridge.read().await.clone();
        match maybe {
            Some(bridge) if bridge.check_alive().await => Some(bridge),
            _ => None,
        }
    }

    async fn ensure_connected_locked(&self) -> Result<Arc<AgyBridge>, AcpError> {
        if let Some(existing) = self.current_alive_bridge().await {
            return Ok(existing);
        }

        // Clear any dead bridge handle cleanly before spawning replacement.
        let had_previous = self.bridge.write().await.take();
        if let Some(old) = had_previous {
            let _ = old.shutdown().await;
            self.set_active_session_state(None).await;
            self.metrics.record_reconnect();
        }

        let bridge = Arc::new(
            AgyBridge::spawn_with_metrics(self.config.clone(), Arc::clone(&self.metrics)).await?,
        );
        bridge.initialize().await?;
        *self.bridge.write().await = Some(Arc::clone(&bridge));
        Ok(bridge)
    }

    async fn reconnect_locked(&self) -> Result<String, AcpError> {
        if let Some(old) = self.bridge.write().await.take() {
            let _ = old.shutdown().await;
        }
        self.set_active_session_state(None).await;
        self.metrics.record_reconnect();

        let bridge = Arc::new(
            AgyBridge::spawn_with_metrics(self.config.clone(), Arc::clone(&self.metrics)).await?,
        );
        bridge.initialize().await?;
        *self.bridge.write().await = Some(Arc::clone(&bridge));
        self.resume_or_create_locked(&bridge).await
    }

    async fn resume_or_create_locked(&self, bridge: &AgyBridge) -> Result<String, AcpError> {
        let workspace_str = self.workspace_dir_str();
        if let Some(record) = self.store.get_active_session(&workspace_str).await? {
            let persisted_model = record.model_id.clone();
            match bridge
                .session_resume(&record.session_id, &workspace_str)
                .await
            {
                Ok(_) => {
                    info!(session_id = %record.session_id, "resumed persisted Yuna ACP session");
                    let model = self.effective_model().await.or(persisted_model);
                    self.store
                        .upsert_session(
                            &record.session_id,
                            &workspace_str,
                            model.as_deref(),
                            record.title.as_deref(),
                            true,
                        )
                        .await?;
                    if let Some(model_id) = &model
                        && let Err(err) = bridge.session_set_model(&record.session_id, model_id).await
                    {
                        warn!(session_id = %record.session_id, error = %err, "failed to reapply model on resume");
                    }
                    self.set_active_session_state(Some(record.session_id.clone()))
                        .await;
                    return Ok(record.session_id);
                }
                Err(resume_err) => {
                    warn!(
                        session_id = %record.session_id,
                        error = %resume_err,
                        "session/resume failed; trying session/load before creating fresh session"
                    );
                    if bridge
                        .session_load(&record.session_id, &workspace_str)
                        .await
                        .is_ok()
                    {
                        self.store.set_active(&record.session_id, true).await?;
                        self.set_active_session_state(Some(record.session_id.clone()))
                            .await;
                        return Ok(record.session_id);
                    }
                    self.store.set_active(&record.session_id, false).await?;
                }
            }
        }

        self.create_and_activate_locked(bridge).await
    }

    async fn create_and_activate_locked(&self, bridge: &AgyBridge) -> Result<String, AcpError> {
        let workspace_str = self.workspace_dir_str();
        let created = bridge.session_new(&workspace_str).await?;
        let model = self.effective_model().await;

        self.store
            .deactivate_workspace_sessions(&workspace_str)
            .await?;
        self.store
            .upsert_session(
                &created.session_id,
                &workspace_str,
                model.as_deref(),
                None,
                true,
            )
            .await?;

        if let Some(model_id) = &model {
            bridge
                .session_set_model(&created.session_id, model_id)
                .await?;
        }
        self.set_active_session_state(Some(created.session_id.clone()))
            .await;
        Ok(created.session_id)
    }

    async fn list_all_server_sessions(
        &self,
        bridge: &AgyBridge,
    ) -> Result<Vec<SessionSummary>, AcpError> {
        let workspace_str = self.workspace_dir_str();
        let mut cursor: Option<String> = None;
        let mut all = Vec::new();
        for _ in 0..MAX_SESSION_LIST_PAGES {
            let page = bridge
                .session_list(Some(&workspace_str), cursor.as_deref())
                .await?;
            all.extend(page.sessions);
            match page.next_cursor {
                Some(next) if !next.is_empty() => cursor = Some(next),
                _ => break,
            }
        }
        Ok(all)
    }

    async fn set_active_session_state(&self, sid: Option<String>) {
        *self.active_session_id.write().await = sid.clone();
        self.metrics.set_active_session(sid);
    }

    async fn effective_model(&self) -> Option<String> {
        self.desired_model_id.read().await.clone()
    }

    fn workspace_dir_str(&self) -> String {
        self.config.workspace_dir.to_string_lossy().into_owned()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_windows_drive_slashes_and_case() {
        assert_eq!(
            normalize_windows_path("/D:/YUNA/Yuna-VTuber/"),
            "d:\\yuna\\yuna-vtuber"
        );
        assert_eq!(
            normalize_windows_path("d:\\yuna\\yuna-vtuber"),
            "d:\\yuna\\yuna-vtuber"
        );
        assert_eq!(
            normalize_windows_path("\\\\?\\C:\\Users\\Hoan Thien\\"),
            "c:\\users\\hoan thien"
        );
        assert!(paths_match_workspace(
            "/D:/YUNA/Yuna-VTuber",
            "D:\\yuna\\Yuna-VTuber\\"
        ));
        assert!(!paths_match_workspace(
            "D:\\YUNA\\Yuna-VTuber",
            "D:\\YUNA"
        ));
    }

    #[test]
    fn preserves_posix_root_slash() {
        assert_eq!(normalize_windows_path("/home/yuna/ws/"), "/home/yuna/ws");
        assert_eq!(normalize_windows_path("/"), "/");
    }
}
