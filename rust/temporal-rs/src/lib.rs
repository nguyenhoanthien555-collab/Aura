//! High-performance temporal calculations and timestamp parsing engine for YUNA.

#![forbid(unsafe_code)]

use pyo3::prelude::*;

const UTC_ALIASES: &[&str] = &["UTC", "GMT", "Z"];

/// Canonical timezone name formatter. Folds UTC aliases to "UTC", trims whitespace.
#[pyfunction]
#[pyo3(signature = (name = None))]
pub fn canonical_timezone_name(name: Option<&str>) -> String {
    let text = name
        .unwrap_or("")
        .trim_matches(|ch: char| ch.is_whitespace() || matches!(ch, '\u{1c}'..='\u{1f}'));
    if UTC_ALIASES
        .iter()
        .any(|&alias| alias.eq_ignore_ascii_case(text))
    {
        "UTC".to_string()
    } else {
        text.to_string()
    }
}

/// Categorizes a local 24-hour hour into ("morning", "afternoon", "evening", "night").
#[pyfunction]
pub fn part_of_day_for_hour(hour: i32) -> &'static str {
    if (5..12).contains(&hour) {
        "morning"
    } else if (12..17).contains(&hour) {
        "afternoon"
    } else if (17..22).contains(&hour) {
        "evening"
    } else {
        "night"
    }
}

/// Checks whether a given local hour falls within any [start, end) quiet window.
/// Handles midnight wrapping (e.g. [23, 7]).
#[pyfunction]
pub fn in_quiet_hours(hour: i32, windows: Vec<(i32, i32)>) -> bool {
    for (start, end) in windows {
        if start == end {
            continue;
        }
        if start < end {
            if hour >= start && hour < end {
                return true;
            }
        } else if hour >= start || hour < end {
            return true;
        }
    }
    false
}

/// Parses an ISO or standard timestamp string into (year, month, day, hour, min, sec).
/// Returns None if string is invalid or unparseable.
#[pyfunction]
pub fn parse_timestamp_parts(value: &str) -> Option<(i32, u32, u32, u32, u32, u32)> {
    let text = value.trim();
    let bytes = text.as_bytes();
    let len = bytes.len();

    if len != 10 && len != 19 {
        return None;
    }

    // Must have YYYY-MM-DD
    if bytes[4] != b'-' || bytes[7] != b'-' {
        return None;
    }

    let parse_2 = |idx: usize| -> Option<u32> {
        let b0 = bytes[idx];
        let b1 = bytes[idx + 1];
        if b0.is_ascii_digit() && b1.is_ascii_digit() {
            Some(((b0 - b'0') as u32) * 10 + ((b1 - b'0') as u32))
        } else {
            None
        }
    };

    let parse_4 = |idx: usize| -> Option<i32> {
        let mut val = 0i32;
        for i in 0..4 {
            let b = bytes[idx + i];
            if b.is_ascii_digit() {
                val = val * 10 + ((b - b'0') as i32);
            } else {
                return None;
            }
        }
        Some(val)
    };

    let year = parse_4(0)?;
    let month = parse_2(5)?;
    let day = parse_2(8)?;

    let days_in_month = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if year % 4 == 0 && (year % 100 != 0 || year % 400 == 0) => 29,
        2 => 28,
        _ => return None,
    };
    if year == 0 || !(1..=days_in_month).contains(&day) {
        return None;
    }

    if len == 10 {
        return Some((year, month, day, 0, 0, 0));
    }

    // Check for separator 'T' or ' '
    if len == 19 {
        let sep = bytes[10];
        if (sep == b'T' || sep == b' ') && bytes[13] == b':' && bytes[16] == b':' {
            let hour = parse_2(11)?;
            let minute = parse_2(14)?;
            let second = parse_2(17)?;

            if hour <= 23 && minute <= 59 && second <= 59 {
                return Some((year, month, day, hour, minute, second));
            }
        }
    }

    None
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(canonical_timezone_name, m)?)?;
    m.add_function(wrap_pyfunction!(part_of_day_for_hour, m)?)?;
    m.add_function(wrap_pyfunction!(in_quiet_hours, m)?)?;
    m.add_function(wrap_pyfunction!(parse_timestamp_parts, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_canonical_timezone_name() {
        assert_eq!(canonical_timezone_name(Some("utc")), "UTC");
        assert_eq!(canonical_timezone_name(Some("gmt")), "UTC");
        assert_eq!(canonical_timezone_name(Some("z")), "UTC");
        assert_eq!(canonical_timezone_name(Some("  UTC  ")), "UTC");
        assert_eq!(
            canonical_timezone_name(Some("Asia/Ho_Chi_Minh")),
            "Asia/Ho_Chi_Minh"
        );
        assert_eq!(canonical_timezone_name(None), "");
    }

    #[test]
    fn test_part_of_day_for_hour() {
        assert_eq!(part_of_day_for_hour(0), "night");
        assert_eq!(part_of_day_for_hour(4), "night");
        assert_eq!(part_of_day_for_hour(5), "morning");
        assert_eq!(part_of_day_for_hour(11), "morning");
        assert_eq!(part_of_day_for_hour(12), "afternoon");
        assert_eq!(part_of_day_for_hour(16), "afternoon");
        assert_eq!(part_of_day_for_hour(17), "evening");
        assert_eq!(part_of_day_for_hour(21), "evening");
        assert_eq!(part_of_day_for_hour(22), "night");
        assert_eq!(part_of_day_for_hour(23), "night");
    }

    #[test]
    fn test_in_quiet_hours() {
        // [23, 7] wraps midnight
        assert!(in_quiet_hours(23, vec![(23, 7)]));
        assert!(in_quiet_hours(0, vec![(23, 7)]));
        assert!(in_quiet_hours(6, vec![(23, 7)]));
        assert!(!in_quiet_hours(7, vec![(23, 7)]));
        assert!(!in_quiet_hours(12, vec![(23, 7)]));

        // [13, 15] normal midday
        assert!(in_quiet_hours(13, vec![(13, 15)]));
        assert!(in_quiet_hours(14, vec![(13, 15)]));
        assert!(!in_quiet_hours(15, vec![(13, 15)]));
    }

    #[test]
    fn test_parse_timestamp_parts() {
        assert_eq!(
            parse_timestamp_parts("2026-08-11T14:32:05"),
            Some((2026, 8, 11, 14, 32, 5))
        );
        assert_eq!(
            parse_timestamp_parts("2026-08-11 14:32:05"),
            Some((2026, 8, 11, 14, 32, 5))
        );
        assert_eq!(
            parse_timestamp_parts("2026-08-11"),
            Some((2026, 8, 11, 0, 0, 0))
        );
        assert_eq!(parse_timestamp_parts("not a date"), None);
        assert_eq!(parse_timestamp_parts("11/08/2026"), None);
        assert_eq!(parse_timestamp_parts("2026-02-31"), None);
        assert_eq!(parse_timestamp_parts("0000-01-01"), None);
        assert_eq!(parse_timestamp_parts("1900-02-29"), None);
        assert_eq!(parse_timestamp_parts("2026-08-11T14:32:05 garbage"), None);
        assert_eq!(
            parse_timestamp_parts("2000-02-29"),
            Some((2000, 2, 29, 0, 0, 0))
        );
    }
}
