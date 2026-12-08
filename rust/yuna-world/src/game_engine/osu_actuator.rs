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

/// Real Windows `SendInput` actuator strictly restricted to:
/// - Cursor coordinates clamped inside the bound osu! viewport, and
/// - `VK_Z` (`0x5A`) / `VK_X` (`0x58`) key events only.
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
            win32_mouse_and_hotkey::send_unicode_search_and_enter(query)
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

#[cfg(windows)]
#[allow(unsafe_code)]
mod win32_mouse_and_hotkey {
    use std::io;

    const INPUT_MOUSE: u32 = 0;
    const INPUT_KEYBOARD: u32 = 1;
    const MOUSEEVENTF_MOVE: u32 = 0x0001;
    const MOUSEEVENTF_ABSOLUTE: u32 = 0x8000;
    const MOUSEEVENTF_VIRTUALDESK: u32 = 0x4000;
    const KEYEVENTF_KEYUP: u32 = 0x0002;
    const KEYEVENTF_UNICODE: u32 = 0x0004;

    const SM_XVIRTUALSCREEN: i32 = 76;
    const SM_YVIRTUALSCREEN: i32 = 77;
    const SM_CXVIRTUALSCREEN: i32 = 78;
    const SM_CYVIRTUALSCREEN: i32 = 79;

    const VK_RETURN: u16 = 0x0D;
    const VK_ESCAPE: i32 = 0x1B;
    const VK_F9: i32 = 0x78;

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
    }

    pub fn send_absolute_mouse(screen_x: i32, screen_y: i32) -> io::Result<()> {
        // SAFETY: Read-only Win32 virtual screen dimension queries.
        let (vx, vy, vw, vh) = unsafe {
            (
                GetSystemMetrics(SM_XVIRTUALSCREEN),
                GetSystemMetrics(SM_YVIRTUALSCREEN),
                GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1),
                GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1),
            )
        };
        let norm_x = (((f64::from(screen_x - vx) + 0.5) * 65535.0) / f64::from(vw))
            .round()
            .clamp(0.0, 65535.0) as i32;
        let norm_y = (((f64::from(screen_y - vy) + 0.5) * 65535.0) / f64::from(vh))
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

    pub fn is_f9_key_down() -> bool {
        // SAFETY: Read-only Win32 async key state polling for VK_F9 (0x78) only.
        unsafe { (GetAsyncKeyState(VK_F9) as u16 & 0x8000) != 0 }
    }

    pub fn is_emergency_stop_key_down() -> bool {
        // SAFETY: Read-only Win32 async key state polling for F9 or Esc.
        unsafe {
            (GetAsyncKeyState(VK_F9) as u16 & 0x8000) != 0
                || (GetAsyncKeyState(VK_ESCAPE) as u16 & 0x8000) != 0
        }
    }

    pub fn send_unicode_search_and_enter(query: &str) -> io::Result<()> {
        const VK_CONTROL: u16 = 0x11;
        const VK_A: u16 = 0x41;
        const VK_BACK: u16 = 0x08;

        let sanitized: String = query
            .trim()
            .chars()
            .filter(|ch| !ch.is_control())
            .take(96)
            .collect();

        if !sanitized.is_empty() {
            // Clear any previous Song Select search text first (Ctrl+A, Backspace).
            let clear_seq = [
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_CONTROL,
                            w_scan: 0,
                            dw_flags: 0,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_A,
                            w_scan: 0,
                            dw_flags: 0,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_A,
                            w_scan: 0,
                            dw_flags: KEYEVENTF_KEYUP,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_CONTROL,
                            w_scan: 0,
                            dw_flags: KEYEVENTF_KEYUP,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_BACK,
                            w_scan: 0,
                            dw_flags: 0,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
                Input {
                    r#type: INPUT_KEYBOARD,
                    u: InputUnion {
                        ki: KeybdInput {
                            w_vk: VK_BACK,
                            w_scan: 0,
                            dw_flags: KEYEVENTF_KEYUP,
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                },
            ];
            // SAFETY: `clear_seq` is stack-allocated with exact Win32 `INPUT` layout and size.
            let _ = unsafe {
                SendInput(
                    clear_seq.len() as u32,
                    clear_seq.as_ptr(),
                    std::mem::size_of::<Input>() as i32,
                )
            };
            std::thread::sleep(std::time::Duration::from_millis(120));

            let mut inputs: Vec<Input> = Vec::with_capacity(sanitized.len() * 2);
            for unit in sanitized.encode_utf16() {
                inputs.push(Input {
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
                });
                inputs.push(Input {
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
                });
            }
            // SAFETY: `inputs` is a contiguous slice of valid Win32 `INPUT` structs.
            let sent = unsafe {
                SendInput(
                    inputs.len() as u32,
                    inputs.as_ptr(),
                    std::mem::size_of::<Input>() as i32,
                )
            };
            if sent != inputs.len() as u32 {
                return Err(io::Error::last_os_error());
            }
            // Allow osu!lazer beatmap carousel filter animation to settle before pressing Enter.
            std::thread::sleep(std::time::Duration::from_millis(700));
        }

        let enter = [
            Input {
                r#type: INPUT_KEYBOARD,
                u: InputUnion {
                    ki: KeybdInput {
                        w_vk: VK_RETURN,
                        w_scan: 0,
                        dw_flags: 0,
                        time: 0,
                        dw_extra_info: 0,
                    },
                },
            },
            Input {
                r#type: INPUT_KEYBOARD,
                u: InputUnion {
                    ki: KeybdInput {
                        w_vk: VK_RETURN,
                        w_scan: 0,
                        dw_flags: KEYEVENTF_KEYUP,
                        time: 0,
                        dw_extra_info: 0,
                    },
                },
            },
        ];
        // SAFETY: `enter` is stack-allocated with exact Win32 `INPUT` layout and size.
        let sent = unsafe {
            SendInput(
                enter.len() as u32,
                enter.as_ptr(),
                std::mem::size_of::<Input>() as i32,
            )
        };
        if sent != enter.len() as u32 {
            return Err(io::Error::last_os_error());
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
