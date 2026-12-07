use std::sync::{
    Mutex,
    atomic::{AtomicBool, AtomicU64, Ordering},
};

use serde::{Deserialize, Serialize};

use crate::acp_protocol::UsageMetrics;

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct AcpMetricsSnapshot {
    pub connected: bool,
    pub active_session_id: Option<String>,
    pub model_id: Option<String>,
    pub workspace_dir: Option<String>,
    pub turns_total: u64,
    pub turns_failed: u64,
    pub turns_cancelled: u64,
    pub reconnects: u64,
    pub permission_denials: u64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    pub cached_read_tokens: u64,
    pub last_ttft_ms: Option<u64>,
    pub last_turn_ms: Option<u64>,
    pub last_error: Option<String>,
}

#[derive(Debug, Default)]
pub struct AcpMetrics {
    connected: AtomicBool,
    turns_total: AtomicU64,
    turns_failed: AtomicU64,
    turns_cancelled: AtomicU64,
    reconnects: AtomicU64,
    permission_denials: AtomicU64,
    input_tokens: AtomicU64,
    output_tokens: AtomicU64,
    cached_read_tokens: AtomicU64,
    strings: Mutex<MetricsStrings>,
}

#[derive(Debug, Default)]
struct MetricsStrings {
    active_session_id: Option<String>,
    model_id: Option<String>,
    workspace_dir: Option<String>,
    last_ttft_ms: Option<u64>,
    last_turn_ms: Option<u64>,
    last_error: Option<String>,
}

impl AcpMetrics {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn set_connected(&self, connected: bool) {
        self.connected.store(connected, Ordering::Release);
    }

    pub fn set_active_session(&self, session_id: Option<String>) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.active_session_id = session_id;
        }
    }

    pub fn set_model_id(&self, model_id: Option<String>) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.model_id = model_id;
        }
    }

    pub fn set_workspace_dir(&self, workspace_dir: Option<String>) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.workspace_dir = workspace_dir;
        }
    }

    pub fn record_turn_started(&self) {
        self.turns_total.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_ttft(&self, ttft_ms: u64) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_ttft_ms = Some(ttft_ms);
        }
    }

    pub fn record_turn_completed(&self, turn_ms: u64, usage: Option<&UsageMetrics>) {
        if let Some(u) = usage {
            self.input_tokens
                .fetch_add(u.input_tokens, Ordering::Relaxed);
            self.output_tokens
                .fetch_add(u.output_tokens, Ordering::Relaxed);
            self.cached_read_tokens
                .fetch_add(u.cached_read_tokens, Ordering::Relaxed);
        }
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_turn_ms = Some(turn_ms);
            guard.last_error = None;
        }
    }

    pub fn record_turn_failed(&self, turn_ms: u64, err: impl Into<String>) {
        self.turns_failed.fetch_add(1, Ordering::Relaxed);
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_turn_ms = Some(turn_ms);
            guard.last_error = Some(err.into());
        }
    }

    pub fn record_turn_cancelled(&self, turn_ms: u64) {
        self.turns_cancelled.fetch_add(1, Ordering::Relaxed);
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_turn_ms = Some(turn_ms);
        }
    }

    pub fn record_reconnect(&self) {
        self.reconnects.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_permission_denial(&self) {
        self.permission_denials.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_error(&self, err: impl Into<String>) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_error = Some(err.into());
        }
    }

    pub fn clear_error(&self) {
        if let Ok(mut guard) = self.strings.lock() {
            guard.last_error = None;
        }
    }

    pub fn snapshot(&self) -> AcpMetricsSnapshot {
        let guard = self.strings.lock().unwrap_or_else(|p| p.into_inner());
        AcpMetricsSnapshot {
            connected: self.connected.load(Ordering::Acquire),
            active_session_id: guard.active_session_id.clone(),
            model_id: guard.model_id.clone(),
            workspace_dir: guard.workspace_dir.clone(),
            turns_total: self.turns_total.load(Ordering::Relaxed),
            turns_failed: self.turns_failed.load(Ordering::Relaxed),
            turns_cancelled: self.turns_cancelled.load(Ordering::Relaxed),
            reconnects: self.reconnects.load(Ordering::Relaxed),
            permission_denials: self.permission_denials.load(Ordering::Relaxed),
            input_tokens: self.input_tokens.load(Ordering::Relaxed),
            output_tokens: self.output_tokens.load(Ordering::Relaxed),
            cached_read_tokens: self.cached_read_tokens.load(Ordering::Relaxed),
            last_ttft_ms: guard.last_ttft_ms,
            last_turn_ms: guard.last_turn_ms,
            last_error: guard.last_error.clone(),
        }
    }
}
