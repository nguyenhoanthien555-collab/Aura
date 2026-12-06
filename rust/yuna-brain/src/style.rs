use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};

use crate::mood::{Mood, mood_hint};

pub const DEFAULT_AVOID_REPEATS: usize = 3;
const OPENER_WORDS: usize = 4;

pub const DEFAULT_HINT: &str = "Reply as Yuna (Aura). Warm, calm, composed, unhurried - a friend talking, not an assistant reporting. Moderately short sentences, commas where a speaker would actually pause, and no more length than the answer needs. No corporate filler, no apology boilerplate, no closing offer of further assistance, and no performed excitement. Light teasing is welcome where it fits; slang is seasoning, not punctuation. Write so it sounds right read aloud. Keep every technical detail exactly as accurate as it would be otherwise: style changes the wording, never the facts.";

const VARIETY_LINE: &str = "Vary your opening phrase from previous turns. Start this reply with a fresh, natural opening and do not fall back on stock or repeated phrases.";

const FILLER_OPENERS: &[&str] = &[
    "certainly",
    "certainly!",
    "of course",
    "of course!",
    "sure thing",
    "absolutely",
    "great question",
    "that's a great question",
    "i understand your request",
    "i'd be happy to help",
    "i would be happy to help",
    "i apologize for the inconvenience",
    "i apologize for any confusion",
    "as an ai language model",
    "as an ai assistant",
    "as a large language model",
];

const FILLER_CLOSERS: &[&str] = &[
    "is there anything else i can help you with",
    "is there anything else you'd like to know",
    "let me know if you have any other questions",
    "let me know if you need anything else",
    "i hope this helps",
    "hope this helps",
    "feel free to ask if you have any questions",
    "please let me know if you have further questions",
];

static CODE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?s)```.*?```|`[^`\n]*`").expect("valid code regex"));
static PLACEHOLDER_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\x00CODE(\d+)\x00").expect("valid placeholder regex"));
static OPENER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)^\s*([^.!?\n]{0,60}?)\s*[,.!:]+\s*").expect("valid opener regex")
});
static CLOSER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?:^|[.!?\n])\s*([^.!?\n]{0,80}?)\s*[.!?]*\s*$").expect("valid closer regex")
});
static NON_NORMAL: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"[^a-z0-9' ]+").expect("valid normalizer regex"));

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct StyleConfig {
    pub enabled: bool,
    pub strip_filler: bool,
    pub hint: String,
    pub avoid_repeats: usize,
}

impl Default for StyleConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            strip_filler: true,
            hint: String::new(),
            avoid_repeats: DEFAULT_AVOID_REPEATS,
        }
    }
}

pub fn initialize() {
    LazyLock::force(&CODE);
    LazyLock::force(&PLACEHOLDER_PATTERN);
    LazyLock::force(&OPENER);
    LazyLock::force(&CLOSER);
    LazyLock::force(&NON_NORMAL);
}

pub fn prompt_hint(config: &StyleConfig, mood: Mood, has_recent_openers: bool) -> String {
    if !config.enabled {
        return String::new();
    }
    let mut parts: Vec<String> = Vec::with_capacity(3);
    let base = if config.hint.is_empty() {
        DEFAULT_HINT
    } else {
        config.hint.as_str()
    };
    parts.push(base.to_owned());
    let mood_line = mood_hint(mood);
    if !mood_line.is_empty() {
        parts.push(mood_line);
    }
    if has_recent_openers && config.avoid_repeats > 0 {
        parts.push(VARIETY_LINE.to_owned());
    }
    parts.join(" ")
}

pub fn hide_code(text: &str) -> (String, Vec<String>) {
    let mut spans = Vec::new();
    let mut result = String::with_capacity(text.len());
    let mut last = 0;
    for found in CODE.find_iter(text) {
        result.push_str(&text[last..found.start()]);
        let index = spans.len();
        spans.push(found.as_str().to_owned());
        result.push_str(&format!("\x00CODE{index}\x00"));
        last = found.end();
    }
    result.push_str(&text[last..]);
    (result, spans)
}

pub fn restore_code(text: &str, spans: &[String]) -> String {
    let mut result = String::with_capacity(text.len());
    let mut last = 0;
    for caps in PLACEHOLDER_PATTERN.captures_iter(text) {
        let full = caps.get(0).expect("full match");
        result.push_str(&text[last..full.start()]);
        let replaced = caps
            .get(1)
            .and_then(|m| m.as_str().parse::<usize>().ok())
            .and_then(|idx| spans.get(idx))
            .map(String::as_str)
            .unwrap_or_else(|| full.as_str());
        result.push_str(replaced);
        last = full.end();
    }
    result.push_str(&text[last..]);
    result
}

pub fn style_reply(config: &StyleConfig, text: &str) -> String {
    if !config.enabled || !config.strip_filler || text.trim().is_empty() {
        return text.to_owned();
    }
    let (protected, spans) = hide_code(text);
    let cleaned = strip_openers(&protected);
    let cleaned = strip_closers(&cleaned);
    let restored = restore_code(&cleaned, &spans);
    let trimmed = restored.trim_matches(['\r', '\n']);
    if trimmed.trim().is_empty() {
        return text.trim_matches(['\r', '\n']).to_owned();
    }
    trimmed.to_owned()
}

pub fn opener_of(text: &str) -> String {
    let stripped = text.trim_start();
    if stripped.is_empty()
        || stripped.starts_with("```")
        || matches!(
            stripped.as_bytes().first(),
            Some(b'`' | b'#' | b'-' | b'*' | b'>')
        )
    {
        return String::new();
    }
    let Some(first_line) = stripped.lines().next() else {
        return String::new();
    };
    let words: Vec<&str> = first_line.split_whitespace().take(OPENER_WORDS).collect();
    if words.is_empty() {
        return String::new();
    }
    words
        .join(" ")
        .trim_matches([' ', ',', '.', ';', ':', '!', '?', '-'])
        .to_owned()
}

fn normalise(phrase: &str) -> String {
    NON_NORMAL
        .replace_all(&phrase.to_lowercase(), "")
        .trim()
        .to_owned()
}

fn recapitalise(text: &str) -> String {
    let stripped = text.trim_start();
    let Some(first_char) = stripped.chars().next() else {
        return text.to_owned();
    };
    if !first_char.is_alphabetic() {
        return text.to_owned();
    }
    let first_word = stripped
        .split_whitespace()
        .next()
        .unwrap_or("")
        .trim_matches(['.', ',', ';', ':', '!', '?']);
    if first_word != first_word.to_lowercase() {
        return stripped.to_owned();
    }
    let mut out = String::with_capacity(stripped.len());
    for ch in first_char.to_uppercase() {
        out.push(ch);
    }
    out.push_str(&stripped[first_char.len_utf8()..]);
    out
}

fn strip_openers(text: &str) -> String {
    let mut current = text.to_owned();
    for _ in 0..3 {
        let Some(caps) = OPENER.captures(&current) else {
            break;
        };
        let phrase = caps.get(1).map_or("", |m| m.as_str());
        if !FILLER_OPENERS.contains(&normalise(phrase).as_str()) {
            break;
        }
        let end = caps.get(0).expect("opener match").end();
        let remainder = &current[end..];
        if remainder.trim().is_empty() {
            break;
        }
        current = recapitalise(remainder);
    }
    current
}

fn strip_closers(text: &str) -> String {
    let mut current = text.to_owned();
    for _ in 0..2 {
        let Some(caps) = CLOSER.captures(&current) else {
            break;
        };
        let phrase = caps.get(1).map_or("", |m| m.as_str());
        if !FILLER_CLOSERS.contains(&normalise(phrase).as_str()) {
            break;
        }
        let full = caps.get(0).expect("closer match");
        let mut cut = full.start();
        if let Some(first_byte) = current.as_bytes().get(cut)
            && matches!(first_byte, b'.' | b'!' | b'?' | b'\n')
        {
            cut += 1;
        }
        let remainder = &current[..cut];
        if remainder.trim().is_empty() {
            break;
        }
        current = remainder.trim_end().to_owned();
    }
    current
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_filler_while_preserving_code_and_identifiers() {
        let cfg = StyleConfig::default();
        assert_eq!(
            style_reply(&cfg, "Certainly! here is the fix. I hope this helps!"),
            "Here is the fix."
        );
        assert_eq!(
            style_reply(&cfg, "Of course, assertEquals works fine."),
            "assertEquals works fine."
        );
        assert_eq!(
            style_reply(&cfg, "```python\n# Certainly, keep me\n```"),
            "```python\n# Certainly, keep me\n```"
        );
        assert_eq!(style_reply(&cfg, "Certainly!"), "Certainly!");
    }
}
