pub mod commands;
pub mod stage;
pub mod win32_stage;

use std::sync::{
    Mutex,
    atomic::{AtomicBool, Ordering},
};

use tauri::{
    Emitter, LogicalSize, Manager, Size,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::TrayIconBuilder,
};

use crate::{
    commands::{
        KillSwitchState, StageState, fetch_mind_state, get_stage_config, load_default_vrm,
        reset_kill_switch, set_autonomy_level, set_click_through, step_mind_tick,
        trigger_kill_switch,
    },
    stage::{
        AutonomyLevel, HotkeySpec, build_autonomy_payload, build_kill_trigger_payload,
        endpoint_url, parse_stage_cli_args,
    },
    win32_stage::{Win32HotkeyGuard, apply_click_through},
};

const TRAY_TOGGLE_CLICK_THROUGH: &str = "toggle_click_through";
const TRAY_TOGGLE_ALWAYS_ON_TOP: &str = "toggle_always_on_top";
const TRAY_AUTONOMY_L0: &str = "autonomy_l0";
const TRAY_AUTONOMY_L1: &str = "autonomy_l1";
const TRAY_AUTONOMY_L3: &str = "autonomy_l3";
const TRAY_PANIC_KILL: &str = "panic_kill_switch";
const TRAY_QUIT: &str = "quit";

struct HotkeyHolder(#[allow(dead_code)] Mutex<Option<Win32HotkeyGuard>>);
struct AlwaysOnTopState(AtomicBool);

fn spawn_backend_autonomy_sync(state: &StageState, level: AutonomyLevel) {
    let cfg = state.config_snapshot();
    let http = state.http.clone();
    let Ok(payload) = build_autonomy_payload(level.as_str()) else {
        return;
    };
    let Ok(url) = endpoint_url(&cfg.backend_url, "/api/autonomy/level") else {
        return;
    };
    tauri::async_runtime::spawn(async move {
        let _ = http.post(url).json(&payload).send().await;
    });
}

fn spawn_backend_kill_sync(state: &StageState, reason: &str) {
    let cfg = state.config_snapshot();
    let http = state.http.clone();
    let payload = build_kill_trigger_payload(Some(reason));
    let Ok(url) = endpoint_url(&cfg.backend_url, "/api/autonomy/kill") else {
        return;
    };
    tauri::async_runtime::spawn(async move {
        let _ = http.post(url).json(&payload).send().await;
    });
}

fn fire_panic_kill(app: &tauri::AppHandle, reason: &str) {
    let state = app.state::<StageState>();
    state.set_kill_switch_flag(true, reason);
    let payload = KillSwitchState {
        active: true,
        reason: reason.to_owned(),
        generation: 1,
    };
    let _ = app.emit("yuna://kill-switch", &payload);
    spawn_backend_kill_sync(&state, reason);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let cli_args = parse_stage_cli_args(std::env::args().skip(1)).unwrap_or_default();

    tauri::Builder::default()
        .manage(StageState::new())
        .manage(AlwaysOnTopState(AtomicBool::new(cli_args.always_on_top)))
        .setup(move |app| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.set_title(&cli_args.title);
                let _ = win.set_size(Size::Logical(LogicalSize::new(
                    f64::from(cli_args.width),
                    f64::from(cli_args.height),
                )));
                let _ = win.set_always_on_top(cli_args.always_on_top);
                if let Some(ref stage_url) = cli_args.url
                    && let Ok(parsed_url) = tauri::Url::parse(stage_url)
                {
                    let _ = win.navigate(parsed_url);
                }
            }

            let toggle_click = MenuItem::with_id(
                app,
                TRAY_TOGGLE_CLICK_THROUGH,
                "Toggle Click-Through",
                true,
                None::<&str>,
            )?;
            let toggle_top = MenuItem::with_id(
                app,
                TRAY_TOGGLE_ALWAYS_ON_TOP,
                "Toggle Always on Top",
                true,
                None::<&str>,
            )?;
            let l0_item = MenuItem::with_id(
                app,
                TRAY_AUTONOMY_L0,
                "Autonomy: L0 (Observe)",
                true,
                None::<&str>,
            )?;
            let l1_item = MenuItem::with_id(
                app,
                TRAY_AUTONOMY_L1,
                "Autonomy: L1 (Default)",
                true,
                None::<&str>,
            )?;
            let l3_item = MenuItem::with_id(
                app,
                TRAY_AUTONOMY_L3,
                "Autonomy: L3 (Trusted)",
                true,
                None::<&str>,
            )?;
            let kill_item = MenuItem::with_id(
                app,
                TRAY_PANIC_KILL,
                "Panic Kill-Switch (Ctrl+Shift+Y)",
                true,
                None::<&str>,
            )?;
            let quit_item = MenuItem::with_id(app, TRAY_QUIT, "Quit", true, None::<&str>)?;

            let sep1 = PredefinedMenuItem::separator(app)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(
                app,
                &[
                    &toggle_click,
                    &toggle_top,
                    &sep1,
                    &l0_item,
                    &l1_item,
                    &l3_item,
                    &sep2,
                    &kill_item,
                    &quit_item,
                ],
            )?;

            let mut tray_builder = TrayIconBuilder::with_id("yuna-stage-tray")
                .tooltip("YUNA Live Stage")
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    TRAY_TOGGLE_CLICK_THROUGH => {
                        let state = app.state::<StageState>();
                        let next = !state.config_snapshot().click_through;
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = apply_click_through(&win, next);
                        }
                        state.set_click_through_flag(next);
                        let _ = app.emit("yuna://click-through", next);
                    }
                    TRAY_TOGGLE_ALWAYS_ON_TOP => {
                        let top_state = app.state::<AlwaysOnTopState>();
                        let next = !top_state.0.load(Ordering::Relaxed);
                        top_state.0.store(next, Ordering::Relaxed);
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.set_always_on_top(next);
                        }
                    }
                    TRAY_AUTONOMY_L0 => {
                        let state = app.state::<StageState>();
                        state.set_autonomy_flag(AutonomyLevel::L0.as_str());
                        let _ = app.emit("yuna://autonomy-level", "L0");
                        spawn_backend_autonomy_sync(&state, AutonomyLevel::L0);
                    }
                    TRAY_AUTONOMY_L1 => {
                        let state = app.state::<StageState>();
                        state.set_autonomy_flag(AutonomyLevel::L1.as_str());
                        let _ = app.emit("yuna://autonomy-level", "L1");
                        spawn_backend_autonomy_sync(&state, AutonomyLevel::L1);
                    }
                    TRAY_AUTONOMY_L3 => {
                        let state = app.state::<StageState>();
                        state.set_autonomy_flag(AutonomyLevel::L3.as_str());
                        let _ = app.emit("yuna://autonomy-level", "L3");
                        spawn_backend_autonomy_sync(&state, AutonomyLevel::L3);
                    }
                    TRAY_PANIC_KILL => {
                        fire_panic_kill(app, "tray_panic_kill");
                    }
                    TRAY_QUIT => {
                        app.exit(0);
                    }
                    _ => {}
                });

            if let Some(icon) = app.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            let _tray = tray_builder.build(app)?;

            let app_handle = app.handle().clone();
            let guard = Win32HotkeyGuard::register(HotkeySpec::ctrl_shift_y(), move || {
                fire_panic_kill(&app_handle, "hotkey_ctrl_shift_y");
            })
            .ok();
            app.manage(HotkeyHolder(Mutex::new(guard)));

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_stage_config,
            set_click_through,
            fetch_mind_state,
            set_autonomy_level,
            trigger_kill_switch,
            reset_kill_switch,
            step_mind_tick,
            load_default_vrm,
        ])
        .run(tauri::generate_context!())
        .expect("error while running YUNA Desktop Stage");
}
