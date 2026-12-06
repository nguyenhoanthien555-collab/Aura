use regex::Regex;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

#[derive(Deserialize)]
struct Assets {
    contract: String,
    language: String,
    restraint: String,
    self_words: BTreeMap<String, String>,
    address_words: BTreeMap<String, String>,
    user_address: Vec<(String, String)>,
    user_self: Vec<(String, String)>,
    assistant_self: Vec<(String, String)>,
    cues: Vec<(String, Vec<String>)>,
    mode_notes: BTreeMap<String, String>,
    mode_dials: BTreeMap<String, Dials>,
    negation: Vec<String>,
    pronoun: String,
    address: String,
    keep: String,
    sparse: String,
    banned: String,
    coarse: String,
    dials: String,
}
static ASSETS: LazyLock<Assets> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../../prompts/native-persona.json"))
        .expect("versioned persona assets")
});
static WORD: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[\p{L}\p{Nl}\p{No}]+").unwrap());
static LETTER: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\p{L}").unwrap());
static CLAUSE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[^.!?,\n]+").unwrap());
static CALL: LazyLock<Vec<Regex>> = LazyLock::new(|| {
    [
        r"(?i)(?:gọi|kêu)[\s\x1c-\x1f]+(?:tô[iıİ]|tớ|tui|mình|anh|em|t)?[\s\x1c-\x1f]*là[\s\x1c-\x1f]+([^\s\x1c-\x1f,.!?\n]+)",
        r"(?i)call[\s\x1c-\x1f]+me[\s\x1c-\x1f]+([^\s\x1c-\x1f,.!?\n]+)",
        r"(?i)(?:gọi|kêu)[\s\x1c-\x1f]+([^\s\x1c-\x1f,.!?\n]+)",
    ]
    .map(|pattern| Regex::new(pattern).unwrap())
    .into()
});

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Message {
    pub role: String,
    pub content: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Dials {
    pub energy: f64,
    pub humor: f64,
    pub brainrot: f64,
    pub technicality: f64,
    pub warmth: f64,
}

#[derive(Default, Debug, Serialize)]
pub struct AddressPreference {
    pub preferred: String,
    pub forbidden: Vec<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct PersonaConfig {
    pub enabled: bool,
    pub default_style: Option<String>,
    pub brainrot_ceiling: Option<f64>,
    pub humor_ceiling: Option<f64>,
}

impl Default for PersonaConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            default_style: None,
            brainrot_ceiling: None,
            humor_ceiling: None,
        }
    }
}

pub fn parse_style(name: &str) -> Option<&'static str> {
    match name.trim().to_lowercase().as_str() {
        "em_anh" => Some("em_anh"),
        "tui_bro" => Some("tui_bro"),
        "cau_to" => Some("cau_to"),
        "minh_ban" => Some("minh_ban"),
        "sparse" => Some("sparse"),
        _ => None,
    }
}

#[derive(Debug, Serialize)]
pub struct Persona {
    pub identity: &'static str,
    pub gender_expression: &'static str,
    pub register: &'static str,
    pub pronoun_style: String,
    pub mode: String,
    pub dials: Dials,
    pub address: AddressPreference,
    pub source: &'static str,
}

impl Persona {
    pub fn self_word(&self) -> &str {
        ASSETS
            .self_words
            .get(&self.pronoun_style)
            .map(String::as_str)
            .unwrap_or("")
    }

    pub fn address_word(&self) -> &str {
        if !self.address.preferred.is_empty() {
            return &self.address.preferred;
        }
        let default_address = ASSETS
            .address_words
            .get(&self.pronoun_style)
            .map(String::as_str)
            .unwrap_or("");
        if !default_address.is_empty()
            && self
                .address
                .forbidden
                .iter()
                .any(|item| item == default_address)
        {
            return "";
        }
        default_address
    }
}

/// Prepare the versioned rules before the listener accepts turns.
pub fn initialize() {
    LazyLock::force(&ASSETS);
    LazyLock::force(&WORD);
    LazyLock::force(&LETTER);
    LazyLock::force(&CLAUSE);
    LazyLock::force(&CALL);
}

fn words(text: &str) -> BTreeSet<String> {
    WORD.find_iter(text)
        .map(|item| item.as_str().to_lowercase())
        .collect()
}
fn style(text: &str, tables: &[&[(String, String)]]) -> Option<String> {
    let tokens = words(text);
    tables
        .iter()
        .flat_map(|table| table.iter())
        .find(|(word, _)| tokens.contains(word))
        .map(|(_, value)| value.clone())
}
fn preference(text: &str, address: &mut AddressPreference) {
    for clause in CLAUSE.find_iter(text) {
        let clause = clause.as_str();
        let lowered = clause.to_lowercase();
        if !["gọi", "kêu", "call me"]
            .iter()
            .any(|word| lowered.contains(word))
        {
            continue;
        }
        let tokens = words(&lowered);
        let negated = ASSETS.negation.iter().any(|word| tokens.contains(word));
        let matched = CALL[0]
            .captures(clause)
            .or_else(|| CALL[1].captures(clause))
            .or_else(|| negated.then(|| CALL[2].captures(clause)).flatten());
        let Some(matched) = matched else {
            continue;
        };
        let word = matched[1]
            .trim()
            .trim_matches(['"', '\'', '“', '”'])
            .to_lowercase();
        if word.is_empty() || matches!(word.as_str(), "là" | "me") {
            continue;
        }
        if negated {
            if !address.forbidden.contains(&word) {
                address.forbidden.push(word);
            }
        } else {
            address.preferred = word;
        }
    }
}
fn mode(text: &str) -> String {
    let lowered = text.to_lowercase();
    let tokens = words(&lowered);
    let letters: Vec<_> = LETTER
        .find_iter(text)
        .flat_map(|item| item.as_str().chars())
        .collect();
    let shouted = letters.len() >= 3
        && letters.iter().filter(|ch| ch.is_uppercase()).count() as f64 / letters.len() as f64
            > 0.7;
    for (mode, cues) in &ASSETS.cues {
        if cues.iter().any(|cue| {
            if cue.contains(' ') {
                lowered.contains(cue)
            } else {
                tokens.contains(cue)
            }
        }) || mode == "excited" && shouted
            || mode == "technical" && text.contains("```")
        {
            return mode.clone();
        }
    }
    "casual".into()
}

/// Derive per-turn state without retaining another session's conversation.
pub fn resolve(history: &[Message], text: &str) -> Persona {
    resolve_with_config(history, text, &PersonaConfig::default()).expect("default persona enabled")
}

fn clamp_level(value: Option<f64>, fallback: f64) -> f64 {
    match value {
        Some(v) if v.is_finite() => v.clamp(0.0, 1.0),
        _ => fallback,
    }
}

/// Derive per-turn persona honoring configured default pronoun style and dial ceilings.
pub fn resolve_with_config(
    history: &[Message],
    text: &str,
    config: &PersonaConfig,
) -> Option<Persona> {
    if !config.enabled {
        return None;
    }
    let mut address = AddressPreference::default();
    for message in history.iter().filter(|message| message.role == "user") {
        preference(&message.content, &mut address);
    }
    preference(text, &mut address);
    let user_tables = [&ASSETS.user_address[..], &ASSETS.user_self[..]];
    let configured_style = config
        .default_style
        .as_deref()
        .and_then(parse_style);
    let (pronoun_style, source) = if let Some(style) = style(text, &user_tables) {
        (style, "mirrored")
    } else if let Some(style) = history
        .iter()
        .rev()
        .filter(|m| m.role == "assistant")
        .find_map(|m| style(&m.content, &[&ASSETS.assistant_self]))
    {
        (style, "continuity")
    } else if let Some(style) = history
        .iter()
        .rev()
        .filter(|m| m.role == "user")
        .find_map(|m| style(&m.content, &user_tables))
    {
        (style, "history")
    } else if let Some(style) = configured_style {
        (style.to_owned(), "configured")
    } else {
        ("sparse".into(), "default")
    };
    let mode = mode(text);
    let mut dials = ASSETS.mode_dials[&mode].clone();
    if config.brainrot_ceiling.is_some() || config.humor_ceiling.is_some() {
        let casual = &ASSETS.mode_dials["casual"];
        let brainrot_cap = clamp_level(config.brainrot_ceiling, casual.brainrot);
        let humor_cap = clamp_level(config.humor_ceiling, casual.humor);
        dials.brainrot = dials.brainrot.min(brainrot_cap);
        dials.humor = dials.humor.min(humor_cap);
    }
    Some(Persona {
        identity: "aura",
        gender_expression: "female",
        register: "casual_gen_z",
        dials,
        mode,
        pronoun_style,
        address,
        source,
    })
}

pub fn render(state: &Persona) -> String {
    let self_word = &ASSETS.self_words[&state.pronoun_style];
    let default_address = &ASSETS.address_words[&state.pronoun_style];
    let address = if !state.address.preferred.is_empty() {
        &state.address.preferred
    } else if state.address.forbidden.contains(default_address) {
        ""
    } else {
        default_address
    };
    let mut pronoun = if self_word.is_empty() {
        ASSETS.sparse.clone()
    } else {
        let mut line = ASSETS.pronoun.replace("{self}", self_word);
        if !address.is_empty() {
            line += &ASSETS.address.replace("{address}", address);
        }
        line + &ASSETS.keep
    };
    if !state.address.forbidden.is_empty() {
        let banned = state
            .address
            .forbidden
            .iter()
            .map(|word| format!("\"{word}\""))
            .collect::<Vec<_>>()
            .join(", ");
        pronoun += &ASSETS.banned.replace("{banned}", &banned);
    }
    pronoun += &ASSETS.coarse;
    let d = &state.dials;
    let dials = ASSETS
        .dials
        .replace("{energy}", &format!("{:.2}", d.energy))
        .replace("{humor}", &format!("{:.2}", d.humor))
        .replace(
            "{brainrot}",
            &format!("{:.0}", (d.brainrot * 5.0).round_ties_even()),
        )
        .replace("{technicality}", &format!("{:.2}", d.technicality))
        .replace("{warmth}", &format!("{:.2}", d.warmth));
    [
        &ASSETS.contract,
        &ASSETS.language,
        &pronoun,
        &ASSETS.mode_notes[&state.mode],
        &dials,
        &ASSETS.restraint,
    ]
    .into_iter()
    .map(String::as_str)
    .collect::<Vec<_>>()
    .join("\n\n")
}
