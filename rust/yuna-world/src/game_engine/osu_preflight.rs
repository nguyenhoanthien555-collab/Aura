use std::{
    env, fs,
    path::{Path, PathBuf},
    time::Duration,
};

use serde::{Deserialize, Serialize};

use crate::game_engine::{
    osu_actuator::{OsuActuatorBackend, Win32OsuActuator},
    osu_beatmap::{OSU_PLAYFIELD_HEIGHT, OSU_PLAYFIELD_WIDTH, OsuPlayfieldTransform},
    osu_state::{OsuWindowState, Win32OsuWindowReader},
};

/// Persisted live playfield & audio timing calibration (`data/osu_calibration.json`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuCalibrationConfig {
    /// Horizontal physical-pixel offset applied on top of `OsuPlayfieldTransform`.
    pub offset_x_px: i32,
    /// Vertical physical-pixel offset applied on top of `OsuPlayfieldTransform`.
    pub offset_y_px: i32,
    /// Multiplicative playfield scale tweak (default `1.0`).
    pub scale_mult: f64,
    /// Global audio timing offset in milliseconds (`+` hits later, `-` hits earlier).
    pub audio_offset_ms: i64,
}

impl Default for OsuCalibrationConfig {
    fn default() -> Self {
        Self {
            offset_x_px: 0,
            offset_y_px: 0,
            scale_mult: 1.0,
            audio_offset_ms: 0,
        }
    }
}

impl OsuCalibrationConfig {
    pub fn sanitized(&self) -> Self {
        Self {
            offset_x_px: self.offset_x_px.clamp(-200, 200),
            offset_y_px: self.offset_y_px.clamp(-200, 200),
            scale_mult: if self.scale_mult.is_finite() {
                self.scale_mult.clamp(0.75, 1.25)
            } else {
                1.0
            },
            audio_offset_ms: self.audio_offset_ms.clamp(-400, 400),
        }
    }

    pub fn load_from(path: &Path) -> Self {
        fs::read_to_string(path)
            .ok()
            .and_then(|raw| serde_json::from_str::<Self>(&raw).ok())
            .map(|c| c.sanitized())
            .unwrap_or_default()
    }

    pub fn save_to(&self, path: &Path) -> Result<(), String> {
        let clean = self.sanitized();
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("không tạo được thư mục calibration: {e}"))?;
        }
        let body = serde_json::to_string_pretty(&clean)
            .map_err(|e| format!("không serialize được calibration: {e}"))?;
        fs::write(path, body).map_err(|e| format!("không lưu được calibration: {e}"))
    }
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct ParsedLazerFrameworkIni {
    pub window_mode: Option<String>,
    pub raw_input: Option<bool>,
    pub cursor_sensitivity: Option<f64>,
    pub confine_mouse_mode: Option<String>,
    pub width: Option<u32>,
    pub height: Option<u32>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ParsedLazerGameIni {
    pub has_username: bool,
    pub has_saved_token: bool,
}

impl ParsedLazerGameIni {
    pub const fn looks_guest_offline(&self) -> bool {
        !self.has_saved_token
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PreflightIssue {
    pub code: String,
    /// `"blocker"` or `"warning"`
    pub severity: String,
    pub message_vi: String,
    pub auto_fixable: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuPreflightReport {
    pub dpi_aware: bool,
    pub osu_installed: bool,
    pub osu_exe_path: Option<String>,
    pub osu_appdata_dir: Option<String>,
    pub osu_running: bool,
    pub osu_focused: bool,
    pub osu_minimized: bool,
    pub osu_viewport: Option<(i32, i32, i32, i32)>,
    pub elevation_mismatch: bool,
    pub window_mode: Option<String>,
    pub raw_input_enabled: Option<bool>,
    pub mouse_sensitivity: Option<f64>,
    pub guest_offline_verified: bool,
    pub tosu_connected: bool,
    pub sync_mode: String,
    pub issues: Vec<PreflightIssue>,
    pub ready_for_live: bool,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PreflightFixReport {
    pub patched: bool,
    pub backup_path: Option<String>,
    pub changes: Vec<String>,
    pub message_vi: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct CalibrationProbePoint {
    pub label: String,
    pub target_x: i32,
    pub target_y: i32,
    pub observed_x: Option<i32>,
    pub observed_y: Option<i32>,
    pub error_px: Option<f64>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuCalibrationProbeResult {
    pub ok: bool,
    pub viewport: (i32, i32, i32, i32),
    pub max_error_px: f64,
    pub points: Vec<CalibrationProbePoint>,
    pub message_vi: String,
}

pub fn default_osu_appdata_dir() -> Option<PathBuf> {
    if let Ok(explicit) = env::var("YUNA_OSU_APPDATA_DIR") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            let p = PathBuf::from(trimmed);
            if p.is_dir() {
                return Some(p);
            }
        }
    }
    env::var("APPDATA")
        .ok()
        .map(|base| Path::new(&base).join("osu"))
        .filter(|p| p.is_dir())
}

pub fn parse_framework_ini(raw: &str) -> ParsedLazerFrameworkIni {
    let mut cfg = ParsedLazerFrameworkIni::default();
    for line in raw.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') || trimmed.starts_with(';') {
            continue;
        }
        let Some((k, v)) = trimmed.split_once('=') else {
            continue;
        };
        let key = k.trim();
        let val = v.trim();
        match key {
            "WindowMode" => {
                if !val.is_empty() {
                    cfg.window_mode = Some(val.to_owned());
                }
            }
            "RawInput" | "UseRelativeMode" => {
                if let Some(b) = parse_ini_bool(val) {
                    // If either RawInput or UseRelativeMode is true, mark raw_input enabled.
                    cfg.raw_input = Some(cfg.raw_input.unwrap_or(false) || b);
                }
            }
            "CursorSensitivity" | "MouseSensitivity" | "Sensitivity" => {
                if let Ok(num) = val.parse::<f64>()
                    && num.is_finite()
                {
                    cfg.cursor_sensitivity = Some(num);
                }
            }
            "ConfineMouseMode" => {
                if !val.is_empty() {
                    cfg.confine_mouse_mode = Some(val.to_owned());
                }
            }
            "WidthFullscreen" | "Width" => {
                if cfg.width.is_none()
                    && let Ok(n) = val.parse::<u32>()
                {
                    cfg.width = Some(n);
                }
            }
            "HeightFullscreen" | "Height" => {
                if cfg.height.is_none()
                    && let Ok(n) = val.parse::<u32>()
                {
                    cfg.height = Some(n);
                }
            }
            _ => {}
        }
    }
    cfg
}

pub fn parse_game_ini(raw: &str) -> ParsedLazerGameIni {
    let mut cfg = ParsedLazerGameIni::default();
    for line in raw.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') || trimmed.starts_with(';') {
            continue;
        }
        let Some((k, v)) = trimmed.split_once('=') else {
            continue;
        };
        let key = k.trim();
        let val = v.trim();
        match key {
            "Username" => cfg.has_username = !val.is_empty(),
            "Token" => cfg.has_saved_token = !val.is_empty(),
            _ => {}
        }
    }
    cfg
}

fn parse_ini_bool(val: &str) -> Option<bool> {
    match val.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Some(true),
        "0" | "false" | "no" | "off" => Some(false),
        _ => None,
    }
}

/// Evaluates `osu!lazer` runtime readiness from live window state, `framework.ini`, `game.ini`,
/// and telemetry bridge state without mutating any OS state.
#[allow(clippy::too_many_arguments)]
pub fn evaluate_preflight(
    dpi_aware: bool,
    osu_exe_path: Option<String>,
    osu_appdata_dir: Option<&Path>,
    window: &OsuWindowState,
    tosu_connected: bool,
    tosu_bancho_logged_in: Option<bool>,
    guest_offline_confirmed: bool,
) -> OsuPreflightReport {
    let fw_cfg = osu_appdata_dir
        .and_then(|d| fs::read_to_string(d.join("framework.ini")).ok())
        .map(|raw| parse_framework_ini(&raw))
        .unwrap_or_default();
    let game_cfg = osu_appdata_dir
        .and_then(|d| fs::read_to_string(d.join("game.ini")).ok())
        .map(|raw| parse_game_ini(&raw))
        .unwrap_or_default();

    let mut issues = Vec::new();
    let osu_installed = osu_exe_path.is_some();

    if !osu_installed && !window.valid {
        issues.push(PreflightIssue {
            code: "osu_not_installed".to_owned(),
            severity: "blocker".to_owned(),
            message_vi:
                "Chưa tìm thấy osu!lazer (osu!.exe). Hãy cài osu!lazer hoặc cấu hình YUNA_OSU_PATH."
                    .to_owned(),
            auto_fixable: false,
        });
    }

    if window.elevated_mismatch {
        issues.push(PreflightIssue {
            code: "uipi_elevation_mismatch".to_owned(),
            severity: "blocker".to_owned(),
            message_vi: "osu! đang chạy quyền Administrator cao hơn Yuna nên Windows sẽ chặn SendInput. Hãy tắt Run as Administrator trên osu!.exe.".to_owned(),
            auto_fixable: false,
        });
    }

    if fw_cfg.raw_input == Some(true) {
        issues.push(PreflightIssue {
            code: "raw_input_enabled".to_owned(),
            severity: "warning".to_owned(),
            message_vi: "osu!lazer đang bật RawInput (dễ lệch hoặc chặn chuột ảo). Bấm 'Tự chỉnh tối ưu' khi game đang đóng để tắt RawInput.".to_owned(),
            auto_fixable: true,
        });
    }

    if let Some(sens) = fw_cfg.cursor_sensitivity
        && (sens - 1.0).abs() > 0.02
    {
        issues.push(PreflightIssue {
            code: "mouse_sensitivity_not_1".to_owned(),
            severity: "warning".to_owned(),
            message_vi: format!(
                "Độ nhạy chuột trong osu!lazer đang là {sens:.2}x (khuyên dùng 1.0x để tọa độ tuyệt đối không bị lệch)."
            ),
            auto_fixable: true,
        });
    }

    if fw_cfg
        .window_mode
        .as_deref()
        .is_some_and(|m| m.eq_ignore_ascii_case("Fullscreen"))
    {
        issues.push(PreflightIssue {
            code: "exclusive_fullscreen".to_owned(),
            severity: "warning".to_owned(),
            message_vi: "osu!lazer đang để Fullscreen độc quyền — khuyên đổi sang Borderless để không che YUNA Live Stage và chuyển focus mượt hơn.".to_owned(),
            auto_fixable: true,
        });
    }

    let online_detected = match tosu_bancho_logged_in {
        Some(true) => true,
        Some(false) => false,
        None => !game_cfg.looks_guest_offline(),
    };
    let guest_offline_verified = !online_detected && (guest_offline_confirmed || tosu_bancho_logged_in == Some(false) || game_cfg.looks_guest_offline());

    if online_detected {
        issues.push(PreflightIssue {
            code: "bancho_logged_in".to_owned(),
            severity: "blocker".to_owned(),
            message_vi: "Phát hiện tài khoản Bancho đang đăng nhập/lưu token trong osu!lazer. Bắt buộc đăng xuất (Guest / Offline) trước khi bật AI chơi thật để bảo vệ tài khoản!".to_owned(),
            auto_fixable: false,
        });
    }

    if !tosu_connected {
        issues.push(PreflightIssue {
            code: "tosu_disconnected".to_owned(),
            severity: "warning".to_owned(),
            message_vi: "Chưa kết nối tosu (127.0.0.1:24050) — Yuna sẽ dùng chế độ dự phòng Visual/Audio Sync. Cài hoặc mở tosu.exe để đồng bộ nhịp ±2ms & đọc combo/HP thật.".to_owned(),
            auto_fixable: false,
        });
    }

    let has_blocker = issues.iter().any(|i| i.severity == "blocker");
    let ready_for_live = !has_blocker;

    OsuPreflightReport {
        dpi_aware,
        osu_installed,
        osu_exe_path,
        osu_appdata_dir: osu_appdata_dir.map(|p| p.to_string_lossy().replace('\\', "/")),
        osu_running: window.valid,
        osu_focused: window.focused,
        osu_minimized: window.minimized,
        osu_viewport: window.valid.then_some(window.viewport),
        elevation_mismatch: window.elevated_mismatch,
        window_mode: fw_cfg.window_mode,
        raw_input_enabled: fw_cfg.raw_input,
        mouse_sensitivity: fw_cfg.cursor_sensitivity,
        guest_offline_verified,
        tosu_connected,
        sync_mode: if tosu_connected {
            "tosu_realtime".to_owned()
        } else {
            "visual_audio_fallback".to_owned()
        },
        issues,
        ready_for_live,
    }
}

/// Safely patches `%APPDATA%\osu\framework.ini` (with `.yuna.bak` backup) to optimize
/// `osu!lazer` for Yuna (`WindowMode = Borderless`, `RawInput = 0`, `CursorSensitivity = 1`).
/// Refuses to patch if `osu_is_running` is true because `osu!lazer` overwrites INI files on exit.
pub fn apply_safe_lazer_config_fix(
    osu_appdata_dir: &Path,
    osu_is_running: bool,
) -> Result<PreflightFixReport, String> {
    if osu_is_running {
        return Err(
            "Vui lòng đóng osu!lazer trước khi bấm 'Tự chỉnh tối ưu' (vì osu!lazer sẽ ghi đè framework.ini lúc thoát)."
                .to_owned(),
        );
    }
    let ini_path = osu_appdata_dir.join("framework.ini");
    if !ini_path.is_file() {
        return Err(format!(
            "Không tìm thấy {} — hãy mở osu!lazer ít nhất 1 lần rồi đóng lại.",
            ini_path.display()
        ));
    }
    let original = fs::read_to_string(&ini_path)
        .map_err(|e| format!("Không đọc được framework.ini: {e}"))?;

    let backup_path = osu_appdata_dir.join("framework.ini.yuna.bak");
    fs::write(&backup_path, &original)
        .map_err(|e| format!("Không tạo được bản backup framework.ini.yuna.bak: {e}"))?;

    let mut changes = Vec::new();
    let mut saw_window_mode = false;
    let mut saw_raw_input = false;
    let mut out_lines: Vec<String> = Vec::new();

    for line in original.lines() {
        let trimmed = line.trim();
        if let Some((raw_k, raw_v)) = trimmed.split_once('=') {
            let key = raw_k.trim();
            let val = raw_v.trim();
            match key {
                "WindowMode" => {
                    saw_window_mode = true;
                    if !val.eq_ignore_ascii_case("Borderless") && !val.eq_ignore_ascii_case("Windowed")
                    {
                        changes.push(format!("WindowMode: {val} -> Borderless"));
                        out_lines.push("WindowMode = Borderless".to_owned());
                        continue;
                    }
                }
                "RawInput" => {
                    saw_raw_input = true;
                    if parse_ini_bool(val) == Some(true) {
                        changes.push("RawInput: 1 -> 0".to_owned());
                        out_lines.push("RawInput = 0".to_owned());
                        continue;
                    }
                }
                "UseRelativeMode" => {
                    if parse_ini_bool(val) == Some(true) {
                        changes.push("UseRelativeMode: 1 -> 0".to_owned());
                        out_lines.push("UseRelativeMode = 0".to_owned());
                        continue;
                    }
                }
                "CursorSensitivity" | "MouseSensitivity"
                    if val.parse::<f64>().is_ok_and(|s| (s - 1.0).abs() > 0.02) =>
                {
                    changes.push(format!("{key}: {val} -> 1.0"));
                    out_lines.push(format!("{key} = 1.0"));
                    continue;
                }
                _ => {}
            }
        }
        out_lines.push(line.to_owned());
    }

    if !saw_window_mode {
        changes.push("WindowMode = Borderless (added)".to_owned());
        out_lines.push("WindowMode = Borderless".to_owned());
    }
    if !saw_raw_input {
        changes.push("RawInput = 0 (added)".to_owned());
        out_lines.push("RawInput = 0".to_owned());
    }

    if changes.is_empty() {
        return Ok(PreflightFixReport {
            patched: false,
            backup_path: Some(backup_path.to_string_lossy().replace('\\', "/")),
            changes,
            message_vi: "Cấu hình osu!lazer (framework.ini) đã tối ưu sẵn cho Yuna.".to_owned(),
        });
    }

    let mut content = out_lines.join("\n");
    content.push('\n');
    fs::write(&ini_path, content).map_err(|e| format!("Không ghi được framework.ini: {e}"))?;

    Ok(PreflightFixReport {
        patched: true,
        backup_path: Some(backup_path.to_string_lossy().replace('\\', "/")),
        changes: changes.clone(),
        message_vi: format!(
            "Đã sao lưu framework.ini.yuna.bak và tối ưu osu!lazer ({}).",
            changes.join(", ")
        ),
    })
}

/// Moves the real Windows cursor across center + 4 corners of the `osu!` playfield inside
/// the currently bound `osu!` client viewport and compares `GetCursorPos` against target pixels
/// to verify DPI awareness & coordinate mapping end-to-end.
pub fn run_cursor_calibration_probe(
    calibration: &OsuCalibrationConfig,
    auto_focus: bool,
) -> Result<OsuCalibrationProbeResult, String> {
    let reader = Win32OsuWindowReader::new();
    let mut window = reader.query_window();
    if !window.valid || window.hwnd == 0 {
        return Err("Chưa mở cửa sổ osu!lazer để test chuột 4 góc.".to_owned());
    }
    if window.elevated_mismatch {
        return Err(
            "osu! đang chạy quyền Admin cao hơn Yuna — Windows chặn chuột ảo (UIPI).".to_owned(),
        );
    }
    if (window.minimized || !window.focused) && auto_focus {
        let _ = Win32OsuWindowReader::restore_and_focus_window(window.hwnd);
        for _ in 0..8 {
            std::thread::sleep(Duration::from_millis(100));
            window = reader.query_window();
            if window.is_ready_for_input() {
                break;
            }
        }
    }
    if !window.is_ready_for_input() {
        return Err("Cửa sổ osu!lazer chưa được focus — hãy bấm vào game rồi thử lại.".to_owned());
    }

    let cal = calibration.sanitized();
    let tf = OsuPlayfieldTransform::from_viewport_with_calibration(
        window.viewport,
        cal.offset_x_px,
        cal.offset_y_px,
        cal.scale_mult,
    )
    .ok_or_else(|| "Viewport của osu!lazer không hợp lệ.".to_owned())?;

    let mut actuator = Win32OsuActuator::new();
    actuator
        .bind_viewport(window.viewport)
        .map_err(|e| format!("Không bind được viewport: {e}"))?;

    let targets: [(&str, f64, f64); 5] = [
        ("center", OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5),
        ("top_left", 0.0, 0.0),
        ("top_right", OSU_PLAYFIELD_WIDTH, 0.0),
        ("bottom_right", OSU_PLAYFIELD_WIDTH, OSU_PLAYFIELD_HEIGHT),
        ("bottom_left", 0.0, OSU_PLAYFIELD_HEIGHT),
    ];

    let mut points = Vec::with_capacity(targets.len());
    let mut max_err = 0.0f64;

    for (label, ox, oy) in targets {
        let (tx, ty) = tf.osu_to_screen(ox, oy);
        actuator
            .move_cursor(tx, ty)
            .map_err(|e| format!("SendInput chuột thất bại tại {label}: {e}"))?;
        std::thread::sleep(Duration::from_millis(75));
        let observed = Win32OsuActuator::cursor_pos();
        let err_px = observed.map(|(rx, ry)| {
            let dx = f64::from(rx - tx);
            let dy = f64::from(ry - ty);
            (dx * dx + dy * dy).sqrt()
        });
        if let Some(e) = err_px {
            max_err = max_err.max(e);
        }
        points.push(CalibrationProbePoint {
            label: label.to_owned(),
            target_x: tx,
            target_y: ty,
            observed_x: observed.map(|p| p.0),
            observed_y: observed.map(|p| p.1),
            error_px: err_px,
        });
    }
    // Return cursor cleanly to playfield center.
    let (cx, cy) = tf.osu_to_screen(OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5);
    let _ = actuator.move_cursor(cx, cy);

    let ok = max_err <= 3.0;
    let message_vi = if ok {
        format!(
            "Calibration PASS! Sai số chuột tối đa {max_err:.1}px trên viewport {}x{} (DPI chuẩn xác).",
            window.viewport.2, window.viewport.3
        )
    } else {
        format!(
            "Phát hiện sai số chuột {max_err:.1}px trên viewport {}x{} — kiểm tra RawInput hoặc DPI scaling.",
            window.viewport.2, window.viewport.3
        )
    };

    Ok(OsuCalibrationProbeResult {
        ok,
        viewport: window.viewport,
        max_error_px: max_err,
        points,
        message_vi,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn parses_framework_and_game_ini_and_flags_issues() {
        let fw = r#"
# osu!lazer framework.ini
WindowMode = Fullscreen
RawInput = 1
CursorSensitivity = 1.45
ConfineMouseMode = Fullscreen
WidthFullscreen = 1920
HeightFullscreen = 1080
"#;
        let parsed_fw = parse_framework_ini(fw);
        assert_eq!(parsed_fw.window_mode.as_deref(), Some("Fullscreen"));
        assert_eq!(parsed_fw.raw_input, Some(true));
        assert!((parsed_fw.cursor_sensitivity.unwrap() - 1.45).abs() < 1e-6);

        let guest_game = "Username = \nToken = \n";
        assert!(parse_game_ini(guest_game).looks_guest_offline());

        let logged_in_game = "Username = PlayerOne\nToken = secret_token_value\n";
        assert!(!parse_game_ini(logged_in_game).looks_guest_offline());
    }

    #[test]
    fn safe_lazer_config_fix_backs_up_and_patches_only_when_closed() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("yuna_osu_preflight_{unique}"));
        fs::create_dir_all(&dir).expect("create temp dir");
        fs::write(
            dir.join("framework.ini"),
            "WindowMode = Fullscreen\nRawInput = 1\nCursorSensitivity = 1.5\nVolumeUniversal = 0.8\n",
        )
        .expect("write ini");

        // Must refuse while osu! is running.
        assert!(apply_safe_lazer_config_fix(&dir, true).is_err());

        // Patches cleanly when closed and creates backup.
        let fix = apply_safe_lazer_config_fix(&dir, false).expect("patch ini");
        assert!(fix.patched);
        assert!(dir.join("framework.ini.yuna.bak").is_file());
        let updated = fs::read_to_string(dir.join("framework.ini")).expect("read updated");
        assert!(updated.contains("WindowMode = Borderless"));
        assert!(updated.contains("RawInput = 0"));
        assert!(updated.contains("CursorSensitivity = 1"));
        assert!(updated.contains("VolumeUniversal = 0.8"));

        // Second run is a no-op.
        let fix2 = apply_safe_lazer_config_fix(&dir, false).expect("second pass");
        assert!(!fix2.patched);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn evaluate_preflight_blocks_logged_in_bancho_or_elevation_mismatch() {
        let win = OsuWindowState {
            hwnd: 100,
            pid: 200,
            viewport: (0, 0, 1920, 1080),
            focused: true,
            valid: true,
            minimized: false,
            elevated_mismatch: true,
        };
        let report = evaluate_preflight(
            true,
            Some("C:/osu!.exe".to_owned()),
            None,
            &win,
            true,
            Some(true),
            true,
        );
        assert!(!report.ready_for_live);
        assert!(report.issues.iter().any(|i| i.code == "uipi_elevation_mismatch"));
        assert!(report.issues.iter().any(|i| i.code == "bancho_logged_in"));
    }
}
