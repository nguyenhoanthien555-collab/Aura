use serde::{Deserialize, Serialize};

pub const DEFAULT_BACKEND_URL: &str = "http://127.0.0.1:8012";
pub const DEFAULT_KILL_HOTKEY_ID: i32 = 0x5955; // "YU"
pub const WIN32_MOD_ALT: u32 = 0x0001;
pub const WIN32_MOD_CONTROL: u32 = 0x0002;
pub const WIN32_MOD_SHIFT: u32 = 0x0004;
pub const WIN32_MOD_NOREPEAT: u32 = 0x4000;
pub const WIN32_VK_Y: u32 = 0x59;

/// Companion autonomy dial (`L0`..`L4`), matching `yuna_agent::autonomy_dial::AutonomyLevel`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Deserialize, Serialize)]
pub enum AutonomyLevel {
    L0,
    #[default]
    L1,
    L2,
    L3,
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

    pub const fn description(self) -> &'static str {
        match self {
            Self::L0 => "Observe only (no proactive speech or autonomous tools)",
            Self::L1 => "Proactive speech + safe read-only tools",
            Self::L2 => "Co-pilot (proposes sensitive tools with confirmation)",
            Self::L3 => "Trusted workflow (auto-executes allowlisted safe/sensitive tools)",
            Self::L4 => "Full companion mode (autonomous within policy & kill-switch)",
        }
    }

    pub fn parse(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "l0" | "0" | "observe" | "observe_only" => Some(Self::L0),
            "l1" | "1" | "default" | "speak_and_safe_read" => Some(Self::L1),
            "l2" | "2" | "copilot" | "copilot_confirm" => Some(Self::L2),
            "l3" | "3" | "trusted" | "trusted_workflow" => Some(Self::L3),
            "l4" | "4" | "full" | "full_companion" => Some(Self::L4),
            _ => None,
        }
    }
}

/// Normalize a user-supplied backend base URL (`http://127.0.0.1:8012/` -> `http://127.0.0.1:8012`).
pub fn normalize_base_url(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(DEFAULT_BACKEND_URL.to_owned());
    }
    let without_trailing = trimmed.trim_end_matches('/');
    let lower = without_trailing.to_ascii_lowercase();
    let rest = if let Some(after) = lower.strip_prefix("http://") {
        after
    } else if let Some(after) = lower.strip_prefix("https://") {
        after
    } else {
        return Err(format!(
            "unsupported backend URL scheme in '{trimmed}'; expected http:// or https://"
        ));
    };
    let host = rest.split('/').next().unwrap_or("");
    if host.is_empty() || host.contains(char::is_whitespace) {
        return Err(format!("invalid backend host in '{trimmed}'"));
    }
    Ok(without_trailing.to_owned())
}

/// Join a normalized base URL with an API route path (e.g. `/api/brain/mind-state`).
pub fn endpoint_url(base_url: &str, route: &str) -> Result<String, String> {
    let base = normalize_base_url(base_url)?;
    let clean_route = route.trim();
    if clean_route.is_empty() {
        return Err("route path cannot be empty".to_owned());
    }
    if clean_route.starts_with('/') {
        Ok(format!("{base}{clean_route}"))
    } else {
        Ok(format!("{base}/{clean_route}"))
    }
}

/// Request payload for `POST /api/autonomy/level`.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct AutonomyLevelPayload {
    pub level: String,
}

pub fn build_autonomy_payload(level: &str) -> Result<AutonomyLevelPayload, String> {
    let parsed = AutonomyLevel::parse(level)
        .ok_or_else(|| format!("invalid autonomy level '{level}'; expected L0..L4"))?;
    Ok(AutonomyLevelPayload {
        level: parsed.as_str().to_owned(),
    })
}

/// Request payload for `POST /api/autonomy/kill`.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, Serialize)]
pub struct KillSwitchPayload {
    pub active: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub action: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

pub fn build_kill_trigger_payload(reason: Option<&str>) -> KillSwitchPayload {
    let cleaned = reason
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("desktop_stage_panic_kill");
    KillSwitchPayload {
        active: true,
        action: Some("trigger".to_owned()),
        reason: Some(cleaned.to_owned()),
    }
}

pub fn build_kill_reset_payload() -> KillSwitchPayload {
    KillSwitchPayload {
        active: false,
        action: Some("reset".to_owned()),
        reason: None,
    }
}

/// Request payload for `POST /api/brain/mind-tick`.
#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct MindTickPayload {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub impulse_summary: Option<String>,
    pub impulse_kind: String,
    pub impulse_priority: String,
}

pub fn build_mind_tick_payload(summary: Option<&str>) -> MindTickPayload {
    let cleaned = summary
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_owned);
    MindTickPayload {
        impulse_summary: cleaned,
        impulse_kind: "desktop_stage".to_owned(),
        impulse_priority: "Normal".to_owned(),
    }
}

/// Continuous PAD coordinates (`[-1.0, 1.0]`).
#[derive(Clone, Copy, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct PadCoordinates {
    #[serde(default)]
    pub pleasure: f64,
    #[serde(default)]
    pub arousal: f64,
    #[serde(default)]
    pub dominance: f64,
}

/// Continuous motivation drives (`[0.0, 1.0]`).
#[derive(Clone, Copy, Debug, PartialEq, Deserialize, Serialize)]
pub struct DriveCoordinates {
    #[serde(default)]
    pub boredom: f64,
    #[serde(default)]
    pub curiosity: f64,
    #[serde(default)]
    pub social_energy: f64,
    #[serde(default)]
    pub playfulness: f64,
}

impl Default for DriveCoordinates {
    fn default() -> Self {
        Self {
            boredom: 0.1,
            curiosity: 0.35,
            social_energy: 0.75,
            playfulness: 0.3,
        }
    }
}

/// Normalized VRM / Live2D blendshape & aura parameters in `[0.0, 1.0]`.
#[derive(Clone, Copy, Debug, PartialEq, Deserialize, Serialize)]
pub struct ExpressionWeights {
    pub happy: f64,
    pub relaxed: f64,
    pub surprised: f64,
    pub angry: f64,
    pub sad: f64,
    pub blink_interval_sec: f64,
    pub aura_hue: f64,
    pub aura_intensity: f64,
}

impl Default for ExpressionWeights {
    fn default() -> Self {
        pad_to_expression_weights(&PadCoordinates::default(), None)
    }
}

fn clamp_bipolar(v: f64) -> f64 {
    if v.is_finite() {
        v.clamp(-1.0, 1.0)
    } else {
        0.0
    }
}

fn clamp_unit(v: f64) -> f64 {
    if v.is_finite() {
        v.clamp(0.0, 1.0)
    } else {
        0.0
    }
}

/// Deterministically map PAD (+ optional Drives) into VRM/Live2D expression weights.
pub fn pad_to_expression_weights(
    pad: &PadCoordinates,
    drives: Option<&DriveCoordinates>,
) -> ExpressionWeights {
    let p = clamp_bipolar(pad.pleasure);
    let a = clamp_bipolar(pad.arousal);
    let d = clamp_bipolar(pad.dominance);

    let playfulness = drives.map(|dr| clamp_unit(dr.playfulness)).unwrap_or(0.3);
    let curiosity = drives.map(|dr| clamp_unit(dr.curiosity)).unwrap_or(0.35);

    let happy = clamp_unit(p.max(0.0) * 0.85 + (playfulness - 0.3).max(0.0) * 0.35);
    let base_calm = (-a).max(0.0) * 0.65 + (1.0 - a.abs()) * 0.25 + p.max(0.0) * 0.15;
    let relaxed = clamp_unit(base_calm * (1.0 - (-p).max(0.0) * 0.7));
    let surprised = clamp_unit(a.max(0.0) * 0.7 + (curiosity - 0.35).max(0.0) * 0.45);
    let angry = clamp_unit((-p).max(0.0) * 0.65 * (a.max(0.0) * 0.5 + d.max(0.0) * 0.5));
    let sad = clamp_unit((-p).max(0.0) * 0.75 * (1.0 - d.max(0.0) * 0.5));

    // Higher arousal speeds blinking slightly; sleepy negative arousal slows it down.
    let blink_interval_sec = (4.2 - a * 1.4).clamp(2.2, 6.2);

    // PRISMA hue wheel: base lavender ~262 deg, shifts sakura (~320) on high pleasure/playfulness,
    // cerulean sky (~210) on calm curiosity.
    let aura_hue = (262.0 + p * 38.0 - (curiosity - 0.35) * 28.0 + d * 12.0).rem_euclid(360.0);
    let aura_intensity = clamp_unit(0.35 + a.abs() * 0.35 + p.abs() * 0.25);

    ExpressionWeights {
        happy,
        relaxed,
        surprised,
        angry,
        sad,
        blink_interval_sec,
        aura_hue,
        aura_intensity,
    }
}

/// Platform-neutral + Win32 specification for the global Kill-Switch hotkey (`Ctrl+Shift+Y`).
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

    pub const fn accelerator(self) -> &'static str {
        self.label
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

pub const DEFAULT_STAGE_TITLE: &str = "YUNA Live Stage";
pub const DEFAULT_STAGE_WIDTH: u32 = 540;
pub const DEFAULT_STAGE_HEIGHT: u32 = 810;

/// Validated startup overrides for launching `yuna-desktop-stage` as a dedicated
/// frameless, transparent or chroma-keyed TikTok Window Capture window.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StageCliArgs {
    pub url: Option<String>,
    pub title: String,
    pub width: u32,
    pub height: u32,
    pub always_on_top: bool,
}

impl Default for StageCliArgs {
    fn default() -> Self {
        Self {
            url: None,
            title: DEFAULT_STAGE_TITLE.to_owned(),
            width: DEFAULT_STAGE_WIDTH,
            height: DEFAULT_STAGE_HEIGHT,
            always_on_top: false,
        }
    }
}

/// Restrict `--url` navigation strictly to local loopback HTTP URLs (`127.0.0.1` or `localhost`).
pub fn validate_loopback_stage_url(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.contains(char::is_whitespace) {
        return Err("stage URL must be a non-empty loopback URL without whitespace".to_owned());
    }
    let lower = trimmed.to_ascii_lowercase();
    let after_scheme = lower
        .strip_prefix("http://")
        .ok_or_else(|| "stage URL must use http:// on loopback".to_owned())?;
    let host_port = after_scheme.split(['/', '?', '#']).next().unwrap_or("");
    let host = host_port.split(':').next().unwrap_or("");
    if host != "127.0.0.1" && host != "localhost" {
        return Err(format!("stage URL host '{host}' is not loopback"));
    }
    Ok(trimmed.to_owned())
}

pub fn parse_stage_cli_args<I, S>(args: I) -> Result<StageCliArgs, String>
where
    I: IntoIterator<Item = S>,
    S: AsRef<str>,
{
    let mut parsed = StageCliArgs::default();
    let mut iter = args.into_iter();
    while let Some(raw) = iter.next() {
        match raw.as_ref() {
            "--url" => {
                let val = iter.next().ok_or_else(|| "--url requires a value".to_owned())?;
                parsed.url = Some(validate_loopback_stage_url(val.as_ref())?);
            }
            "--title" => {
                let val = iter.next().ok_or_else(|| "--title requires a value".to_owned())?;
                let cleaned = val.as_ref().trim();
                if !cleaned.is_empty() {
                    parsed.title = cleaned.to_owned();
                }
            }
            "--width" => {
                let val = iter.next().ok_or_else(|| "--width requires a number".to_owned())?;
                let w = val
                    .as_ref()
                    .parse::<u32>()
                    .map_err(|e| format!("invalid --width: {e}"))?;
                parsed.width = w.clamp(360, 2560);
            }
            "--height" => {
                let val = iter.next().ok_or_else(|| "--height requires a number".to_owned())?;
                let h = val
                    .as_ref()
                    .parse::<u32>()
                    .map_err(|e| format!("invalid --height: {e}"))?;
                parsed.height = h.clamp(480, 2560);
            }
            "--always-on-top" => parsed.always_on_top = true,
            _ => {}
        }
    }
    Ok(parsed)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn endpoint_normalization_handles_defaults_slashes_and_rejects_bad_schemes() {
        assert_eq!(normalize_base_url("").unwrap(), DEFAULT_BACKEND_URL);
        assert_eq!(normalize_base_url("   ").unwrap(), DEFAULT_BACKEND_URL);
        assert_eq!(
            normalize_base_url(" http://127.0.0.1:8012/// ").unwrap(),
            "http://127.0.0.1:8012"
        );
        assert_eq!(
            endpoint_url("https://yuna.local/", "/api/brain/mind-state").unwrap(),
            "https://yuna.local/api/brain/mind-state"
        );
        assert_eq!(
            endpoint_url("http://127.0.0.1:8012", "api/autonomy/kill").unwrap(),
            "http://127.0.0.1:8012/api/autonomy/kill"
        );
        assert!(normalize_base_url("ftp://127.0.0.1:8012").is_err());
        assert!(normalize_base_url("http://").is_err());
        assert!(endpoint_url("http://127.0.0.1:8012", "  ").is_err());
    }

    #[test]
    fn autonomy_and_kill_payloads_serialize_expected_contract() {
        let l3 = build_autonomy_payload(" l3 ").unwrap();
        assert_eq!(l3.level, "L3");
        assert_eq!(serde_json::to_string(&l3).unwrap(), r#"{"level":"L3"}"#);
        assert!(build_autonomy_payload("L9").is_err());

        let trigger = build_kill_trigger_payload(Some("  user_panic  "));
        let trigger_json = serde_json::to_value(&trigger).unwrap();
        assert_eq!(trigger_json["active"], true);
        assert_eq!(trigger_json["action"], "trigger");
        assert_eq!(trigger_json["reason"], "user_panic");

        let default_trigger = build_kill_trigger_payload(Some("   "));
        assert_eq!(
            default_trigger.reason.as_deref(),
            Some("desktop_stage_panic_kill")
        );

        let reset = build_kill_reset_payload();
        let reset_json = serde_json::to_value(&reset).unwrap();
        assert_eq!(reset_json["active"], false);
        assert_eq!(reset_json["action"], "reset");
        assert!(reset_json.get("reason").is_none());

        let tick = build_mind_tick_payload(Some("Desktop idle check"));
        assert_eq!(tick.impulse_kind, "desktop_stage");
        assert_eq!(tick.impulse_priority, "Normal");
        assert_eq!(tick.impulse_summary.as_deref(), Some("Desktop idle check"));
    }

    #[test]
    fn pad_to_expression_weights_maps_affect_axes_and_clamps_non_finite() {
        let happy = pad_to_expression_weights(
            &PadCoordinates {
                pleasure: 0.85,
                arousal: 0.35,
                dominance: 0.25,
            },
            Some(&DriveCoordinates {
                boredom: 0.05,
                curiosity: 0.4,
                social_energy: 0.8,
                playfulness: 0.75,
            }),
        );
        assert!(happy.happy > 0.75);
        assert!(happy.sad < 0.01);
        assert!(happy.angry < 0.01);

        let sleepy = pad_to_expression_weights(
            &PadCoordinates {
                pleasure: 0.1,
                arousal: -0.8,
                dominance: 0.0,
            },
            None,
        );
        assert!(sleepy.relaxed > 0.4);
        assert!(sleepy.blink_interval_sec > 5.0);

        let sad = pad_to_expression_weights(
            &PadCoordinates {
                pleasure: -0.85,
                arousal: -0.1,
                dominance: -0.4,
            },
            None,
        );
        assert!(sad.sad > 0.55);

        let corrupted = pad_to_expression_weights(
            &PadCoordinates {
                pleasure: f64::NAN,
                arousal: 9.0,
                dominance: f64::NEG_INFINITY,
            },
            None,
        );
        assert!((0.0..=1.0).contains(&corrupted.happy));
        assert!((0.0..=1.0).contains(&corrupted.surprised));
        assert!((2.2..=6.2).contains(&corrupted.blink_interval_sec));
    }

    #[test]
    fn hotkey_spec_matches_ctrl_shift_y_and_rejects_mismatches() {
        let spec = HotkeySpec::ctrl_shift_y();
        assert_eq!(spec.accelerator(), "Ctrl+Shift+Y");
        assert_eq!(spec.virtual_key, WIN32_VK_Y);
        assert_ne!(spec.modifiers & WIN32_MOD_CONTROL, 0);
        assert_ne!(spec.modifiers & WIN32_MOD_SHIFT, 0);
        assert_ne!(spec.modifiers & WIN32_MOD_NOREPEAT, 0);

        assert!(spec.matches_key_combo(true, true, false, "y"));
        assert!(spec.matches_key_combo(true, true, false, "Y"));
        assert!(!spec.matches_key_combo(true, false, false, "y"));
        assert!(!spec.matches_key_combo(true, true, true, "y"));
        assert!(!spec.matches_key_combo(true, true, false, "x"));

        assert!(spec.matches_win32_hotkey(
            DEFAULT_KILL_HOTKEY_ID,
            WIN32_MOD_CONTROL | WIN32_MOD_SHIFT,
            WIN32_VK_Y
        ));
        assert!(!spec.matches_win32_hotkey(DEFAULT_KILL_HOTKEY_ID + 1, WIN32_MOD_CONTROL | WIN32_MOD_SHIFT, WIN32_VK_Y));
    }

    #[test]
    fn parses_stage_cli_args_and_rejects_non_loopback_urls() {
        let parsed = parse_stage_cli_args([
            "--url",
            "http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30",
            "--width",
            "720",
            "--height",
            "1080",
            "--title",
            "YUNA Live Stage",
            "--always-on-top",
        ])
        .expect("valid loopback args");
        assert_eq!(
            parsed.url.as_deref(),
            Some("http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30")
        );
        assert_eq!(parsed.width, 720);
        assert_eq!(parsed.height, 1080);
        assert_eq!(parsed.title, "YUNA Live Stage");
        assert!(parsed.always_on_top);

        assert!(validate_loopback_stage_url("http://localhost:8012/studio").is_ok());
        assert!(validate_loopback_stage_url("https://evil.example/studio").is_err());
        assert!(validate_loopback_stage_url("http://192.168.1.10:8012/studio").is_err());
        assert!(validate_loopback_stage_url("file:///C:/Windows/System32").is_err());
    }
}
