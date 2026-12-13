use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::game_engine::osu_state::OsuWindowState;

pub const VK_OSU_Z: u16 = 0x5A;
pub const VK_OSU_X: u16 = 0x58;
pub const DEFAULT_MAX_FRAME_AGE_MS: u64 = 30;
pub const DEFAULT_TAP_DURATION_MS: u64 = 25;

/// Strictly bounded set of osu! gameplay input keys (`Z` and `X` only).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum OsuKey {
    Z,
    X,
}

impl OsuKey {
    pub const fn vk_code(self) -> u16 {
        match self {
            Self::Z => VK_OSU_Z,
            Self::X => VK_OSU_X,
        }
    }

    pub const fn other(self) -> Self {
        match self {
            Self::Z => Self::X,
            Self::X => Self::Z,
        }
    }
}

/// Lock-free input kill-switch for immediate hardware input cancellation.
#[derive(Clone, Debug, Default)]
pub struct KillSwitch {
    triggered: Arc<AtomicBool>,
}

impl KillSwitch {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn from_shared(triggered: Arc<AtomicBool>) -> Self {
        Self { triggered }
    }

    pub fn trigger(&self) {
        self.triggered.store(true, Ordering::SeqCst);
    }

    pub fn reset(&self) {
        self.triggered.store(false, Ordering::SeqCst);
    }

    pub fn is_triggered(&self) -> bool {
        self.triggered.load(Ordering::SeqCst)
    }
}

/// Note or slider timing descriptor for [`OsuTimingPlanner`].
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuNoteTiming {
    pub start_ms: u64,
    pub end_ms: Option<u64>,
    pub tap_duration_ms: u64,
}

impl OsuNoteTiming {
    pub const fn tap(start_ms: u64) -> Self {
        Self {
            start_ms,
            end_ms: None,
            tap_duration_ms: DEFAULT_TAP_DURATION_MS,
        }
    }

    pub const fn hold(start_ms: u64, end_ms: u64) -> Self {
        Self {
            start_ms,
            end_ms: Some(end_ms),
            tap_duration_ms: DEFAULT_TAP_DURATION_MS,
        }
    }

    pub const fn is_hold(&self) -> bool {
        matches!(self.end_ms, Some(end) if end > self.start_ms)
    }

    pub const fn release_ms(&self) -> u64 {
        match self.end_ms {
            Some(end) if end > self.start_ms => end,
            _ => {
                let dur = if self.tap_duration_ms == 0 {
                    DEFAULT_TAP_DURATION_MS
                } else {
                    self.tap_duration_ms
                };
                self.start_ms.saturating_add(dur)
            }
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlannedNoteAction {
    pub key: OsuKey,
    pub press_ms: u64,
    pub release_ms: u64,
    pub is_hold: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlannedKeyEvent {
    pub key: OsuKey,
    pub at_ms: u64,
    pub down: bool,
}

/// Alternating `Z` / `X` tap and slider hold planner.
#[derive(Clone, Debug)]
pub struct OsuTimingPlanner {
    next_key: OsuKey,
}

impl Default for OsuTimingPlanner {
    fn default() -> Self {
        Self::new()
    }
}

impl OsuTimingPlanner {
    pub const fn new() -> Self {
        Self {
            next_key: OsuKey::Z,
        }
    }

    pub const fn next_key(&self) -> OsuKey {
        self.next_key
    }

    pub fn reset(&mut self) {
        self.next_key = OsuKey::Z;
    }

    pub fn plan_note(&mut self, note: &OsuNoteTiming) -> PlannedNoteAction {
        let key = self.next_key;
        self.next_key = key.other();
        PlannedNoteAction {
            key,
            press_ms: note.start_ms,
            release_ms: note.release_ms(),
            is_hold: note.is_hold(),
        }
    }

    /// Plan a chronological sequence of alternating key-down and key-up events.
    pub fn plan_sequence(&mut self, notes: &[OsuNoteTiming]) -> Vec<PlannedKeyEvent> {
        let mut events = Vec::with_capacity(notes.len() * 2);
        for note in notes {
            let planned = self.plan_note(note);
            events.push(PlannedKeyEvent {
                key: planned.key,
                at_ms: planned.press_ms,
                down: true,
            });
            events.push(PlannedKeyEvent {
                key: planned.key,
                at_ms: planned.release_ms,
                down: false,
            });
        }
        events.sort_by_key(|ev| (ev.at_ms, ev.down));
        events
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct BoundOsuWindow {
    pub hwnd: u64,
    pub pid: u32,
    pub viewport: (i32, i32, i32, i32),
}

#[derive(Clone, Copy, Debug, Error, PartialEq, Eq, Serialize, Deserialize)]
pub enum InputGuardRejection {
    #[error("input kill-switch is active")]
    KillSwitchActive,
    #[error("osu! input controller is not armed")]
    NotArmed,
    #[error("osu! window is invalid or not running")]
    WindowInvalid,
    #[error("osu! window is not focused")]
    WindowUnfocused,
    #[error("no osu! window is bound")]
    WindowNotBound,
    #[error("osu! window (hwnd/pid) changed after arming")]
    WindowMismatch,
    #[error("osu! viewport changed after arming")]
    ViewportChanged,
    #[error("osu! frame is stale ({age_ms}ms > {max_age_ms}ms)")]
    StaleFrame { age_ms: u64, max_age_ms: u64 },
}

/// Fail-closed hardware input guard: disabled (`armed = false`) by default and requires
/// KillSwitch clear, exact bound `(hwnd, pid)`, `focused == true`, unchanged viewport,
/// and fresh frame age (`<= max_age_ms`, default `30ms`).
#[derive(Clone, Debug)]
pub struct OsuInputGuard {
    pub armed: bool,
    pub kill_switch: KillSwitch,
    pub bound_window: Option<BoundOsuWindow>,
    pub max_age_ms: u64,
}

impl Default for OsuInputGuard {
    fn default() -> Self {
        Self::new(KillSwitch::new(), DEFAULT_MAX_FRAME_AGE_MS)
    }
}

impl OsuInputGuard {
    pub fn new(kill_switch: KillSwitch, max_age_ms: u64) -> Self {
        Self {
            armed: false,
            kill_switch,
            bound_window: None,
            max_age_ms: max_age_ms.max(1),
        }
    }

    pub fn arm(&mut self, window: &OsuWindowState) -> Result<(), InputGuardRejection> {
        if self.kill_switch.is_triggered() {
            return Err(InputGuardRejection::KillSwitchActive);
        }
        if !window.valid || window.hwnd == 0 || window.pid == 0 {
            return Err(InputGuardRejection::WindowInvalid);
        }
        if !window.focused || window.minimized {
            return Err(InputGuardRejection::WindowUnfocused);
        }
        self.bound_window = Some(BoundOsuWindow {
            hwnd: window.hwnd,
            pid: window.pid,
            viewport: window.viewport,
        });
        self.armed = true;
        Ok(())
    }

    pub fn disarm(&mut self) {
        self.armed = false;
        self.bound_window = None;
    }

    pub fn validate(
        &self,
        window: &OsuWindowState,
        frame_timestamp_ms: u64,
        now_ms: u64,
    ) -> Result<(), InputGuardRejection> {
        if self.kill_switch.is_triggered() {
            return Err(InputGuardRejection::KillSwitchActive);
        }
        if !self.armed {
            return Err(InputGuardRejection::NotArmed);
        }
        if !window.valid || window.hwnd == 0 || window.pid == 0 {
            return Err(InputGuardRejection::WindowInvalid);
        }
        if !window.focused || window.minimized {
            return Err(InputGuardRejection::WindowUnfocused);
        }
        let Some(bound) = self.bound_window else {
            return Err(InputGuardRejection::WindowNotBound);
        };
        if window.hwnd != bound.hwnd || window.pid != bound.pid {
            return Err(InputGuardRejection::WindowMismatch);
        }
        if window.viewport != bound.viewport {
            return Err(InputGuardRejection::ViewportChanged);
        }
        let age_ms = now_ms.saturating_sub(frame_timestamp_ms);
        if age_ms > self.max_age_ms {
            return Err(InputGuardRejection::StaleFrame {
                age_ms,
                max_age_ms: self.max_age_ms,
            });
        }
        Ok(())
    }
}

pub trait KeyInputBackend {
    type Error: std::fmt::Debug;
    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error>;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MockKeyEvent {
    pub key: OsuKey,
    pub down: bool,
}

#[derive(Debug, Default)]
pub struct MockKeyBackend {
    pub events: Vec<MockKeyEvent>,
    pub z_down: bool,
    pub x_down: bool,
    pub fail_next: bool,
}

impl KeyInputBackend for MockKeyBackend {
    type Error = &'static str;

    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error> {
        if self.fail_next {
            self.fail_next = false;
            return Err("mock key injection failure");
        }
        match key {
            OsuKey::Z => self.z_down = down,
            OsuKey::X => self.x_down = down,
        }
        self.events.push(MockKeyEvent { key, down });
        Ok(())
    }
}

/// Win32 `SendInput` backend restricted strictly to virtual keys `Z` (`0x5A`) and `X` (`0x58`).
#[derive(Debug, Default)]
pub struct Win32KeyBackend;

impl Win32KeyBackend {
    pub const fn new() -> Self {
        Self
    }

    pub const fn allowed_vk(key: OsuKey) -> u16 {
        key.vk_code()
    }
}

#[cfg(windows)]
#[allow(unsafe_code)]
mod win32_input {
    use std::io;

    use super::{OsuKey, VK_OSU_X, VK_OSU_Z};

    const INPUT_KEYBOARD: u32 = 1;
    const KEYEVENTF_KEYUP: u32 = 0x0002;
    const KEYEVENTF_SCANCODE: u32 = 0x0008;
    const MAPVK_VK_TO_VSC: u32 = 0;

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
        fn MapVirtualKeyW(u_code: u32, u_map_type: u32) -> u32;
    }

    pub fn send_osu_key(key: OsuKey, down: bool) -> io::Result<()> {
        let vk = match key {
            OsuKey::Z => VK_OSU_Z,
            OsuKey::X => VK_OSU_X,
        };
        // Populate hardware scan code (`Z` = 0x2C, `X` = 0x2D on QWERTY) via `MapVirtualKeyW`
        // and send with `KEYEVENTF_SCANCODE` so SDL2/SDL3 in `osu!lazer` registers 100% of
        // keystrokes cleanly even when Vietnamese IME (Unikey/EVKey) is active.
        // SAFETY: Read-only Win32 virtual-key to hardware-scancode lookup.
        let mapped = unsafe { MapVirtualKeyW(u32::from(vk), MAPVK_VK_TO_VSC) as u16 };
        let scan = if mapped != 0 {
            mapped
        } else {
            match key {
                OsuKey::Z => 0x2C,
                OsuKey::X => 0x2D,
            }
        };
        let mut flags = KEYEVENTF_SCANCODE;
        if !down {
            flags |= KEYEVENTF_KEYUP;
        }
        let input = Input {
            r#type: INPUT_KEYBOARD,
            u: InputUnion {
                ki: KeybdInput {
                    w_vk: 0,
                    w_scan: scan,
                    dw_flags: flags,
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
}

impl KeyInputBackend for Win32KeyBackend {
    type Error = std::io::Error;

    fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error> {
        #[cfg(windows)]
        {
            win32_input::send_osu_key(key, down)
        }
        #[cfg(not(windows))]
        {
            let _ = (key, down);
            Err(std::io::Error::new(
                std::io::ErrorKind::Unsupported,
                "Win32KeyBackend is only supported on Windows",
            ))
        }
    }
}

#[derive(Debug, Error)]
pub enum OsuInputError<E: std::fmt::Debug> {
    #[error("input guard rejected action: {0}")]
    Rejected(#[from] InputGuardRejection),
    #[error("key backend failed: {0:?}")]
    Backend(E),
}

/// Guarded osu! Z/X controller ensuring `release_all()` on disarm, unfocus,
/// window loss, stale frames, kill-switch activation, and [`Drop`].
pub struct OsuKeyController<B: KeyInputBackend> {
    backend: B,
    guard: OsuInputGuard,
    pressed_z: bool,
    pressed_x: bool,
}

impl<B: KeyInputBackend> OsuKeyController<B> {
    pub fn new(backend: B) -> Self {
        Self::with_guard(backend, OsuInputGuard::default())
    }

    pub fn with_guard(backend: B, guard: OsuInputGuard) -> Self {
        Self {
            backend,
            guard,
            pressed_z: false,
            pressed_x: false,
        }
    }

    pub fn backend(&self) -> &B {
        &self.backend
    }

    pub fn backend_mut(&mut self) -> &mut B {
        &mut self.backend
    }

    pub fn guard(&self) -> &OsuInputGuard {
        &self.guard
    }

    pub fn is_armed(&self) -> bool {
        self.guard.armed && !self.guard.kill_switch.is_triggered()
    }

    pub fn arm(&mut self, window: &OsuWindowState) -> Result<(), InputGuardRejection> {
        self.guard.arm(window)
    }

    pub fn disarm(&mut self) -> Result<(), B::Error> {
        self.guard.disarm();
        self.release_all()
    }

    pub fn trigger_kill_switch(&mut self) -> Result<(), B::Error> {
        self.guard.kill_switch.trigger();
        self.guard.disarm();
        self.release_all()
    }

    /// Re-verify guard invariants for the latest observed window/frame; if any
    /// check fails, immediately release all held keys and disarm.
    pub fn sync_window(
        &mut self,
        window: &OsuWindowState,
        frame_timestamp_ms: u64,
        now_ms: u64,
    ) -> Result<(), InputGuardRejection> {
        match self.guard.validate(window, frame_timestamp_ms, now_ms) {
            Ok(()) => Ok(()),
            Err(reason) => {
                let _ = self.release_all();
                if matches!(
                    reason,
                    InputGuardRejection::KillSwitchActive
                        | InputGuardRejection::WindowInvalid
                        | InputGuardRejection::WindowMismatch
                        | InputGuardRejection::ViewportChanged
                ) {
                    self.guard.disarm();
                }
                Err(reason)
            }
        }
    }

    pub fn key_down(
        &mut self,
        key: OsuKey,
        window: &OsuWindowState,
        frame_timestamp_ms: u64,
        now_ms: u64,
    ) -> Result<(), OsuInputError<B::Error>> {
        if let Err(reason) = self.sync_window(window, frame_timestamp_ms, now_ms) {
            return Err(OsuInputError::Rejected(reason));
        }
        self.backend
            .send_key(key, true)
            .map_err(OsuInputError::Backend)?;
        match key {
            OsuKey::Z => self.pressed_z = true,
            OsuKey::X => self.pressed_x = true,
        }
        Ok(())
    }

    pub fn key_up(&mut self, key: OsuKey) -> Result<(), B::Error> {
        self.backend.send_key(key, false)?;
        match key {
            OsuKey::Z => self.pressed_z = false,
            OsuKey::X => self.pressed_x = false,
        }
        Ok(())
    }

    pub fn tap(
        &mut self,
        key: OsuKey,
        window: &OsuWindowState,
        frame_timestamp_ms: u64,
        now_ms: u64,
    ) -> Result<(), OsuInputError<B::Error>> {
        self.key_down(key, window, frame_timestamp_ms, now_ms)?;
        self.key_up(key).map_err(OsuInputError::Backend)
    }

    /// Unconditionally release any held Z/X keys.
    pub fn release_all(&mut self) -> Result<(), B::Error> {
        let mut first_err: Option<B::Error> = None;
        if self.pressed_z {
            self.pressed_z = false;
            if let Err(err) = self.backend.send_key(OsuKey::Z, false) {
                first_err = Some(err);
            }
        }
        if self.pressed_x {
            self.pressed_x = false;
            if let Err(err) = self.backend.send_key(OsuKey::X, false)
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
}

impl<B: KeyInputBackend> Drop for OsuKeyController<B> {
    fn drop(&mut self) {
        let _ = self.release_all();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::rc::Rc;

    fn valid_osu_window() -> OsuWindowState {
        OsuWindowState {
            hwnd: 0x1234_5678,
            pid: 4242,
            viewport: (0, 0, 1920, 1080),
            focused: true,
            valid: true,
            minimized: false,
            elevated_mismatch: false,
        }
    }

    #[test]
    fn timing_planner_alternates_z_and_x_for_taps_and_slider_holds() {
        let mut planner = OsuTimingPlanner::new();
        assert_eq!(planner.next_key(), OsuKey::Z);

        let notes = [
            OsuNoteTiming::tap(1_000),
            OsuNoteTiming::hold(1_150, 1_400),
            OsuNoteTiming::tap(1_550),
        ];
        let events = planner.plan_sequence(&notes);
        assert_eq!(events.len(), 6);
        assert_eq!(
            events[0],
            PlannedKeyEvent {
                key: OsuKey::Z,
                at_ms: 1_000,
                down: true
            }
        );
        assert_eq!(
            events[1],
            PlannedKeyEvent {
                key: OsuKey::Z,
                at_ms: 1_025,
                down: false
            }
        );
        assert_eq!(
            events[2],
            PlannedKeyEvent {
                key: OsuKey::X,
                at_ms: 1_150,
                down: true
            }
        );
        assert_eq!(
            events[3],
            PlannedKeyEvent {
                key: OsuKey::X,
                at_ms: 1_400,
                down: false
            }
        );
        assert_eq!(
            events[4],
            PlannedKeyEvent {
                key: OsuKey::Z,
                at_ms: 1_550,
                down: true
            }
        );
        assert_eq!(
            events[5],
            PlannedKeyEvent {
                key: OsuKey::Z,
                at_ms: 1_575,
                down: false
            }
        );
        assert_eq!(Win32KeyBackend::allowed_vk(OsuKey::Z), 0x5A);
        assert_eq!(Win32KeyBackend::allowed_vk(OsuKey::X), 0x58);
    }

    #[test]
    fn controller_starts_disarmed_and_rejects_stale_frames() {
        let win = valid_osu_window();
        let mut ctrl = OsuKeyController::new(MockKeyBackend::default());
        assert!(!ctrl.is_armed());

        let err = ctrl.key_down(OsuKey::Z, &win, 1_000, 1_005).unwrap_err();
        assert!(matches!(
            err,
            OsuInputError::Rejected(InputGuardRejection::NotArmed)
        ));

        ctrl.arm(&win).unwrap();
        assert!(ctrl.is_armed());

        // Fresh frame (<= 30ms) succeeds.
        ctrl.key_down(OsuKey::Z, &win, 1_000, 1_030).unwrap();
        assert!(ctrl.backend().z_down);

        // Stale frame (> 30ms) is rejected and unconditionally releases held keys.
        let stale = ctrl.key_down(OsuKey::X, &win, 1_000, 1_031).unwrap_err();
        assert!(matches!(
            stale,
            OsuInputError::Rejected(InputGuardRejection::StaleFrame {
                age_ms: 31,
                max_age_ms: 30
            })
        ));
        assert!(!ctrl.backend().z_down);
    }

    #[test]
    fn unfocus_and_window_loss_release_held_keys_immediately() {
        let win = valid_osu_window();
        let mut ctrl = OsuKeyController::new(MockKeyBackend::default());
        ctrl.arm(&win).unwrap();

        ctrl.key_down(OsuKey::Z, &win, 2_000, 2_010).unwrap();
        assert!(ctrl.backend().z_down);

        // Unfocus must emit key-up and reject input.
        let unfocused = OsuWindowState {
            focused: false,
            ..win.clone()
        };
        let res = ctrl.sync_window(&unfocused, 2_015, 2_020);
        assert_eq!(res, Err(InputGuardRejection::WindowUnfocused));
        assert!(!ctrl.backend().z_down);
        assert_eq!(
            ctrl.backend().events.last().copied(),
            Some(MockKeyEvent {
                key: OsuKey::Z,
                down: false
            })
        );

        // Viewport drift also releases and disarms.
        ctrl.key_down(OsuKey::X, &win, 2_030, 2_035).unwrap();
        assert!(ctrl.backend().x_down);
        let moved = OsuWindowState {
            viewport: (100, 100, 1280, 720),
            ..win
        };
        assert_eq!(
            ctrl.sync_window(&moved, 2_040, 2_045),
            Err(InputGuardRejection::ViewportChanged)
        );
        assert!(!ctrl.backend().x_down);
        assert!(!ctrl.is_armed());
    }

    #[test]
    fn kill_switch_and_drop_unconditionally_release_all_keys() {
        let ks = KillSwitch::new();
        let win = valid_osu_window();
        let guard = OsuInputGuard::new(ks.clone(), DEFAULT_MAX_FRAME_AGE_MS);
        let mut ctrl = OsuKeyController::with_guard(MockKeyBackend::default(), guard);
        ctrl.arm(&win).unwrap();
        ctrl.key_down(OsuKey::Z, &win, 3_000, 3_005).unwrap();
        ctrl.key_down(OsuKey::X, &win, 3_005, 3_010).unwrap();
        assert!(ctrl.backend().z_down && ctrl.backend().x_down);

        ctrl.trigger_kill_switch().unwrap();
        assert!(!ctrl.backend().z_down);
        assert!(!ctrl.backend().x_down);
        assert!(!ctrl.is_armed());
        assert!(matches!(
            ctrl.arm(&win),
            Err(InputGuardRejection::KillSwitchActive)
        ));

        // Verify Drop releases held keys automatically.
        struct SharedBackend(Rc<RefCell<MockKeyBackend>>);
        impl KeyInputBackend for SharedBackend {
            type Error = &'static str;
            fn send_key(&mut self, key: OsuKey, down: bool) -> Result<(), Self::Error> {
                self.0.borrow_mut().send_key(key, down)
            }
        }

        let shared = Rc::new(RefCell::new(MockKeyBackend::default()));
        {
            let mut scoped = OsuKeyController::new(SharedBackend(shared.clone()));
            scoped.arm(&win).unwrap();
            scoped.key_down(OsuKey::Z, &win, 4_000, 4_005).unwrap();
            assert!(shared.borrow().z_down);
        }
        assert!(!shared.borrow().z_down);
    }
}
