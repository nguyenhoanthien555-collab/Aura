use std::collections::VecDeque;
use std::time::{SystemTime, UNIX_EPOCH};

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
    #[default]
    Unknown,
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
}

impl OsuWindowState {
    pub const fn is_ready_for_input(&self) -> bool {
        !self.minimized && self.valid && self.focused && self.hwnd != 0 && self.pid != 0
    }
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
                let minimized = IsIconic(hwnd) != 0;
                let mut rect = Rect {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                };
                let got_rect = GetWindowRect(hwnd, &mut rect) != 0;
                let width = if got_rect {
                    rect.right.saturating_sub(rect.left)
                } else {
                    0
                };
                let height = if got_rect {
                    rect.bottom.saturating_sub(rect.top)
                } else {
                    0
                };
                if !minimized && (width <= 0 || height <= 0) {
                    return 1;
                }

                state.found = Some(OsuWindowState {
                    hwnd: hwnd as u64,
                    pid,
                    viewport: (rect.left, rect.top, width.max(0), height.max(0)),
                    focused: !minimized && hwnd == state.fg_hwnd,
                    valid: true,
                    minimized,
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
        #[link(name = "user32")]
        unsafe extern "system" {
            fn IsWindow(hwnd: isize) -> i32;
            fn IsIconic(hwnd: isize) -> i32;
            fn ShowWindow(hwnd: isize, n_cmd_show: i32) -> i32;
            fn SetForegroundWindow(hwnd: isize) -> i32;
            fn GetForegroundWindow() -> isize;
        }
        let h = hwnd as isize;
        // SAFETY: Validated `hwnd != 0` and checked with `IsWindow` before invoking `ShowWindow` / `SetForegroundWindow`.
        unsafe {
            if IsWindow(h) == 0 {
                return false;
            }
            if IsIconic(h) != 0 {
                let _ = ShowWindow(h, SW_RESTORE);
            }
            let focused = SetForegroundWindow(h) != 0;
            focused || GetForegroundWindow() == h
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
    trimmed == "osu!"
        || trimmed == "osu!lazer"
        || trimmed.starts_with("osu!  - ")
        || trimmed.starts_with("osu!lazer - ")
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
    fn title_matcher_only_accepts_osu_titles() {
        assert!(is_osu_window_title("osu!"));
        assert!(is_osu_window_title("osu!lazer"));
        assert!(is_osu_window_title("osu!  - xi - FREEDOM DiVE"));
        assert!(!is_osu_window_title("osu! - Google Chrome"));
        assert!(!is_osu_window_title("Visual Studio Code"));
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
