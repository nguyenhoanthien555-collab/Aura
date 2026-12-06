use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::{
    consistency::ConsistencyConfig,
    mood::Mood,
    persona::{self, Message, Persona, PersonaConfig},
    style::{self, StyleConfig},
    validator,
};

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
pub struct BrainConfig {
    pub persona: PersonaConfig,
    pub consistency: ConsistencyConfig,
    pub style: StyleConfig,
    pub enable_time: bool,
    pub timezone_name: String,
    pub utc_offset_minutes: i32,
    pub validate_replies: bool,
    /// Optional production identity normalization (e.g., Some("Yuna")).
    /// None preserves legacy "Aura" prompt parity for existing oracle suites.
    #[serde(default)]
    pub identity_name: Option<String>,
}

impl BrainConfig {
    /// Minimal persona-only mode matching the earlier YUNA_LOCAL_PROVIDER_PERSONA=1 preview.
    pub fn persona_only(persona: PersonaConfig) -> Self {
        Self {
            persona,
            consistency: ConsistencyConfig {
                enabled: false,
                ..ConsistencyConfig::default()
            },
            style: StyleConfig {
                enabled: false,
                strip_filler: false,
                ..StyleConfig::default()
            },
            enable_time: false,
            timezone_name: String::new(),
            utc_offset_minutes: 0,
            validate_replies: false,
            identity_name: None,
        }
    }

    /// Full everyday Brain mode (persona + mood + consistency + style + validator + time).
    pub fn full_native() -> Self {
        Self {
            persona: PersonaConfig::default(),
            consistency: ConsistencyConfig::default(),
            style: StyleConfig::default(),
            enable_time: true,
            timezone_name: "local time".into(),
            utc_offset_minutes: 7 * 60,
            validate_replies: true,
            identity_name: None,
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct CurrentAppContext {
    pub label: String,
    pub package: String,
    pub activity: String,
    pub screen_note: String,
}

impl CurrentAppContext {
    pub fn from_json(context: &Map<String, Value>) -> Option<Self> {
        let app = context.get("app")?.as_object()?;
        let label = app
            .get("label")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_owned();
        let package = app
            .get("package")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_owned();
        let activity = app
            .get("activity")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_owned();
        let screen_note = context
            .get("screen_note")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_owned();
        if label.is_empty() && package.is_empty() {
            return None;
        }
        Some(Self {
            label,
            package,
            activity,
            screen_note,
        })
    }

    pub fn render_lines(&self) -> Vec<String> {
        let mut lines = Vec::with_capacity(4);
        if !self.label.is_empty() {
            lines.push(format!("Application: {}", self.label));
        }
        if !self.package.is_empty() {
            lines.push(format!("Package: {}", self.package));
        }
        if !self.activity.is_empty() {
            lines.push(format!("Activity: {}", self.activity));
        }
        if !self.screen_note.is_empty() {
            lines.push(self.screen_note.clone());
        }
        lines
    }
}

pub struct TurnInput<'a> {
    pub static_system: Option<&'a str>,
    pub history: &'a [Message],
    pub user_text: &'a str,
    pub mood: Mood,
    pub has_recent_openers: bool,
    pub temporal_override: Option<&'a [String]>,
    pub memory_lines: &'a [String],
    pub current_app: Option<&'a CurrentAppContext>,
}

pub struct PreparedTurn {
    pub system_prompt: Option<String>,
    pub persona: Option<Persona>,
}

#[derive(Clone, Debug)]
pub struct BrainEngine {
    pub config: BrainConfig,
}

impl BrainEngine {
    pub fn new(config: BrainConfig) -> Self {
        persona::initialize();
        style::initialize();
        validator::initialize();
        Self { config }
    }

    /// Compose the structured system instruction in exact Python PromptBuilder order:
    /// SYSTEM/PERSONALITY -> PERSONA -> CURRENT TIME -> MEMORY -> CURRENT APP ->
    /// WHO YOU ARE (IDENTITY) -> RESPONSE STYLE.
    pub fn prepare_turn(&self, input: TurnInput<'_>) -> PreparedTurn {
        let mut sections: Vec<String> = Vec::with_capacity(8);
        if let Some(base) = input.static_system
            && !base.is_empty()
        {
            sections.push(base.to_owned());
        }

        let resolved_persona =
            persona::resolve_with_config(input.history, input.user_text, &self.config.persona);
        if let Some(ref state) = resolved_persona {
            let rendered = persona::render(state);
            let trimmed = rendered.trim();
            if !trimmed.is_empty() {
                sections.push(format!("===== PERSONA =====\n{trimmed}"));
            }
        }

        if let Some(lines) = input.temporal_override {
            if let Some(section) = format_section("===== CURRENT TIME =====", lines) {
                sections.push(section);
            }
        } else if self.config.enable_time {
            let lines = render_current_time(
                self.config.utc_offset_minutes,
                &self.config.timezone_name,
            );
            if let Some(section) = format_section("===== CURRENT TIME =====", &lines) {
                sections.push(section);
            }
        }

        if !input.memory_lines.is_empty() {
            let bullets: Vec<String> = input
                .memory_lines
                .iter()
                .map(|line| line.trim())
                .filter(|line| !line.is_empty())
                .map(|line| format!("- {line}"))
                .collect();
            if let Some(section) = format_section("===== MEMORY =====", &bullets) {
                sections.push(section);
            }
        }

        if let Some(app) = input.current_app {
            let lines = app.render_lines();
            if let Some(section) = format_section("===== CURRENT APP =====", &lines) {
                sections.push(section);
            }
        }

        let identity_line = self.config.consistency.anchor(input.history.len());
        if !identity_line.trim().is_empty() {
            sections.push(format!("===== WHO YOU ARE =====\n{}", identity_line.trim()));
        }

        let style_line =
            style::prompt_hint(&self.config.style, input.mood, input.has_recent_openers);
        if !style_line.trim().is_empty() {
            sections.push(format!("===== RESPONSE STYLE =====\n{}", style_line.trim()));
        }

        let system_prompt = if sections.is_empty() {
            None
        } else {
            let mut joined = sections.join("\n\n");
            if let Some(name) = self
                .config
                .identity_name
                .as_deref()
                .map(str::trim)
                .filter(|n| !n.is_empty() && !n.eq_ignore_ascii_case("aura"))
            {
                joined = joined
                    .replace("You are Aura", &format!("You are {name}"))
                    .replace("You are still Yuna (Aura)", &format!("You are still {name}"))
                    .replace("You are still Aura", &format!("You are still {name}"))
                    .replace("Reply as Yuna (Aura)", &format!("Reply as {name}"))
                    .replace("Reply as Aura", &format!("Reply as {name}"));
            }
            Some(joined)
        };
        PreparedTurn {
            system_prompt,
            persona: resolved_persona,
        }
    }

    /// Post-process a completed reply in exact Python order: style filter THEN persona validator.
    pub fn finalize_reply(&self, raw_reply: &str, persona: Option<&Persona>) -> String {
        let styled = style::style_reply(&self.config.style, raw_reply);
        if self.config.validate_replies {
            validator::validate(&styled, persona)
        } else {
            styled
        }
    }
}

fn format_section(header: &str, lines: &[String]) -> Option<String> {
    let cleaned: Vec<&str> = lines
        .iter()
        .map(String::as_str)
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .collect();
    if cleaned.is_empty() {
        return None;
    }
    Some(format!("{header}\n{}", cleaned.join("\n\n")))
}

/// Format current local time matching `core/temporal.py` `TemporalContext.render()`.
pub fn render_current_time(utc_offset_minutes: i32, timezone_name: &str) -> Vec<String> {
    let unix_secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs() as i64;
    render_unix_time(unix_secs, utc_offset_minutes, timezone_name)
}

pub fn render_unix_time(
    unix_secs: i64,
    utc_offset_minutes: i32,
    timezone_name: &str,
) -> Vec<String> {
    let local_secs = unix_secs + i64::from(utc_offset_minutes) * 60;
    let days = local_secs.div_euclid(86_400);
    let secs_of_day = local_secs.rem_euclid(86_400);
    let hour = (secs_of_day / 3600) as u32;
    let minute = ((secs_of_day % 3600) / 60) as u32;

    let (year, month, day) = civil_from_days(days);
    // 1970-01-01 was Thursday (index 4 in Sun=0..Sat=6).
    let weekday_idx = (days + 4).rem_euclid(7) as usize;
    let weekday = [
        "Sunday",
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
    ][weekday_idx];
    let month_name = [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ][(month - 1) as usize];

    let part_of_day = if (5..12).contains(&hour) {
        "morning"
    } else if (12..17).contains(&hour) {
        "afternoon"
    } else if (17..22).contains(&hour) {
        "evening"
    } else {
        "night"
    };

    let sign = if utc_offset_minutes >= 0 { '+' } else { '-' };
    let abs_mins = utc_offset_minutes.unsigned_abs();
    let offset_str = format!("{sign}{:02}:{:02}", abs_mins / 60, abs_mins % 60);
    let zone_base = if timezone_name.trim().is_empty() {
        "local time"
    } else {
        timezone_name.trim()
    };
    let zone = format!("{zone_base}, UTC{offset_str}");

    vec![
        format!("Today is {weekday} {day:02} {month_name} {year:04}."),
        format!("The local time is {hour:02}:{minute:02} ({zone}) - {part_of_day}."),
    ]
}

/// Howard Hinnant's proleptic Gregorian civil calendar conversion.
fn civil_from_days(days_since_epoch: i64) -> (i64, u32, u32) {
    let z = days_since_epoch + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = (if mp < 10 { mp + 3 } else { mp - 9 }) as u32;
    let year = y + i64::from(m <= 2);
    (year, m, d)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unix_time_renders_python_temporal_format() {
        // 2026-12-01 11:45:00 UTC => 2026-12-01 18:45:00 UTC+07:00 (Tuesday, evening)
        let lines = render_unix_time(1_796_125_500, 7 * 60, "Asia/Ho_Chi_Minh");
        assert_eq!(
            lines,
            vec![
                "Today is Tuesday 01 December 2026.",
                "The local time is 18:45 (Asia/Ho_Chi_Minh, UTC+07:00) - evening.",
            ]
        );
    }

    #[test]
    fn composer_orders_sections_identically_to_python() {
        let engine = BrainEngine::new(BrainConfig {
            enable_time: false,
            ..BrainConfig::full_native()
        });
        let history: Vec<Message> = (0..6)
            .map(|i| Message {
                role: if i % 2 == 0 { "user" } else { "assistant" }.into(),
                content: if i == 1 { "tớ hiểu rồi" } else { "ok" }.into(),
            })
            .collect();
        let temporal = vec![
            "Today is Tuesday 01 December 2026.".into(),
            "The local time is 18:45 (Asia/Ho_Chi_Minh, UTC+07:00) - evening.".into(),
        ];
        let memories = vec!["Owner uses Katana 15".into()];
        let app = CurrentAppContext {
            label: "VS Code".into(),
            package: "com.vscode".into(),
            activity: String::new(),
            screen_note: String::new(),
        };
        let prepared = engine.prepare_turn(TurnInput {
            static_system: Some("===== SYSTEM =====\nRules"),
            history: &history,
            user_text: "hello",
            mood: Mood::Curious,
            has_recent_openers: true,
            temporal_override: Some(&temporal),
            memory_lines: &memories,
            current_app: Some(&app),
        });
        let prompt = prepared.system_prompt.expect("composed prompt");
        let idx_sys = prompt.find("===== SYSTEM =====").unwrap();
        let idx_per = prompt.find("===== PERSONA =====").unwrap();
        let idx_time = prompt.find("===== CURRENT TIME =====").unwrap();
        let idx_mem = prompt.find("===== MEMORY =====").unwrap();
        let idx_app = prompt.find("===== CURRENT APP =====").unwrap();
        let idx_id = prompt.find("===== WHO YOU ARE =====").unwrap();
        let idx_style = prompt.find("===== RESPONSE STYLE =====").unwrap();
        assert!(idx_sys < idx_per);
        assert!(idx_per < idx_time);
        assert!(idx_time < idx_mem);
        assert!(idx_mem < idx_app);
        assert!(idx_app < idx_id);
        assert!(idx_id < idx_style);
        assert!(prompt.contains("- Owner uses Katana 15"));
        assert!(prompt.contains("Application: VS Code"));
        assert!(prompt.contains("She is curious right now"));
    }
}
