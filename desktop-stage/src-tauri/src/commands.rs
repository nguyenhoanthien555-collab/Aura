use std::{
    sync::RwLock,
    time::Duration,
};

use reqwest::header::{AUTHORIZATION, HeaderMap, HeaderValue};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{AppHandle, Emitter, Manager, State};

use crate::{
    stage::{
        AutonomyLevel, DEFAULT_BACKEND_URL, DriveCoordinates, ExpressionWeights, HotkeySpec,
        PadCoordinates, build_autonomy_payload, build_kill_reset_payload,
        build_kill_trigger_payload, build_mind_tick_payload, endpoint_url, normalize_base_url,
        pad_to_expression_weights,
    },
    win32_stage::apply_click_through,
};

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct StageConfigSnapshot {
    pub backend_url: String,
    pub click_through: bool,
    pub always_on_top: bool,
    pub autonomy_level: String,
    pub kill_switch_active: bool,
    pub kill_switch_reason: String,
    pub hotkey_label: String,
    pub expression_weights: ExpressionWeights,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
pub struct KillSwitchState {
    #[serde(default)]
    pub active: bool,
    #[serde(default)]
    pub reason: String,
    #[serde(default)]
    pub generation: u64,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
pub struct AffectPayload {
    #[serde(default)]
    pub pad: PadCoordinates,
    #[serde(default)]
    pub drives: DriveCoordinates,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct StageMindState {
    pub autonomy_level: String,
    pub kill_switch: KillSwitchState,
    pub affect: AffectPayload,
    pub mood: String,
    pub tick_count: u64,
    pub pending_impulses: usize,
    pub inner_thought: Option<String>,
    pub spoken_text: Option<String>,
    pub expression_weights: ExpressionWeights,
}

#[derive(Deserialize)]
struct BackendMindSnapshot {
    #[serde(default = "default_autonomy_str")]
    autonomy_level: String,
    #[serde(default)]
    kill_switch: KillSwitchState,
    #[serde(default)]
    affect: AffectPayload,
    #[serde(default = "default_mood_str")]
    mood: String,
    #[serde(default)]
    tick_count: u64,
    #[serde(default)]
    pending_impulses: usize,
    #[serde(default)]
    last_event: Option<Value>,
}

fn default_autonomy_str() -> String {
    "L1".to_owned()
}

fn default_mood_str() -> String {
    "neutral".to_owned()
}

pub struct StageState {
    pub http: reqwest::Client,
    inner: RwLock<StageConfigSnapshot>,
}

impl Default for StageState {
    fn default() -> Self {
        Self::new()
    }
}

impl StageState {
    pub fn new() -> Self {
        let http = reqwest::Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(5))
            .build()
            .unwrap_or_else(|_| reqwest::Client::new());

        let snapshot = StageConfigSnapshot {
            backend_url: DEFAULT_BACKEND_URL.to_owned(),
            click_through: false,
            always_on_top: true,
            autonomy_level: AutonomyLevel::L1.as_str().to_owned(),
            kill_switch_active: false,
            kill_switch_reason: String::new(),
            hotkey_label: HotkeySpec::ctrl_shift_y().accelerator().to_owned(),
            expression_weights: ExpressionWeights::default(),
        };

        Self {
            http,
            inner: RwLock::new(snapshot),
        }
    }

    pub fn config_snapshot(&self) -> StageConfigSnapshot {
        self.inner.read().expect("stage state read").clone()
    }

    pub fn update_backend_url(&self, base_url: &str) {
        if let Ok(normalized) = normalize_base_url(base_url) {
            self.inner.write().expect("stage state write").backend_url = normalized;
        }
    }

    pub fn set_click_through_flag(&self, enabled: bool) {
        self.inner.write().expect("stage state write").click_through = enabled;
    }

    pub fn set_autonomy_flag(&self, level: &str) {
        if let Some(parsed) = AutonomyLevel::parse(level) {
            self.inner.write().expect("stage state write").autonomy_level =
                parsed.as_str().to_owned();
        }
    }

    pub fn set_kill_switch_flag(&self, active: bool, reason: &str) {
        let mut guard = self.inner.write().expect("stage state write");
        guard.kill_switch_active = active;
        guard.kill_switch_reason = if active { reason.to_owned() } else { String::new() };
    }

    pub fn update_from_mind_state(&self, state: &StageMindState) {
        let mut guard = self.inner.write().expect("stage state write");
        guard.autonomy_level = state.autonomy_level.clone();
        guard.kill_switch_active = state.kill_switch.active;
        guard.kill_switch_reason = state.kill_switch.reason.clone();
        guard.expression_weights = state.expression_weights;
    }
}

fn auth_headers(token: Option<&str>) -> Result<HeaderMap, String> {
    let mut headers = HeaderMap::new();
    if let Some(raw) = token.map(str::trim).filter(|t| !t.is_empty()) {
        let header_val = HeaderValue::from_str(&format!("Bearer {raw}"))
            .map_err(|err| format!("invalid auth token header: {err}"))?;
        headers.insert(AUTHORIZATION, header_val);
    }
    Ok(headers)
}

fn extract_thought_and_speech(last_event: Option<&Value>) -> (Option<String>, Option<String>) {
    let Some(ev) = last_event else {
        return (None, None);
    };
    let outcome = ev.get("outcome").unwrap_or(ev);
    let inner_thought = outcome
        .get("inner_thought")
        .or_else(|| outcome.get("thought"))
        .and_then(Value::as_str)
        .map(str::to_owned);
    let spoken_text = outcome
        .get("spoken_text")
        .and_then(Value::as_str)
        .map(str::to_owned);
    (inner_thought, spoken_text)
}

fn normalize_mind_snapshot(raw: BackendMindSnapshot) -> StageMindState {
    let (inner_thought, spoken_text) = extract_thought_and_speech(raw.last_event.as_ref());
    let expression_weights = pad_to_expression_weights(&raw.affect.pad, Some(&raw.affect.drives));
    StageMindState {
        autonomy_level: raw.autonomy_level,
        kill_switch: raw.kill_switch,
        affect: raw.affect,
        mood: raw.mood,
        tick_count: raw.tick_count,
        pending_impulses: raw.pending_impulses,
        inner_thought,
        spoken_text,
        expression_weights,
    }
}

#[tauri::command]
pub fn get_stage_config(state: State<'_, StageState>) -> StageConfigSnapshot {
    state.config_snapshot()
}

#[tauri::command]
pub fn set_click_through(
    enabled: bool,
    app: AppHandle,
    state: State<'_, StageState>,
) -> Result<bool, String> {
    if let Some(window) = app.get_webview_window("main") {
        apply_click_through(&window, enabled)?;
    }
    state.set_click_through_flag(enabled);
    let _ = app.emit("yuna://click-through", enabled);
    Ok(enabled)
}

#[tauri::command]
pub async fn fetch_mind_state(
    base_url: String,
    token: Option<String>,
    state: State<'_, StageState>,
) -> Result<StageMindState, String> {
    state.update_backend_url(&base_url);
    let url = endpoint_url(&base_url, "/api/brain/mind-state")?;
    let headers = auth_headers(token.as_deref())?;
    let resp = state
        .http
        .get(url)
        .headers(headers)
        .send()
        .await
        .map_err(|err| format!("failed to reach mind-state endpoint: {err}"))?;

    if !resp.status().is_success() {
        return Err(format!("mind-state returned HTTP {}", resp.status()));
    }

    let raw: BackendMindSnapshot = resp
        .json()
        .await
        .map_err(|err| format!("invalid mind-state JSON: {err}"))?;
    let normalized = normalize_mind_snapshot(raw);
    state.update_from_mind_state(&normalized);
    Ok(normalized)
}

#[tauri::command]
pub async fn set_autonomy_level(
    base_url: String,
    token: Option<String>,
    level: String,
    app: AppHandle,
    state: State<'_, StageState>,
) -> Result<Value, String> {
    state.update_backend_url(&base_url);
    let payload = build_autonomy_payload(&level)?;
    let url = endpoint_url(&base_url, "/api/autonomy/level")?;
    let headers = auth_headers(token.as_deref())?;
    let resp = state
        .http
        .post(url)
        .headers(headers)
        .json(&payload)
        .send()
        .await
        .map_err(|err| format!("failed to update autonomy level: {err}"))?;

    if !resp.status().is_success() {
        return Err(format!("autonomy level update returned HTTP {}", resp.status()));
    }

    let body: Value = resp
        .json()
        .await
        .map_err(|err| format!("invalid autonomy response JSON: {err}"))?;
    state.set_autonomy_flag(&payload.level);
    let _ = app.emit("yuna://autonomy-level", &payload.level);
    Ok(body)
}

#[tauri::command]
pub async fn trigger_kill_switch(
    base_url: String,
    token: Option<String>,
    reason: Option<String>,
    app: AppHandle,
    state: State<'_, StageState>,
) -> Result<KillSwitchState, String> {
    state.update_backend_url(&base_url);
    let payload = build_kill_trigger_payload(reason.as_deref());
    let reason_label = payload.reason.clone().unwrap_or_default();
    let url = endpoint_url(&base_url, "/api/autonomy/kill")?;
    let headers = auth_headers(token.as_deref())?;
    let resp = state
        .http
        .post(url)
        .headers(headers)
        .json(&payload)
        .send()
        .await
        .map_err(|err| format!("failed to trigger kill-switch: {err}"))?;

    if !resp.status().is_success() {
        return Err(format!("kill-switch trigger returned HTTP {}", resp.status()));
    }

    let body: Value = resp
        .json()
        .await
        .map_err(|err| format!("invalid kill-switch JSON: {err}"))?;
    let ks = body
        .get("kill_switch")
        .cloned()
        .map(serde_json::from_value::<KillSwitchState>)
        .transpose()
        .map_err(|err| format!("invalid kill_switch payload: {err}"))?
        .unwrap_or(KillSwitchState {
            active: true,
            reason: reason_label,
            generation: 1,
        });

    state.set_kill_switch_flag(ks.active, &ks.reason);
    let _ = app.emit("yuna://kill-switch", &ks);
    Ok(ks)
}

#[tauri::command]
pub async fn reset_kill_switch(
    base_url: String,
    token: Option<String>,
    app: AppHandle,
    state: State<'_, StageState>,
) -> Result<KillSwitchState, String> {
    state.update_backend_url(&base_url);
    let payload = build_kill_reset_payload();
    let url = endpoint_url(&base_url, "/api/autonomy/kill")?;
    let headers = auth_headers(token.as_deref())?;
    let resp = state
        .http
        .post(url)
        .headers(headers)
        .json(&payload)
        .send()
        .await
        .map_err(|err| format!("failed to reset kill-switch: {err}"))?;

    if !resp.status().is_success() {
        return Err(format!("kill-switch reset returned HTTP {}", resp.status()));
    }

    let body: Value = resp
        .json()
        .await
        .map_err(|err| format!("invalid kill-switch reset JSON: {err}"))?;
    let ks = body
        .get("kill_switch")
        .cloned()
        .map(serde_json::from_value::<KillSwitchState>)
        .transpose()
        .map_err(|err| format!("invalid kill_switch payload: {err}"))?
        .unwrap_or(KillSwitchState {
            active: false,
            reason: String::new(),
            generation: 0,
        });

    state.set_kill_switch_flag(ks.active, &ks.reason);
    let _ = app.emit("yuna://kill-switch", &ks);
    Ok(ks)
}

#[tauri::command]
pub async fn step_mind_tick(
    base_url: String,
    token: Option<String>,
    summary: Option<String>,
    state: State<'_, StageState>,
) -> Result<StageMindState, String> {
    state.update_backend_url(&base_url);
    let payload = build_mind_tick_payload(summary.as_deref());
    let url = endpoint_url(&base_url, "/api/brain/mind-tick")?;
    let headers = auth_headers(token.as_deref())?;
    let resp = state
        .http
        .post(url)
        .headers(headers)
        .json(&payload)
        .send()
        .await
        .map_err(|err| format!("failed to step mind tick: {err}"))?;

    if !resp.status().is_success() {
        return Err(format!("mind-tick returned HTTP {}", resp.status()));
    }

    let body: Value = resp
        .json()
        .await
        .map_err(|err| format!("invalid mind-tick JSON: {err}"))?;
    let raw_state = body
        .get("state")
        .cloned()
        .ok_or_else(|| "mind-tick response missing 'state' field".to_owned())?;
    let parsed: BackendMindSnapshot = serde_json::from_value(raw_state)
        .map_err(|err| format!("invalid nested mind state JSON: {err}"))?;
    let normalized = normalize_mind_snapshot(parsed);
    state.update_from_mind_state(&normalized);
    Ok(normalized)
}

#[tauri::command]
pub async fn load_default_vrm() -> Result<Option<Vec<u8>>, String> {
    tokio::task::spawn_blocking(|| {
        let mut candidates: Vec<std::path::PathBuf> = Vec::new();
        if let Some(explicit) = std::env::var_os("YUNA_VRM_PATH") {
            candidates.push(std::path::PathBuf::from(explicit));
        }
        candidates.push(std::path::PathBuf::from(
            r"D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm",
        ));
        candidates.push(std::path::PathBuf::from(
            "../YUNA-VTuber/avatar/assets/aura_v0/yuna.vrm",
        ));
        candidates.push(std::path::PathBuf::from(
            "../../YUNA-VTuber/avatar/assets/aura_v0/yuna.vrm",
        ));
        candidates.push(std::path::PathBuf::from("avatar/yuna.vrm"));

        let Some(found) = candidates.into_iter().find(|p| p.is_file()) else {
            return Ok(None);
        };
        std::fs::read(&found)
            .map(Some)
            .map_err(|err| format!("failed reading VRM at {}: {err}", found.display()))
    })
    .await
    .map_err(|err| format!("vrm read join error: {err}"))?
}
