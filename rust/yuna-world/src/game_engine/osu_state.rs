use std::collections::VecDeque;
use std::sync::{Arc, RwLock};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

/// Coarse osu! scene classification used by the gameplay loop and event summarizer.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuScene {
    Menu,
    SongSelect,
    Playing,
    Paused,
    Results,
    Fail,
    #[default]
    Unknown,
}

/// Active closed-loop synchronization source for real `osu!lazer` playback.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuTelemetrySource {
    #[default]
    None,
    TosuWebsocket,
    VisualFallback,
}

/// Real-time telemetry snapshot populated by `tosu` WebSocket v2 or pure-Rust Win32 visual fallback.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct OsuLiveTelemetrySnapshot {
    pub source: OsuTelemetrySource,
    pub connected: bool,
    pub scene: OsuScene,
    pub paused: bool,
    /// Current song audio clock in milliseconds (may be negative during lead-in/countdown).
    pub audio_time_ms: i64,
    pub first_object_ms: i64,
    pub full_duration_ms: i64,
    pub updated_at_epoch_ms: u64,
    /// Active mod acronyms, e.g. `"NM"`, `"HR"`, `"DT"`, `"HDDT"`.
    pub mods_name: String,
    /// osu! standard mod bitmask (`EZ=2`, `HR=16`, `DT=64`, `HT=256`, `NC=512`).
    pub mods_bitmask: u32,
    pub beatmap_md5: String,
    pub beatmap_id: i64,
    pub beatmapset_id: i64,
    pub beatmap_title: String,
    pub beatmap_artist: String,
    pub beatmap_version: String,
    pub combo: u32,
    pub max_combo: u32,
    pub hits_300: u32,
    pub hits_100: u32,
    pub hits_50: u32,
    pub misses: u32,
    pub score: u64,
    pub accuracy_pct: f32,
    pub hp_pct: f32,
    /// True whenever an online Bancho account session is detected.
    pub bancho_logged_in: bool,
    pub profile_name: String,
}

#[derive(Clone, Debug, Default)]
struct TimedOsuTelemetry {
    snapshot: OsuLiveTelemetrySnapshot,
    received_at: Option<Instant>,
}

/// Lock-light shared live telemetry handle updated by the async `tosu` / visual monitor
/// and read at 500 Hz by the closed-loop osu! gameplay scheduler and navigator.
#[derive(Clone, Debug, Default)]
pub struct SharedOsuTelemetry {
    inner: Arc<RwLock<TimedOsuTelemetry>>,
}

impl SharedOsuTelemetry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn update(&self, mut snapshot: OsuLiveTelemetrySnapshot) {
        if snapshot.updated_at_epoch_ms == 0 {
            snapshot.updated_at_epoch_ms = now_unix_ms();
        }
        if let Ok(mut guard) = self.inner.write() {
            guard.snapshot = snapshot;
            guard.received_at = Some(Instant::now());
        }
    }

    pub fn mark_disconnected(&self, source: OsuTelemetrySource) {
        if let Ok(mut guard) = self.inner.write()
            && guard.snapshot.source == source
        {
            guard.snapshot.connected = false;
            guard.snapshot.updated_at_epoch_ms = now_unix_ms();
        }
    }

    pub fn snapshot(&self) -> (OsuLiveTelemetrySnapshot, Option<Instant>) {
        self.inner
            .read()
            .map(|g| (g.snapshot.clone(), g.received_at))
            .unwrap_or_else(|_| (OsuLiveTelemetrySnapshot::default(), None))
    }

    pub fn current(&self) -> OsuLiveTelemetrySnapshot {
        self.inner
            .read()
            .map(|g| g.snapshot.clone())
            .unwrap_or_default()
    }

    /// Projects the current song audio clock in milliseconds using the latest `tosu` sample
    /// plus monotonic elapsed wall-clock time scaled by `speed_mult` (e.g. `1.5` for DT, `0.75` for HT).
    /// Positive user calibration delays input, so the scheduling clock trails the audio.
    pub fn projected_audio_time_ms(&self, speed_mult: f64, audio_offset_ms: i64) -> Option<f64> {
        let guard = self.inner.read().ok()?;
        let snap = &guard.snapshot;
        if snap.source != OsuTelemetrySource::TosuWebsocket
            || !snap.connected
            || snap.scene != OsuScene::Playing
        {
            return None;
        }
        let received = guard.received_at?;
        let age = received.elapsed();
        if age.as_millis() > 500 {
            return None;
        }
        if snap.paused {
            return Some(snap.audio_time_ms as f64 - audio_offset_ms as f64);
        }
        let elapsed_ms = age.as_secs_f64() * 1000.0;
        Some(snap.audio_time_ms as f64 + elapsed_ms * speed_mult.clamp(0.5, 2.0) - audio_offset_ms as f64)
    }
}

/// Verified osu! window identity, focus, and client/screen viewport bounds.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuWindowState {
    pub hwnd: u64,
    pub pid: u32,
    pub viewport: (i32, i32, i32, i32),
    pub focused: bool,
    pub valid: bool,
    #[serde(default)]
    pub minimized: bool,
    #[serde(default)]
    pub elevated_mismatch: bool,
}

impl OsuWindowState {
    pub const fn is_ready_for_input(&self) -> bool {
        !self.minimized
            && !self.elevated_mismatch
            && self.valid
            && self.focused
            && self.hwnd != 0
            && self.pid != 0
    }
}

/// Enables Per-Monitor DPI Awareness v2 on Windows so `GetClientRect`, `ClientToScreen`,
/// `GetSystemMetrics(SM_CXVIRTUALSCREEN)`, and `SendInput` all use identical physical pixels
/// matching `osu!lazer` even on 125% / 150% Windows display scaling.
#[cfg(windows)]
#[allow(unsafe_code)]
pub fn enable_process_dpi_awareness() -> bool {
    // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
    const DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2: isize = -4;
    #[link(name = "user32")]
    unsafe extern "system" {
        fn SetProcessDpiAwarenessContext(value: isize) -> i32;
        fn SetProcessDPIAware() -> i32;
    }
    // SAFETY: Standard process-global Win32 DPI awareness initialization.
    unsafe {
        if SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) != 0 {
            return true;
        }
        SetProcessDPIAware() != 0
    }
}

#[cfg(not(windows))]
pub fn enable_process_dpi_awareness() -> bool {
    true
}

/// O(1) lock-free Win32 focus check for a bound `osu!` HWND (avoids `EnumWindows` inside
/// high-frequency 250-500 Hz gameplay loops).
#[cfg(windows)]
#[allow(unsafe_code)]
pub fn is_bound_window_focused(hwnd: u64) -> bool {
    if hwnd == 0 {
        return false;
    }
    #[link(name = "user32")]
    unsafe extern "system" {
        fn IsWindow(hwnd: isize) -> i32;
        fn IsIconic(hwnd: isize) -> i32;
        fn GetForegroundWindow() -> isize;
    }
    let h = hwnd as isize;
    // SAFETY: Read-only Win32 queries on validated `hwnd`.
    unsafe { IsWindow(h) != 0 && IsIconic(h) == 0 && GetForegroundWindow() == h }
}

#[cfg(not(windows))]
pub fn is_bound_window_focused(_hwnd: u64) -> bool {
    false
}

/// O(1) Win32 client-area physical pixel rect query for an already-bound `osu!` HWND.
#[cfg(windows)]
#[allow(unsafe_code)]
pub fn query_client_viewport(hwnd: u64) -> Option<(i32, i32, i32, i32)> {
    if hwnd == 0 {
        return None;
    }
    #[repr(C)]
    struct Rect {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }
    #[repr(C)]
    struct Point {
        x: i32,
        y: i32,
    }
    #[link(name = "user32")]
    unsafe extern "system" {
        fn IsWindow(hwnd: isize) -> i32;
        fn IsIconic(hwnd: isize) -> i32;
        fn GetClientRect(hwnd: isize, lp_rect: *mut Rect) -> i32;
        fn ClientToScreen(hwnd: isize, lp_point: *mut Point) -> i32;
    }
    let h = hwnd as isize;
    // SAFETY: Stack-allocated `Rect` & `Point` queried against validated `hwnd`.
    unsafe {
        if IsWindow(h) == 0 || IsIconic(h) != 0 {
            return None;
        }
        let mut rect = Rect {
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
        };
        let mut origin = Point { x: 0, y: 0 };
        if GetClientRect(h, &mut rect) == 0 || ClientToScreen(h, &mut origin) == 0 {
            return None;
        }
        let w = rect.right.saturating_sub(rect.left);
        let h_px = rect.bottom.saturating_sub(rect.top);
        if w <= 0 || h_px <= 0 {
            return None;
        }
        Some((origin.x, origin.y, w, h_px))
    }
}

#[cfg(not(windows))]
pub fn query_client_viewport(_hwnd: u64) -> Option<(i32, i32, i32, i32)> {
    None
}

/// O(1) Win32 window title query for a bound `osu!` HWND (used for real-time beatmap title
/// detection when `osu!lazer` transitions from `"osu!"` to `"osu! - Artist - Title [Diff]"`).
#[cfg(windows)]
#[allow(unsafe_code)]
pub fn query_window_title(hwnd: u64) -> Option<String> {
    if hwnd == 0 {
        return None;
    }
    #[link(name = "user32")]
    unsafe extern "system" {
        fn IsWindow(hwnd: isize) -> i32;
        fn GetWindowTextLengthW(hwnd: isize) -> i32;
        fn GetWindowTextW(hwnd: isize, lpstring: *mut u16, nmaxcount: i32) -> i32;
    }
    let h = hwnd as isize;
    // SAFETY: Standard read-only Win32 title query on validated `hwnd`.
    unsafe {
        if IsWindow(h) == 0 {
            return None;
        }
        let raw_len = GetWindowTextLengthW(h);
        if raw_len <= 0 {
            return None;
        }
        let len = raw_len.clamp(0, 512) as usize;
        let mut buf = vec![0u16; len + 1];
        let written = GetWindowTextW(h, buf.as_mut_ptr(), buf.len() as i32);
        if written <= 0 {
            return None;
        }
        Some(String::from_utf16_lossy(&buf[..written as usize]))
    }
}

#[cfg(not(windows))]
pub fn query_window_title(_hwnd: u64) -> Option<String> {
    None
}

/// Parses an active gameplay `osu!lazer` / `osu!stable` window title such as
/// `"osu! - Stingie - HAWAY REMIX [Boss' Normal]"` into `(artist, title, version)`.
pub fn parse_osu_playing_title(title: &str) -> Option<(String, String, String)> {
    let trimmed = title.trim();
    let rest = trimmed
        .strip_prefix("osu!  - ")
        .or_else(|| trimmed.strip_prefix("osu! - "))
        .or_else(|| trimmed.strip_prefix("osu!lazer - "))?
        .trim();
    let open_bracket = rest.rfind('[')?;
    if !rest.ends_with(']') || open_bracket == 0 {
        return None;
    }
    let version = rest[open_bracket + 1..rest.len() - 1].trim();
    let before_diff = rest[..open_bracket].trim();
    let (artist, song_title) = before_diff.split_once(" - ")?;
    let artist = artist.trim();
    let song_title = song_title.trim();
    if song_title.is_empty() || version.is_empty() {
        return None;
    }
    Some((artist.to_owned(), song_title.to_owned(), version.to_owned()))
}

/// Structured osu! gameplay snapshot consumed by input guards and event summarization.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct OsuGameplayState {
    pub scene: OsuScene,
    pub window: OsuWindowState,
    pub beatmap_title: String,
    pub combo: u32,
    pub max_combo: u32,
    pub misses: u32,
    pub score: u64,
    pub accuracy: f32,
    pub captured_at_ms: u64,
}

pub trait OsuStateReader: Send {
    fn read_state(&mut self) -> OsuGameplayState;
}

/// Deterministic mock osu! state reader for unit and integration tests.
#[derive(Debug, Default)]
pub struct MockOsuStateReader {
    queued: VecDeque<OsuGameplayState>,
    current: OsuGameplayState,
}

impl MockOsuStateReader {
    pub fn new(initial: OsuGameplayState) -> Self {
        Self {
            queued: VecDeque::new(),
            current: initial,
        }
    }

    pub fn push_state(&mut self, state: OsuGameplayState) {
        self.queued.push_back(state);
    }

    pub fn set_state(&mut self, state: OsuGameplayState) {
        self.current = state;
    }
}

impl OsuStateReader for MockOsuStateReader {
    fn read_state(&mut self) -> OsuGameplayState {
        if let Some(next) = self.queued.pop_front() {
            self.current = next;
        }
        self.current.clone()
    }
}

/// Safe Win32 osu! window detector returning `valid: false` whenever osu! is not running.
#[derive(Debug, Default)]
pub struct Win32OsuWindowReader;

impl Win32OsuWindowReader {
    pub fn new() -> Self {
        Self
    }

    #[cfg(windows)]
    #[allow(unsafe_code)]
    pub fn query_window(&self) -> OsuWindowState {
        #[repr(C)]
        struct Rect {
            left: i32,
            top: i32,
            right: i32,
            bottom: i32,
        }

        #[repr(C)]
        struct Point {
            x: i32,
            y: i32,
        }

        struct SearchState {
            fg_hwnd: isize,
            found: Option<OsuWindowState>,
        }

        #[link(name = "user32")]
        unsafe extern "system" {
            fn GetForegroundWindow() -> isize;
            fn EnumWindows(
                lp_enum_func: unsafe extern "system" fn(isize, isize) -> i32,
                l_param: isize,
            ) -> i32;
            fn IsWindowVisible(hwnd: isize) -> i32;
            fn IsIconic(hwnd: isize) -> i32;
            fn GetWindowTextLengthW(hwnd: isize) -> i32;
            fn GetWindowTextW(hwnd: isize, lpstring: *mut u16, nmaxcount: i32) -> i32;
            fn GetWindowThreadProcessId(hwnd: isize, lpdwprocessid: *mut u32) -> u32;
            fn GetWindowRect(hwnd: isize, lp_rect: *mut Rect) -> i32;
            fn GetClientRect(hwnd: isize, lp_rect: *mut Rect) -> i32;
            fn ClientToScreen(hwnd: isize, lp_point: *mut Point) -> i32;
        }

        unsafe extern "system" fn enum_cb(hwnd: isize, l_param: isize) -> i32 {
            if l_param == 0 {
                return 0;
            }
            // SAFETY: `l_param` points to stack-pinned `SearchState` for the synchronous duration of `EnumWindows`.
            let state = unsafe { &mut *(l_param as *mut SearchState) };
            // SAFETY: Standard read-only Win32 user32 queries on enumerated `hwnd`.
            unsafe {
                if IsWindowVisible(hwnd) == 0 {
                    return 1;
                }
                let raw_len = GetWindowTextLengthW(hwnd);
                if raw_len <= 0 {
                    return 1;
                }
                let len = raw_len.clamp(0, 256) as usize;
                let mut buf = vec![0u16; len + 1];
                let written = GetWindowTextW(hwnd, buf.as_mut_ptr(), buf.len() as i32);
                if written <= 0 {
                    return 1;
                }
                let title = String::from_utf16_lossy(&buf[..written as usize]);
                if !is_osu_window_title(&title) {
                    return 1;
                }

                let mut pid: u32 = 0;
                GetWindowThreadProcessId(hwnd, &mut pid);
                if pid == 0 {
                    return 1;
                }
                let (is_osu_exe, elevated_mismatch) = inspect_process_for_osu(pid);
                if let Some(false) = is_osu_exe {
                    return 1;
                }
                let minimized = IsIconic(hwnd) != 0;
                let mut client_rect = Rect {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                };
                let mut origin = Point { x: 0, y: 0 };
                let (left, top, width, height) = if !minimized
                    && GetClientRect(hwnd, &mut client_rect) != 0
                    && ClientToScreen(hwnd, &mut origin) != 0
                    && client_rect.right > client_rect.left
                    && client_rect.bottom > client_rect.top
                {
                    (
                        origin.x,
                        origin.y,
                        client_rect.right.saturating_sub(client_rect.left),
                        client_rect.bottom.saturating_sub(client_rect.top),
                    )
                } else {
                    let mut rect = Rect {
                        left: 0,
                        top: 0,
                        right: 0,
                        bottom: 0,
                    };
                    let got_rect = GetWindowRect(hwnd, &mut rect) != 0;
                    let w = if got_rect {
                        rect.right.saturating_sub(rect.left)
                    } else {
                        0
                    };
                    let h = if got_rect {
                        rect.bottom.saturating_sub(rect.top)
                    } else {
                        0
                    };
                    (rect.left, rect.top, w, h)
                };
                if !minimized && (width <= 0 || height <= 0) {
                    return 1;
                }

                state.found = Some(OsuWindowState {
                    hwnd: hwnd as u64,
                    pid,
                    viewport: (left, top, width.max(0), height.max(0)),
                    focused: !minimized && hwnd == state.fg_hwnd,
                    valid: true,
                    minimized,
                    elevated_mismatch,
                });
                0
            }
        }

        // SAFETY: `state` lives on the stack for the entire synchronous `EnumWindows` call.
        unsafe {
            let mut state = SearchState {
                fg_hwnd: GetForegroundWindow(),
                found: None,
            };
            EnumWindows(enum_cb, (&raw mut state) as isize);
            state.found.unwrap_or_default()
        }
    }

    #[cfg(not(windows))]
    pub fn query_window(&self) -> OsuWindowState {
        OsuWindowState::default()
    }

    #[cfg(windows)]
    #[allow(unsafe_code)]
    pub fn restore_and_focus_window(hwnd: u64) -> bool {
        if hwnd == 0 {
            return false;
        }
        const SW_RESTORE: i32 = 9;
        const VK_MENU: u8 = 0x12;
        const KEYEVENTF_EXTENDEDKEY: u32 = 0x0001;
        const KEYEVENTF_KEYUP: u32 = 0x0002;
        const HWND_TOPMOST: isize = -1;
        const HWND_NOTOPMOST: isize = -2;
        const SWP_NOMOVE: u32 = 0x0002;
        const SWP_NOSIZE: u32 = 0x0001;
        const SWP_SHOWWINDOW: u32 = 0x0040;
        #[link(name = "user32")]
        unsafe extern "system" {
            fn IsWindow(hwnd: isize) -> i32;
            fn IsIconic(hwnd: isize) -> i32;
            fn ShowWindow(hwnd: isize, n_cmd_show: i32) -> i32;
            fn BringWindowToTop(hwnd: isize) -> i32;
            fn SetForegroundWindow(hwnd: isize) -> i32;
            fn SwitchToThisWindow(hwnd: isize, f_alt_tab: i32);
            fn SetWindowPos(
                hwnd: isize,
                hwnd_insert_after: isize,
                x: i32,
                y: i32,
                cx: i32,
                cy: i32,
                u_flags: u32,
            ) -> i32;
            fn GetForegroundWindow() -> isize;
            fn GetWindowThreadProcessId(hwnd: isize, lpdwprocessid: *mut u32) -> u32;
            fn AttachThreadInput(id_attach: u32, id_attach_to: u32, f_attach: i32) -> i32;
            fn keybd_event(b_vk: u8, b_scan: u8, dw_flags: u32, dw_extra_info: usize);
        }
        #[link(name = "kernel32")]
        unsafe extern "system" {
            fn GetCurrentThreadId() -> u32;
        }
        let h = hwnd as isize;
        // SAFETY: Validated `hwnd != 0` and checked with `IsWindow` before Win32 focus transfer.
        unsafe {
            if IsWindow(h) == 0 {
                return false;
            }
            if IsIconic(h) != 0 {
                let _ = ShowWindow(h, SW_RESTORE);
            }
            let fg = GetForegroundWindow();
            if fg == h {
                return true;
            }
            let cur_tid = GetCurrentThreadId();
            let fg_tid = if fg != 0 {
                GetWindowThreadProcessId(fg, std::ptr::null_mut())
            } else {
                0
            };
            let target_tid = GetWindowThreadProcessId(h, std::ptr::null_mut());

            let attached_fg = fg_tid != 0 && fg_tid != cur_tid && AttachThreadInput(cur_tid, fg_tid, 1) != 0;
            let attached_target =
                target_tid != 0 && target_tid != cur_tid && AttachThreadInput(cur_tid, target_tid, 1) != 0;

            let _ = BringWindowToTop(h);
            let mut ok = SetForegroundWindow(h) != 0 || GetForegroundWindow() == h;
            if !ok {
                // Standard Windows workaround when background process lacks foreground lock:
                // tap ALT briefly + SwitchToThisWindow + temporary topmost toggle.
                keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0);
                keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0);
                let _ = SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
                let _ = SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
                SwitchToThisWindow(h, 1);
                let _ = BringWindowToTop(h);
                ok = SetForegroundWindow(h) != 0 || GetForegroundWindow() == h;
            }

            if attached_target {
                let _ = AttachThreadInput(cur_tid, target_tid, 0);
            }
            if attached_fg {
                let _ = AttachThreadInput(cur_tid, fg_tid, 0);
            }
            ok || GetForegroundWindow() == h
        }
    }

    #[cfg(not(windows))]
    pub fn restore_and_focus_window(hwnd: u64) -> bool {
        let _ = hwnd;
        false
    }
}

impl OsuStateReader for Win32OsuWindowReader {
    fn read_state(&mut self) -> OsuGameplayState {
        let window = self.query_window();
        let scene = if window.valid {
            OsuScene::Menu
        } else {
            OsuScene::Unknown
        };
        OsuGameplayState {
            scene,
            window,
            captured_at_ms: now_unix_ms(),
            ..OsuGameplayState::default()
        }
    }
}

fn is_osu_window_title(title: &str) -> bool {
    let trimmed = title.trim();
    if trimmed == "osu!"
        || trimmed == "osu!lazer"
        || trimmed.starts_with("osu!  - ")
        || trimmed.starts_with("osu!lazer - ")
        || trimmed.starts_with("osu!lazer (")
    {
        return true;
    }
    if let Some(rest) = trimmed.strip_prefix("osu! - ") {
        let lower = rest.to_ascii_lowercase();
        let is_non_game = lower.ends_with("google chrome")
            || lower.ends_with("microsoft edge")
            || lower.ends_with("firefox")
            || lower.ends_with("opera")
            || lower.ends_with("brave")
            || lower.ends_with("visual studio code");
        return !is_non_game && !rest.trim().is_empty();
    }
    false
}

/// Checks if `pid` belongs to `osu!.exe` and detects UIPI elevation mismatch (if `osu!.exe`
/// runs as Administrator while Yuna runs unelevated, Windows silently drops `SendInput`).
/// Returns `(Option<is_osu_exe>, elevated_mismatch)`.
#[cfg(windows)]
#[allow(unsafe_code)]
fn inspect_process_for_osu(pid: u32) -> (Option<bool>, bool) {
    const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    const TOKEN_QUERY: u32 = 0x0008;
    const TOKEN_ELEVATION_CLASS: u32 = 20;

    #[repr(C)]
    struct TokenElevation {
        token_is_elevated: u32,
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn OpenProcess(dw_desired_access: u32, b_inherit_handle: i32, dw_process_id: u32) -> isize;
        fn QueryFullProcessImageNameW(
            h_process: isize,
            dw_flags: u32,
            lp_exe_name: *mut u16,
            lpdw_size: *mut u32,
        ) -> i32;
        fn CloseHandle(h_object: isize) -> i32;
        fn GetCurrentProcess() -> isize;
        fn GetLastError() -> u32;
    }

    #[link(name = "advapi32")]
    unsafe extern "system" {
        fn OpenProcessToken(
            process_handle: isize,
            desired_access: u32,
            token_handle: *mut isize,
        ) -> i32;
        fn GetTokenInformation(
            token_handle: isize,
            token_information_class: u32,
            token_information: *mut core::ffi::c_void,
            token_information_length: u32,
            return_length: *mut u32,
        ) -> i32;
    }

    unsafe fn process_is_elevated(h_proc: isize) -> Option<bool> {
        let mut h_tok: isize = 0;
        if unsafe { OpenProcessToken(h_proc, TOKEN_QUERY, &mut h_tok) } == 0 || h_tok == 0 {
            return None;
        }
        let mut elev = TokenElevation {
            token_is_elevated: 0,
        };
        let mut out_len: u32 = 0;
        let ok = unsafe {
            GetTokenInformation(
                h_tok,
                TOKEN_ELEVATION_CLASS,
                (&raw mut elev).cast(),
                std::mem::size_of::<TokenElevation>() as u32,
                &mut out_len,
            )
        };
        unsafe {
            let _ = CloseHandle(h_tok);
        }
        (ok != 0).then_some(elev.token_is_elevated != 0)
    }

    // SAFETY: Standard read-only Win32 process/token queries; all handles closed before returning.
    unsafe {
        let h_proc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if h_proc == 0 {
            // ERROR_ACCESS_DENIED (5) on an osu!-titled window strongly indicates elevated target.
            let access_denied = GetLastError() == 5;
            return (None, access_denied);
        }

        let mut buf = vec![0u16; 512];
        let mut len = buf.len() as u32;
        let is_osu = if QueryFullProcessImageNameW(h_proc, 0, buf.as_mut_ptr(), &mut len) != 0
            && len > 0
        {
            let full = String::from_utf16_lossy(&buf[..(len as usize).min(buf.len())]);
            let lower = full.to_ascii_lowercase();
            Some(lower.ends_with("\\osu!.exe") || lower.ends_with("/osu!.exe") || lower == "osu!.exe")
        } else {
            None
        };

        let self_elevated = process_is_elevated(GetCurrentProcess()).unwrap_or(false);
        let target_elevated = process_is_elevated(h_proc).unwrap_or(false);
        let elevated_mismatch = target_elevated && !self_elevated;

        let _ = CloseHandle(h_proc);
        (is_osu, elevated_mismatch)
    }
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn win32_reader_returns_invalid_window_safely_when_osu_absent() {
        let mut reader = Win32OsuWindowReader::new();
        let state = reader.read_state();
        if !state.window.valid {
            assert_eq!(state.scene, OsuScene::Unknown);
            assert!(!state.window.focused);
            assert!(!state.window.is_ready_for_input());
        }
    }

    #[test]
    fn audio_offset_delays_positive_values_and_ignores_preview_music() {
        let clock = SharedOsuTelemetry::new();
        let mut frame = OsuLiveTelemetrySnapshot {
            connected: true,
            source: OsuTelemetrySource::TosuWebsocket,
            scene: OsuScene::SongSelect,
            audio_time_ms: 5000,
            paused: true,
            ..Default::default()
        };
        clock.update(frame.clone());
        assert_eq!(clock.projected_audio_time_ms(1.0, 0), None);
        frame.scene = OsuScene::Playing;
        clock.update(frame);
        assert_eq!(clock.projected_audio_time_ms(1.0, 20), Some(4980.0));
        assert_eq!(clock.projected_audio_time_ms(1.0, -20), Some(5020.0));
    }

    #[test]
    fn title_matcher_only_accepts_osu_titles() {
        assert!(is_osu_window_title("osu!"));
        assert!(is_osu_window_title("osu!lazer"));
        assert!(is_osu_window_title("osu!  - xi - FREEDOM DiVE"));
        assert!(is_osu_window_title(
            "osu! - Stingie - HAWAY REMIX [Boss' Normal]"
        ));
        assert!(!is_osu_window_title("osu! - Google Chrome"));
        assert!(!is_osu_window_title("Visual Studio Code"));

        let parsed = parse_osu_playing_title("osu! - Stingie - HAWAY REMIX [Boss' Normal]")
            .expect("parse lazer playing title");
        assert_eq!(parsed.0, "Stingie");
        assert_eq!(parsed.1, "HAWAY REMIX");
        assert_eq!(parsed.2, "Boss' Normal");
        assert!(parse_osu_playing_title("osu!").is_none());
    }

    #[test]
    fn minimized_window_blocks_input_readiness_and_serde_defaults_false() {
        let ready = OsuWindowState {
            hwnd: 0x1000,
            pid: 4242,
            viewport: (0, 0, 1920, 1080),
            focused: true,
            valid: true,
            minimized: false,
            elevated_mismatch: false,
        };
        assert!(ready.is_ready_for_input());

        let minimized = OsuWindowState {
            minimized: true,
            ..ready
        };
        assert!(!minimized.is_ready_for_input());

        // Legacy JSON missing `minimized` deserializes cleanly with `minimized: false`.
        let legacy_json =
            r#"{"hwnd":4096,"pid":4242,"viewport":[0,0,1920,1080],"focused":true,"valid":true}"#;
        let parsed: OsuWindowState =
            serde_json::from_str(legacy_json).expect("deserialize legacy window state");
        assert!(!parsed.minimized);
        assert!(parsed.is_ready_for_input());

        assert!(!Win32OsuWindowReader::restore_and_focus_window(0));
    }
}
