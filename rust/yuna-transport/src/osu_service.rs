use std::{
    env,
    fs::{self, File},
    io::Read,
    path::{Path, PathBuf},
    process::{Command as StdCommand, Stdio},
    sync::Arc,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::{process::Command, sync::Mutex};
use yuna_world::game_engine::{
    osu_beatmap::{OsuBeatmap, OsuBeatmapSummary, SAMPLE_DEMO_OSU_V14},
    osu_library::{OsuCatalogEntry, OsuCatalogSource, OsuLibraryIndex},
    osu_player::{HeadlessOsuRunner, OsuAimProfile, OsuFaultInjection, OsuSimulationReport},
    osu_queue::{
        OsuSongQueue, SongFilterConfig, SongFilterDecision, SongFilterVerdict, SongRequestItem,
        SongRequestStatus, YunaMoodSnapshot, evaluate_song_filter, parse_song_request,
    },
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

struct OsuServiceInner {
    mode: OsuSessionMode,
    play_mode: OsuPlayMode,
    game_mode_active: bool,
    guest_offline_confirmed: bool,
    viewer_requests_enabled: bool,
    auto_pick_enabled: bool,
    auto_download_enabled: bool,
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

impl Default for OsuServiceInner {
    fn default() -> Self {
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
        Self {
            mode: OsuSessionMode::Idle,
            play_mode: OsuPlayMode::Headless,
            game_mode_active: false,
            guest_offline_confirmed: false,
            viewer_requests_enabled: true,
            auto_pick_enabled: true,
            auto_download_enabled: false,
            mirror_base_url,
            data_dir,
            downloaded_sets: Vec::new(),
            loaded_beatmap: None,
            loaded_source: None,
            last_simulation: None,
            recent_brain_events: Vec::new(),
            library: OsuLibraryIndex::new_with_builtins(),
            scanned_dirs: Vec::new(),
            queue: OsuSongQueue::default(),
            filter_config: SongFilterConfig::default(),
        }
    }
}

/// Manages `.osu` beatmaps, song search, `.osz` download & extraction,
/// in-game `osu!lazer` import, TikTok viewer request queue, and deterministic
/// headless verification without ever touching OS input in `yuna-transport`.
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
        }
        for default_dir in Self::default_song_dirs(&data_dir) {
            if default_dir.is_dir() && !dirs_to_scan.contains(&default_dir) {
                dirs_to_scan.push(default_dir);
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
                total_added += lib.scan_directory(dir, 400);
            }
            (lib, total_added)
        })
        .await
        .map_err(|e| format!("library scan failed: {e}"))?;

        let mut guard = self.inner.lock().await;
        guard.library = updated_lib;
        for label in &scanned_labels {
            if !guard.scanned_dirs.contains(label) {
                guard.scanned_dirs.push(label.clone());
            }
        }
        let indexed_total = guard.library.len();
        let all_scanned = guard.scanned_dirs.clone();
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
        let cap = limit.clamp(1, 30);
        let (mut results, mirror_base) = {
            let guard = self.inner.lock().await;
            (
                guard.library.search(query, cap),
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
        let entry = guard
            .library
            .auto_pick(&recent, mood_hint)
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
        let mut guard = self.inner.lock().await;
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

        let target_mode = req.mode.unwrap_or(guard.play_mode);
        if !req.active {
            guard.game_mode_active = false;
            guard.mode = OsuSessionMode::Stopped;
        } else if target_mode == OsuPlayMode::Live {
            if !guard.guest_offline_confirmed {
                return Err(
                    "Vui lòng xác nhận chế độ Guest / Offline trên osu!lazer trước khi bật Live Play."
                        .to_owned(),
                );
            }
            guard.play_mode = OsuPlayMode::Live;
            guard.game_mode_active = true;
            guard.mode = OsuSessionMode::ArmedLive;
        } else {
            guard.play_mode = OsuPlayMode::Headless;
            guard.game_mode_active = true;
            guard.mode = OsuSessionMode::HeadlessReady;
        }

        Ok(json!({
            "active": guard.game_mode_active,
            "play_mode": guard.play_mode,
            "mode": guard.mode,
            "guest_offline_confirmed": guard.guest_offline_confirmed,
            "viewer_requests_enabled": guard.viewer_requests_enabled,
            "auto_pick_enabled": guard.auto_pick_enabled,
            "auto_download_enabled": guard.auto_download_enabled,
            "filter_config": guard.filter_config,
        }))
    }

    pub async fn play_song(&self, req: &OsuPlayRequest) -> Result<OsuPlayOutcome, String> {
        let req_mode = req.mode.unwrap_or(OsuPlayMode::Headless);
        if req_mode == OsuPlayMode::Live {
            let guard = self.inner.lock().await;
            if !guard.guest_offline_confirmed {
                return Err(
                    "Chế độ Live Play yêu cầu xác nhận Guest / Offline trên osu!lazer.".to_owned(),
                );
            }
            return Err(
                "Đang bật chế độ test headless: không tự điều khiển cửa sổ Live trong phase test."
                    .to_owned(),
            );
        }

        let (entry, request_id, beatmap) = {
            let mut guard = self.inner.lock().await;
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
                    && let Some(local_fallback) =
                        guard.library.search(&found.raw_query, 1).into_iter().next()
                {
                    resolved_entry = Some(local_fallback);
                }
            } else if req.next_in_queue.unwrap_or(false) {
                if let Some(next_item) = guard.queue.next_queued().cloned() {
                    resolved_req_id = Some(next_item.id.clone());
                    resolved_entry = next_item.matched;
                } else if guard.auto_pick_enabled {
                    let recent = guard.queue.recently_played_ids();
                    if let Some(picked) = guard.library.auto_pick(&recent, None) {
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
            } else if let Some(first_local) = guard.library.entries().first().cloned() {
                resolved_entry = Some(first_local);
            }

            let entry = resolved_entry
                .ok_or_else(|| "no playable beatmap matched request or queue".to_owned())?;
            if entry.source == OsuCatalogSource::OnlineMirror {
                let dl = entry.download_url.as_deref().unwrap_or("catboy.best");
                return Err(format!(
                    "Bài hát \"{}\" tìm thấy trên Mirror Online ({dl}) — bấm 'Tải & Nạp Game' để tải .osz về trước.",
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

            let parsed = OsuBeatmap::parse(&raw_osu).map_err(|e| e.to_string())?;
            guard.loaded_beatmap = Some(parsed.clone());
            guard.loaded_source = Some(entry.id.clone());
            guard.game_mode_active = true;
            guard.play_mode = OsuPlayMode::Headless;
            guard.mode = OsuSessionMode::HeadlessReady;
            if let Some(ref rid) = resolved_req_id {
                guard.queue.mark_active(rid);
            }
            (entry, resolved_req_id, parsed)
        };

        let fault_at = req.fault_at_ms.unwrap_or(2_000);
        let fault = parse_fault_mode(req.inject_fault.as_deref(), fault_at)?;
        let report = tokio::task::spawn_blocking(move || {
            HeadlessOsuRunner::run(&beatmap, &OsuAimProfile::default(), fault)
        })
        .await
        .map_err(|e| format!("headless gameplay task failed: {e}"))?;

        let mut guard = self.inner.lock().await;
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
        guard.game_mode_active = false;
        guard.mode = OsuSessionMode::Stopped;
    }

    pub async fn status_snapshot(&self) -> Value {
        let install_path = Self::detect_osu_install();
        let guard = self.inner.lock().await;
        let downloads_dir = guard
            .data_dir
            .join("osu_downloads")
            .to_string_lossy()
            .replace('\\', "/");
        json!({
            "mode": guard.mode,
            "play_mode": guard.play_mode,
            "game_mode_active": guard.game_mode_active,
            "osu_install_detected": install_path.is_some(),
            "osu_install_path": install_path,
            "osu_lazer_import_ready": install_path.is_some(),
            "guest_offline_confirmed": guard.guest_offline_confirmed,
            "viewer_requests_enabled": guard.viewer_requests_enabled,
            "auto_pick_enabled": guard.auto_pick_enabled,
            "auto_download_enabled": guard.auto_download_enabled,
            "filter_config": guard.filter_config,
            "downloaded_count": guard.downloaded_sets.len(),
            "downloads_dir": downloads_dir,
            "library_count": guard.library.len(),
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
