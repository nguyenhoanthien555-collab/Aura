use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, AtomicU64, Ordering},
};

use serde::{Deserialize, Serialize};
use tokio::sync::watch;

use crate::policy::{SideEffect, ToolRisk};

/// Win32 modifier mask for Ctrl (`MOD_CONTROL`).
pub const WIN32_MOD_CONTROL: u32 = 0x0002;
/// Win32 modifier mask for Shift (`MOD_SHIFT`).
pub const WIN32_MOD_SHIFT: u32 = 0x0004;
/// Win32 modifier mask for Alt (`MOD_ALT`).
pub const WIN32_MOD_ALT: u32 = 0x0001;
/// Win32 modifier mask preventing key-repeat (`MOD_NOREPEAT`).
pub const WIN32_MOD_NOREPEAT: u32 = 0x4000;
/// Win32 virtual-key code for `'Y'` (`VK_Y`).
pub const WIN32_VK_Y: u32 = 0x59;
/// Default Win32 hotkey identifier for the global Kill-Switch.
pub const DEFAULT_KILL_HOTKEY_ID: i32 = 0x5955; // "YU"

/// Companion autonomy dial (`L0`..`L4`), defaulting to `L1`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord, Hash, Deserialize, Serialize)]
pub enum AutonomyLevel {
    /// Observe-only mode: no proactive speech and no autonomous tool execution.
    L0,
    /// Default companion level: proactive speech allowed (when unsuppressed) and Safe ReadOnly tools only.
    #[default]
    L1,
    /// Co-pilot mode: may propose Safe/Sensitive tools, requiring explicit approval for Sensitive/Dangerous.
    L2,
    /// Trusted workflow mode: auto-executes allowlisted Safe & Sensitive tools; Dangerous still requires approval.
    L3,
    /// Full companion mode: full autonomous access across allowlisted tools per `ToolPolicy`.
    L4,
}

impl AutonomyLevel {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::L0 => "L0",
            Self::L1 => "L1",
            Self::L2 => "L2",
            Self::L3 => "L3",
            Self::L4 => "L4",
        }
    }

    pub fn parse(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "l0" | "0" | "observe" | "observe_only" => Some(Self::L0),
            "l1" | "1" | "speak_and_safe_read" | "default" => Some(Self::L1),
            "l2" | "2" | "copilot" | "copilot_confirm" => Some(Self::L2),
            "l3" | "3" | "trusted" | "trusted_workflow" => Some(Self::L3),
            "l4" | "4" | "full" | "full_companion" => Some(Self::L4),
            _ => None,
        }
    }

    pub const fn allows_proactive_speech(self) -> bool {
        !matches!(self, Self::L0)
    }

    pub const fn allows_autonomous_tools(self) -> bool {
        !matches!(self, Self::L0)
    }

    /// Whether an autonomous call with `(risk, side_effect)` is permitted to be considered at all
    /// (either auto-executed or queued for confirmation) under this dial level.
    pub const fn permits_autonomous_tool(self, risk: ToolRisk, side_effect: SideEffect) -> bool {
        match self {
            Self::L0 => false,
            Self::L1 => matches!((risk, side_effect), (ToolRisk::Safe, SideEffect::ReadOnly)),
            Self::L2 | Self::L3 => !matches!(risk, ToolRisk::Dangerous),
            Self::L4 => true,
        }
    }

    /// Whether an autonomous call with `(risk, side_effect)` may auto-execute without confirmation.
    pub const fn can_auto_execute_autonomous(
        self,
        risk: ToolRisk,
        side_effect: SideEffect,
    ) -> bool {
        match self {
            Self::L0 => false,
            Self::L1 => matches!((risk, side_effect), (ToolRisk::Safe, SideEffect::ReadOnly)),
            Self::L2 => matches!(risk, ToolRisk::Safe),
            Self::L3 | Self::L4 => !matches!(risk, ToolRisk::Dangerous),
        }
    }
}

/// Snapshot broadcast over `tokio::sync::watch` whenever `KillSwitch` changes state.
#[derive(Clone, Debug, Default, PartialEq, Eq, Deserialize, Serialize)]
pub struct KillSignal {
    pub active: bool,
    pub reason: String,
    pub generation: u64,
}

/// Lock-free atomic + async `watch` global Kill-Switch for `< 5ms` cancellation across tasks.
#[derive(Clone, Debug)]
pub struct KillSwitch {
    active: Arc<AtomicBool>,
    generation: Arc<AtomicU64>,
    tx: Arc<watch::Sender<KillSignal>>,
    // Keeps the watch channel open even when no external subscribers are currently attached.
    _keepalive: watch::Receiver<KillSignal>,
}

impl Default for KillSwitch {
    fn default() -> Self {
        Self::new()
    }
}

impl KillSwitch {
    pub fn new() -> Self {
        let (tx, keepalive) = watch::channel(KillSignal::default());
        Self {
            active: Arc::new(AtomicBool::new(false)),
            generation: Arc::new(AtomicU64::new(0)),
            tx: Arc::new(tx),
            _keepalive: keepalive,
        }
    }

    /// Immediately engage the Kill-Switch and broadcast to all subscribers.
    pub fn trigger(&self, reason: impl Into<String>) -> u64 {
        self.active.store(true, Ordering::SeqCst);
        let generation = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        let _ = self.tx.send(KillSignal {
            active: true,
            reason: reason.into(),
            generation,
        });
        generation
    }

    /// Clear the Kill-Switch so normal autonomy may resume.
    pub fn reset(&self) -> u64 {
        self.active.store(false, Ordering::SeqCst);
        let generation = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        let _ = self.tx.send(KillSignal {
            active: false,
            reason: String::new(),
            generation,
        });
        generation
    }

    pub fn is_triggered(&self) -> bool {
        self.active.load(Ordering::SeqCst)
    }

    /// Exposes the underlying lock-free atomic kill flag so low-level hardware guards
    /// (such as `yuna-world`'s osu! input guard) share the exact same `< 2ms` abort signal.
    pub fn active_flag(&self) -> Arc<AtomicBool> {
        Arc::clone(&self.active)
    }

    pub fn snapshot(&self) -> KillSignal {
        self.tx.borrow().clone()
    }

    pub fn subscribe(&self) -> watch::Receiver<KillSignal> {
        self.tx.subscribe()
    }

    /// Resolves immediately if already triggered, or as soon as `trigger()` is called.
    pub async fn wait_until_triggered(&self) -> KillSignal {
        if self.is_triggered() {
            return self.snapshot();
        }
        let mut rx = self.subscribe();
        loop {
            {
                let current = rx.borrow_and_update();
                if current.active || self.is_triggered() {
                    return current.clone();
                }
            }
            if rx.changed().await.is_err() {
                return self.snapshot();
            }
        }
    }
}

/// Platform-neutral global hotkey specification (defaulting to Windows `Ctrl+Shift+Y`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct HotkeySpec {
    pub id: i32,
    pub modifiers: u32,
    pub virtual_key: u32,
    pub label: &'static str,
}

impl HotkeySpec {
    pub const fn ctrl_shift_y() -> Self {
        Self {
            id: DEFAULT_KILL_HOTKEY_ID,
            modifiers: WIN32_MOD_CONTROL | WIN32_MOD_SHIFT | WIN32_MOD_NOREPEAT,
            virtual_key: WIN32_VK_Y,
            label: "Ctrl+Shift+Y",
        }
    }

    pub fn matches_key_combo(&self, ctrl: bool, shift: bool, alt: bool, key: &str) -> bool {
        let want_ctrl = (self.modifiers & WIN32_MOD_CONTROL) != 0;
        let want_shift = (self.modifiers & WIN32_MOD_SHIFT) != 0;
        let want_alt = (self.modifiers & WIN32_MOD_ALT) != 0;
        ctrl == want_ctrl
            && shift == want_shift
            && alt == want_alt
            && key.trim().eq_ignore_ascii_case("y")
    }

    pub const fn matches_win32_hotkey(&self, hotkey_id: i32, modifiers: u32, vk: u32) -> bool {
        let mask = WIN32_MOD_CONTROL | WIN32_MOD_SHIFT | WIN32_MOD_ALT;
        hotkey_id == self.id
            && (modifiers & mask) == (self.modifiers & mask)
            && vk == self.virtual_key
    }
}

pub type HotkeyCallback = Arc<dyn Fn() + Send + Sync>;

/// Safe abstraction for binding an OS/UI hotkey (`Ctrl+Shift+Y`) to `KillSwitch::trigger`.
/// Keeps `yuna-agent` free of `unsafe` while letting `desktop-stage` / `yuna-transport`
/// plug in native Win32 or Tauri global-shortcut registration.
pub trait HotkeyBackend: Send + Sync {
    fn register(&self, spec: HotkeySpec, on_trigger: HotkeyCallback) -> Result<(), String>;
    fn unregister(&self, hotkey_id: i32);
}

/// RAII handle that unregisters the Kill-Switch hotkey on drop.
pub struct HotkeyRegistration {
    spec: HotkeySpec,
    backend: Arc<dyn HotkeyBackend>,
}

impl HotkeyRegistration {
    pub fn spec(&self) -> HotkeySpec {
        self.spec
    }
}

impl Drop for HotkeyRegistration {
    fn drop(&mut self) {
        self.backend.unregister(self.spec.id);
    }
}

/// Register the global `Ctrl+Shift+Y` Kill-Switch hotkey against a `HotkeyBackend`.
pub fn register_kill_switch_hotkey(
    kill_switch: &KillSwitch,
    backend: Arc<dyn HotkeyBackend>,
) -> Result<HotkeyRegistration, String> {
    let spec = HotkeySpec::ctrl_shift_y();
    let ks = kill_switch.clone();
    let callback: HotkeyCallback = Arc::new(move || {
        ks.trigger(format!("hotkey:{}", spec.label));
    });
    backend.register(spec, callback)?;
    Ok(HotkeyRegistration { spec, backend })
}

/// Deterministic in-memory hotkey backend for tests and headless environments.
#[derive(Default)]
pub struct InMemoryHotkeyBackend {
    bindings: Mutex<Vec<(HotkeySpec, HotkeyCallback)>>,
}

impl InMemoryHotkeyBackend {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn is_registered(&self, hotkey_id: i32) -> bool {
        self.bindings
            .lock()
            .expect("hotkey lock")
            .iter()
            .any(|(spec, _)| spec.id == hotkey_id)
    }

    pub fn simulate_press(&self, hotkey_id: i32) -> bool {
        let callback = {
            let guard = self.bindings.lock().expect("hotkey lock");
            guard
                .iter()
                .find(|(spec, _)| spec.id == hotkey_id)
                .map(|(_, cb)| Arc::clone(cb))
        };
        if let Some(cb) = callback {
            cb();
            true
        } else {
            false
        }
    }
}

impl HotkeyBackend for InMemoryHotkeyBackend {
    fn register(&self, spec: HotkeySpec, on_trigger: HotkeyCallback) -> Result<(), String> {
        let mut guard = self.bindings.lock().expect("hotkey lock");
        guard.retain(|(existing, _)| existing.id != spec.id);
        guard.push((spec, on_trigger));
        Ok(())
    }

    fn unregister(&self, hotkey_id: i32) {
        let mut guard = self.bindings.lock().expect("hotkey lock");
        guard.retain(|(existing, _)| existing.id != hotkey_id);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    #[test]
    fn autonomy_level_defaults_to_l1_and_enforces_dial_matrix() {
        assert_eq!(AutonomyLevel::default(), AutonomyLevel::L1);
        assert_eq!(AutonomyLevel::parse("L3"), Some(AutonomyLevel::L3));
        assert!(!AutonomyLevel::L0.allows_proactive_speech());
        assert!(AutonomyLevel::L1.allows_proactive_speech());

        assert!(!AutonomyLevel::L0.permits_autonomous_tool(ToolRisk::Safe, SideEffect::ReadOnly));
        assert!(AutonomyLevel::L1.permits_autonomous_tool(ToolRisk::Safe, SideEffect::ReadOnly));
        assert!(!AutonomyLevel::L1.permits_autonomous_tool(ToolRisk::Safe, SideEffect::Mutating));
        assert!(AutonomyLevel::L2.permits_autonomous_tool(ToolRisk::Sensitive, SideEffect::Mutating));
        assert!(!AutonomyLevel::L2.can_auto_execute_autonomous(ToolRisk::Sensitive, SideEffect::Mutating));
        assert!(AutonomyLevel::L3.can_auto_execute_autonomous(ToolRisk::Sensitive, SideEffect::Mutating));
        assert!(!AutonomyLevel::L4.can_auto_execute_autonomous(ToolRisk::Dangerous, SideEffect::External));
        assert!(AutonomyLevel::L4.permits_autonomous_tool(ToolRisk::Dangerous, SideEffect::External));
    }

    #[test]
    fn hotkey_spec_and_registration_trigger_kill_switch_and_cleanup_on_drop() {
        let spec = HotkeySpec::ctrl_shift_y();
        assert!(spec.matches_key_combo(true, true, false, "Y"));
        assert!(!spec.matches_key_combo(true, false, false, "y"));
        assert!(spec.matches_win32_hotkey(
            DEFAULT_KILL_HOTKEY_ID,
            WIN32_MOD_CONTROL | WIN32_MOD_SHIFT,
            WIN32_VK_Y
        ));

        let ks = KillSwitch::new();
        let backend = Arc::new(InMemoryHotkeyBackend::new());
        {
            let _reg = register_kill_switch_hotkey(&ks, backend.clone()).unwrap();
            assert!(backend.is_registered(DEFAULT_KILL_HOTKEY_ID));
            assert!(!ks.is_triggered());
            assert!(backend.simulate_press(DEFAULT_KILL_HOTKEY_ID));
            assert!(ks.is_triggered());
            assert_eq!(ks.snapshot().reason, "hotkey:Ctrl+Shift+Y");
        }
        assert!(!backend.is_registered(DEFAULT_KILL_HOTKEY_ID));
    }

    #[tokio::test]
    async fn kill_switch_broadcasts_cancellation_in_under_5ms() {
        let ks = KillSwitch::new();
        let waiter_ks = ks.clone();
        let (ready_tx, ready_rx) = tokio::sync::oneshot::channel::<()>();

        let handle = tokio::spawn(async move {
            let mut rx = waiter_ks.subscribe();
            let _ = ready_tx.send(());
            loop {
                if rx.borrow_and_update().active {
                    return Instant::now();
                }
                if rx.changed().await.is_err() {
                    panic!("watch channel closed");
                }
            }
        });

        ready_rx.await.unwrap();
        let triggered_at = Instant::now();
        ks.trigger("emergency_stop");
        let observed_at = handle.await.unwrap();
        let elapsed = observed_at.saturating_duration_since(triggered_at);
        assert!(
            elapsed.as_millis() < 5,
            "KillSwitch broadcast exceeded 5ms: {elapsed:?}"
        );
    }
}
