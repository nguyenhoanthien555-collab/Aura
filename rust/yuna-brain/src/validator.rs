use std::{borrow::Cow, collections::HashMap, sync::LazyLock};

use regex::Regex;

use crate::{
    persona::Persona,
    style::{hide_code, restore_code},
};

const CORRECTABLE: &[(&str, Role)] = &[
    ("mày", Role::Address),
    ("tao", Role::SelfWord),
    ("ông", Role::Address),
    ("bà", Role::Address),
];

const NOT_VOCATIVE: &[&str] = &[
    "ấy", "ta", "ý", "này", "đó", "kia", "nọ", "nào", "nội", "ngoại", "bà", "ông", "cụ", "chủ",
    "trùm", "già",
];

const SELF_WORDS: &[&str] = &["em", "tui", "tớ", "mình"];
const NOT_SELF_BEFORE_MINH: &[&str] = &["của", "tự", "chúng", "riêng", "bản", "quê"];
const MIN_SENTENCES_FOR_A_HABIT: usize = 3;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Role {
    SelfWord,
    Address,
}

static QUOTED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new("\"[^\"\\n]*\"|'[^'\\n]*'|“[^”\\n]*”|‘[^’\\n]*’").expect("valid quote regex")
});
static QUOTE_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\x00QUOTE(\d+)\x00").expect("valid quote placeholder regex"));
static FOLLOWED_WORD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^\s+([\p{L}\p{Nl}\p{No}]+)").expect("valid followed word regex")
});
static PRECEDED_WORD: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"([\p{L}\p{Nl}\p{No}]+)\s+$").expect("valid preceded word regex")
});
static EMOJI_RUN: LazyLock<Regex> = LazyLock::new(|| {
    let emoji = r"\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}";
    let token = format!(r"[{emoji}](?:\u{{FE0F}}|\u{{200D}}[{emoji}]|[\u{{1F3FB}}-\u{{1F3FF}}])*");
    Regex::new(&format!(r"({token})(?:[ \t]*{token})+")).expect("valid emoji run regex")
});

static STATIC_WORD_PATTERNS: LazyLock<HashMap<&'static str, Regex>> = LazyLock::new(|| {
    let words = [
        "mày", "tao", "ông", "bà", "tui", "tớ", "mình", "bro", "cậu", "bạn",
    ];
    words
        .into_iter()
        .map(|w| {
            (
                w,
                Regex::new(&format!(r"(?i)\b{}\b", regex::escape(w))).expect("valid static word"),
            )
        })
        .collect()
});

pub fn initialize() {
    LazyLock::force(&QUOTED);
    LazyLock::force(&QUOTE_PATTERN);
    LazyLock::force(&FOLLOWED_WORD);
    LazyLock::force(&PRECEDED_WORD);
    LazyLock::force(&EMOJI_RUN);
    LazyLock::force(&STATIC_WORD_PATTERNS);
}

pub fn validate(text: &str, state: Option<&Persona>) -> String {
    let Some(state) = state else {
        return text.to_owned();
    };
    if text.is_empty() {
        return String::new();
    }
    let (protected, code) = hide_code(text);
    let (mut protected, quotes) = hide_quotes(&protected);

    protected = correct_address(&protected, state);
    protected = correct_forbidden(&protected, state);
    protected = correct_self(&protected, state);

    protected = collapse_emoji(&protected);
    protected = thin_address(&protected, state);

    protected = restore_quotes(&protected, &quotes);
    restore_code(&protected, &code)
}

fn hide_quotes(text: &str) -> (String, Vec<String>) {
    let mut spans = Vec::new();
    let mut result = String::with_capacity(text.len());
    let mut last = 0;
    for found in QUOTED.find_iter(text) {
        result.push_str(&text[last..found.start()]);
        let index = spans.len();
        spans.push(found.as_str().to_owned());
        result.push_str(&format!("\x00QUOTE{index}\x00"));
        last = found.end();
    }
    result.push_str(&text[last..]);
    (result, spans)
}

fn restore_quotes(text: &str, spans: &[String]) -> String {
    let mut result = String::with_capacity(text.len());
    let mut last = 0;
    for caps in QUOTE_PATTERN.captures_iter(text) {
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

fn word_pattern(word: &str) -> Cow<'static, Regex> {
    if let Some(cached) = STATIC_WORD_PATTERNS.get(word) {
        Cow::Borrowed(cached)
    } else {
        Cow::Owned(
            Regex::new(&format!(r"(?i)\b{}\b", regex::escape(word))).expect("valid word regex"),
        )
    }
}

fn matched_case(replacement: &str, original: &str) -> String {
    if replacement.is_empty() || original.is_empty() {
        return replacement.to_owned();
    }
    if original.chars().next().is_some_and(char::is_uppercase) {
        let mut chars = replacement.chars();
        if let Some(first) = chars.next() {
            let mut out = String::with_capacity(replacement.len());
            for ch in first.to_uppercase() {
                out.push(ch);
            }
            out.push_str(chars.as_str());
            return out;
        }
    }
    replacement.to_owned()
}

fn followed_by(text: &str, end: usize) -> String {
    FOLLOWED_WORD
        .captures(&text[end..])
        .and_then(|caps| caps.get(1))
        .map(|m| m.as_str().to_lowercase())
        .unwrap_or_default()
}

fn preceded_by(text: &str, start: usize) -> String {
    PRECEDED_WORD
        .captures(&text[..start])
        .and_then(|caps| caps.get(1))
        .map(|m| m.as_str().to_lowercase())
        .unwrap_or_default()
}

fn drop_span(text: &str, start: usize, end: usize) -> String {
    let before = &text[..start];
    let after = &text[end..];
    if let Some(rest) = after.strip_prefix(' ') {
        format!("{before}{rest}")
    } else if let Some(rest) = before.strip_suffix(' ') {
        format!("{rest}{after}")
    } else {
        format!("{before}{after}")
    }
}

type MatchGuard = fn(&str, usize, usize) -> bool;

fn substitute(
    text: &str,
    word: &str,
    replacement: &str,
    guard: Option<MatchGuard>,
) -> String {
    let pattern = word_pattern(word);
    let matches: Vec<(usize, usize)> = pattern
        .find_iter(text)
        .map(|m| (m.start(), m.end()))
        .collect();
    if matches.is_empty() {
        return text.to_owned();
    }
    let mut result = text.to_owned();
    for (start, end) in matches.into_iter().rev() {
        if let Some(check) = guard
            && !check(&result, start, end)
        {
            continue;
        }
        if !replacement.is_empty() {
            let orig = &result[start..end];
            let rep = matched_case(replacement, orig);
            result.replace_range(start..end, &rep);
        } else {
            result = drop_span(&result, start, end);
        }
    }
    result
}

fn is_vocative(text: &str, _start: usize, end: usize) -> bool {
    !NOT_VOCATIVE.contains(&followed_by(text, end).as_str())
}

fn is_self_minh(text: &str, start: usize, _end: usize) -> bool {
    !NOT_SELF_BEFORE_MINH.contains(&preceded_by(text, start).as_str())
}

fn correct_address(text: &str, state: &Persona) -> String {
    let address = state.address_word();
    let myself = state.self_word();
    let preferred = state.address.preferred.to_lowercase();
    let mut current = text.to_owned();
    for &(word, role) in CORRECTABLE {
        if word == preferred {
            continue;
        }
        let replacement = match role {
            Role::Address => address,
            Role::SelfWord => myself,
        };
        let guard: Option<MatchGuard> = if matches!(word, "ông" | "bà") {
            Some(is_vocative)
        } else {
            None
        };
        current = substitute(&current, word, replacement, guard);
    }
    current
}

fn correct_forbidden(text: &str, state: &Persona) -> String {
    let mut current = text.to_owned();
    for word in &state.address.forbidden {
        current = substitute(&current, word, "", None);
    }
    current
}

fn correct_self(text: &str, state: &Persona) -> String {
    let myself = state.self_word();
    if myself.is_empty() {
        return text.to_owned();
    }
    let mut current = text.to_owned();
    for &word in SELF_WORDS {
        if word == myself {
            continue;
        }
        let guard: Option<MatchGuard> = if word == "mình" {
            Some(is_self_minh)
        } else {
            None
        };
        current = substitute(&current, word, myself, guard);
    }
    current
}

fn collapse_emoji(text: &str) -> String {
    EMOJI_RUN.replace_all(text, "$1").into_owned()
}

/// Split matching Python `re.compile(r"(?<=[.!?])\s+|\n+")`, returning byte
/// ranges of each piece so original separators are preserved verbatim.
fn split_sentence_ranges(text: &str) -> Vec<(usize, usize)> {
    let mut ranges = Vec::new();
    let bytes = text.as_bytes();
    let mut piece_start = 0;
    let mut idx = 0;
    while idx < text.len() {
        let ch = text[idx..].chars().next().expect("valid utf8 boundary");
        if ch == '\n' {
            ranges.push((piece_start, idx));
            while idx < bytes.len() && bytes[idx] == b'\n' {
                idx += 1;
            }
            piece_start = idx;
            continue;
        }
        if matches!(ch, '.' | '!' | '?') {
            let after_punct = idx + 1;
            if after_punct < text.len() {
                let next_ch = text[after_punct..].chars().next().expect("valid utf8");
                if next_ch.is_whitespace() {
                    ranges.push((piece_start, after_punct));
                    let mut ws_end = after_punct;
                    while ws_end < text.len() {
                        let c = text[ws_end..].chars().next().expect("valid utf8");
                        if c.is_whitespace() {
                            ws_end += c.len_utf8();
                        } else {
                            break;
                        }
                    }
                    piece_start = ws_end;
                    idx = ws_end;
                    continue;
                }
            }
        }
        idx += ch.len_utf8();
    }
    ranges.push((piece_start, text.len()));
    ranges
}

fn recapitalise_sentence(sentence: &str) -> String {
    let stripped = sentence.trim_start();
    if stripped.is_empty() {
        return sentence.to_owned();
    }
    let lead_len = sentence.len() - stripped.len();
    let lead = &sentence[..lead_len];
    let mut chars = stripped.chars();
    let first = chars.next().expect("non-empty stripped");
    let mut out = String::with_capacity(sentence.len());
    out.push_str(lead);
    for ch in first.to_uppercase() {
        out.push(ch);
    }
    out.push_str(chars.as_str());
    out
}

fn thin_address(text: &str, state: &Persona) -> String {
    let address = state.address_word();
    if address.is_empty() {
        return text.to_owned();
    }
    let ranges = split_sentence_ranges(text);
    let pattern = word_pattern(address);
    let mut carrying = 0;
    let mut non_empty = 0;
    for &(start, end) in &ranges {
        let piece = &text[start..end];
        if !piece.trim().is_empty() {
            non_empty += 1;
        }
        if pattern.is_match(piece) {
            carrying += 1;
        }
    }
    if carrying < MIN_SENTENCES_FOR_A_HABIT || carrying != non_empty {
        return text.to_owned();
    }

    let mut out = String::with_capacity(text.len());
    let mut prev_end = 0;
    let mut seen = false;
    for (start, end) in ranges {
        out.push_str(&text[prev_end..start]);
        let piece = &text[start..end];
        if !pattern.is_match(piece) {
            out.push_str(piece);
        } else if !seen {
            seen = true;
            out.push_str(piece);
        } else {
            let dropped = substitute(piece, address, "", None);
            out.push_str(&recapitalise_sentence(&dropped));
        }
        prev_end = end;
    }
    out.push_str(&text[prev_end..]);
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::persona::resolve;

    #[test]
    fn validates_coarse_pronouns_quotes_code_emoji_and_thinning() {
        let state = resolve(&[], "cậu xem giúp tớ");
        assert_eq!(
            validate(r#"Tao thấy mày sai rồi, còn "mày" và `tao_count` giữ nguyên 💀 😭 😂"#, Some(&state)),
            r#"Tớ thấy cậu sai rồi, còn "mày" và `tao_count` giữ nguyên 💀"#
        );
        assert_eq!(
            validate("Cậu thử lại đi. Cậu xem log nhé. Cậu ổn chưa?", Some(&state)),
            "Cậu thử lại đi. Xem log nhé. Ổn chưa?"
        );
        assert_eq!(
            validate("Ông ấy làm của mình ổn mà.", Some(&state)),
            "Ông ấy làm của mình ổn mà."
        );
    }
}
