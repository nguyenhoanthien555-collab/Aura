use std::convert::Infallible;
use std::io;

use serde::{Deserialize, Serialize};

use crate::game_engine::osu_input::OsuKey;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum RecordedActuatorEvent {
    MoveCursor { x: i32, y: i32 },
    Key { key: OsuKey, down: bool },
    ReleaseAll,
}

/// Deterministic actuator abstraction for `osu!` cursor movement and `Z`/`X` keystrokes.
pub trait OsuActuatorBackend: Send {
    type Error: std::fmt::Debug;

    fn move_cursor(&mut self, screen_x: i32, screen_y: i32) -> Result<(), Self::Error>;
    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error>;
    fn release_all(&mut self) -> Result<(), Self::Error>;

    fn emergency_stop_pressed(&self) -> bool {
        false
    }
}

/// 100% headless actuator recording all cursor moves, key presses, and releases in memory.
#[derive(Debug, Default)]
pub struct MockOsuActuator {
    pub events: Vec<RecordedActuatorEvent>,
    pub cursor: (i32, i32),
    pub pressed_z: bool,
    pub pressed_x: bool,
    pub emergency_stop: bool,
}

impl MockOsuActuator {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn cursor_move_count(&self) -> usize {
        self.events
            .iter()
            .filter(|ev| matches!(ev, RecordedActuatorEvent::MoveCursor { .. }))
            .count()
    }

    pub fn key_press_count(&self) -> usize {
        self.events
            .iter()
            .filter(|ev| matches!(ev, RecordedActuatorEvent::Key { down: true, .. }))
            .count()
    }

    pub fn key_release_count(&self) -> usize {
        self.events
            .iter()
            .filter(|ev| matches!(ev, RecordedActuatorEvent::Key { down: false, .. }))
            .count()
    }
}

impl OsuActuatorBackend for MockOsuActuator {
    type Error = Infallible;

    fn move_cursor(&mut self, screen_x: i32, screen_y: i32) -> Result<(), Self::Error> {
        self.cursor = (screen_x, screen_y);
        self.events.push(RecordedActuatorEvent::MoveCursor {
            x: screen_x,
            y: screen_y,
        });
        Ok(())
    }

    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error> {
        match key {
            OsuKey::Z => self.pressed_z = down,
            OsuKey::X => self.pressed_x = down,
        }
        self.events.push(RecordedActuatorEvent::Key { key, down });
        Ok(())
    }

    fn release_all(&mut self) -> Result<(), Self::Error> {
        if self.pressed_z {
            self.pressed_z = false;
            self.events.push(RecordedActuatorEvent::Key {
                key: OsuKey::Z,
                down: false,
            });
        }
        if self.pressed_x {
            self.pressed_x = false;
            self.events.push(RecordedActuatorEvent::Key {
                key: OsuKey::X,
                down: false,
            });
        }
        self.events.push(RecordedActuatorEvent::ReleaseAll);
        Ok(())
    }

    fn emergency_stop_pressed(&self) -> bool {
        self.emergency_stop
    }
}

/// Bounded set of UI navigation keys allowed exclusively while bound to the `osu!` viewport.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuNavKey {
    Enter,
    Escape,
    KeyP,
    ArrowDown,
    ArrowUp,
    Space,
    F2,
    CtrlF,
    CtrlA,
    Backspace,
}

/// RAII Windows 1ms multimedia timer guard (`timeBeginPeriod(1)` / `timeEndPeriod(1)`).
/// Eliminates Windows' default `15.6ms` `thread::sleep` jitter during live `osu!` playback.
#[derive(Debug)]
pub struct Win32HighResTimer {
    active: bool,
}

impl Win32HighResTimer {
    pub fn acquire() -> Self {
        #[cfg(windows)]
        {
            let active = win32_mouse_and_hotkey::begin_timer_period_1ms();
            Self { active }
        }
        #[cfg(not(windows))]
        {
            Self { active: false }
        }
    }

    pub const fn is_active(&self) -> bool {
        self.active
    }
}

impl Drop for Win32HighResTimer {
    fn drop(&mut self) {
        #[cfg(windows)]
        if self.active {
            win32_mouse_and_hotkey::end_timer_period_1ms();
            self.active = false;
        }
    }
}

/// Real Windows `SendInput` actuator strictly restricted to:
/// - Cursor coordinates & clicks clamped inside the bound osu! viewport,
/// - `VK_Z` (`0x5A`) / `VK_X` (`0x58`) gameplay key events (hardware scancodes), and
/// - Bounded [`OsuNavKey`] / search input strictly while bound to the osu! window.
#[derive(Debug, Default)]
pub struct Win32OsuActuator {
    bound_viewport: Option<(i32, i32, i32, i32)>,
    pressed_z: bool,
    pressed_x: bool,
}

impl Win32OsuActuator {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn bind_viewport(&mut self, viewport: (i32, i32, i32, i32)) -> io::Result<()> {
        if viewport.2 <= 0 || viewport.3 <= 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "cannot bind Win32OsuActuator to empty viewport",
            ));
        }
        self.bound_viewport = Some(viewport);
        Ok(())
    }

    pub fn unbind(&mut self) {
        self.bound_viewport = None;
    }

    pub const fn bound_viewport(&self) -> Option<(i32, i32, i32, i32)> {
        self.bound_viewport
    }

    /// Reads current physical OS cursor coordinates via `GetCursorPos`.
    pub fn cursor_pos() -> Option<(i32, i32)> {
        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::get_cursor_pos()
        }
        #[cfg(not(windows))]
        {
            None
        }
    }

    /// Moves cursor (clamped to `bound_viewport`) and performs a single left click.
    pub fn click_at(&mut self, screen_x: i32, screen_y: i32) -> io::Result<()> {
        let Some((left, top, width, height)) = self.bound_viewport else {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "refusing Win32 click without bound osu! viewport",
            ));
        };
        let clamped_x = screen_x.clamp(left, left + width.saturating_sub(1));
        let clamped_y = screen_y.clamp(top, top + height.saturating_sub(1));

        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::send_absolute_mouse(clamped_x, clamped_y)?;
            std::thread::sleep(std::time::Duration::from_millis(20));
            win32_mouse_and_hotkey::send_left_click()
        }
        #[cfg(not(windows))]
        {
            let _ = (clamped_x, clamped_y);
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }

    /// Sends a bounded UI navigation key using hardware scan codes.
    pub fn send_nav_key(&mut self, key: OsuNavKey) -> io::Result<()> {
        if self.bound_viewport.is_none() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "refusing Win32 nav key without bound osu! viewport",
            ));
        }
        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::send_nav_key(key)
        }
        #[cfg(not(windows))]
        {
            let _ = key;
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }

    /// Clears Song Select search box and types `query` cleanly with inter-key pacing
    /// so `osu!lazer` SDL text input never drops characters.
    pub fn send_search_text(&mut self, query: &str) -> io::Result<()> {
        if self.bound_viewport.is_none() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "refusing Win32 search text without bound osu! viewport",
            ));
        }
        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::send_unicode_search_text(query)
        }
        #[cfg(not(windows))]
        {
            let _ = query;
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }

    /// Sends Unicode characters for `query` followed by `VK_RETURN` via `SendInput`.
    /// Refuses to emit any OS input unless `bound_viewport` is set.
    pub fn send_search_and_enter(&mut self, query: &str) -> io::Result<()> {
        if self.bound_viewport.is_none() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "refusing Win32 search input without bound osu! viewport",
            ));
        }

        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::send_unicode_search_text(query)?;
            std::thread::sleep(std::time::Duration::from_millis(650));
            win32_mouse_and_hotkey::send_nav_key(OsuNavKey::Enter)
        }
        #[cfg(not(windows))]
        {
            let _ = query;
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }
}

/// Polls ONLY `VK_F9` (`0x78`) via `GetAsyncKeyState` on Windows (`false` on non-Windows).
pub fn is_f9_pressed() -> bool {
    #[cfg(windows)]
    {
        win32_mouse_and_hotkey::is_f9_key_down()
    }
    #[cfg(not(windows))]
    {
        false
    }
}

/// Polls global `Ctrl+Shift+Y` kill-switch hotkey via `GetAsyncKeyState` on Windows,
/// ensuring instant `< 2ms` hardware stop even while `osu!lazer` holds focus.
pub fn is_global_kill_hotkey_pressed() -> bool {
    #[cfg(windows)]
    {
        win32_mouse_and_hotkey::is_ctrl_shift_y_down()
    }
    #[cfg(not(windows))]
    {
        false
    }
}

#[cfg(windows)]
#[allow(unsafe_code)]
mod win32_mouse_and_hotkey {
    use std::io;
    use std::time::Duration;

    use super::OsuNavKey;

    const INPUT_MOUSE: u32 = 0;
    const INPUT_KEYBOARD: u32 = 1;
    const MOUSEEVENTF_MOVE: u32 = 0x0001;
    const MOUSEEVENTF_LEFTDOWN: u32 = 0x0002;
    const MOUSEEVENTF_LEFTUP: u32 = 0x0004;
    const MOUSEEVENTF_ABSOLUTE: u32 = 0x8000;
    const MOUSEEVENTF_VIRTUALDESK: u32 = 0x4000;
    const KEYEVENTF_EXTENDEDKEY: u32 = 0x0001;
    const KEYEVENTF_KEYUP: u32 = 0x0002;
    const KEYEVENTF_UNICODE: u32 = 0x0004;
    const KEYEVENTF_SCANCODE: u32 = 0x0008;
    const MAPVK_VK_TO_VSC: u32 = 0;

    const SM_XVIRTUALSCREEN: i32 = 76;
    const SM_YVIRTUALSCREEN: i32 = 77;
    const SM_CXVIRTUALSCREEN: i32 = 78;
    const SM_CYVIRTUALSCREEN: i32 = 79;

    const VK_BACK: u16 = 0x08;
    const VK_RETURN: u16 = 0x0D;
    const VK_SHIFT: i32 = 0x10;
    const VK_CONTROL_I32: i32 = 0x11;
    const VK_CONTROL: u16 = 0x11;
    const VK_ESCAPE: u16 = 0x1B;
    const VK_SPACE: u16 = 0x20;
    const VK_UP: u16 = 0x26;
    const VK_DOWN: u16 = 0x28;
    const VK_A: u16 = 0x41;
    const VK_F: u16 = 0x46;
    const VK_P: u16 = 0x50;
    const VK_Y: i32 = 0x59;
    const VK_F2: u16 = 0x71;
    const VK_F9: i32 = 0x78;

    #[repr(C)]
    struct Point {
        x: i32,
        y: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct MouseInput {
        dx: i32,
        dy: i32,
        mouse_data: u32,
        dw_flags: u32,
        time: u32,
        dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct KeybdInput {
        w_vk: u16,
        w_scan: u16,
        dw_flags: u32,
        time: u32,
        dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct HardwareInput {
        u_msg: u32,
        w_param_l: u16,
        w_param_h: u16,
    }

    #[repr(C)]
    union InputUnion {
        mi: MouseInput,
        ki: KeybdInput,
        hi: HardwareInput,
    }

    #[repr(C)]
    struct Input {
        r#type: u32,
        u: InputUnion,
    }

    #[cfg(target_pointer_width = "64")]
    const _: () = assert!(std::mem::size_of::<Input>() == 40);
    #[cfg(target_pointer_width = "32")]
    const _: () = assert!(std::mem::size_of::<Input>() == 28);

    #[link(name = "user32")]
    unsafe extern "system" {
        fn SendInput(c_inputs: u32, p_inputs: *const Input, cb_size: i32) -> u32;
        fn GetSystemMetrics(n_index: i32) -> i32;
        fn GetAsyncKeyState(v_key: i32) -> i16;
        fn GetCursorPos(lp_point: *mut Point) -> i32;
        fn MapVirtualKeyW(u_code: u32, u_map_type: u32) -> u32;
    }

    #[link(name = "winmm")]
    unsafe extern "system" {
        fn timeBeginPeriod(u_period: u32) -> u32;
        fn timeEndPeriod(u_period: u32) -> u32;
    }

    pub fn begin_timer_period_1ms() -> bool {
        // SAFETY: Standard Windows multimedia timer resolution request (paired with `timeEndPeriod(1)`).
        unsafe { timeBeginPeriod(1) == 0 }
    }

    pub fn end_timer_period_1ms() {
        // SAFETY: Paired release of `timeBeginPeriod(1)`.
        unsafe {
            let _ = timeEndPeriod(1);
        }
    }

    pub fn get_cursor_pos() -> Option<(i32, i32)> {
        let mut pt = Point { x: 0, y: 0 };
        // SAFETY: Stack-allocated `Point` passed to read-only `GetCursorPos`.
        let ok = unsafe { GetCursorPos(&mut pt) };
        (ok != 0).then_some((pt.x, pt.y))
    }

    pub fn send_absolute_mouse(screen_x: i32, screen_y: i32) -> io::Result<()> {
        // SAFETY: Read-only Win32 virtual screen dimension queries.
        let (vx, vy, vw, vh) = unsafe {
            (
                GetSystemMetrics(SM_XVIRTUALSCREEN),
                GetSystemMetrics(SM_YVIRTUALSCREEN),
                GetSystemMetrics(SM_CXVIRTUALSCREEN).max(2),
                GetSystemMetrics(SM_CYVIRTUALSCREEN).max(2),
            )
        };
        let norm_x = ((f64::from(screen_x - vx) * 65535.0) / f64::from(vw - 1))
            .round()
            .clamp(0.0, 65535.0) as i32;
        let norm_y = ((f64::from(screen_y - vy) * 65535.0) / f64::from(vh - 1))
            .round()
            .clamp(0.0, 65535.0) as i32;

        let input = Input {
            r#type: INPUT_MOUSE,
            u: InputUnion {
                mi: MouseInput {
                    dx: norm_x,
                    dy: norm_y,
                    mouse_data: 0,
                    dw_flags: MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                    time: 0,
                    dw_extra_info: 0,
                },
            },
        };
        // SAFETY: `input` is stack-allocated with exact Win32 `INPUT` layout and size.
        let sent = unsafe { SendInput(1, &raw const input, std::mem::size_of::<Input>() as i32) };
        if sent != 1 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    pub fn send_left_click() -> io::Result<()> {
        let down = Input {
            r#type: INPUT_MOUSE,
            u: InputUnion {
                mi: MouseInput {
                    dx: 0,
                    dy: 0,
                    mouse_data: 0,
                    dw_flags: MOUSEEVENTF_LEFTDOWN,
                    time: 0,
                    dw_extra_info: 0,
                },
            },
        };
        let up = Input {
            r#type: INPUT_MOUSE,
            u: InputUnion {
                mi: MouseInput {
                    dx: 0,
                    dy: 0,
                    mouse_data: 0,
                    dw_flags: MOUSEEVENTF_LEFTUP,
                    time: 0,
                    dw_extra_info: 0,
                },
            },
        };
        // SAFETY: Stack-allocated `Input` structs passed to `SendInput`.
        let s1 = unsafe { SendInput(1, &raw const down, std::mem::size_of::<Input>() as i32) };
        if s1 != 1 {
            return Err(io::Error::last_os_error());
        }
        std::thread::sleep(Duration::from_millis(25));
        let s2 = unsafe { SendInput(1, &raw const up, std::mem::size_of::<Input>() as i32) };
        if s2 != 1 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    pub fn is_f9_key_down() -> bool {
        // SAFETY: Read-only Win32 async key state polling for VK_F9 (0x78) only.
        unsafe { (GetAsyncKeyState(VK_F9) as u16 & 0x8000) != 0 }
    }

    pub fn is_ctrl_shift_y_down() -> bool {
        // SAFETY: Read-only Win32 async key state polling for Ctrl+Shift+Y kill-switch.
        unsafe {
            (GetAsyncKeyState(VK_CONTROL_I32) as u16 & 0x8000) != 0
                && (GetAsyncKeyState(VK_SHIFT) as u16 & 0x8000) != 0
                && (GetAsyncKeyState(VK_Y) as u16 & 0x8000) != 0
        }
    }

    pub fn is_emergency_stop_key_down() -> bool {
        is_f9_key_down() || is_ctrl_shift_y_down()
    }

    fn scancode_input(vk: u16, extended: bool, down: bool) -> Input {
        // SAFETY: Read-only virtual-key to scancode mapping.
        let scan = unsafe { MapVirtualKeyW(u32::from(vk), MAPVK_VK_TO_VSC) as u16 };
        let (w_vk, w_scan, mut flags) = if scan != 0 {
            (0, scan, KEYEVENTF_SCANCODE)
        } else {
            (vk, 0, 0)
        };
        if extended {
            flags |= KEYEVENTF_EXTENDEDKEY;
        }
        if !down {
            flags |= KEYEVENTF_KEYUP;
        }
        Input {
            r#type: INPUT_KEYBOARD,
            u: InputUnion {
                ki: KeybdInput {
                    w_vk,
                    w_scan,
                    dw_flags: flags,
                    time: 0,
                    dw_extra_info: 0,
                },
            },
        }
    }

    fn tap_vk(vk: u16, extended: bool) -> io::Result<()> {
        let down = scancode_input(vk, extended, true);
        let up = scancode_input(vk, extended, false);
        // SAFETY: Valid stack-allocated Win32 `Input` structs.
        let s1 = unsafe { SendInput(1, &raw const down, std::mem::size_of::<Input>() as i32) };
        if s1 != 1 {
            return Err(io::Error::last_os_error());
        }
        std::thread::sleep(Duration::from_millis(22));
        let s2 = unsafe { SendInput(1, &raw const up, std::mem::size_of::<Input>() as i32) };
        if s2 != 1 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    fn tap_ctrl_chord(vk: u16) -> io::Result<()> {
        let seq = [
            scancode_input(VK_CONTROL, false, true),
            scancode_input(vk, false, true),
            scancode_input(vk, false, false),
            scancode_input(VK_CONTROL, false, false),
        ];
        // SAFETY: Contiguous stack-allocated slice of Win32 `Input` structs.
        let sent = unsafe {
            SendInput(
                seq.len() as u32,
                seq.as_ptr(),
                std::mem::size_of::<Input>() as i32,
            )
        };
        if sent != seq.len() as u32 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    pub fn send_nav_key(key: OsuNavKey) -> io::Result<()> {
        match key {
            OsuNavKey::Enter => tap_vk(VK_RETURN, false),
            OsuNavKey::Escape => tap_vk(VK_ESCAPE, false),
            OsuNavKey::KeyP => tap_vk(VK_P, false),
            OsuNavKey::ArrowDown => tap_vk(VK_DOWN, true),
            OsuNavKey::ArrowUp => tap_vk(VK_UP, true),
            OsuNavKey::Space => tap_vk(VK_SPACE, false),
            OsuNavKey::F2 => tap_vk(VK_F2, false),
            OsuNavKey::CtrlF => tap_ctrl_chord(VK_F),
            OsuNavKey::CtrlA => tap_ctrl_chord(VK_A),
            OsuNavKey::Backspace => tap_vk(VK_BACK, false),
        }
    }

    pub fn send_unicode_search_text(query: &str) -> io::Result<()> {
        let sanitized: String = query
            .trim()
            .chars()
            .filter(|ch| !ch.is_control())
            .take(96)
            .collect();

        // Clear any existing Song Select search text first (Ctrl+A -> Backspace).
        let _ = tap_ctrl_chord(VK_A);
        std::thread::sleep(Duration::from_millis(45));
        let _ = tap_vk(VK_BACK, false);
        std::thread::sleep(Duration::from_millis(90));

        if sanitized.is_empty() {
            return Ok(());
        }

        // Send character-by-character with 8ms pacing so SDL text buffers never drop characters.
        for unit in sanitized.encode_utf16() {
            let pair = [
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: 0,
                            w_scan: unit,
                            dw_flags: KEYEVENTF_UNICODE,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: 0,
                            w_scan: unit,
                            dw_flags: KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
            ];
            // SAFETY: Stack-allocated pair of valid Win32 `Input` structs.
            let sent = unsafe {
                SendInput(
                    pair.len() as u32,
                    pair.as_ptr(),
                    std::mem::size_of::<Input>() as i32,
                )
            };
            if sent != pair.len() as u32 {
                return Err(io::Error::last_os_error());
            }
            std::thread::sleep(Duration::from_millis(8));
        }
        Ok(())
    }
}

impl OsuActuatorBackend for Win32OsuActuator {
    type Error = io::Error;

    fn move_cursor(&mut self, screen_x: i32, screen_y: i32) -> Result<(), Self::Error> {
        let Some((left, top, width, height)) = self.bound_viewport else {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "refusing Win32 cursor move without bound osu! viewport",
            ));
        };
        let clamped_x = screen_x.clamp(left, left + width.saturating_sub(1));
        let clamped_y = screen_y.clamp(top, top + height.saturating_sub(1));

        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::send_absolute_mouse(clamped_x, clamped_y)
        }
        #[cfg(not(windows))]
        {
            let _ = (clamped_x, clamped_y);
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }

    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error> {
        #[cfg(windows)]
        {
            use crate::game_engine::osu_input::KeyInputBackend;
            let mut kb = crate::game_engine::osu_input::Win32KeyBackend::new();
            kb.send_key(key, down)?;
            match key {
                OsuKey::Z => self.pressed_z = down,
                OsuKey::X => self.pressed_x = down,
            }
            Ok(())
        }
        #[cfg(not(windows))]
        {
            let _ = (key, down);
            Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "Win32OsuActuator is only supported on Windows",
            ))
        }
    }

    fn release_all(&mut self) -> Result<(), Self::Error> {
        let mut first_err: Option<io::Error> = None;
        if self.pressed_z {
            self.pressed_z = false;
            if let Err(err) = self.send_key(OsuKey::Z, false) {
                first_err = Some(err);
            }
        }
        if self.pressed_x {
            self.pressed_x = false;
            if let Err(err) = self.send_key(OsuKey::X, false)
                && first_err.is_none()
            {
                first_err = Some(err);
            }
        }
        match first_err {
            Some(err) => Err(err),
            None => Ok(()),
        }
    }

    fn emergency_stop_pressed(&self) -> bool {
        #[cfg(windows)]
        {
            win32_mouse_and_hotkey::is_emergency_stop_key_down()
        }
        #[cfg(not(windows))]
        {
            false
        }
    }
}

impl Drop for Win32OsuActuator {
    fn drop(&mut self) {
        let _ = self.release_all();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mock_actuator_tracks_moves_keys_and_releases_all() {
        let mut act = MockOsuActuator::new();
        act.move_cursor(640, 360).expect("move");
        act.send_key(OsuKey::Z, true).expect("z down");
        act.send_key(OsuKey::X, true).expect("x down");
        assert!(act.pressed_z && act.pressed_x);

        act.release_all().expect("release all");
        assert!(!act.pressed_z && !act.pressed_x);
        assert_eq!(act.cursor_move_count(), 1);
        assert_eq!(act.key_press_count(), 2);
        assert_eq!(act.key_release_count(), 2);
    }

    #[test]
    fn win32_actuator_refuses_cursor_move_and_search_when_unbound() {
        let mut act = Win32OsuActuator::new();
        let err = act.move_cursor(100, 100).expect_err("must refuse unbound");
        assert_eq!(err.kind(), io::ErrorKind::InvalidInput);

        let search_err = act
            .send_search_and_enter("FREEDOM DiVE")
            .expect_err("must refuse search without bound viewport");
        assert_eq!(search_err.kind(), io::ErrorKind::InvalidInput);
    }
}
