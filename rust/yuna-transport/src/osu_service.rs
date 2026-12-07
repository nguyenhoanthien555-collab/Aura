use std::{
    env,
    fs,
    path::{Path, PathBuf},
    sync::Arc,
};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::sync::Mutex;
use yuna_world::game_engine::{
    osu_beatmap::{OsuBeatmap, OsuBeatmapSummary, SAMPLE_DEMO_OSU_V14},
    osu_player::{HeadlessOsuRunner, OsuAimProfile, OsuFaultInjection, OsuSimulationReport},
};

const MAX_BEATMAP_FILE_BYTES: u64 = 1_048_576;
const MAX_RECENT_BRAIN_EVENTS: usize = 20;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuSessionMode {
    #[default]
    Idle,
    HeadlessReady,
    ArmedLive,
    Stopped,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuLoadBeatmapRequest {
    pub source: Option<String>,
    pub content: Option<String>,
    pub path: Option<String>,
    pub label: Option<String>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuSimulateRequest {
    pub aim_jitter_px: Option<f64>,
    pub timing_offset_ms: Option<i64>,
    pub inject_fault: Option<String>,
    pub fault_at_ms: Option<u64>,
    pub use_demo_if_empty: Option<bool>,
    pub record_to_memory: Option<bool>,
}

#[derive(Default)]
struct OsuServiceInner {
    mode: OsuSessionMode,
    guest_offline_confirmed: bool,
    loaded_beatmap: Option<OsuBeatmap>,
    loaded_source: Option<String>,
    last_simulation: Option<OsuSimulationReport>,
    recent_brain_events: Vec<String>,
}

/// Manages `.osu` beatmaps, deterministic headless verification runs, and
/// live safety metadata without ever touching OS input in `yuna-transport`.
pub struct OsuSessionService {
    inner: Arc<Mutex<OsuServiceInner>>,
}

impl Default for OsuSessionService {
    fn default() -> Self {
        Self::new()
    }
}

impl OsuSessionService {
    pub fn new() -> Self {
        Self {
            inner: Arc::new(Mutex::new(OsuServiceInner::default())),
        }
    }

    pub fn detect_osu_install() -> Option<String> {
        let mut candidates: Vec<PathBuf> = Vec::new();
        if let Ok(explicit) = env::var("YUNA_OSU_PATH") {
            let trimmed = explicit.trim();
            if !trimmed.is_empty() {
                candidates.push(PathBuf::from(trimmed));
            }
        }
        if let Ok(local_app_data) = env::var("LOCALAPPDATA") {
            let base = Path::new(&local_app_data);
            candidates.push(base.join("osulazer").join("osu!.exe"));
            candidates.push(base.join("osu!").join("osu!.exe"));
        }
        candidates
            .into_iter()
            .find(|p| p.is_file())
            .map(|p| p.to_string_lossy().replace('\\', "/"))
    }

    pub async fn load_demo_beatmap(&self) -> Result<OsuBeatmapSummary, String> {
        self.load_beatmap_content(SAMPLE_DEMO_OSU_V14, Some("builtin:demo".to_owned()))
            .await
    }

    pub async fn load_beatmap_content(
        &self,
        content: &str,
        label: Option<String>,
    ) -> Result<OsuBeatmapSummary, String> {
        let parsed = OsuBeatmap::parse(content).map_err(|e| e.to_string())?;
        let summary = parsed.summary();
        let mut guard = self.inner.lock().await;
        guard.loaded_beatmap = Some(parsed);
        guard.loaded_source = Some(label.unwrap_or_else(|| "inline".to_owned()));
        if guard.mode != OsuSessionMode::ArmedLive {
            guard.mode = OsuSessionMode::HeadlessReady;
        }
        Ok(summary)
    }

    pub async fn load_beatmap_path(&self, raw_path: &str) -> Result<OsuBeatmapSummary, String> {
        let trimmed = raw_path.trim();
        if trimmed.is_empty() {
            return Err("beatmap path must not be empty".to_owned());
        }
        let path = Path::new(trimmed);
        let is_osu_ext = path
            .extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| e.eq_ignore_ascii_case("osu"));
        if !is_osu_ext {
            return Err("beatmap file must have .osu extension".to_owned());
        }
        let canonical = fs::canonicalize(path).map_err(|e| format!("invalid beatmap path: {e}"))?;
        let meta = fs::metadata(&canonical).map_err(|e| format!("failed to stat beatmap: {e}"))?;
        if !meta.is_file() {
            return Err("beatmap path is not a regular file".to_owned());
        }
        if meta.len() > MAX_BEATMAP_FILE_BYTES {
            return Err(format!(
                "beatmap file exceeds {} bytes limit",
                MAX_BEATMAP_FILE_BYTES
            ));
        }
        let content =
            fs::read_to_string(&canonical).map_err(|e| format!("failed to read .osu file: {e}"))?;
        let label = canonical.to_string_lossy().replace('\\', "/");
        self.load_beatmap_content(&content, Some(label)).await
    }

    pub async fn run_headless_simulation(
        &self,
        req: &OsuSimulateRequest,
    ) -> Result<OsuSimulationReport, String> {
        let use_demo = req.use_demo_if_empty.unwrap_or(true);
        let beatmap = {
            let mut guard = self.inner.lock().await;
            if let Some(existing) = guard.loaded_beatmap.clone() {
                existing
            } else if use_demo {
                let parsed = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).map_err(|e| e.to_string())?;
                guard.loaded_beatmap = Some(parsed.clone());
                guard.loaded_source = Some("builtin:demo".to_owned());
                if guard.mode != OsuSessionMode::ArmedLive {
                    guard.mode = OsuSessionMode::HeadlessReady;
                }
                parsed
            } else {
                return Err("no beatmap loaded; load a .osu beatmap first".to_owned());
            }
        };

        let profile = OsuAimProfile {
            aim_jitter_px: req.aim_jitter_px.unwrap_or(0.0).clamp(0.0, 48.0),
            timing_offset_ms: req.timing_offset_ms.unwrap_or(0).clamp(-500, 500),
            ..OsuAimProfile::default()
        };
        let fault_at = req.fault_at_ms.unwrap_or(2_000);
        let fault = match req
            .inject_fault
            .as_deref()
            .map(str::trim)
            .map(str::to_ascii_lowercase)
            .as_deref()
        {
            None | Some("") | Some("none") => OsuFaultInjection::None,
            Some("unfocus") => OsuFaultInjection::UnfocusAtMs(fault_at),
            Some("kill_switch") => OsuFaultInjection::KillSwitchAtMs(fault_at),
            Some("stale_frame") => OsuFaultInjection::StaleFrameAtMs(fault_at),
            Some("emergency_stop") => OsuFaultInjection::EmergencyStopAtMs(fault_at),
            Some(other) => {
                return Err(format!("unsupported fault injection mode '{other}'"));
            }
        };

        let report =
            tokio::task::spawn_blocking(move || HeadlessOsuRunner::run(&beatmap, &profile, fault))
                .await
                .map_err(|e| format!("headless simulation task failed: {e}"))?;

        let mut guard = self.inner.lock().await;
        for prompt in &report.brain_prompts {
            guard.recent_brain_events.push(prompt.clone());
        }
        if guard.recent_brain_events.len() > MAX_RECENT_BRAIN_EVENTS {
            let excess = guard.recent_brain_events.len() - MAX_RECENT_BRAIN_EVENTS;
            guard.recent_brain_events.drain(..excess);
        }
        guard.last_simulation = Some(report.clone());
        if guard.mode != OsuSessionMode::ArmedLive {
            guard.mode = OsuSessionMode::HeadlessReady;
        }
        Ok(report)
    }

    pub async fn set_guest_offline_confirmed(&self, confirmed: bool) {
        let mut guard = self.inner.lock().await;
        guard.guest_offline_confirmed = confirmed;
    }

    pub async fn mark_armed_live(&self, armed: bool) {
        let mut guard = self.inner.lock().await;
        guard.mode = if armed {
            OsuSessionMode::ArmedLive
        } else if guard.loaded_beatmap.is_some() {
            OsuSessionMode::HeadlessReady
        } else {
            OsuSessionMode::Stopped
        };
    }

    pub async fn stop(&self) {
        let mut guard = self.inner.lock().await;
        guard.mode = OsuSessionMode::Stopped;
    }

    pub async fn status_snapshot(&self) -> Value {
        let install_path = Self::detect_osu_install();
        let guard = self.inner.lock().await;
        json!({
            "mode": guard.mode,
            "osu_install_detected": install_path.is_some(),
            "osu_install_path": install_path,
            "guest_offline_confirmed": guard.guest_offline_confirmed,
            "loaded_source": guard.loaded_source,
            "loaded_beatmap": guard.loaded_beatmap.as_ref().map(OsuBeatmap::summary),
            "last_simulation": guard.last_simulation,
            "recent_brain_events": guard.recent_brain_events,
        })
    }
}
