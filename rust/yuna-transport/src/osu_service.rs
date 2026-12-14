use std::{
    env,
    fs::{self, File},
    io::Read,
    path::{Path, PathBuf},
    process::{Child, Command as StdCommand, Stdio},
    sync::{
        Arc, Weak,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::{process::Command, sync::Mutex};
use tokio_util::sync::CancellationToken;
use yuna_autonomy::arbiter::{Impulse, ImpulsePriority};
use yuna_voice::tts_client::PadEmotionInput;
use yuna_world::game_engine::{
    osu_actuator::{is_f9_pressed, is_global_kill_hotkey_pressed},
    osu_beatmap::{OsuActiveMods, OsuBeatmap, OsuBeatmapSummary, SAMPLE_DEMO_OSU_V14},
    osu_input::KillSwitch as OsuKillSwitch,
    osu_library::{OsuCatalogEntry, OsuCatalogSource, OsuLibraryIndex, md5_hex},
    osu_navigator::{
        TITLE_LEAD_IN_MS, navigate_and_start_beatmap, return_to_song_select, telemetry_matches_entry,
    },
    osu_player::{
        HeadlessOsuRunner, LiveOsuPlaybackConfig, OsuAimProfile, OsuFaultInjection,
        OsuPlayOutcomeKind, OsuSimulationReport, OsuSkillProfile, OsuSkillTier,
        run_live_playback_closed_loop,
    },
    osu_preflight::{
        OsuCalibrationConfig, OsuCalibrationProbeResult, OsuPreflightReport, PreflightFixReport,
        apply_safe_lazer_config_fix, default_osu_appdata_dir, evaluate_preflight,
        run_cursor_calibration_probe,
    },
    osu_queue::{
        OsuSongQueue, SongFilterConfig, SongFilterDecision, SongFilterVerdict, SongRequestItem,
        SongRequestStatus, YunaMoodSnapshot, evaluate_song_filter, parse_song_request,
    },
    osu_state::{
        OsuScene, OsuTelemetrySource, OsuWindowState, SharedOsuTelemetry, Win32OsuWindowReader,
        parse_osu_playing_title, query_window_title,
    },
};

use crate::{
    mind_routes::{LipSyncBroadcast, MindHub},
    osu_telemetry::try_spawn_tosu_if_installed,
    stage_window::{StageLaunchRequest, StageWindowManager},
    stream_director::StreamDirector,
};

const MAX_BEATMAP_FILE_BYTES: u64 = 1_048_576;
const MIN_OSZ_BYTES: u64 = 64;
const MAX_OSZ_BYTES: u64 = 83_886_080; // 80 MiB cap for downloaded .osz archives
const MAX_RECENT_BRAIN_EVENTS: usize = 20;
const DEFAULT_MIRROR_BASE_URL: &str = "https://catboy.best";
const FALLBACK_NERINYAN_BASE_URL: &str = "https://api.nerinyan.moe";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuSessionMode {
    #[default]
    Idle,
    HeadlessReady,
    ArmedLive,
    Stopped,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuPlayMode {
    #[default]
    Headless,
    Live,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuLiveGameplayMode {
    #[default]
    AutoDjAndTakeover,
    TakeoverOnly,
}

/// Persisted 1-click Live Stream profile stored at `data/stream_profile.json`.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct StreamProfile {
    pub tiktok_username: String,
    pub skill_tier: OsuSkillTier,
    pub humanize_enabled: bool,
    pub gameplay_mode: OsuLiveGameplayMode,
    pub auto_launch_osu: bool,
    pub auto_launch_stage: bool,
    pub auto_start_tts: bool,
    pub auto_connect_tiktok: bool,
    pub viewer_requests_enabled: bool,
    pub guest_offline_confirmed: bool,
}

impl Default for StreamProfile {
    fn default() -> Self {
        Self {
            tiktok_username: String::new(),
            skill_tier: OsuSkillTier::Expert7To8Star,
            humanize_enabled: true,
            gameplay_mode: OsuLiveGameplayMode::AutoDjAndTakeover,
            auto_launch_osu: true,
            auto_launch_stage: true,
            auto_start_tts: true,
            auto_connect_tiktok: true,
            viewer_requests_enabled: true,
            guest_offline_confirmed: true,
        }
    }
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct GoLiveRequest {
    pub tiktok_username: Option<String>,
    pub skill_tier: Option<OsuSkillTier>,
    pub humanize_enabled: Option<bool>,
    pub gameplay_mode: Option<OsuLiveGameplayMode>,
    pub auto_launch_osu: Option<bool>,
    pub auto_launch_stage: Option<bool>,
    #[serde(default)]
    pub stage: StageLaunchRequest,
    pub auto_start_tts: Option<bool>,
    pub auto_connect_tiktok: Option<bool>,
    pub viewer_requests_enabled: Option<bool>,
    pub guest_offline_confirmed: Option<bool>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct StopLiveRequest {
    /// `"soft_outro"` (default F9 style: stop game, keep Stage & TTS alive for goodbye)
    /// or `"hard_stop"` (stop game + mute TTS + disconnect TikTok).
    pub mode: Option<String>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuCalibrateRequest {
    pub offset_x_px: Option<i32>,
    pub offset_y_px: Option<i32>,
    pub scale_mult: Option<f64>,
    pub audio_offset_ms: Option<i64>,
    pub run_probe: Option<bool>,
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

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuActivateRequest {
    #[serde(default)]
    pub active: bool,
    pub mode: Option<OsuPlayMode>,
    pub guest_offline_confirmed: Option<bool>,
    pub viewer_requests_enabled: Option<bool>,
    pub auto_pick_enabled: Option<bool>,
    pub auto_download_enabled: Option<bool>,
    pub mood_filter_enabled: Option<bool>,
    pub auto_accept_max_secs: Option<u64>,
    pub hesitate_min_secs: Option<u64>,
    pub busy_queue_threshold: Option<usize>,
    pub skill_tier: Option<OsuSkillTier>,
    pub humanize_enabled: Option<bool>,
    pub auto_play_enabled: Option<bool>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuLibraryScanRequest {
    pub dir: Option<String>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuQueueRequestBody {
    pub requester: Option<String>,
    pub query: String,
    pub from_chat: Option<bool>,
    pub include_online: Option<bool>,
    pub force_accept: Option<bool>,
}

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "result", rename_all = "snake_case")]
pub enum OsuEnqueueOutcome {
    Enqueued {
        item: SongRequestItem,
        decision: SongFilterDecision,
    },
    Declined {
        query: String,
        matched: Option<OsuCatalogEntry>,
        decision: SongFilterDecision,
    },
    Ignored,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuAutoPickRequest {
    pub mood_hint: Option<String>,
    pub requester: Option<String>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuPlayRequest {
    pub song_id: Option<String>,
    pub request_id: Option<String>,
    pub next_in_queue: Option<bool>,
    pub mode: Option<OsuPlayMode>,
    pub inject_fault: Option<String>,
    pub fault_at_ms: Option<u64>,
    pub record_to_memory: Option<bool>,
    pub skill_tier: Option<OsuSkillTier>,
    pub humanize: Option<bool>,
    pub auto_focus_window: Option<bool>,
    pub search_in_game: Option<bool>,
    pub start_delay_ms: Option<u64>,
    pub mood: Option<String>,
    pub social_energy: Option<f32>,
    pub background: Option<bool>,
    pub allow_mid_song_join: Option<bool>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuDownloadRequest {
    pub beatmapset_id: Option<u64>,
    pub query: Option<String>,
    pub request_id: Option<String>,
    pub import_to_game: Option<bool>,
    pub in_game_overlay_only: Option<bool>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct OsuOpenInGameRequest {
    pub beatmapset_id: Option<u64>,
    pub osz_path: Option<String>,
    pub overlay: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuInGameImportStatus {
    pub attempted: bool,
    pub imported: bool,
    pub status: String,
    pub osu_exe: Option<String>,
    pub osz_path: Option<String>,
    pub deep_link: Option<String>,
    pub command_preview: Option<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct OsuDownloadOutcome {
    pub beatmapset_id: u64,
    pub osz_path: String,
    pub extract_dir: String,
    pub extracted_maps: Vec<OsuCatalogEntry>,
    pub in_game_import: OsuInGameImportStatus,
}

#[derive(Clone, Debug, Serialize)]
pub struct OsuScanOutcome {
    pub indexed_total: usize,
    pub newly_added: usize,
    pub scanned_dirs: Vec<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct OsuPlayOutcome {
    pub played_entry: OsuCatalogEntry,
    pub request_id: Option<String>,
    pub report: OsuSimulationReport,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct TikTokBridgeStatus {
    pub running: bool,
    pub username: Option<String>,
    pub script_available: bool,
}

struct OsuServiceInner {
    mode: OsuSessionMode,
    play_mode: OsuPlayMode,
    game_mode_active: bool,
    guest_offline_confirmed: bool,
    viewer_requests_enabled: bool,
    auto_pick_enabled: bool,
    auto_download_enabled: bool,
    skill_tier: OsuSkillTier,
    humanize_enabled: bool,
    auto_play_enabled: bool,
    auto_takeover_enabled: bool,
    gameplay_mode: OsuLiveGameplayMode,
    live_stream_active: bool,
    live_playing: bool,
    current_live_song: Option<OsuCatalogEntry>,
    f9_soft_stopped: bool,
    last_outro_message: Option<String>,
    last_error: Option<String>,
    live_stop_flag: Arc<AtomicBool>,
    live_kill_switch: OsuKillSwitch,
    telemetry: SharedOsuTelemetry,
    director: Option<Arc<StreamDirector>>,
    calibration: OsuCalibrationConfig,
    stream_profile: StreamProfile,
    auto_play_generation: u64,
    f9_watcher_generation: u64,
    tiktok_bridge_username: Option<String>,
    tiktok_bridge_child: Option<Child>,
    mirror_base_url: String,
    data_dir: PathBuf,
    downloaded_sets: Vec<u64>,
    loaded_beatmap: Option<OsuBeatmap>,
    loaded_source: Option<String>,
    last_simulation: Option<OsuSimulationReport>,
    recent_brain_events: Vec<String>,
    library: OsuLibraryIndex,
    scanned_dirs: Vec<String>,
    queue: OsuSongQueue,
    filter_config: SongFilterConfig,
}

impl Drop for OsuServiceInner {
    fn drop(&mut self) {
        self.live_stop_flag.store(true, Ordering::SeqCst);
        if let Some(mut child) = self.tiktok_bridge_child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl OsuServiceInner {
    fn new_with(
        live_kill_switch: OsuKillSwitch,
        telemetry: SharedOsuTelemetry,
        director: Option<Arc<StreamDirector>>,
    ) -> Self {
        let mirror_base_url = env::var("YUNA_OSU_MIRROR_BASE_URL")
            .ok()
            .map(|s| s.trim().trim_end_matches('/').to_owned())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| DEFAULT_MIRROR_BASE_URL.to_owned());
        let data_dir = env::var("YUNA_OSU_DATA_DIR")
            .ok()
            .map(|s| s.trim().to_owned())
            .filter(|s| !s.is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("data"));
        let mut library = OsuLibraryIndex::new_with_builtins();
        let mut scanned_dirs = Vec::new();
        if env::var_os("YUNA_STUDIO_DIR").is_some()
            && let Some((cached_dirs, cached_entries)) = load_library_cache(&data_dir)
        {
            library.load_cached_entries(cached_entries);
            scanned_dirs = cached_dirs;
        }
        let calibration = OsuCalibrationConfig::load_from(&calibration_file_path(&data_dir));
        let stream_profile = load_stream_profile(&data_dir);
        Self {
            mode: OsuSessionMode::Idle,
            play_mode: OsuPlayMode::Headless,
            game_mode_active: false,
            guest_offline_confirmed: false,
            viewer_requests_enabled: stream_profile.viewer_requests_enabled,
            auto_pick_enabled: true,
            auto_download_enabled: false,
            skill_tier: stream_profile.skill_tier,
            humanize_enabled: stream_profile.humanize_enabled,
            auto_play_enabled: false,
            auto_takeover_enabled: true,
            gameplay_mode: stream_profile.gameplay_mode,
            live_stream_active: false,
            live_playing: false,
            current_live_song: None,
            f9_soft_stopped: false,
            last_outro_message: None,
            last_error: None,
            live_stop_flag: Arc::new(AtomicBool::new(false)),
            live_kill_switch,
            telemetry,
            director,
            calibration,
            stream_profile,
            auto_play_generation: 0,
            f9_watcher_generation: 0,
            tiktok_bridge_username: None,
            tiktok_bridge_child: None,
            mirror_base_url,
            data_dir,
            downloaded_sets: Vec::new(),
            loaded_beatmap: None,
            loaded_source: None,
            last_simulation: None,
            recent_brain_events: Vec::new(),
            library,
            scanned_dirs,
            queue: OsuSongQueue::default(),
            filter_config: SongFilterConfig::default(),
        }
    }
}

impl Default for OsuServiceInner {
    fn default() -> Self {
        Self::new_with(OsuKillSwitch::new(), SharedOsuTelemetry::new(), None)
    }
}

/// Manages `.osu` beatmaps, song search, `.osz` download & extraction,
/// in-game `osu!lazer` import, TikTok viewer request queue, closed-loop live gameplay,
/// Auto-Takeover, and 1-click Live Stream orchestration.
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

    pub fn with_shared_runtime(
        kill_switch: OsuKillSwitch,
        telemetry: SharedOsuTelemetry,
        director: Arc<StreamDirector>,
    ) -> Self {
        Self {
            inner: Arc::new(Mutex::new(OsuServiceInner::new_with(
                kill_switch,
                telemetry,
                Some(director),
            ))),
        }
    }

    pub async fn configure_for_test(&self, mirror_base_url: String, data_dir: PathBuf) {
        let mut guard = self.inner.lock().await;
        guard.mirror_base_url = mirror_base_url.trim().trim_end_matches('/').to_owned();
        guard.data_dir = data_dir;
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
            candidates.push(base.join("osulazer").join("current").join("osu!.exe"));
            candidates.push(base.join("osulazer").join("osu!.exe"));
            candidates.push(base.join("osu!").join("osu!.exe"));
        }
        candidates
            .into_iter()
            .find(|p| p.is_file())
            .map(|p| p.to_string_lossy().replace('\\', "/"))
    }

    pub fn default_song_dirs(data_dir: &Path) -> Vec<PathBuf> {
        let mut dirs = Vec::new();
        if let Ok(explicit) = env::var("YUNA_OSU_SONGS_DIR") {
            let trimmed = explicit.trim();
            if !trimmed.is_empty() {
                dirs.push(PathBuf::from(trimmed));
            }
        }
        if let Ok(local_app_data) = env::var("LOCALAPPDATA") {
            dirs.push(Path::new(&local_app_data).join("osu!").join("Songs"));
        }
        if let Ok(app_data) = env::var("APPDATA") {
            dirs.push(Path::new(&app_data).join("osu").join("files"));
        }
        dirs.push(data_dir.join("osu_songs"));
        dirs
    }

    pub async fn scan_library(&self, extra_dir: Option<&str>) -> Result<OsuScanOutcome, String> {
        let (existing, data_dir) = {
            let guard = self.inner.lock().await;
            (guard.library.clone(), guard.data_dir.clone())
        };

        let mut dirs_to_scan = Vec::new();
        if let Some(raw) = extra_dir.map(str::trim).filter(|s| !s.is_empty()) {
            let candidate = PathBuf::from(raw);
            if !candidate.is_dir() {
                return Err(format!("directory does not exist: {raw}"));
            }
            dirs_to_scan.push(candidate);
        } else {
            for default_dir in Self::default_song_dirs(&data_dir) {
                if default_dir.is_dir() && !dirs_to_scan.contains(&default_dir) {
                    dirs_to_scan.push(default_dir);
                }
            }
        }

        let scanned_labels: Vec<String> = dirs_to_scan
            .iter()
            .map(|p| p.to_string_lossy().replace('\\', "/"))
            .collect();

        let (updated_lib, newly_added) = tokio::task::spawn_blocking(move || {
            let mut lib = existing;
            let mut total_added = 0usize;
            for dir in &dirs_to_scan {
                total_added += lib.scan_directory(dir, 10_000);
            }
            (lib, total_added)
        })
        .await
        .map_err(|e| format!("library scan failed: {e}"))?;

        let (indexed_total, all_scanned, cache_snapshot) = {
            let mut guard = self.inner.lock().await;
            guard.library = updated_lib;
            for label in &scanned_labels {
                if !guard.scanned_dirs.contains(label) {
                    guard.scanned_dirs.push(label.clone());
                }
            }
            let local_entries: Vec<OsuCatalogEntry> = guard
                .library
                .entries()
                .iter()
                .filter(|e| e.source == OsuCatalogSource::LocalFile)
                .cloned()
                .collect();
            (
                guard.library.len(),
                guard.scanned_dirs.clone(),
                (extra_dir.is_none() && !local_entries.is_empty()).then_some((
                    guard.data_dir.clone(),
                    guard.scanned_dirs.clone(),
                    local_entries,
                )),
            )
        };
        if let Some((dir, dirs, entries)) = cache_snapshot {
            let _ = tokio::task::spawn_blocking(move || {
                save_library_cache(&dir, &dirs, &entries);
            })
            .await;
        }
        Ok(OsuScanOutcome {
            indexed_total,
            newly_added,
            scanned_dirs: all_scanned,
        })
    }

    pub async fn search_songs(
        &self,
        query: &str,
        include_online: bool,
        limit: usize,
    ) -> Vec<OsuCatalogEntry> {
        self.search_songs_filtered(query, include_online, limit, false)
            .await
    }

    pub async fn search_songs_filtered(
        &self,
        query: &str,
        include_online: bool,
        limit: usize,
        exclude_builtins: bool,
    ) -> Vec<OsuCatalogEntry> {
        let cap = limit.clamp(1, 30);
        let (mut results, mirror_base) = {
            let guard = self.inner.lock().await;
            (
                guard.library.search_filtered(query, cap, exclude_builtins),
                guard.mirror_base_url.clone(),
            )
        };

        if include_online && !query.trim().is_empty() && results.len() < cap {
            let remaining = cap.saturating_sub(results.len());
            let online_hits = Self::search_online_mirror(&mirror_base, query, remaining).await;
            for hit in online_hits {
                if !results.iter().any(|existing| existing.id == hit.id) {
                    results.push(hit);
                }
            }
        }
        results
    }

    async fn search_online_mirror(
        mirror_base_url: &str,
        query: &str,
        limit: usize,
    ) -> Vec<OsuCatalogEntry> {
        let encoded = url_encode_query(query.trim());
        let cap = limit.clamp(1, 15);
        let primary_url = format!("{mirror_base_url}/api/v2/search?q={encoded}&mode=0&limit={cap}");

        if let Some(json_val) = curl_fetch_json(&primary_url).await {
            let parsed = parse_mirror_search_results(mirror_base_url, &json_val, limit);
            if !parsed.is_empty() {
                return parsed;
            }
        }

        if mirror_base_url == DEFAULT_MIRROR_BASE_URL {
            let fallback_url =
                format!("{FALLBACK_NERINYAN_BASE_URL}/search?q={encoded}&m=0&ps={cap}");
            if let Some(json_val) = curl_fetch_json(&fallback_url).await {
                return parse_mirror_search_results(FALLBACK_NERINYAN_BASE_URL, &json_val, limit);
            }
        }
        Vec::new()
    }

    pub async fn download_beatmap(
        &self,
        req: &OsuDownloadRequest,
    ) -> Result<OsuDownloadOutcome, String> {
        let (mirror_base, data_dir, play_mode) = {
            let guard = self.inner.lock().await;
            (
                guard.mirror_base_url.clone(),
                guard.data_dir.clone(),
                guard.play_mode,
            )
        };

        let set_id = match req.beatmapset_id.filter(|id| *id > 0) {
            Some(id) => id,
            None => {
                let query = req
                    .query
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .ok_or_else(|| "cần cung cấp beatmapset_id hoặc query để tải beatmap".to_owned())?;
                let hits = Self::search_online_mirror(&mirror_base, query, 1).await;
                hits.into_iter()
                    .find_map(|entry| entry.beatmapset_id)
                    .ok_or_else(|| format!("không tìm thấy beatmap online khớp \"{query}\""))?
            }
        };

        let downloads_dir = data_dir.join("osu_downloads");
        let songs_dir = data_dir.join("osu_songs");
        let extract_dir = songs_dir.join(format!("set_{set_id}"));
        let osz_path = downloads_dir.join(format!("{set_id}.osz"));

        fs::create_dir_all(&downloads_dir)
            .map_err(|e| format!("không tạo được thư mục tải beatmap: {e}"))?;
        fs::create_dir_all(&extract_dir)
            .map_err(|e| format!("không tạo được thư mục giải nén beatmap: {e}"))?;

        let primary_dl = format!("{mirror_base}/d/{set_id}");
        let downloaded_ok = curl_download_file(&primary_dl, &osz_path).await;
        if !downloaded_ok && mirror_base == DEFAULT_MIRROR_BASE_URL {
            let fallback_dl = format!("{FALLBACK_NERINYAN_BASE_URL}/d/{set_id}");
            if !curl_download_file(&fallback_dl, &osz_path).await {
                let _ = fs::remove_file(&osz_path);
                return Err(format!("tải beatmapset {set_id} thất bại từ mirror"));
            }
        } else if !downloaded_ok {
            let _ = fs::remove_file(&osz_path);
            return Err(format!("tải beatmapset {set_id} thất bại từ {primary_dl}"));
        }

        validate_osz_zip_magic(&osz_path)?;
        verify_archive_no_zip_slip(&osz_path).await?;
        extract_osz_archive(&osz_path, &extract_dir).await?;

        let (mut lib_copy, osu_exe) = {
            let guard = self.inner.lock().await;
            (guard.library.clone(), Self::detect_osu_install())
        };
        let extract_dir_for_scan = extract_dir.clone();
        let (updated_lib, extracted_maps, first_beatmap) = tokio::task::spawn_blocking(move || {
            let _added = lib_copy.scan_directory(&extract_dir_for_scan, 64);
            let canonical_extract = fs::canonicalize(&extract_dir_for_scan)
                .unwrap_or(extract_dir_for_scan)
                .to_string_lossy()
                .replace('\\', "/");
            let mut extracted: Vec<OsuCatalogEntry> = lib_copy
                .entries()
                .iter()
                .filter(|entry| {
                    entry
                        .path
                        .as_deref()
                        .is_some_and(|p| p.starts_with(&canonical_extract))
                })
                .cloned()
                .map(|mut entry| {
                    entry.beatmapset_id = Some(set_id);
                    entry
                })
                .collect();
            extracted.sort_by(|a, b| a.cs.total_cmp(&b.cs));

            let first_parsed = extracted.first().and_then(|first| {
                first
                    .path
                    .as_deref()
                    .and_then(|p| fs::read_to_string(p).ok())
                    .and_then(|raw| OsuBeatmap::parse(&raw).ok())
            });
            (lib_copy, extracted, first_parsed)
        })
        .await
        .map_err(|e| format!("quét file .osu sau giải nén thất bại: {e}"))?;

        if extracted_maps.is_empty() {
            return Err(format!(
                "file {set_id}.osz không chứa beatmap osu!standard (.osu) hợp lệ"
            ));
        }

        let osz_str = fs::canonicalize(&osz_path)
            .unwrap_or(osz_path.clone())
            .to_string_lossy()
            .replace('\\', "/");
        let extract_str = fs::canonicalize(&extract_dir)
            .unwrap_or(extract_dir.clone())
            .to_string_lossy()
            .replace('\\', "/");

        {
            let mut guard = self.inner.lock().await;
            guard.library = updated_lib;
            if !guard.downloaded_sets.contains(&set_id) {
                guard.downloaded_sets.push(set_id);
            }
            if let Some(parsed) = first_beatmap {
                guard.loaded_beatmap = Some(parsed);
                guard.loaded_source = Some(extracted_maps[0].id.clone());
            }
            if guard.mode != OsuSessionMode::ArmedLive {
                guard.mode = OsuSessionMode::HeadlessReady;
            }
            if let Some(first_entry) = extracted_maps.first() {
                guard.queue.update_matched_for_set(
                    req.request_id.as_deref(),
                    set_id,
                    first_entry,
                );
            }
        }

        let import_requested = req.import_to_game.unwrap_or(true);
        let overlay_only = req.in_game_overlay_only.unwrap_or(false);
        let in_game_import = perform_in_game_import(
            play_mode,
            import_requested,
            overlay_only,
            Some(set_id),
            Some(&osz_str),
            osu_exe.as_deref(),
        );

        Ok(OsuDownloadOutcome {
            beatmapset_id: set_id,
            osz_path: osz_str,
            extract_dir: extract_str,
            extracted_maps,
            in_game_import,
        })
    }

    pub async fn open_in_game(
        &self,
        req: &OsuOpenInGameRequest,
    ) -> Result<OsuInGameImportStatus, String> {
        let play_mode = {
            let guard = self.inner.lock().await;
            guard.play_mode
        };
        let osu_exe = Self::detect_osu_install();
        let overlay = req.overlay.unwrap_or(req.osz_path.is_none());
        if req.beatmapset_id.is_none() && req.osz_path.as_deref().is_none_or(|s| s.trim().is_empty())
        {
            return Err("cần cung cấp beatmapset_id hoặc osz_path".to_owned());
        }
        Ok(perform_in_game_import(
            play_mode,
            true,
            overlay,
            req.beatmapset_id,
            req.osz_path.as_deref(),
            osu_exe.as_deref(),
        ))
    }

    pub async fn enqueue_request(
        &self,
        requester: &str,
        raw_text: &str,
        from_chat: bool,
        include_online: bool,
        mood: &YunaMoodSnapshot,
        force_accept: bool,
    ) -> Result<OsuEnqueueOutcome, String> {
        let (trimmed_query, auto_download) = {
            let guard = self.inner.lock().await;
            if from_chat {
                if !guard.viewer_requests_enabled {
                    return Ok(OsuEnqueueOutcome::Ignored);
                }
                let Some(parsed) = parse_song_request(raw_text) else {
                    return Ok(OsuEnqueueOutcome::Ignored);
                };
                (parsed, guard.auto_download_enabled)
            } else {
                let q = raw_text.trim().to_owned();
                if q.is_empty() {
                    return Err("song query must not be empty".to_owned());
                }
                (q, guard.auto_download_enabled)
            }
        };

        let mut matched = self
            .search_songs(&trimmed_query, include_online || auto_download, 1)
            .await
            .into_iter()
            .next();

        if auto_download
            && (matched.is_none()
                || matched
                    .as_ref()
                    .is_some_and(|m| m.source == OsuCatalogSource::OnlineMirror))
        {
            let dl_req = OsuDownloadRequest {
                beatmapset_id: matched.as_ref().and_then(|m| m.beatmapset_id),
                query: Some(trimmed_query.clone()),
                request_id: None,
                import_to_game: Some(true),
                in_game_overlay_only: Some(false),
            };
            if let Ok(outcome) = self.download_beatmap(&dl_req).await
                && let Some(first_local) = outcome.extracted_maps.into_iter().next()
            {
                matched = Some(first_local);
            }
        }

        let duration_ms = matched.as_ref().map(|m| m.duration_ms).unwrap_or(0);
        let mut guard = self.inner.lock().await;
        let pending_count = guard.queue.pending_count();
        let decision = evaluate_song_filter(
            duration_ms,
            pending_count,
            mood,
            &guard.filter_config,
            force_accept,
        );

        match decision.verdict {
            SongFilterVerdict::Declined => Ok(OsuEnqueueOutcome::Declined {
                query: trimmed_query,
                matched,
                decision,
            }),
            SongFilterVerdict::NeedsReview => {
                let item = guard.queue.enqueue_with_status(
                    requester,
                    &trimmed_query,
                    matched,
                    SongRequestStatus::PendingReview,
                    Some(decision.clone()),
                    now_unix_ms(),
                )?;
                Ok(OsuEnqueueOutcome::Enqueued { item, decision })
            }
            SongFilterVerdict::Accepted | SongFilterVerdict::AcceptedAfterConsideration => {
                let item = guard.queue.enqueue_with_status(
                    requester,
                    &trimmed_query,
                    matched,
                    SongRequestStatus::Queued,
                    Some(decision.clone()),
                    now_unix_ms(),
                )?;
                Ok(OsuEnqueueOutcome::Enqueued { item, decision })
            }
        }
    }

    pub async fn auto_pick_song(
        &self,
        mood_hint: Option<&str>,
        requester: Option<&str>,
    ) -> Result<SongRequestItem, String> {
        let mut guard = self.inner.lock().await;
        let recent = guard.queue.recently_played_ids();
        let effective_mood = mood_hint
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or("neutral");
        let (min_star, max_star, max_duration_secs) =
            mood_star_band(effective_mood, guard.skill_tier);
        let exclude_builtins =
            guard.play_mode == OsuPlayMode::Live && guard.library.has_local_entries();
        let entry = guard
            .library
            .auto_pick_for_mood_filtered(
                &recent,
                effective_mood,
                min_star,
                max_star,
                max_duration_secs,
                exclude_builtins,
            )
            .ok_or_else(|| "no beatmaps available in library".to_owned())?;
        let who = requester
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or("Yuna");
        let query = entry.title.clone();
        guard
            .queue
            .enqueue(who, &query, Some(entry), now_unix_ms())
    }

    pub async fn queue_snapshot(&self) -> Value {
        let guard = self.inner.lock().await;
        json!({
            "viewer_requests_enabled": guard.viewer_requests_enabled,
            "auto_pick_enabled": guard.auto_pick_enabled,
            "auto_download_enabled": guard.auto_download_enabled,
            "filter_config": guard.filter_config,
            "pending": guard.queue.pending_count(),
            "items": guard.queue.items(),
        })
    }

    pub async fn approve_queue_item(&self, id: &str) -> Option<SongRequestItem> {
        let mut guard = self.inner.lock().await;
        guard.queue.approve_review(id)
    }

    pub async fn skip_queue_item(&self, id: &str) -> bool {
        let mut guard = self.inner.lock().await;
        guard.queue.skip(id)
    }

    pub async fn remove_queue_item(&self, id: &str) -> bool {
        let mut guard = self.inner.lock().await;
        guard.queue.remove(id)
    }

    pub async fn activate(&self, req: &OsuActivateRequest) -> Result<Value, String> {
        self.activate_with_mind(req, None).await
    }

    pub async fn activate_with_mind(
        &self,
        req: &OsuActivateRequest,
        mind: Option<Arc<MindHub>>,
    ) -> Result<Value, String> {
        let should_auto_scan = {
            let guard = self.inner.lock().await;
            let target_mode = req.mode.unwrap_or(guard.play_mode);
            let confirmed = req
                .guest_offline_confirmed
                .unwrap_or(guard.guest_offline_confirmed);
            req.active
                && target_mode == OsuPlayMode::Live
                && confirmed
                && !guard.library.has_local_entries()
                && guard.scanned_dirs.is_empty()
        };
        if should_auto_scan {
            let _ = self.scan_library(None).await;
        }

        let mut spawn_f9_watcher: Option<(Arc<AtomicBool>, u64)> = None;
        let mut spawn_auto_play: Option<(Arc<AtomicBool>, u64, OsuPlayMode)> = None;

        let response = {
            let mut guard = self.inner.lock().await;
            guard.last_error = None;
            if let Some(vr) = req.viewer_requests_enabled {
                guard.viewer_requests_enabled = vr;
            }
            if let Some(ap) = req.auto_pick_enabled {
                guard.auto_pick_enabled = ap;
            }
            if let Some(ad) = req.auto_download_enabled {
                guard.auto_download_enabled = ad;
            }
            if let Some(mf) = req.mood_filter_enabled {
                guard.filter_config.enabled = mf;
            }
            if let Some(max_s) = req.auto_accept_max_secs {
                guard.filter_config.auto_accept_max_secs = max_s.max(30);
            }
            if let Some(min_s) = req.hesitate_min_secs {
                guard.filter_config.hesitate_min_secs =
                    min_s.max(guard.filter_config.auto_accept_max_secs);
            }
            if let Some(threshold) = req.busy_queue_threshold {
                guard.filter_config.busy_queue_threshold = threshold.max(1);
            }
            if let Some(confirmed) = req.guest_offline_confirmed {
                guard.guest_offline_confirmed = confirmed;
            }
            if let Some(tier) = req.skill_tier {
                guard.skill_tier = tier;
            }
            if let Some(humanize) = req.humanize_enabled {
                guard.humanize_enabled = humanize;
            }

            let target_mode = req.mode.unwrap_or(guard.play_mode);
            if !req.active {
                guard.live_stop_flag.store(true, Ordering::SeqCst);
                guard.auto_play_enabled = false;
                guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
                guard.f9_watcher_generation = guard.f9_watcher_generation.wrapping_add(1);
                guard.game_mode_active = false;
                guard.live_playing = false;
                guard.mode = OsuSessionMode::Stopped;
            } else if target_mode == OsuPlayMode::Live {
                if !guard.guest_offline_confirmed {
                    return Err(
                        "Vui lòng xác nhận chế độ Guest / Offline trên osu!lazer trước khi bật Live Play."
                            .to_owned(),
                    );
                }
                if req.auto_play_enabled.is_some() || !guard.game_mode_active {
                    // Cancel any prior loop/watcher via the previous stop flag, then swap in a fresh flag.
                    guard.live_stop_flag.store(true, Ordering::SeqCst);
                    guard.live_stop_flag = Arc::new(AtomicBool::new(false));
                }
                guard.play_mode = OsuPlayMode::Live;
                guard.game_mode_active = true;
                guard.f9_soft_stopped = false;
                guard.mode = OsuSessionMode::ArmedLive;
                if let Some(auto_play) = req.auto_play_enabled {
                    guard.auto_play_enabled = auto_play;
                }
                guard.f9_watcher_generation = guard.f9_watcher_generation.wrapping_add(1);
                spawn_f9_watcher = Some((
                    Arc::clone(&guard.live_stop_flag),
                    guard.f9_watcher_generation,
                ));
                if req.auto_play_enabled == Some(true) {
                    guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
                    spawn_auto_play = Some((
                        Arc::clone(&guard.live_stop_flag),
                        guard.auto_play_generation,
                        OsuPlayMode::Live,
                    ));
                } else if req.auto_play_enabled == Some(false) {
                    guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
                }
            } else {
                if req.auto_play_enabled.is_some() || !guard.game_mode_active {
                    guard.live_stop_flag.store(true, Ordering::SeqCst);
                    guard.live_stop_flag = Arc::new(AtomicBool::new(false));
                }
                guard.play_mode = OsuPlayMode::Headless;
                guard.game_mode_active = true;
                guard.f9_soft_stopped = false;
                guard.mode = OsuSessionMode::HeadlessReady;
                guard.f9_watcher_generation = guard.f9_watcher_generation.wrapping_add(1);
                if let Some(auto_play) = req.auto_play_enabled {
                    guard.auto_play_enabled = auto_play;
                }
                if req.auto_play_enabled == Some(true) {
                    guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
                    spawn_auto_play = Some((
                        Arc::clone(&guard.live_stop_flag),
                        guard.auto_play_generation,
                        OsuPlayMode::Headless,
                    ));
                } else if req.auto_play_enabled == Some(false) {
                    guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
                }
            }

            json!({
                "active": guard.game_mode_active,
                "play_mode": guard.play_mode,
                "mode": guard.mode,
                "guest_offline_confirmed": guard.guest_offline_confirmed,
                "viewer_requests_enabled": guard.viewer_requests_enabled,
                "auto_pick_enabled": guard.auto_pick_enabled,
                "auto_download_enabled": guard.auto_download_enabled,
                "skill_tier": guard.skill_tier,
                "humanize_enabled": guard.humanize_enabled,
                "auto_play_enabled": guard.auto_play_enabled,
                "live_playing": guard.live_playing,
                "f9_soft_stopped": guard.f9_soft_stopped,
                "filter_config": guard.filter_config,
            })
        };

        if let Some((stop_flag, watcher_gen)) = spawn_f9_watcher {
            self.spawn_f9_watcher(stop_flag, watcher_gen, mind.clone());
        }
        if let Some((stop_flag, loop_gen, loop_mode)) = spawn_auto_play {
            self.spawn_auto_play_loop(stop_flag, loop_gen, loop_mode, mind);
        }

        Ok(response)
    }

    fn spawn_f9_watcher(
        &self,
        stop_flag: Arc<AtomicBool>,
        watcher_gen: u64,
        mind: Option<Arc<MindHub>>,
    ) {
        let weak_inner: Weak<Mutex<OsuServiceInner>> = Arc::downgrade(&self.inner);
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_millis(80)).await;
                if stop_flag.load(Ordering::SeqCst) {
                    break;
                }
                let Some(inner_arc) = weak_inner.upgrade() else {
                    break;
                };
                let should_watch = {
                    let guard = inner_arc.lock().await;
                    guard.f9_watcher_generation == watcher_gen
                        && (guard.game_mode_active || guard.live_playing)
                };
                if !should_watch {
                    break;
                }
                if is_global_kill_hotkey_pressed() {
                    let svc = OsuSessionService { inner: inner_arc };
                    if let Some(ref hub) = mind {
                        hub.kill_switch().trigger("ctrl_shift_y_hotkey");
                    }
                    svc.stop().await;
                    break;
                }
                if is_f9_pressed() {
                    let svc = OsuSessionService { inner: inner_arc };
                    let mood = if let Some(ref hub) = mind {
                        hub.snapshot().await.mood
                    } else {
                        "neutral".to_owned()
                    };
                    let outro = svc.soft_stop_for_outro(&mood).await;
                    let spoken = outro["outro_spoken_vi"].as_str().unwrap_or("").to_owned();
                    let prompt = outro["outro_prompt"].as_str().unwrap_or("").to_owned();
                    if let Some(ref hub) = mind {
                        Self::broadcast_outro_to_mind(hub, &spoken, &prompt).await;
                    }
                    if !spoken.is_empty() {
                        svc.speak_via_director(&spoken, "osu_f9_outro").await;
                    }
                    break;
                }
            }
        });
    }

    fn spawn_auto_play_loop(
        &self,
        stop_flag: Arc<AtomicBool>,
        loop_gen: u64,
        loop_mode: OsuPlayMode,
        mind: Option<Arc<MindHub>>,
    ) {
        let weak_inner: Weak<Mutex<OsuServiceInner>> = Arc::downgrade(&self.inner);
        tokio::spawn(async move {
            loop {
                if stop_flag.load(Ordering::SeqCst) {
                    break;
                }
                if loop_mode == OsuPlayMode::Live
                    && (is_f9_pressed() || is_global_kill_hotkey_pressed())
                {
                    break;
                }
                let Some(inner_arc) = weak_inner.upgrade() else {
                    break;
                };
                let svc = OsuSessionService {
                    inner: Arc::clone(&inner_arc),
                };

                let (still_active, has_queued, can_auto_pick, live_busy, kill_active) = {
                    let guard = inner_arc.lock().await;
                    (
                        guard.auto_play_generation == loop_gen
                            && guard.auto_play_enabled
                            && guard.game_mode_active
                            && !guard.f9_soft_stopped,
                        guard.queue.next_queued().is_some(),
                        guard.auto_pick_enabled,
                        guard.live_playing,
                        guard.live_kill_switch.is_triggered(),
                    )
                };
                if !still_active || kill_active {
                    break;
                }
                if live_busy {
                    tokio::time::sleep(Duration::from_millis(200)).await;
                    continue;
                }

                let (live_mood, live_energy) = if let Some(ref hub) = mind {
                    let snap = hub.snapshot().await;
                    (snap.mood, snap.affect.drives.social_energy as f32)
                } else {
                    ("neutral".to_owned(), 0.75)
                };

                if !has_queued {
                    if !can_auto_pick {
                        if !sleep_cancellable(Duration::from_millis(2_500), &stop_flag, &weak_inner)
                            .await
                        {
                            break;
                        }
                        continue;
                    }
                    if svc
                        .auto_pick_song(Some(&live_mood), Some("Yuna"))
                        .await
                        .is_err()
                    {
                        break;
                    }
                }

                let play_req = OsuPlayRequest {
                    next_in_queue: Some(true),
                    mode: Some(loop_mode),
                    mood: Some(live_mood),
                    social_energy: Some(live_energy),
                    auto_focus_window: Some(loop_mode == OsuPlayMode::Live),
                    search_in_game: Some(loop_mode == OsuPlayMode::Live),
                    start_delay_ms: if loop_mode == OsuPlayMode::Live {
                        Some(0)
                    } else {
                        None
                    },
                    ..OsuPlayRequest::default()
                };

                match svc.play_song_with_mind(&play_req, mind.clone()).await {
                    Ok(outcome) => {
                        if stop_flag.load(Ordering::SeqCst) {
                            break;
                        }
                        if outcome.report.outcome == OsuPlayOutcomeKind::Aborted {
                            let reason = outcome.report.aborted_reason.as_deref().unwrap_or("");
                            let hard_abort = reason == "emergency_stop_hotkey_triggered"
                                || reason == "f9_emergency_stop_triggered"
                                || reason == "kill_switch_triggered"
                                || reason == "stop_flag_triggered"
                                || reason == "bancho_online_account_detected";
                            if hard_abort || loop_mode == OsuPlayMode::Headless {
                                let mut guard = inner_arc.lock().await;
                                if guard.auto_play_generation == loop_gen {
                                    guard.auto_play_enabled = false;
                                }
                                break;
                            }
                            {
                                let mut guard = inner_arc.lock().await;
                                guard.last_error = Some(
                                    "Tạm dừng vì cửa sổ osu!lazer bị mất focus — sẽ tự tiếp tục sau 3s (bấm F9 để nghỉ game)."
                                        .to_owned(),
                                );
                            }
                            if !sleep_cancellable(
                                Duration::from_millis(3_000),
                                &stop_flag,
                                &weak_inner,
                            )
                            .await
                            {
                                break;
                            }
                            continue;
                        }
                        {
                            let mut guard = inner_arc.lock().await;
                            guard.last_error = None;
                        }
                        // Return cleanly from Results/Fail back to Song Select before picking the next song.
                        if loop_mode == OsuPlayMode::Live {
                            if !sleep_cancellable(
                                Duration::from_millis(2_200),
                                &stop_flag,
                                &weak_inner,
                            )
                            .await
                            {
                                break;
                            }
                            let (telem, ks) = {
                                let guard = inner_arc.lock().await;
                                (guard.telemetry.clone(), guard.live_kill_switch.clone())
                            };
                            let sf = Arc::clone(&stop_flag);
                            let _ = tokio::task::spawn_blocking(move || {
                                let _ = return_to_song_select(Some(&telem), &sf, &ks);
                            })
                            .await;
                        }
                    }
                    Err(err) => {
                        let recoverable_focus = loop_mode == OsuPlayMode::Live
                            && !stop_flag.load(Ordering::SeqCst)
                            && (err.contains("minimized or not focused")
                                || err.contains("osu! window not found")
                                || err.contains("osu!lazer window not found")
                                || err.contains("lost focus"));
                        {
                            let mut guard = inner_arc.lock().await;
                            guard.last_error = Some(err);
                            if !recoverable_focus && guard.auto_play_generation == loop_gen {
                                guard.auto_play_enabled = false;
                            }
                        }
                        if recoverable_focus {
                            if !sleep_cancellable(
                                Duration::from_millis(3_000),
                                &stop_flag,
                                &weak_inner,
                            )
                            .await
                            {
                                break;
                            }
                            continue;
                        }
                        break;
                    }
                }

                // In Headless mode, avoid infinite busy loops in tests when queue drains.
                if loop_mode == OsuPlayMode::Headless {
                    let has_more_queued = {
                        let guard = inner_arc.lock().await;
                        guard.queue.next_queued().is_some()
                    };
                    if !has_more_queued {
                        let mut guard = inner_arc.lock().await;
                        if guard.auto_play_generation == loop_gen {
                            guard.auto_play_enabled = false;
                        }
                        break;
                    }
                }

                if !sleep_cancellable(Duration::from_millis(1_800), &stop_flag, &weak_inner).await {
                    break;
                }
            }
        });
    }

    pub async fn play_song(&self, req: &OsuPlayRequest) -> Result<OsuPlayOutcome, String> {
        self.play_song_with_mind(req, None).await
    }

    pub async fn play_song_with_mind(
        &self,
        req: &OsuPlayRequest,
        mind: Option<Arc<MindHub>>,
    ) -> Result<OsuPlayOutcome, String> {
        self.play_song_at(req, mind, None).await
    }

    async fn play_song_at(
        &self,
        req: &OsuPlayRequest,
        mind: Option<Arc<MindHub>>,
        title_transition: Option<Instant>,
    ) -> Result<OsuPlayOutcome, String> {
        let (entry, request_id, beatmap, req_mode, profile, live_ctx) = {
            let mut guard = self.inner.lock().await;
            let req_mode = req.mode.unwrap_or(guard.play_mode);
            if req_mode == OsuPlayMode::Live {
                if guard.live_kill_switch.is_triggered() {
                    return Err(
                        "KillSwitch đang kích hoạt — hãy tắt KillSwitch trước khi chơi Live."
                            .to_owned(),
                    );
                }
                if !guard.guest_offline_confirmed {
                    return Err(
                        "Chế độ Live Play yêu cầu xác nhận Guest / Offline trên osu!lazer."
                            .to_owned(),
                    );
                }
                if guard.telemetry.current().bancho_logged_in {
                    return Err(
                        "Phát hiện tài khoản Bancho Online đang đăng nhập! Hãy đăng xuất sang Guest / Offline trước khi bật Yuna Live."
                            .to_owned(),
                    );
                }
                if guard.live_playing {
                    return Err(
                        "Yuna đang chơi Live một bài khác — hãy đợi xong hoặc bấm F9 để nghỉ game."
                            .to_owned(),
                    );
                }
            }

            let effective_mood = req
                .mood
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or("neutral")
                .to_owned();
            let skill_tier = req.skill_tier.unwrap_or(guard.skill_tier);

            let mut resolved_req_id: Option<String> = None;
            let mut resolved_entry: Option<OsuCatalogEntry> = None;

            if let Some(ref rid) = req.request_id {
                let found = guard
                    .queue
                    .items()
                    .iter()
                    .find(|i| i.id == *rid)
                    .cloned()
                    .ok_or_else(|| format!("queue item '{rid}' not found"))?;
                resolved_req_id = Some(found.id.clone());
                resolved_entry = found.matched;
                if let Some(ref entry) = resolved_entry
                    && entry.source == OsuCatalogSource::OnlineMirror
                    && let Some(local_fallback) = guard
                        .library
                        .search_filtered(&found.raw_query, 1, req_mode == OsuPlayMode::Live)
                        .into_iter()
                        .next()
                {
                    resolved_entry = Some(local_fallback);
                }
            } else if req.next_in_queue.unwrap_or(false) {
                if let Some(next_item) = guard.queue.next_queued().cloned() {
                    resolved_req_id = Some(next_item.id.clone());
                    resolved_entry = next_item.matched;
                } else if guard.auto_pick_enabled {
                    let recent = guard.queue.recently_played_ids();
                    let (min_star, max_star, max_dur) =
                        mood_star_band(&effective_mood, skill_tier);
                    let exclude_builtins =
                        req_mode == OsuPlayMode::Live && guard.library.has_local_entries();
                    if let Some(picked) = guard.library.auto_pick_for_mood_filtered(
                        &recent,
                        &effective_mood,
                        min_star,
                        max_star,
                        max_dur,
                        exclude_builtins,
                    ) {
                        let q = picked.title.clone();
                        let created = guard.queue.enqueue(
                            "Yuna",
                            &q,
                            Some(picked.clone()),
                            now_unix_ms(),
                        )?;
                        resolved_req_id = Some(created.id);
                        resolved_entry = Some(picked);
                    }
                }
            } else if let Some(ref sid) = req.song_id {
                let found = guard
                    .library
                    .get_by_id(sid)
                    .cloned()
                    .ok_or_else(|| format!("song '{sid}' not found in local library"))?;
                resolved_entry = Some(found);
            } else if let Some(first_local) = guard
                .library
                .search_filtered("", 1, req_mode == OsuPlayMode::Live && guard.library.has_local_entries())
                .into_iter()
                .next()
            {
                resolved_entry = Some(first_local);
            }

            let mut entry = resolved_entry
                .ok_or_else(|| "no playable beatmap matched request or queue".to_owned())?;
            if entry.source == OsuCatalogSource::OnlineMirror {
                let dl = entry.download_url.as_deref().unwrap_or("catboy.best");
                return Err(format!(
                    "Bài hát \"{}\" tìm thấy trên Mirror Online ({dl}) — bấm 'Tải & Nạp Game' để tải .osz về trước.",
                    entry.display_name()
                ));
            }
            if req_mode == OsuPlayMode::Live && entry.source == OsuCatalogSource::BuiltinDemo {
                return Err(format!(
                    "Bài \"{}\" là bản đồ demo nội bộ không có trong osu!lazer — hãy quét thư viện osu!lazer và chọn bài thật.",
                    entry.display_name()
                ));
            }

            let raw_osu = if let Some(builtin_raw) = OsuLibraryIndex::builtin_content(&entry.id) {
                builtin_raw.to_owned()
            } else if let Some(ref path_str) = entry.path {
                fs::read_to_string(path_str)
                    .map_err(|e| format!("failed to read beatmap file '{path_str}': {e}"))?
            } else {
                return Err(format!("beatmap '{}' has no readable .osu source", entry.id));
            };

            if req_mode == OsuPlayMode::Live {
                // A pre-checksum cache must not make an ambiguous match authoritative.
                entry.md5 = Some(md5_hex(raw_osu.as_bytes()));
            }
            let parsed = OsuBeatmap::parse(&raw_osu).map_err(|e| e.to_string())?;
            let humanize = req.humanize.unwrap_or(guard.humanize_enabled);
            let social_energy = req.social_energy.unwrap_or(0.75).clamp(0.0, 1.0);
            let seed = compute_play_seed(&entry.title, now_unix_ms());
            let profile = OsuAimProfile {
                skill: OsuSkillProfile {
                    tier: skill_tier,
                    mood: effective_mood,
                    social_energy,
                    seed,
                    humanize,
                },
                ..OsuAimProfile::default()
            };

            guard.loaded_beatmap = Some(parsed.clone());
            guard.loaded_source = Some(entry.id.clone());
            guard.game_mode_active = true;
            guard.play_mode = req_mode;

            let live_ctx = if req_mode == OsuPlayMode::Live {
                guard.mode = OsuSessionMode::ArmedLive;
                guard.live_playing = true;
                guard.current_live_song = Some(entry.clone());
                guard.live_stop_flag.store(false, Ordering::SeqCst);
                guard.f9_soft_stopped = false;
                Some((
                    Arc::clone(&guard.live_stop_flag),
                    guard.live_kill_switch.clone(),
                    guard.telemetry.clone(),
                    guard.calibration.clone(),
                    guard.director.clone(),
                ))
            } else {
                guard.mode = OsuSessionMode::HeadlessReady;
                None
            };

            if let Some(ref rid) = resolved_req_id {
                guard.queue.mark_active(rid);
            }
            (entry, resolved_req_id, parsed, req_mode, profile, live_ctx)
        };

        if req_mode == OsuPlayMode::Live
            && let Some(ref hub) = mind
        {
            hub.set_focus_mode(true).await;
        }

        let report_result: Result<OsuSimulationReport, String> = if req_mode == OsuPlayMode::Live {
            let (stop_flag, kill_switch, telemetry, calibration, director) =
                live_ctx.expect("live context must be initialized for Live mode");
            let entry_for_nav = entry.clone();
            let search_in_game = req.search_in_game.unwrap_or(true);
            let auto_focus_window = req.auto_focus_window.unwrap_or(true);
            let start_delay_ms = req.start_delay_ms.unwrap_or(0);
            let allow_mid_song_join = req.allow_mid_song_join.unwrap_or(true);

            match tokio::task::spawn_blocking(move || {
                let mut fallback_start_song_ms = title_transition
                    .map_or(0, |at| at.elapsed().as_millis() as i64 - TITLE_LEAD_IN_MS);
                if search_in_game {
                    let nav = navigate_and_start_beatmap(
                        &entry_for_nav,
                        Some(&telemetry),
                        &stop_flag,
                        &kill_switch,
                    )?;
                    fallback_start_song_ms = nav.fallback_start_song_ms;
                }

                let snap = telemetry.current();
                if snap.connected && snap.source == OsuTelemetrySource::TosuWebsocket
                    && snap.scene == OsuScene::Playing && !telemetry_matches_entry(&snap, &entry_for_nav)
                {
                    return Err("Beatmap trong osu! không khớp tệp đang phát.".to_owned());
                }
                let active_mods = if snap.connected && snap.mods_bitmask != 0 {
                    OsuActiveMods::from_bitmask(snap.mods_bitmask)
                } else if snap.connected && !snap.mods_name.is_empty() {
                    OsuActiveMods::from_acronym_str(&snap.mods_name)
                } else {
                    OsuActiveMods::default()
                };

                let cfg = LiveOsuPlaybackConfig {
                    profile,
                    auto_focus_window,
                    start_delay_ms,
                    search_and_enter_title: None,
                    calibration,
                    active_mods,
                    allow_mid_song_join,
                    fallback_start_song_ms,
                };
                run_live_playback_closed_loop(
                    &beatmap,
                    &cfg,
                    Some(&telemetry),
                    &stop_flag,
                    &kill_switch,
                    |ev| {
                        if let Some(ref dir) = director {
                            dir.emit_game_event(ev.clone());
                        }
                    },
                )
            })
            .await
            {
                Ok(res) => res,
                Err(e) => Err(format!("live gameplay task failed: {e}")),
            }
        } else {
            let fault_at = req.fault_at_ms.unwrap_or(2_000);
            let fault = parse_fault_mode(req.inject_fault.as_deref(), fault_at)?;
            tokio::task::spawn_blocking(move || HeadlessOsuRunner::run(&beatmap, &profile, fault))
                .await
                .map_err(|e| format!("headless gameplay task failed: {e}"))
        };

        if req_mode == OsuPlayMode::Live
            && let Some(ref hub) = mind
        {
            hub.set_focus_mode(false).await;
        }

        let mut guard = self.inner.lock().await;
        if req_mode == OsuPlayMode::Live {
            guard.live_playing = false;
            guard.current_live_song = None;
        }
        match report_result {
            Ok(report) => {
                if let Some(ref rid) = request_id {
                    if report.completed {
                        guard.queue.mark_completed(rid);
                    } else {
                        guard.queue.skip(rid);
                    }
                }
                push_recent_prompts(&mut guard.recent_brain_events, &report.brain_prompts);
                guard.last_simulation = Some(report.clone());

                Ok(OsuPlayOutcome {
                    played_entry: entry,
                    request_id,
                    report,
                })
            }
            Err(err) => {
                if let Some(ref rid) = request_id {
                    guard.queue.skip(rid);
                }
                guard.last_error = Some(err.clone());
                Err(err)
            }
        }
    }

    /// Non-blocking wrapper for HTTP `POST /api/game/osu/play` in Live Mode so Studio UI
    /// receives an immediate acknowledgement instead of timing out during a 2-5 minute song.
    pub async fn start_live_play_background(
        &self,
        req: OsuPlayRequest,
        mind: Option<Arc<MindHub>>,
    ) -> Result<Value, String> {
        {
            let guard = self.inner.lock().await;
            if guard.live_kill_switch.is_triggered() {
                return Err(
                    "KillSwitch đang kích hoạt — hãy tắt KillSwitch trước khi chơi Live."
                        .to_owned(),
                );
            }
            if !guard.guest_offline_confirmed {
                return Err(
                    "Chế độ Live Play yêu cầu xác nhận Guest / Offline trên osu!lazer.".to_owned(),
                );
            }
            if guard.telemetry.current().bancho_logged_in {
                return Err(
                    "Phát hiện tài khoản Bancho Online đang đăng nhập! Hãy chuyển sang Guest / Offline."
                        .to_owned(),
                );
            }
            if guard.live_playing {
                return Err(
                    "Yuna đang chơi Live một bài khác — hãy đợi xong hoặc bấm F9 để nghỉ game."
                        .to_owned(),
                );
            }
        }
        let svc = OsuSessionService {
            inner: Arc::clone(&self.inner),
        };
        tokio::spawn(async move {
            if let Err(err) = svc.play_song_with_mind(&req, mind).await {
                tracing::warn!(error = %err, "background live osu! play ended with error");
            }
        });
        Ok(json!({
            "ok": true,
            "started": true,
            "async_job": true,
            "mode": "live",
        }))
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
        let fault = parse_fault_mode(req.inject_fault.as_deref(), fault_at)?;

        let report =
            tokio::task::spawn_blocking(move || HeadlessOsuRunner::run(&beatmap, &profile, fault))
                .await
                .map_err(|e| format!("headless simulation task failed: {e}"))?;

        let mut guard = self.inner.lock().await;
        push_recent_prompts(&mut guard.recent_brain_events, &report.brain_prompts);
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
        guard.game_mode_active = armed;
        if armed {
            guard.play_mode = OsuPlayMode::Live;
            guard.mode = OsuSessionMode::ArmedLive;
        } else if guard.loaded_beatmap.is_some() {
            guard.mode = OsuSessionMode::HeadlessReady;
        } else {
            guard.mode = OsuSessionMode::Stopped;
        }
    }

    pub async fn stop(&self) {
        let mut guard = self.inner.lock().await;
        // Signal local gameplay stop flag only — NEVER mutate the unified global MindHub KillSwitch.
        guard.live_stop_flag.store(true, Ordering::SeqCst);
        guard.auto_play_enabled = false;
        guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
        guard.f9_watcher_generation = guard.f9_watcher_generation.wrapping_add(1);
        guard.game_mode_active = false;
        guard.live_stream_active = false;
        guard.live_playing = false;
        guard.current_live_song = None;
        guard.mode = OsuSessionMode::Stopped;
    }

    pub async fn speak_via_director(&self, text: &str, source: &str) {
        let director = {
            let guard = self.inner.lock().await;
            guard.director.clone()
        };
        if let Some(dir) = director {
            let owned_text = text.to_owned();
            let owned_source = source.to_owned();
            tokio::spawn(async move {
                let _ = dir
                    .speak_text(
                        &owned_text,
                        PadEmotionInput {
                            pleasure: 0.65,
                            arousal: 0.45,
                            dominance: 0.2,
                        },
                        &owned_source,
                    )
                    .await;
            });
        }
    }

    /// Ensures `osu!lazer` is running, launching it from the detected install path if needed.
    pub async fn ensure_osu_lazer_running(&self) -> Result<OsuWindowState, String> {
        let existing = tokio::task::spawn_blocking(|| Win32OsuWindowReader::new().query_window())
            .await
            .map_err(|e| format!("window probe failed: {e}"))?;
        if existing.valid && existing.hwnd != 0 {
            if existing.elevated_mismatch {
                return Err(
                    "osu!lazer đang chạy bằng quyền Administrator; hãy mở lại osu!lazer ở quyền bình thường."
                        .to_owned(),
                );
            }
            let hwnd = existing.hwnd;
            let _ = tokio::task::spawn_blocking(move || {
                Win32OsuWindowReader::restore_and_focus_window(hwnd)
            })
            .await;
            return Ok(existing);
        }

        let Some(exe_path) = Self::detect_osu_install() else {
            return Err(
                "Không tìm thấy osu!lazer (osu!.exe) trên máy — hãy cài osu!lazer hoặc đặt YUNA_OSU_PATH."
                    .to_owned(),
            );
        };

        let mut cmd = StdCommand::new(&exe_path);
        if let Some(parent) = Path::new(&exe_path).parent() {
            cmd.current_dir(parent);
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        cmd.spawn()
            .map_err(|e| format!("Không mở được osu!lazer ({exe_path}): {e}"))?;

        let deadline = tokio::time::Instant::now() + Duration::from_secs(16);
        while tokio::time::Instant::now() < deadline {
            tokio::time::sleep(Duration::from_millis(450)).await;
            let win = tokio::task::spawn_blocking(|| Win32OsuWindowReader::new().query_window())
                .await
                .unwrap_or_default();
            if win.valid && win.hwnd != 0 {
                return Ok(win);
            }
        }
        Err("Đã khởi chạy osu!lazer nhưng chưa thấy cửa sổ xuất hiện sau 16 giây.".to_owned())
    }

    pub async fn preflight_report(&self) -> OsuPreflightReport {
        let (telem_snap, guest_confirmed) = {
            let guard = self.inner.lock().await;
            (guard.telemetry.current(), guard.guest_offline_confirmed)
        };
        let tosu_connected =
            telem_snap.connected && telem_snap.source == OsuTelemetrySource::TosuWebsocket;
        let tosu_bancho = tosu_connected.then_some(telem_snap.bancho_logged_in);
        let osu_exe = Self::detect_osu_install();
        tokio::task::spawn_blocking(move || {
            let win = Win32OsuWindowReader::new().query_window();
            let appdata = default_osu_appdata_dir();
            evaluate_preflight(
                true,
                osu_exe,
                appdata.as_deref(),
                &win,
                tosu_connected,
                tosu_bancho,
                guest_confirmed,
            )
        })
        .await
        .unwrap_or_else(|_| {
            evaluate_preflight(
                true,
                None,
                None,
                &OsuWindowState::default(),
                false,
                None,
                false,
            )
        })
    }

    pub async fn apply_preflight_fix(&self) -> Result<PreflightFixReport, String> {
        tokio::task::spawn_blocking(|| {
            let appdata = default_osu_appdata_dir().ok_or_else(|| {
                "Không tìm thấy thư mục cấu hình %APPDATA%\\osu (hãy mở osu!lazer ít nhất 1 lần)."
                    .to_owned()
            })?;
            let win = Win32OsuWindowReader::new().query_window();
            apply_safe_lazer_config_fix(&appdata, win.valid)
        })
        .await
        .map_err(|e| format!("preflight fix task failed: {e}"))?
    }

    pub async fn calibration_config(&self) -> OsuCalibrationConfig {
        self.inner.lock().await.calibration.clone()
    }

    pub async fn update_calibration_and_probe(
        &self,
        req: &OsuCalibrateRequest,
    ) -> Result<(OsuCalibrationConfig, Option<OsuCalibrationProbeResult>), String> {
        let (updated, data_dir) = {
            let mut guard = self.inner.lock().await;
            if let Some(x) = req.offset_x_px {
                guard.calibration.offset_x_px = x;
            }
            if let Some(y) = req.offset_y_px {
                guard.calibration.offset_y_px = y;
            }
            if let Some(s) = req.scale_mult {
                guard.calibration.scale_mult = s;
            }
            if let Some(a) = req.audio_offset_ms {
                guard.calibration.audio_offset_ms = a;
            }
            guard.calibration = guard.calibration.sanitized();
            (guard.calibration.clone(), guard.data_dir.clone())
        };

        let cal_path = calibration_file_path(&data_dir);
        let updated_to_save = updated.clone();
        let _ = tokio::task::spawn_blocking(move || updated_to_save.save_to(&cal_path)).await;

        let probe = if req.run_probe.unwrap_or(false) {
            let cal_for_probe = updated.clone();
            let res = tokio::task::spawn_blocking(move || {
                run_cursor_calibration_probe(&cal_for_probe, true)
            })
            .await
            .map_err(|e| format!("calibration probe failed: {e}"))??;
            Some(res)
        } else {
            None
        };

        Ok((updated, probe))
    }

    pub async fn get_stream_profile(&self) -> StreamProfile {
        self.inner.lock().await.stream_profile.clone()
    }

    pub async fn save_stream_profile(&self, profile: StreamProfile) -> StreamProfile {
        let data_dir = {
            let mut guard = self.inner.lock().await;
            guard.stream_profile = profile.clone();
            guard.skill_tier = profile.skill_tier;
            guard.humanize_enabled = profile.humanize_enabled;
            guard.gameplay_mode = profile.gameplay_mode;
            guard.viewer_requests_enabled = profile.viewer_requests_enabled;
            guard.data_dir.clone()
        };
        let to_save = profile.clone();
        let _ = tokio::task::spawn_blocking(move || persist_stream_profile(&data_dir, &to_save))
            .await;
        profile
    }

    /// Background watcher enabling seamless **Auto-Takeover**:
    /// whenever Yuna is Live-armed and the user manually starts ANY beatmap inside `osu!lazer`,
    /// `tosu` reports `Playing + beatmap_md5`, Yuna resolves the exact `.osu` file in O(1),
    /// and immediately takes over cursor & `Z`/`X` mid-song!
    pub fn spawn_auto_takeover_watcher(
        &self,
        mind: Arc<MindHub>,
        shutdown: CancellationToken,
    ) -> tokio::task::JoinHandle<()> {
        let weak_inner = Arc::downgrade(&self.inner);
        tokio::spawn(async move {
            let mut last_attempt_key: Option<(String, tokio::time::Instant)> = None;
            let mut title_clock = TitleClock::default();
            let mut poll_ms = 250;
            loop {
                tokio::select! {
                    _ = shutdown.cancelled() => break,
                    _ = tokio::time::sleep(Duration::from_millis(poll_ms)) => {}
                }
                let Some(inner_arc) = weak_inner.upgrade() else {
                    break;
                };

                let candidate = {
                    let guard = inner_arc.lock().await;
                    let eligible = guard.game_mode_active
                        && guard.play_mode == OsuPlayMode::Live
                        && guard.auto_takeover_enabled
                        && guard.guest_offline_confirmed
                        && !guard.live_playing
                        && !guard.f9_soft_stopped
                        && !guard.live_kill_switch.is_triggered();
                    poll_ms = 250;
                    if !eligible {
                        title_clock = TitleClock::default();
                        None
                    } else {
                        let mut snap = guard.telemetry.current();
                        if snap.bancho_logged_in || snap.paused {
                            title_clock = TitleClock::default();
                            continue;
                        }
                        let transition = if snap.connected && snap.source == OsuTelemetrySource::TosuWebsocket {
                            title_clock = TitleClock::default();
                            if snap.scene != OsuScene::Playing
                                || guard.telemetry.projected_audio_time_ms(1.0, 0).is_none()
                            {
                                continue;
                            }
                            None
                        } else {
                            // The visual monitor samples too slowly to timestamp a beat.
                            // Read only a cached HWND's title while waiting for a new song.
                            let detected = title_clock.poll();
                            if title_clock.hwnd != 0 {
                                poll_ms = 16;
                            }
                            let Some((at, (artist, title, version))) = detected else {
                                continue;
                            };
                            snap.beatmap_title = title;
                            snap.beatmap_artist = artist;
                            snap.beatmap_version = version;
                            snap.beatmap_md5.clear();
                            Some(at)
                        };
                        let key = if !snap.beatmap_md5.is_empty() {
                            snap.beatmap_md5.clone()
                        } else {
                            format!("{}::{}", snap.beatmap_title, snap.beatmap_version)
                        };
                        let recently_tried = transition.is_none() && last_attempt_key.as_ref()
                            .is_some_and(|(k, at)| k == &key && at.elapsed() < Duration::from_secs(4));
                        if recently_tried {
                            None
                        } else {
                            guard.library.resolve_live_beatmap(
                                (!snap.beatmap_md5.is_empty()).then_some(snap.beatmap_md5.as_str()),
                                Some(&snap.beatmap_title),
                                Some(&snap.beatmap_version),
                                Some(&snap.beatmap_artist),
                            ).cloned().map(|entry| (key, entry, transition))
                        }
                    }
                };

                if let Some((key, entry, transition)) = candidate {
                    last_attempt_key = Some((key, tokio::time::Instant::now()));
                    tracing::info!(
                        song = %entry.display_name(),
                        "Auto-Takeover detected manually started osu!lazer map — engaging closed-loop player"
                    );
                    let svc = OsuSessionService {
                        inner: Arc::clone(&inner_arc),
                    };
                    let mind_snap = mind.snapshot().await;
                    let req = OsuPlayRequest {
                        song_id: Some(entry.id),
                        mode: Some(OsuPlayMode::Live),
                        mood: Some(mind_snap.mood),
                        social_energy: Some(mind_snap.affect.drives.social_energy as f32),
                        auto_focus_window: Some(true),
                        search_in_game: Some(false),
                        start_delay_ms: Some(0),
                        allow_mid_song_join: Some(true),
                        ..OsuPlayRequest::default()
                    };
                    let mind_clone = Arc::clone(&mind);
                    tokio::spawn(async move {
                        if let Err(err) = svc.play_song_at(&req, Some(mind_clone), transition).await {
                            tracing::warn!(error = %err, "Auto-Takeover live run ended");
                        }
                    });
                }
            }
        })
    }

    /// One-Click Go-Live orchestrator: persists profile, checks preflight, opens `osu!lazer`,
    /// scans songs, connects `tosu`/visual fallback, launches `YUNA Live Stage`, starts TTS +
    /// StreamDirector, connects TikTok Live chat, and arms Auto-DJ + Auto-Takeover!
    #[allow(clippy::too_many_arguments)]
    pub async fn go_live(
        &self,
        req: &GoLiveRequest,
        mind: Arc<MindHub>,
        stage_window: &StageWindowManager,
        transport_url: &str,
        auth_token: Option<&str>,
    ) -> Result<Value, String> {
        if mind.kill_switch().is_triggered() {
            return Err(
                "Global KillSwitch đang bật — hãy tắt KillSwitch trước khi bấm Go-Live."
                    .to_owned(),
            );
        }

        // 1. Merge & persist StreamProfile.
        let mut profile = self.get_stream_profile().await;
        if let Some(ref u) = req.tiktok_username {
            profile.tiktok_username = u.trim().to_owned();
        }
        if let Some(tier) = req.skill_tier {
            profile.skill_tier = tier;
        }
        if let Some(h) = req.humanize_enabled {
            profile.humanize_enabled = h;
        }
        if let Some(gm) = req.gameplay_mode {
            profile.gameplay_mode = gm;
        }
        if let Some(v) = req.auto_launch_osu {
            profile.auto_launch_osu = v;
        }
        if let Some(v) = req.auto_launch_stage {
            profile.auto_launch_stage = v;
        }
        if let Some(v) = req.auto_start_tts {
            profile.auto_start_tts = v;
        }
        if let Some(v) = req.auto_connect_tiktok {
            profile.auto_connect_tiktok = v;
        }
        if let Some(v) = req.viewer_requests_enabled {
            profile.viewer_requests_enabled = v;
        }
        if let Some(v) = req.guest_offline_confirmed {
            profile.guest_offline_confirmed = v;
        }
        if !profile.guest_offline_confirmed {
            return Err(
                "Bắt buộc xác nhận chế độ Guest / Offline trên osu!lazer để bảo vệ tài khoản."
                    .to_owned(),
            );
        }
        self.save_stream_profile(profile.clone()).await;
        self.set_guest_offline_confirmed(true).await;

        let mut steps: Vec<Value> = Vec::new();

        // 2. Preflight check (hard-blocks only Bancho online login or Admin elevation mismatch).
        let preflight = self.preflight_report().await;
        let hard_blockers: Vec<String> = preflight
            .issues
            .iter()
            .filter(|i| i.severity == "blocker" && i.code != "osu_not_installed")
            .map(|i| i.message_vi.clone())
            .collect();
        if !hard_blockers.is_empty() {
            return Err(hard_blockers.join(" | "));
        }
        let warnings: Vec<String> = preflight
            .issues
            .iter()
            .filter(|i| i.severity != "blocker")
            .map(|i| i.message_vi.clone())
            .collect();
        steps.push(json!({
            "step": "preflight",
            "ok": true,
            "warnings": warnings,
        }));

        // 3. Auto-launch osu!lazer if requested and not open yet.
        let mut osu_window_ready = preflight.osu_running;
        if profile.auto_launch_osu {
            match self.ensure_osu_lazer_running().await {
                Ok(win) => {
                    osu_window_ready = win.valid;
                    steps.push(json!({ "step": "osu_lazer", "ok": true, "hwnd": win.hwnd }));
                }
                Err(err) => {
                    steps.push(json!({ "step": "osu_lazer", "ok": false, "warning": err }));
                }
            }
        }

        // 4. Auto-scan osu!lazer local beatmaps if fewer than 5 local maps are indexed.
        let local_count = {
            let guard = self.inner.lock().await;
            guard
                .library
                .entries()
                .iter()
                .filter(|e| e.source == OsuCatalogSource::LocalFile)
                .count()
        };
        if local_count < 5 {
            match self.scan_library(None).await {
                Ok(scan) => steps.push(json!({
                    "step": "library_scan",
                    "ok": true,
                    "indexed_total": scan.indexed_total,
                })),
                Err(err) => steps.push(json!({
                    "step": "library_scan",
                    "ok": false,
                    "warning": err,
                })),
            }
        }

        // 5. Try spawning `tosu` if installed & offline (VisualFallback remains active otherwise).
        let telem_now = self.inner.lock().await.telemetry.current();
        if !(telem_now.connected && telem_now.source == OsuTelemetrySource::TosuWebsocket) {
            if let Some(tosu_path) = try_spawn_tosu_if_installed() {
                steps.push(json!({ "step": "tosu", "ok": true, "spawned": tosu_path }));
            } else {
                steps.push(json!({
                    "step": "tosu",
                    "ok": true,
                    "mode": "visual_fallback",
                }));
            }
        } else {
            steps.push(json!({ "step": "tosu", "ok": true, "mode": "tosu_websocket" }));
        }

        // 6. Launch YUNA Live Stage window if enabled.
        if profile.auto_launch_stage {
            match stage_window.launch(&req.stage) {
                Ok(st) => steps.push(json!({
                    "step": "stage",
                    "ok": true,
                    "running": st.running,
                    "url": st.stage_url,
                })),
                Err(err) => steps.push(json!({
                    "step": "stage",
                    "ok": false,
                    "warning": err,
                })),
            }
        }

        // 7. Start local TTS worker & enable StreamDirector live commentary!
        if profile.auto_start_tts {
            let director = self.inner.lock().await.director.clone();
            if let Some(dir) = director {
                let (tts_ok, backend) = dir.ensure_tts_running().await;
                dir.set_live_commentary_enabled(true);
                steps.push(json!({
                    "step": "tts_director",
                    "ok": tts_ok,
                    "backend": backend,
                }));
                let greeting = match profile.gameplay_mode {
                    OsuLiveGameplayMode::AutoDjAndTakeover => {
                        "Yuna lên sóng rồi nè mọi người ơi! Bắt đầu chiến osu!lazer thôi, ai muốn request bài cứ nhắn chấm than req nha!"
                    }
                    OsuLiveGameplayMode::TakeoverOnly => {
                        "Yuna đã sẵn sàng lên sóng rồi nè! Anh mở bài nào trong osu!lazer là em tự bắt nhịp đánh liền nha!"
                    }
                };
                self.speak_via_director(greeting, "go_live_greeting").await;
            }
        }

        // 8. Connect TikTok Live chat bridge if username configured.
        if profile.auto_connect_tiktok && !profile.tiktok_username.trim().is_empty() {
            match self
                .connect_tiktok_bridge(&profile.tiktok_username, transport_url, auth_token)
                .await
            {
                Ok(tt) => steps.push(json!({
                    "step": "tiktok",
                    "ok": tt.running,
                    "username": tt.username,
                })),
                Err(err) => steps.push(json!({
                    "step": "tiktok",
                    "ok": false,
                    "warning": err,
                })),
            }
        }

        // 9. Re-focus osu!lazer right after Stage window launched so osu! holds foreground focus!
        if osu_window_ready {
            let _ = tokio::task::spawn_blocking(|| {
                let win = Win32OsuWindowReader::new().query_window();
                if win.valid && win.hwnd != 0 {
                    Win32OsuWindowReader::restore_and_focus_window(win.hwnd);
                }
            })
            .await;
        }

        // 10. Arm Live mode, Auto-Takeover, and (if AutoDjAndTakeover) Auto-DJ loop!
        let want_auto_dj =
            profile.gameplay_mode == OsuLiveGameplayMode::AutoDjAndTakeover && osu_window_ready;
        {
            let mut guard = self.inner.lock().await;
            guard.auto_takeover_enabled = true;
            guard.gameplay_mode = profile.gameplay_mode;
            guard.live_stream_active = true;
        }
        let act_req = OsuActivateRequest {
            active: true,
            mode: Some(OsuPlayMode::Live),
            guest_offline_confirmed: Some(true),
            viewer_requests_enabled: Some(profile.viewer_requests_enabled),
            auto_pick_enabled: Some(true),
            skill_tier: Some(profile.skill_tier),
            humanize_enabled: Some(profile.humanize_enabled),
            auto_play_enabled: Some(want_auto_dj),
            ..OsuActivateRequest::default()
        };
        let activate_status = self.activate_with_mind(&act_req, Some(Arc::clone(&mind))).await?;
        steps.push(json!({
            "step": "gameplay",
            "ok": true,
            "auto_dj": want_auto_dj,
            "auto_takeover": true,
        }));

        let live_status = self.live_status_snapshot(&mind, stage_window).await;
        Ok(json!({
            "ok": true,
            "is_live": true,
            "steps": steps,
            "activate_status": activate_status,
            "live_status": live_status,
        }))
    }

    pub async fn stop_live(
        &self,
        req: &StopLiveRequest,
        mind: &MindHub,
        stage_window: &StageWindowManager,
    ) -> Value {
        let mode = req
            .mode
            .as_deref()
            .unwrap_or("soft_outro")
            .trim()
            .to_ascii_lowercase();
        let director = self.inner.lock().await.director.clone();

        if mode == "hard_stop" || mode == "hard" {
            self.stop().await;
            let _ = self.disconnect_tiktok_bridge().await;
            if let Some(ref dir) = director {
                dir.set_live_commentary_enabled(false);
                dir.cancel_speech().await;
            }
            mind.set_focus_mode(false).await;
            return json!({
                "ok": true,
                "mode": "hard_stop",
                "is_live": false,
                "live_status": self.live_status_snapshot(mind, stage_window).await,
            });
        }

        // Default: graceful F9 soft-outro — stops osu! gameplay, keeps Stage & TTS alive, speaks outro!
        let mind_snap = mind.snapshot().await;
        let outro = self.soft_stop_for_outro(&mind_snap.mood).await;
        {
            self.inner.lock().await.live_stream_active = false;
        }
        mind.set_focus_mode(false).await;
        let spoken = outro["outro_spoken_vi"].as_str().unwrap_or("").to_owned();
        let prompt = outro["outro_prompt"].as_str().unwrap_or("").to_owned();
        Self::broadcast_outro_to_mind(mind, &spoken, &prompt).await;
        if !spoken.is_empty() {
            self.speak_via_director(&spoken, "stop_live_outro").await;
        }
        json!({
            "ok": true,
            "mode": "soft_outro",
            "is_live": false,
            "outro": outro,
            "live_status": self.live_status_snapshot(mind, stage_window).await,
        })
    }

    pub async fn live_status_snapshot(
        &self,
        mind: &MindHub,
        stage_window: &StageWindowManager,
    ) -> Value {
        let preflight = self.preflight_report().await;
        let stage = stage_window.status();
        let kill_switch_active = mind.kill_switch().is_triggered();

        let (
            is_live,
            gameplay_mode,
            profile,
            telemetry,
            director_opt,
            tiktok,
            live_playing,
            auto_play_enabled,
            auto_takeover_enabled,
            queue_pending,
            local_count,
            current_song,
            last_error,
            last_outro,
            calibration,
            f9_soft_stopped,
        ) = {
            let mut guard = self.inner.lock().await;
            let tiktok = refresh_tiktok_bridge_status(&mut guard);
            let local_count = guard
                .library
                .entries()
                .iter()
                .filter(|e| e.source == OsuCatalogSource::LocalFile)
                .count();
            (
                guard.live_stream_active || (guard.game_mode_active && guard.play_mode == OsuPlayMode::Live),
                guard.gameplay_mode,
                guard.stream_profile.clone(),
                guard.telemetry.current(),
                guard.director.clone(),
                tiktok,
                guard.live_playing,
                guard.auto_play_enabled,
                guard.auto_takeover_enabled,
                guard.queue.pending_count(),
                local_count,
                guard.current_live_song.clone(),
                guard.last_error.clone(),
                guard.last_outro_message.clone(),
                guard.calibration.clone(),
                guard.f9_soft_stopped,
            )
        };

        let director_status = match director_opt {
            Some(dir) => {
                let _ = dir.probe_tts_health().await;
                dir.status().await
            }
            None => crate::stream_director::StreamDirectorStatus::default(),
        };

        json!({
            "is_live": is_live,
            "gameplay_mode": gameplay_mode,
            "kill_switch_active": kill_switch_active,
            "profile": profile,
            "preflight": preflight,
            "telemetry": telemetry,
            "director": director_status,
            "stage": stage,
            "tiktok": tiktok,
            "osu": {
                "live_playing": live_playing,
                "auto_play_enabled": auto_play_enabled,
                "auto_takeover_enabled": auto_takeover_enabled,
                "f9_soft_stopped": f9_soft_stopped,
                "queue_pending": queue_pending,
                "library_local_count": local_count,
                "current_song": current_song,
                "last_error": last_error,
                "last_outro_message": last_outro,
                "calibration": calibration,
            }
        })
    }

    /// Gracefully stops osu! gameplay (`F9` soft-stop) so Yuna can chat & say goodbye
    /// while AGY ACP and TTS remain 100% live (NEVER triggers Global `KillSwitch`).
    pub async fn soft_stop_for_outro(&self, current_mood: &str) -> Value {
        let mut guard = self.inner.lock().await;
        guard.live_stop_flag.store(true, Ordering::SeqCst);
        guard.auto_play_enabled = false;
        guard.auto_play_generation = guard.auto_play_generation.wrapping_add(1);
        guard.f9_watcher_generation = guard.f9_watcher_generation.wrapping_add(1);
        guard.game_mode_active = false;
        guard.live_playing = false;
        guard.mode = OsuSessionMode::Stopped;
        guard.f9_soft_stopped = true;

        let mood_clean = {
            let trimmed = current_mood.trim();
            if trimmed.is_empty() {
                "neutral"
            } else {
                trimmed
            }
        };

        let (outro_prompt, outro_spoken_vi) = if let Some(ref rep) = guard.last_simulation {
            let song_label = format!("{} - {}", rep.beatmap.artist, rep.beatmap.title);
            let (outcome_tag, outcome_vi) = match rep.outcome {
                OsuPlayOutcomeKind::Passed => ("Pass", "pass khá gọn"),
                OsuPlayOutcomeKind::ClutchPassed => ("Clutch", "suýt fail nhưng clutch cực căng"),
                OsuPlayOutcomeKind::Failed => ("Fail", "tạch giữa chừng hơi cay nhưng vui"),
                OsuPlayOutcomeKind::Aborted => ("Stopped", "tạm dừng giữa chừng"),
            };
            let spoken = format!(
                "Mình vừa nghỉ tay sau bài {} ({}, acc {:.1}%) rồi nha mọi người. Cảm ơn mấy bạn đã request bài và cổ vũ, giờ tụi mình tám chuyện thêm xíu trước khi chào tạm biệt nhé!",
                rep.beatmap.title, outcome_vi, rep.accuracy_pct
            );
            let prompt = format!(
                "[GAME_SOFT_STOPPED_OUTRO] Host pressed F9 to stop osu! gameplay gracefully (mood={mood_clean}, last_song=\"{song_label}\", outcome={outcome_tag}, acc={:.1}%, min_hp={:.1}%). Stop talking about or picking next maps; chat warmly about the session, thank viewers and requesters, and smoothly guide toward saying goodbye while AGY ACP and TTS stay live.",
                rep.accuracy_pct, rep.min_hp_pct
            );
            (prompt, spoken)
        } else {
            let spoken = "Mình vừa tạm nghỉ tay chơi osu! rồi nha mọi người. Cảm ơn mấy bạn đã ở lại xem cùng mình, giờ tụi mình trò chuyện thêm một lát trước khi kết thúc stream nhé!".to_owned();
            let prompt = format!(
                "[GAME_SOFT_STOPPED_OUTRO] Host pressed F9 to stop osu! gameplay gracefully (mood={mood_clean}, last_song=none). Stop talking about or picking next maps; chat warmly with viewers, thank everyone for hanging out, and smoothly guide toward saying goodbye while AGY ACP and TTS stay live."
            );
            (prompt, spoken)
        };

        guard.last_outro_message = Some(outro_spoken_vi.clone());
        push_recent_prompts(&mut guard.recent_brain_events, std::slice::from_ref(&outro_prompt));

        json!({
            "ok": true,
            "soft_stopped": true,
            "kill_switch_active": false,
            "tts_and_agy_alive": true,
            "outro_prompt": outro_prompt,
            "outro_spoken_vi": outro_spoken_vi,
        })
    }

    pub(crate) async fn broadcast_outro_to_mind(
        mind: &MindHub,
        outro_spoken_vi: &str,
        outro_prompt: &str,
    ) {
        let lip_sync = build_outro_lip_sync(outro_spoken_vi);
        let _ = mind.publish_lip_sync(lip_sync);
        if !outro_prompt.trim().is_empty() {
            let impulse = Impulse::new(
                "game_soft_stopped_outro",
                "osu_soft_stop",
                ImpulsePriority::High,
                outro_prompt,
                now_unix_ms() as i64,
            );
            let _ = mind.submit_impulse(impulse).await;
        }
    }

    pub async fn tiktok_bridge_status(&self) -> TikTokBridgeStatus {
        let mut guard = self.inner.lock().await;
        refresh_tiktok_bridge_status(&mut guard)
    }

    pub async fn connect_tiktok_bridge(
        &self,
        raw_username: &str,
        transport_url: &str,
        auth_token: Option<&str>,
    ) -> Result<TikTokBridgeStatus, String> {
        let username = validate_tiktok_username(raw_username)?;
        let script_path = locate_tiktok_bridge_script().ok_or_else(|| {
            "Không tìm thấy scripts/tiktok_chat_bridge.py để kết nối chat TikTok Live.".to_owned()
        })?;
        let python_bin = env::var("YUNA_PYTHON_EXE")
            .ok()
            .map(|s| s.trim().to_owned())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| "python".to_owned());

        let mut guard = self.inner.lock().await;
        terminate_tiktok_bridge(&mut guard);

        let mut cmd = StdCommand::new(&python_bin);
        cmd.arg(&script_path)
            .arg("--username")
            .arg(&username)
            .arg("--transport")
            .arg(transport_url);
        if let Some(tok) = auth_token.map(str::trim).filter(|s| !s.is_empty()) {
            cmd.arg("--token").arg(tok);
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());

        let child = cmd.spawn().map_err(|e| {
            format!(
                "Không khởi chạy được TikTok chat bridge ({python_bin} {}): {e}",
                script_path.display()
            )
        })?;

        guard.tiktok_bridge_username = Some(username);
        guard.tiktok_bridge_child = Some(child);
        Ok(refresh_tiktok_bridge_status(&mut guard))
    }

    pub async fn disconnect_tiktok_bridge(&self) -> TikTokBridgeStatus {
        let mut guard = self.inner.lock().await;
        terminate_tiktok_bridge(&mut guard);
        guard.tiktok_bridge_username = None;
        TikTokBridgeStatus {
            running: false,
            username: None,
            script_available: locate_tiktok_bridge_script().is_some(),
        }
    }

    pub async fn status_snapshot(&self) -> Value {
        let install_path = Self::detect_osu_install();
        let mut guard = self.inner.lock().await;
        let tiktok_bridge = refresh_tiktok_bridge_status(&mut guard);
        let downloads_dir = guard
            .data_dir
            .join("osu_downloads")
            .to_string_lossy()
            .replace('\\', "/");
        let telemetry = guard.telemetry.current();
        let local_count = guard
            .library
            .entries()
            .iter()
            .filter(|e| e.source == OsuCatalogSource::LocalFile)
            .count();
        json!({
            "mode": guard.mode,
            "play_mode": guard.play_mode,
            "gameplay_mode": guard.gameplay_mode,
            "live_stream_active": guard.live_stream_active,
            "game_mode_active": guard.game_mode_active,
            "osu_install_detected": install_path.is_some(),
            "osu_install_path": install_path,
            "osu_lazer_import_ready": install_path.is_some(),
            "guest_offline_confirmed": guard.guest_offline_confirmed,
            "viewer_requests_enabled": guard.viewer_requests_enabled,
            "auto_pick_enabled": guard.auto_pick_enabled,
            "auto_download_enabled": guard.auto_download_enabled,
            "auto_takeover_enabled": guard.auto_takeover_enabled,
            "skill_tier": guard.skill_tier,
            "humanize_enabled": guard.humanize_enabled,
            "auto_play_enabled": guard.auto_play_enabled,
            "live_playing": guard.live_playing,
            "current_live_song": guard.current_live_song,
            "f9_soft_stopped": guard.f9_soft_stopped,
            "last_outro_message": guard.last_outro_message,
            "last_error": guard.last_error,
            "tiktok_bridge": tiktok_bridge,
            "telemetry": telemetry,
            "calibration": guard.calibration,
            "filter_config": guard.filter_config,
            "downloaded_count": guard.downloaded_sets.len(),
            "downloads_dir": downloads_dir,
            "library_count": guard.library.len(),
            "library_local_count": local_count,
            "scanned_dirs": guard.scanned_dirs,
            "queue_pending": guard.queue.pending_count(),
            "queue": guard.queue.items(),
            "loaded_source": guard.loaded_source,
            "loaded_beatmap": guard.loaded_beatmap.as_ref().map(OsuBeatmap::summary),
            "last_simulation": guard.last_simulation,
            "recent_brain_events": guard.recent_brain_events,
        })
    }
}

/// Bracket the title change between consecutive samples. A title first seen
/// halfway through a song cannot establish its clock without tosu.
#[derive(Default)]
struct TitleClock {
    hwnd: u64,
    last_idle: Option<Instant>,
}

impl TitleClock {
    fn poll(&mut self) -> Option<(Instant, (String, String, String))> {
        if self.hwnd == 0 {
            let window = Win32OsuWindowReader::new().query_window();
            if !window.valid || window.minimized {
                return None;
            }
            self.hwnd = window.hwnd;
        }
        let Some(title) = query_window_title(self.hwnd) else {
            *self = Self::default();
            return None;
        };
        self.observe(&title, Instant::now())
    }

    fn observe(&mut self, title: &str, now: Instant) -> Option<(Instant, (String, String, String))> {
        let Some(map) = parse_osu_playing_title(title) else {
            self.last_idle = Some(now);
            return None;
        };
        let before = self.last_idle.take()?;
        let gap = now.duration_since(before);
        (gap <= Duration::from_millis(100)).then_some((before + gap / 2, map))
    }
}

#[cfg(test)]
#[test]
fn title_clock_brackets_a_new_map_and_never_restarts_an_active_song() {
    let mut clock = TitleClock::default();
    let start = Instant::now();
    let playing = "osu! - A - B [Hard]";
    assert!(clock.observe(playing, start).is_none());
    assert!(clock.observe("osu!", start).is_none());
    let (anchor, (_, title, version)) = clock.observe(playing, start + Duration::from_millis(16)).unwrap();
    assert_eq!(anchor, start + Duration::from_millis(8));
    assert_eq!((title.as_str(), version.as_str()), ("B", "Hard"));
    assert!(clock.observe(playing, start + Duration::from_secs(1)).is_none());
    clock.observe("osu!", start + Duration::from_secs(2));
    assert!(clock.observe(playing, start + Duration::from_secs(3)).is_none());
}

fn calibration_file_path(data_dir: &Path) -> PathBuf {
    data_dir.join("osu_calibration.json")
}

fn stream_profile_path(data_dir: &Path) -> PathBuf {
    data_dir.join("stream_profile.json")
}

fn load_stream_profile(data_dir: &Path) -> StreamProfile {
    fs::read_to_string(stream_profile_path(data_dir))
        .ok()
        .and_then(|raw| serde_json::from_str::<StreamProfile>(&raw).ok())
        .unwrap_or_default()
}

fn persist_stream_profile(data_dir: &Path, profile: &StreamProfile) {
    let _ = fs::create_dir_all(data_dir);
    if let Ok(raw) = serde_json::to_string_pretty(profile) {
        let tmp = data_dir.join("stream_profile.json.tmp");
        let dest = stream_profile_path(data_dir);
        if fs::write(&tmp, raw).is_ok() {
            let _ = fs::rename(&tmp, &dest).or_else(|_| fs::copy(&tmp, &dest).map(|_| ()));
            let _ = fs::remove_file(&tmp);
        }
    }
}

#[derive(Serialize, Deserialize)]
struct OsuLibraryCacheFile {
    scanned_dirs: Vec<String>,
    entries: Vec<OsuCatalogEntry>,
}

fn library_cache_path(data_dir: &Path) -> PathBuf {
    data_dir.join("osu_library_cache.json")
}

fn load_library_cache(data_dir: &Path) -> Option<(Vec<String>, Vec<OsuCatalogEntry>)> {
    let raw = fs::read_to_string(library_cache_path(data_dir)).ok()?;
    let parsed: OsuLibraryCacheFile = serde_json::from_str(&raw).ok()?;
    if parsed.entries.is_empty() {
        return None;
    }
    Some((parsed.scanned_dirs, parsed.entries))
}

fn save_library_cache(data_dir: &Path, scanned_dirs: &[String], entries: &[OsuCatalogEntry]) {
    let _ = fs::create_dir_all(data_dir);
    let payload = OsuLibraryCacheFile {
        scanned_dirs: scanned_dirs.to_vec(),
        entries: entries.to_vec(),
    };
    if let Ok(json_bytes) = serde_json::to_vec(&payload) {
        let tmp = data_dir.join("osu_library_cache.json.tmp");
        let dest = library_cache_path(data_dir);
        if fs::write(&tmp, json_bytes).is_ok() {
            let _ = fs::rename(&tmp, &dest).or_else(|_| fs::copy(&tmp, &dest).map(|_| ()));
            let _ = fs::remove_file(&tmp);
        }
    }
}

pub fn mood_star_band(mood: &str, tier: OsuSkillTier) -> (f32, f32, Option<u64>) {
    let normalized = mood.trim().to_ascii_lowercase();
    let (mut min_star, mut max_star, max_duration_secs) = match normalized.as_str() {
        "focused" => (6.5_f32, 8.2_f32, None),
        "happy" | "teasing" | "energetic" => (5.0_f32, 7.8_f32, None),
        "curious" => (4.5_f32, 8.0_f32, None),
        "sleepy" | "chill" => (1.0_f32, 4.5_f32, Some(300)),
        _ => (4.0_f32, 7.5_f32, None),
    };
    match tier {
        OsuSkillTier::Casual5Star => {
            max_star = max_star.min(5.5);
            min_star = min_star.min((max_star - 1.5).max(1.0));
        }
        OsuSkillTier::Expert7To8Star => {}
        OsuSkillTier::Challenge8Plus => {
            min_star = 7.5;
            max_star = 9.5;
        }
    }
    (min_star, max_star, max_duration_secs)
}

fn compute_play_seed(title: &str, now_ms: u64) -> u64 {
    let mut hash = 0xcbf2_9ce4_8422_2325_u64 ^ now_ms;
    for byte in title.as_bytes() {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
    }
    if hash == 0 { 1 } else { hash }
}

async fn sleep_cancellable(
    total: Duration,
    stop_flag: &AtomicBool,
    weak_inner: &Weak<Mutex<OsuServiceInner>>,
) -> bool {
    let step = Duration::from_millis(100);
    let mut elapsed = Duration::ZERO;
    while elapsed < total {
        if stop_flag.load(Ordering::SeqCst) || weak_inner.strong_count() == 0 {
            return false;
        }
        let chunk = (total - elapsed).min(step);
        tokio::time::sleep(chunk).await;
        elapsed += chunk;
    }
    !stop_flag.load(Ordering::SeqCst) && weak_inner.strong_count() > 0
}

fn build_outro_lip_sync(spoken_text: &str) -> LipSyncBroadcast {
    const FRAME_MS: u32 = 20;
    let mut frames = Vec::new();
    for word in spoken_text.split_whitespace() {
        let word_len = word.chars().count().clamp(1, 8);
        let active_frames = (word_len.div_ceil(2) + 1).clamp(2, 5);
        for idx in 0..active_frames {
            let phase = (idx as f32 + 1.0) / (active_frames as f32 + 1.0);
            let env = (phase * std::f32::consts::PI).sin().clamp(0.18, 0.85);
            frames.push((env * 0.78).clamp(0.0, 1.0));
        }
        let ends_sentence = word.ends_with(['.', '!', '?', '…']);
        let pause_frames = if ends_sentence { 4 } else { 1 };
        frames.extend(std::iter::repeat_n(0.05, pause_frames));
        if frames.len() >= 220 {
            break;
        }
    }
    if frames.is_empty() {
        frames.extend([0.25, 0.55, 0.72, 0.48, 0.22, 0.05]);
    }
    frames.truncate(220);
    let duration_ms = frames.len() as u64 * u64::from(FRAME_MS);
    LipSyncBroadcast {
        frames,
        frame_ms: FRAME_MS,
        duration_ms,
        source: "osu_soft_stop_outro".to_owned(),
    }
}

pub fn validate_tiktok_username(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    let stripped = trimmed.strip_prefix('@').unwrap_or(trimmed);
    if stripped.is_empty() || stripped.len() > 48 {
        return Err(
            "Tên kênh TikTok không hợp lệ (cần 1–48 ký tự gồm chữ, số, '_' hoặc '.').".to_owned(),
        );
    }
    if !stripped
        .chars()
        .all(|ch| ch.is_ascii_alphanumeric() || ch == '_' || ch == '.')
    {
        return Err(
            "Tên kênh TikTok chỉ được chứa chữ không dấu, số, '_' hoặc '.'.".to_owned(),
        );
    }
    Ok(stripped.to_owned())
}

pub fn locate_tiktok_bridge_script() -> Option<PathBuf> {
    if let Some(explicit) = env::var_os("YUNA_TIKTOK_BRIDGE_SCRIPT") {
        let candidate = PathBuf::from(explicit);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    if let Ok(cwd) = env::current_dir() {
        let mut cursor = Some(cwd.as_path());
        for _ in 0..4 {
            let Some(dir) = cursor else { break };
            let candidate = dir.join("scripts").join("tiktok_chat_bridge.py");
            if candidate.is_file() {
                return Some(candidate);
            }
            cursor = dir.parent();
        }
    }
    if let Ok(exe) = env::current_exe() {
        let mut cursor = exe.parent();
        for _ in 0..5 {
            let Some(dir) = cursor else { break };
            let candidate = dir.join("scripts").join("tiktok_chat_bridge.py");
            if candidate.is_file() {
                return Some(candidate);
            }
            cursor = dir.parent();
        }
    }
    None
}

fn terminate_tiktok_bridge(inner: &mut OsuServiceInner) {
    if let Some(mut child) = inner.tiktok_bridge_child.take() {
        let _ = child.kill();
        let _ = child.wait();
    }
}

fn refresh_tiktok_bridge_status(inner: &mut OsuServiceInner) -> TikTokBridgeStatus {
    let script_available = locate_tiktok_bridge_script().is_some();
    let running = if let Some(child) = inner.tiktok_bridge_child.as_mut() {
        match child.try_wait() {
            Ok(None) => true,
            Ok(Some(_)) | Err(_) => {
                inner.tiktok_bridge_child = None;
                false
            }
        }
    } else {
        false
    };
    TikTokBridgeStatus {
        running,
        username: if running {
            inner.tiktok_bridge_username.clone()
        } else {
            None
        },
        script_available,
    }
}

async fn curl_fetch_json(url: &str) -> Option<Value> {
    let curl_bin = if cfg!(windows) { "curl.exe" } else { "curl" };
    let Ok(Ok(output)) = tokio::time::timeout(
        Duration::from_secs(5),
        Command::new(curl_bin)
            .args([
                "--noproxy",
                "127.0.0.1,localhost",
                "--location",
                "--silent",
                "--fail",
                "--max-time",
                "4",
                "-A",
                "YunaVTuberStudio/0.1",
                "--",
                url,
            ])
            .output(),
    )
    .await
    else {
        return None;
    };
    if !output.status.success() {
        return None;
    }
    serde_json::from_slice::<Value>(&output.stdout).ok()
}

async fn curl_download_file(url: &str, dest_path: &Path) -> bool {
    let curl_bin = if cfg!(windows) { "curl.exe" } else { "curl" };
    let dest_str = dest_path.to_string_lossy().into_owned();
    let Ok(Ok(output)) = tokio::time::timeout(
        Duration::from_secs(38),
        Command::new(curl_bin)
            .args([
                "--noproxy",
                "127.0.0.1,localhost",
                "--location",
                "--silent",
                "--fail",
                "--max-time",
                "35",
                "--max-filesize",
                "83886080",
                "-A",
                "YunaVTuberStudio/0.1",
                "-o",
                &dest_str,
                "--",
                url,
            ])
            .output(),
    )
    .await
    else {
        return false;
    };
    output.status.success()
}

fn validate_osz_zip_magic(osz_path: &Path) -> Result<(), String> {
    let meta = fs::metadata(osz_path).map_err(|e| format!("không đọc được file .osz: {e}"))?;
    if !meta.is_file() || meta.len() < MIN_OSZ_BYTES || meta.len() > MAX_OSZ_BYTES {
        return Err(format!("kích thước file .osz không hợp lệ ({} bytes)", meta.len()));
    }
    let mut file = File::open(osz_path).map_err(|e| format!("không mở được file .osz: {e}"))?;
    let mut magic = [0u8; 4];
    file.read_exact(&mut magic)
        .map_err(|e| format!("file .osz quá ngắn: {e}"))?;
    if magic != [0x50, 0x4B, 0x03, 0x04] {
        return Err("file tải về không đúng định dạng ZIP/.osz".to_owned());
    }
    Ok(())
}

async fn verify_archive_no_zip_slip(osz_path: &Path) -> Result<(), String> {
    let tar_bin = if cfg!(windows) { "tar.exe" } else { "tar" };
    let osz_str = osz_path.to_string_lossy().into_owned();
    let output = tokio::time::timeout(
        Duration::from_secs(10),
        Command::new(tar_bin).args(["-tf", &osz_str]).output(),
    )
    .await
    .map_err(|_| "kiểm tra file .osz bị timeout".to_owned())?
    .map_err(|e| format!("không chạy được tar để kiểm tra .osz: {e}"))?;

    if !output.status.success() {
        return Err(format!(
            "tar không đọc được danh sách file .osz: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        ));
    }

    let listing = String::from_utf8_lossy(&output.stdout);
    let mut file_count = 0usize;
    for raw_entry in listing.lines() {
        let entry = raw_entry.trim();
        if entry.is_empty() {
            continue;
        }
        file_count += 1;
        if entry.starts_with('/')
            || entry.starts_with('\\')
            || entry.contains(':')
            || entry
                .split(['/', '\\'])
                .any(|segment| segment == "..")
        {
            return Err(format!("phát hiện đường dẫn không an toàn trong .osz: {entry}"));
        }
    }
    if file_count == 0 {
        return Err("file .osz rỗng".to_owned());
    }
    Ok(())
}

async fn extract_osz_archive(osz_path: &Path, extract_dir: &Path) -> Result<(), String> {
    let tar_bin = if cfg!(windows) { "tar.exe" } else { "tar" };
    let osz_str = osz_path.to_string_lossy().into_owned();
    let dir_str = extract_dir.to_string_lossy().into_owned();
    let output = tokio::time::timeout(
        Duration::from_secs(20),
        Command::new(tar_bin)
            .args(["-xf", &osz_str, "-C", &dir_str])
            .output(),
    )
    .await
    .map_err(|_| "giải nén .osz bị timeout".to_owned())?
    .map_err(|e| format!("không chạy được tar giải nén .osz: {e}"))?;

    if !output.status.success() {
        return Err(format!(
            "giải nén .osz thất bại: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        ));
    }
    Ok(())
}

fn perform_in_game_import(
    play_mode: OsuPlayMode,
    import_requested: bool,
    overlay_only: bool,
    set_id: Option<u64>,
    osz_path: Option<&str>,
    osu_exe: Option<&str>,
) -> OsuInGameImportStatus {
    let deep_link = set_id.map(|id| format!("osu://s/{id}"));
    let osz_owned = osz_path.map(str::to_owned);
    let exe_owned = osu_exe.map(str::to_owned);
    let target_arg = if overlay_only {
        deep_link.clone()
    } else {
        osz_owned.clone().or_else(|| deep_link.clone())
    };
    let preview = exe_owned
        .as_deref()
        .zip(target_arg.as_deref())
        .map(|(exe, arg)| format!("\"{exe}\" \"{arg}\""));

    if !import_requested {
        return OsuInGameImportStatus {
            attempted: false,
            imported: false,
            status: "skipped".to_owned(),
            osu_exe: exe_owned,
            osz_path: osz_owned,
            deep_link,
            command_preview: preview,
        };
    }

    if play_mode == OsuPlayMode::Headless {
        return OsuInGameImportStatus {
            attempted: false,
            imported: false,
            status: "headless_dry_run".to_owned(),
            osu_exe: exe_owned,
            osz_path: osz_owned,
            deep_link,
            command_preview: preview,
        };
    }

    let (Some(exe), Some(arg)) = (exe_owned.as_deref(), target_arg.as_deref()) else {
        return OsuInGameImportStatus {
            attempted: true,
            imported: false,
            status: "osu_not_found".to_owned(),
            osu_exe: exe_owned,
            osz_path: osz_owned,
            deep_link,
            command_preview: preview,
        };
    };

    match StdCommand::new(exe)
        .arg(arg)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(_child) => OsuInGameImportStatus {
            attempted: true,
            imported: true,
            status: if overlay_only {
                "opened_in_game_overlay".to_owned()
            } else {
                "imported_in_game".to_owned()
            },
            osu_exe: exe_owned,
            osz_path: osz_owned,
            deep_link,
            command_preview: preview,
        },
        Err(_err) => OsuInGameImportStatus {
            attempted: true,
            imported: false,
            status: "spawn_failed".to_owned(),
            osu_exe: exe_owned,
            osz_path: osz_owned,
            deep_link,
            command_preview: preview,
        },
    }
}

fn parse_fault_mode(raw: Option<&str>, fault_at: u64) -> Result<OsuFaultInjection, String> {
    match raw
        .map(str::trim)
        .map(str::to_ascii_lowercase)
        .as_deref()
    {
        None | Some("") | Some("none") => Ok(OsuFaultInjection::None),
        Some("unfocus") => Ok(OsuFaultInjection::UnfocusAtMs(fault_at)),
        Some("kill_switch") => Ok(OsuFaultInjection::KillSwitchAtMs(fault_at)),
        Some("stale_frame") => Ok(OsuFaultInjection::StaleFrameAtMs(fault_at)),
        Some("emergency_stop") => Ok(OsuFaultInjection::EmergencyStopAtMs(fault_at)),
        Some(other) => Err(format!("unsupported fault injection mode '{other}'")),
    }
}

fn push_recent_prompts(target: &mut Vec<String>, prompts: &[String]) {
    for prompt in prompts {
        target.push(prompt.clone());
    }
    if target.len() > MAX_RECENT_BRAIN_EVENTS {
        let excess = target.len() - MAX_RECENT_BRAIN_EVENTS;
        target.drain(..excess);
    }
}

fn parse_mirror_search_results(
    mirror_base_url: &str,
    val: &Value,
    limit: usize,
) -> Vec<OsuCatalogEntry> {
    let Some(arr) = val.as_array() else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for set in arr.iter().take(limit.clamp(1, 20)) {
        let set_id = set.get("id").and_then(Value::as_u64);
        let artist = set
            .get("artist")
            .and_then(Value::as_str)
            .unwrap_or("Unknown")
            .to_owned();
        let title = set
            .get("title")
            .and_then(Value::as_str)
            .unwrap_or("Untitled")
            .to_owned();
        let creator = set
            .get("creator")
            .and_then(Value::as_str)
            .unwrap_or("Unknown")
            .to_owned();
        let beatmaps = set.get("beatmaps").and_then(Value::as_array);
        let std_diff = beatmaps.and_then(|list| {
            list.iter()
                .find(|bm| bm.get("mode_int").and_then(Value::as_u64).unwrap_or(0) == 0)
                .or_else(|| list.first())
        });
        let version = std_diff
            .and_then(|d| d.get("version").and_then(Value::as_str))
            .unwrap_or("Standard")
            .to_owned();
        let cs = std_diff
            .and_then(|d| d.get("cs").and_then(Value::as_f64))
            .unwrap_or(4.0);
        let ar = std_diff
            .and_then(|d| d.get("ar").and_then(Value::as_f64))
            .unwrap_or(8.5);
        let od = std_diff
            .and_then(|d| d.get("accuracy").and_then(Value::as_f64))
            .unwrap_or(7.0);
        let hp = std_diff
            .and_then(|d| d.get("drain").and_then(Value::as_f64))
            .unwrap_or(5.0);
        let total_sec = std_diff
            .and_then(|d| d.get("total_length").and_then(Value::as_u64))
            .unwrap_or(120);
        let star_rating = std_diff
            .and_then(|d| d.get("difficulty_rating").and_then(Value::as_f64))
            .map(|v| v as f32);

        let id = format!(
            "catboy:{}",
            set_id.map_or_else(|| format!("title:{title}"), |n| n.to_string())
        );
        let download_url = set_id.map(|sid| format!("{mirror_base_url}/d/{sid}"));

        out.push(OsuCatalogEntry {
            id,
            title,
            artist,
            creator,
            version,
            source: OsuCatalogSource::OnlineMirror,
            path: None,
            beatmapset_id: set_id,
            download_url,
            md5: None,
            cs,
            ar,
            od,
            hp,
            duration_ms: total_sec.saturating_mul(1000),
            total_objects: 0,
            circles: 0,
            sliders: 0,
            spinners: 0,
            star_rating,
            tags: vec!["online_mirror".to_owned()],
        });
    }
    out
}

fn url_encode_query(input: &str) -> String {
    let mut out = String::with_capacity(input.len() * 2);
    for b in input.as_bytes() {
        match *b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(*b as char);
            }
            b' ' => out.push_str("%20"),
            other => {
                use std::fmt::Write;
                let _ = write!(out, "%{other:02X}");
            }
        }
    }
    out
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}
