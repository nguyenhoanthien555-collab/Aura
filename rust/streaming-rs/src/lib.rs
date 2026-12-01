//! High-performance streaming sentence aggregator and token boundary scanner for YUNA.
//!
//! Provides zero-latency sentence aggregation from token streams for full-duplex
//! voice synthesis, markdown code block fencing, abbreviation filtering, and
//! calendar/number boundary protection.

#![forbid(unsafe_code)]

use pyo3::prelude::*;
use regex::Regex;
use std::sync::LazyLock;

const FENCE: &str = "```";

const ABBREVIATIONS: &[&str] = &[
    "e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "st.", "approx.", "fig.", "no.",
    "vol.", "cf.", "al.",
];

fn is_python_space(ch: char) -> bool {
    ch.is_whitespace() || matches!(ch, '\u{1c}'..='\u{1f}')
}

fn is_decimal_digit(ch: char) -> bool {
    static DECIMAL_DIGIT: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^\d$").expect("decimal digit pattern"));
    if ch.is_ascii() {
        return ch.is_ascii_digit();
    }
    DECIMAL_DIGIT.is_match(ch.encode_utf8(&mut [0; 4]))
}

/// Punctuation recognized by the Python sentence boundary pattern.
#[inline]
fn is_punct(c: char) -> bool {
    c == '.' || c == '!' || c == '?'
}

/// Checks if the punctuation closing at `end` belongs to a known abbreviation.
fn is_abbreviation(text: &str, end: usize) -> bool {
    let prefix = &text[..end];
    let last_word = prefix.rsplit(is_python_space).next().unwrap_or("");
    let lower = last_word.to_lowercase();
    ABBREVIATIONS.iter().any(|&abbr| abbr == lower)
}

/// Find the byte index right after the next valid sentence ending in `text`,
/// starting search from `start_offset`.
fn find_next_sentence_end(text: &str) -> Option<usize> {
    let chars: Vec<(usize, char)> = text.char_indices().collect();
    let num_chars = chars.len();
    let mut i = 0;

    while i < num_chars {
        let (_byte_pos, ch) = chars[i];

        if is_punct(ch) {
            // Check lookbehind on the FIRST punctuation mark:
            // (?<![A-Z])(?<!\d)
            let valid_lookbehind = if i == 0 {
                true
            } else {
                let (_, prev_char) = chars[i - 1];
                !prev_char.is_ascii_uppercase() && !is_decimal_digit(prev_char)
            };
            if !valid_lookbehind {
                // The regex can match a later mark in the same run, as in "A?!".
                i += 1;
                continue;
            }

            // Consume all contiguous sentence punctuation [.!?]+
            let mut j = i;
            while j < num_chars && is_punct(chars[j].1) {
                j += 1;
            }
            let end_byte_pos = if j < num_chars {
                chars[j].0
            } else {
                text.len()
            };

            // Check lookahead: (?=\s|$)(?!\s*\d)
            if chars.get(j).is_none_or(|&(_, ch)| is_python_space(ch)) {
                let next_word = chars[j..].iter().find(|&&(_, ch)| !is_python_space(ch));
                if next_word.is_none_or(|&(_, ch)| !is_decimal_digit(ch))
                    && !is_abbreviation(text, end_byte_pos)
                {
                    return Some(end_byte_pos);
                }
            }

            // Move past this punctuation sequence
            i = j;
            continue;
        }

        i += 1;
    }

    None
}

/// Native sentence aggregator managing buffered fragment stream and sentence boundary dispatch.
#[pyclass(name = "SentenceAggregator")]
pub struct PySentenceAggregator {
    min_chars: usize,
    buffer: String,
    fenced: bool,
}

#[pymethods]
impl PySentenceAggregator {
    #[new]
    #[pyo3(signature = (min_chars = 0))]
    pub fn new(min_chars: isize) -> Self {
        Self {
            min_chars: min_chars.max(0) as usize,
            buffer: String::new(),
            fenced: false,
        }
    }

    #[getter]
    pub fn pending(&self) -> &str {
        &self.buffer
    }

    /// Add a fragment. Returns whatever sentences it completed.
    pub fn feed(&mut self, fragment: &str) -> Vec<String> {
        if fragment.is_empty() {
            return Vec::new();
        }

        self.buffer.push_str(fragment);

        let fence_count = fragment.matches(FENCE).count();
        if fence_count % 2 == 1 {
            self.fenced = !self.fenced;
            if self.fenced {
                return Vec::new();
            }
        }

        if self.fenced {
            return Vec::new();
        }

        self.take_sentences()
    }

    /// Everything still held, and empty the buffer.
    pub fn flush(&mut self) -> String {
        let remainder = self.buffer.trim_matches(is_python_space).to_string();
        self.buffer.clear();
        self.fenced = false;
        remainder
    }

    pub fn __repr__(&self) -> String {
        format!(
            "SentenceAggregator(pending={} chars, fenced={})",
            self.buffer.chars().count(),
            if self.fenced { "True" } else { "False" }
        )
    }
}

impl PySentenceAggregator {
    fn take_sentences(&mut self) -> Vec<String> {
        let mut sentences: Vec<String> = Vec::new();

        loop {
            let next_end = find_next_sentence_end(&self.buffer);
            match next_end {
                None => break,
                Some(cut) => {
                    let candidate = &self.buffer[..cut];
                    let trimmed = candidate.trim_matches(is_python_space);

                    if trimmed.chars().count() < self.min_chars {
                        break;
                    }

                    sentences.push(trimmed.to_string());
                    let remaining = self.buffer[cut..].trim_start_matches(is_python_space);
                    self.buffer = remaining.to_string();
                }
            }
        }

        sentences
    }
}

/// Consume an iterator of fragments and yield completed sentences.
#[pyfunction]
#[pyo3(signature = (fragments, min_chars = 0))]
pub fn sentences_of(fragments: Vec<String>, min_chars: isize) -> Vec<String> {
    let mut agg = PySentenceAggregator::new(min_chars);
    let mut results: Vec<String> = Vec::new();

    for f in fragments {
        let s = agg.feed(&f);
        results.extend(s);
    }

    let tail = agg.flush();
    if !tail.is_empty() {
        results.push(tail);
    }

    results
}

/// Instant sentence splitter for a single complete text block.
#[pyfunction]
pub fn split_sentences(text: &str) -> Vec<String> {
    let mut agg = PySentenceAggregator::new(0);
    let mut res = agg.feed(text);
    let tail = agg.flush();
    if !tail.is_empty() {
        res.push(tail);
    }
    res
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<PySentenceAggregator>()?;
    m.add_function(wrap_pyfunction!(sentences_of, m)?)?;
    m.add_function(wrap_pyfunction!(split_sentences, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_single_sentence() {
        let mut agg = PySentenceAggregator::new(0);
        let res = agg.feed("Hello world.");
        assert_eq!(res, vec!["Hello world."]);
        assert_eq!(agg.flush(), "");
    }

    #[test]
    fn test_split_across_fragments() {
        let mut agg = PySentenceAggregator::new(0);
        assert_eq!(agg.feed("Hello "), Vec::<String>::new());
        assert_eq!(agg.feed("world"), Vec::<String>::new());
        assert_eq!(agg.feed("! "), vec!["Hello world!"]);
        assert_eq!(agg.flush(), "");
    }

    #[test]
    fn test_multiple_sentences() {
        let mut agg = PySentenceAggregator::new(0);
        let res = agg.feed("One. Two? Three!");
        assert_eq!(res, vec!["One.", "Two?", "Three!"]);
        assert_eq!(agg.flush(), "");
    }

    #[test]
    fn test_decimals_and_initials() {
        let mut agg = PySentenceAggregator::new(0);
        let res = agg.feed("Version v1.2 is 3.14 times better. Next sentence.");
        assert_eq!(
            res,
            vec!["Version v1.2 is 3.14 times better.", "Next sentence."]
        );
    }

    #[test]
    fn test_abbreviations() {
        let mut agg = PySentenceAggregator::new(0);
        let res = agg.feed("See e.g. this example or vs. that one. Done.");
        assert_eq!(res, vec!["See e.g. this example or vs. that one.", "Done."]);
    }

    #[test]
    fn test_fenced_blocks() {
        let mut agg = PySentenceAggregator::new(0);
        assert_eq!(agg.feed("Code: ```python\nx = 1.\n"), Vec::<String>::new());
        let res = agg.feed("``` That was code.");
        assert_eq!(res, vec!["Code: ```python\nx = 1.\n``` That was code."]);
    }

    #[test]
    fn test_min_chars() {
        let mut agg = PySentenceAggregator::new(20);
        assert_eq!(agg.feed("Short."), Vec::<String>::new());
        assert_eq!(agg.feed(" Another short."), Vec::<String>::new());
        assert_eq!(agg.flush(), "Short. Another short.");
    }

    #[test]
    fn test_vietnamese() {
        let mut agg = PySentenceAggregator::new(0);
        let res = agg.feed("Chào bạn! Mình là Yuna. Bạn cần giúp gì không?");
        assert_eq!(
            res,
            vec!["Chào bạn!", "Mình là Yuna.", "Bạn cần giúp gì không?"]
        );
    }
}
