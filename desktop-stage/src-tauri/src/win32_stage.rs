use std::sync::Arc;

use tauri::WebviewWindow;

use crate::stage::HotkeySpec;

/// Apply Win32 / Tauri cursor pass-through and always-on-top framing on the stage window.
pub fn apply_click_through(window: &WebviewWindow, enabled: bool) -> Result<(), String> {
    window
        .set_ignore_cursor_events(enabled)
        .map_err(|err| format!("failed to set ignore cursor events ({enabled}): {err}"))?;
    let _ = window.set_always_on_top(true);
    Ok(())
}

/// RAII handle for a global OS hotkey listener (`Ctrl+Shift+Y` panic kill-switch on Windows).
pub struct Win32HotkeyGuard {
    #[cfg(windows)]
    thread_id: u32,
    #[cfg(windows)]
    join: Option<std::thread::JoinHandle<()>>,
}

impl Win32HotkeyGuard {
    #[cfg(windows)]
    pub fn register<F>(spec: HotkeySpec, on_trigger: F) -> Result<Self, String>
    where
        F: Fn() + Send + Sync + 'static,
    {
        use std::sync::mpsc;
        use windows_sys::Win32::{
            System::Threading::GetCurrentThreadId,
            UI::{
                Input::KeyboardAndMouse::{RegisterHotKey, UnregisterHotKey},
                WindowsAndMessaging::{GetMessageW, MSG, WM_HOTKEY, WM_QUIT},
            },
        };

        let callback: Arc<dyn Fn() + Send + Sync> = Arc::new(on_trigger);
        let (tx, rx) = mpsc::channel::<Result<u32, String>>();

        let join = std::thread::Builder::new()
            .name("yuna-stage-hotkey".to_owned())
            .spawn(move || {
                // SAFETY: Calling Win32 thread-local hotkey registration and message pump on this
                // dedicated thread; HWND=null binds the hotkey to this thread's message queue.
                unsafe {
                    let tid = GetCurrentThreadId();
                    let ok = RegisterHotKey(
                        core::ptr::null_mut(),
                        spec.id,
                        spec.modifiers,
                        spec.virtual_key,
                    );
                    if ok == 0 {
                        let _ = tx.send(Err(format!(
                            "RegisterHotKey({}) failed (already registered or denied)",
                            spec.label
                        )));
                        return;
                    }
                    let _ = tx.send(Ok(tid));

                    let mut msg: MSG = core::mem::zeroed();
                    loop {
                        let status = GetMessageW(&mut msg, core::ptr::null_mut(), 0, 0);
                        if status <= 0 || msg.message == WM_QUIT {
                            break;
                        }
                        if msg.message == WM_HOTKEY && msg.wParam as i32 == spec.id {
                            callback();
                        }
                    }

                    let _ = UnregisterHotKey(core::ptr::null_mut(), spec.id);
                }
            })
            .map_err(|err| format!("failed to spawn hotkey thread: {err}"))?;

        match rx.recv() {
            Ok(Ok(thread_id)) => Ok(Self {
                thread_id,
                join: Some(join),
            }),
            Ok(Err(err)) => {
                let _ = join.join();
                Err(err)
            }
            Err(_) => {
                let _ = join.join();
                Err("hotkey thread exited unexpectedly during registration".to_owned())
            }
        }
    }

    #[cfg(not(windows))]
    pub fn register<F>(_spec: HotkeySpec, _on_trigger: F) -> Result<Self, String>
    where
        F: Fn() + Send + Sync + 'static,
    {
        Ok(Self {})
    }
}

impl Drop for Win32HotkeyGuard {
    fn drop(&mut self) {
        #[cfg(windows)]
        {
            use windows_sys::Win32::UI::WindowsAndMessaging::{PostThreadMessageW, WM_QUIT};
            // SAFETY: `self.thread_id` belongs to the live message-pump thread spawned by `register`.
            unsafe {
                if self.thread_id != 0 {
                    let _ = PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0);
                }
            }
            if let Some(join) = self.join.take() {
                let _ = join.join();
            }
        }
    }
}
