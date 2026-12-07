use std::{
    env,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        Mutex,
        atomic::{AtomicU16, Ordering},
    },
};

use serde::{Deserialize, Serialize};

pub const DEFAULT_STAGE_WINDOW_TITLE: &str = "YUNA Live Stage";
pub const DEFAULT_STAGE_WIDTH: u32 = 540;
pub const DEFAULT_STAGE_HEIGHT: u32 = 810;

#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct StageLaunchRequest {
    #[serde(default = "default_mode")]
    pub mode: String,
    #[serde(default = "default_bg")]
    pub bg: String,
    #[serde(default = "default_camera")]
    pub camera: String,
    #[serde(default = "default_fps")]
    pub fps: u16,
    #[serde(default)]
    pub width: Option<u32>,
    #[serde(default)]
    pub height: Option<u32>,
    #[serde(default)]
    pub always_on_top: Option<bool>,
}

fn default_mode() -> String {
    "2d".to_owned()
}
fn default_bg() -> String {
    "transparent".to_owned()
}
fn default_camera() -> String {
    "portrait".to_owned()
}
fn default_fps() -> u16 {
    30
}

impl Default for StageLaunchRequest {
    fn default() -> Self {
        Self {
            mode: default_mode(),
            bg: default_bg(),
            camera: default_camera(),
            fps: default_fps(),
            width: None,
            height: None,
            always_on_top: None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NormalizedStageParams {
    pub mode: &'static str,
    pub bg: &'static str,
    pub camera: &'static str,
    pub fps: u16,
    pub width: u32,
    pub height: u32,
    pub always_on_top: bool,
}

impl NormalizedStageParams {
    pub fn from_request(req: &StageLaunchRequest) -> Self {
        let mode = match req.mode.trim().to_ascii_lowercase().as_str() {
            "3d" => "3d",
            _ => "2d",
        };
        let bg = match req.bg.trim().to_ascii_lowercase().as_str() {
            "chroma-magenta" | "magenta" => "chroma-magenta",
            "chroma-green" | "green" => "chroma-green",
            _ => "transparent",
        };
        let camera = match req.camera.trim().to_ascii_lowercase().as_str() {
            "full" => "full",
            _ => "portrait",
        };
        let fps = if req.fps >= 45 { 60 } else { 30 };
        let width = req.width.unwrap_or(DEFAULT_STAGE_WIDTH).clamp(360, 2560);
        let height = req.height.unwrap_or(DEFAULT_STAGE_HEIGHT).clamp(480, 2560);
        let always_on_top = req.always_on_top.unwrap_or(false);
        Self {
            mode,
            bg,
            camera,
            fps,
            width,
            height,
            always_on_top,
        }
    }

    pub fn build_url(&self, port: u16) -> String {
        format!(
            "http://127.0.0.1:{port}/studio?output={}&mode={}&camera={}&fps={}",
            self.bg, self.mode, self.camera, self.fps
        )
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct StageWindowStatus {
    pub running: bool,
    pub backend: String,
    pub window_title: String,
    pub stage_url: Option<String>,
    pub mode: String,
    pub bg: String,
    pub camera: String,
    pub fps: u16,
    pub width: u32,
    pub height: u32,
    pub always_on_top: bool,
    pub pid: Option<u32>,
}

impl Default for StageWindowStatus {
    fn default() -> Self {
        Self {
            running: false,
            backend: "none".to_owned(),
            window_title: DEFAULT_STAGE_WINDOW_TITLE.to_owned(),
            stage_url: None,
            mode: "2d".to_owned(),
            bg: "transparent".to_owned(),
            camera: "portrait".to_owned(),
            fps: 30,
            width: DEFAULT_STAGE_WIDTH,
            height: DEFAULT_STAGE_HEIGHT,
            always_on_top: false,
            pid: None,
        }
    }
}

struct ActiveStageChild {
    child: Child,
    backend: String,
    stage_url: String,
    params: NormalizedStageParams,
}

impl ActiveStageChild {
    fn as_status(&self, running: bool) -> StageWindowStatus {
        StageWindowStatus {
            running,
            backend: if running {
                self.backend.clone()
            } else {
                "none".to_owned()
            },
            window_title: DEFAULT_STAGE_WINDOW_TITLE.to_owned(),
            stage_url: Some(self.stage_url.clone()),
            mode: self.params.mode.to_owned(),
            bg: self.params.bg.to_owned(),
            camera: self.params.camera.to_owned(),
            fps: self.params.fps,
            width: self.params.width,
            height: self.params.height,
            always_on_top: self.params.always_on_top,
            pid: if running { Some(self.child.id()) } else { None },
        }
    }
}

/// Manages a dedicated frameless, zero-HUD desktop stage window (`YUNA Live Stage`)
/// that OBS / TikTok Live Studio can capture via Window Capture without local browser-source URLs.
pub struct StageWindowManager {
    port: AtomicU16,
    active: Mutex<Option<ActiveStageChild>>,
}

impl Default for StageWindowManager {
    fn default() -> Self {
        Self::new(8012)
    }
}

impl StageWindowManager {
    pub fn new(port: u16) -> Self {
        Self {
            port: AtomicU16::new(port),
            active: Mutex::new(None),
        }
    }

    pub fn set_port(&self, port: u16) {
        self.port.store(port, Ordering::Relaxed);
    }

    pub fn status(&self) -> StageWindowStatus {
        let mut guard = self.active.lock().unwrap_or_else(|e| e.into_inner());
        refresh_active_status(&mut guard)
    }

    pub fn launch(&self, req: &StageLaunchRequest) -> Result<StageWindowStatus, String> {
        let port = self.port.load(Ordering::Relaxed);
        let params = NormalizedStageParams::from_request(req);
        let stage_url = params.build_url(port);

        let mut guard = self.active.lock().unwrap_or_else(|e| e.into_inner());
        terminate_active(&mut guard);

        let (child, backend) = spawn_stage_process(&stage_url, &params)?;
        let active = ActiveStageChild {
            child,
            backend,
            stage_url,
            params,
        };
        let status = active.as_status(true);
        *guard = Some(active);
        Ok(status)
    }

    pub fn close(&self) -> StageWindowStatus {
        let mut guard = self.active.lock().unwrap_or_else(|e| e.into_inner());
        let had = guard.as_ref().map(|a| a.as_status(false));
        terminate_active(&mut guard);
        had.unwrap_or_default()
    }
}

impl Drop for StageWindowManager {
    fn drop(&mut self) {
        if let Ok(mut guard) = self.active.lock() {
            terminate_active(&mut guard);
        }
    }
}

fn refresh_active_status(active: &mut Option<ActiveStageChild>) -> StageWindowStatus {
    let Some(entry) = active.as_mut() else {
        return StageWindowStatus::default();
    };
    match entry.child.try_wait() {
        Ok(None) => entry.as_status(true),
        Ok(Some(_)) | Err(_) => {
            let ended = entry.as_status(false);
            *active = None;
            ended
        }
    }
}

fn terminate_active(active: &mut Option<ActiveStageChild>) {
    if let Some(mut entry) = active.take() {
        let _ = entry.child.kill();
        let _ = entry.child.wait();
    }
}

pub fn resolve_tauri_stage_exe() -> Option<PathBuf> {
    if let Some(explicit) = env::var_os("YUNA_STAGE_EXE") {
        let p = PathBuf::from(explicit);
        if p.is_file() {
            return Some(p);
        }
    }
    if let Ok(exe) = env::current_exe()
        && let Some(dir) = exe.parent()
    {
        let sibling = dir.join("yuna-desktop-stage.exe");
        if sibling.is_file() {
            return Some(sibling);
        }
        if let Some(target_dir) = dir.parent()
            && let Some(root) = target_dir.parent()
        {
            let built = root
                .join("desktop-stage")
                .join("src-tauri")
                .join("target")
                .join("release")
                .join("yuna-desktop-stage.exe");
            if built.is_file() {
                return Some(built);
            }
        }
    }
    let cwd_candidate = Path::new("desktop-stage")
        .join("src-tauri")
        .join("target")
        .join("release")
        .join("yuna-desktop-stage.exe");
    cwd_candidate.is_file().then_some(cwd_candidate)
}

fn resolve_browser_app_exe() -> Option<PathBuf> {
    let candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ];
    candidates.into_iter().map(PathBuf::from).find(|p| p.is_file())
}

fn spawn_stage_process(
    stage_url: &str,
    params: &NormalizedStageParams,
) -> Result<(Child, String), String> {
    if let Some(stage_exe) = resolve_tauri_stage_exe() {
        let mut cmd = Command::new(&stage_exe);
        cmd.arg("--url")
            .arg(stage_url)
            .arg("--width")
            .arg(params.width.to_string())
            .arg("--height")
            .arg(params.height.to_string())
            .arg("--title")
            .arg(DEFAULT_STAGE_WINDOW_TITLE);
        if params.always_on_top {
            cmd.arg("--always-on-top");
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        let child = cmd
            .spawn()
            .map_err(|e| format!("failed to spawn {}: {e}", stage_exe.display()))?;
        return Ok((child, "tauri_transparent".to_owned()));
    }

    if let Some(browser_exe) = resolve_browser_app_exe() {
        let profile_dir = env::temp_dir().join("yuna-live-stage-profile");
        let _ = std::fs::create_dir_all(&profile_dir);
        let mut cmd = Command::new(&browser_exe);
        cmd.arg(format!("--app={stage_url}"))
            .arg(format!("--window-size={},{}", params.width, params.height))
            .arg(format!("--user-data-dir={}", profile_dir.display()))
            .arg("--no-first-run")
            .arg("--no-default-browser-check")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        let child = cmd
            .spawn()
            .map_err(|e| format!("failed to spawn {}: {e}", browser_exe.display()))?;
        return Ok((child, "browser_app".to_owned()));
    }

    Err("neither yuna-desktop-stage.exe nor Chrome/Edge was found".to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_stage_launch_request_and_builds_loopback_url() {
        let req = StageLaunchRequest {
            mode: "3D".to_owned(),
            bg: "magenta".to_owned(),
            camera: "FULL".to_owned(),
            fps: 60,
            width: Some(120),
            height: Some(5000),
            always_on_top: Some(true),
        };
        let norm = NormalizedStageParams::from_request(&req);
        assert_eq!(norm.mode, "3d");
        assert_eq!(norm.bg, "chroma-magenta");
        assert_eq!(norm.camera, "full");
        assert_eq!(norm.fps, 60);
        assert_eq!(norm.width, 360);
        assert_eq!(norm.height, 2560);
        assert!(norm.always_on_top);
        assert_eq!(
            norm.build_url(8012),
            "http://127.0.0.1:8012/studio?output=chroma-magenta&mode=3d&camera=full&fps=60"
        );
    }

    #[test]
    fn defaults_to_ultra_light_2d_transparent_portrait() {
        let norm = NormalizedStageParams::from_request(&StageLaunchRequest::default());
        assert_eq!(norm.mode, "2d");
        assert_eq!(norm.bg, "transparent");
        assert_eq!(norm.camera, "portrait");
        assert_eq!(norm.fps, 30);
        assert!(!norm.always_on_top);
        assert_eq!(
            norm.build_url(8019),
            "http://127.0.0.1:8019/studio?output=transparent&mode=2d&camera=portrait&fps=30"
        );
    }

    #[test]
    fn status_starts_closed_and_close_is_idempotent() {
        let mgr = StageWindowManager::new(8012);
        let initial = mgr.status();
        assert!(!initial.running);
        assert_eq!(initial.backend, "none");
        let after_close = mgr.close();
        assert!(!after_close.running);
    }
}
