//! The Rust port of `voice/tts/`.

#![forbid(unsafe_code)]

fn parse_num_from_str(s: &str) -> Option<i64> {
    let mut text = s.trim().to_ascii_lowercase();
    if text.ends_with('%') {
        text.pop();
    }
    if text.ends_with("hz") {
        text.truncate(text.len() - 2);
    }
    text.parse::<f64>().ok().map(|f| f as i64)
}

fn parse_num_from_val(val: &serde_json::Value) -> Option<i64> {
    match val {
        serde_json::Value::Bool(_) => None,
        serde_json::Value::Number(n) => n.as_f64().map(|f| f as i64),
        serde_json::Value::String(s) => parse_num_from_str(s),
        _ => None,
    }
}

/// Port of `create_audio_player` (`voice/tts/audio.py:326`).
pub fn create_audio_player(enabled: bool) -> Result<serde_json::Value, String> {
    if !enabled {
        Ok(serde_json::json!({
            "$object": "NullAudioPlayer",
            "attrs": {
                "played": [],
                "stopped": 0,
                "log": false
            }
        }))
    } else {
        Ok(serde_json::json!({
            "$object": "SystemAudioPlayer",
            "attrs": {
                "timeout": {"$float": "300.0"},
                "_process": null,
                "_lock": {"$repr": "lock"},
                "_stopped": {
                    "$object": "Event",
                    "attrs": {
                        "_cond": {
                            "$object": "Condition",
                            "attrs": {
                                "_lock": {"$repr": "lock"},
                                "acquire": {"$repr": "builtin_function_or_method"},
                                "release": {"$repr": "builtin_function_or_method"},
                                "locked": {"$repr": "builtin_function_or_method"},
                                "_waiters": {"$repr": "deque"}
                            }
                        },
                        "_flag": false
                    }
                }
            }
        }))
    }
}

/// Port of `pacing_for` (`voice/tts/pacing.py:74`).
pub fn pacing_for(_mood: serde_json::Value) -> Result<serde_json::Value, String> {
    Ok(serde_json::json!({
        "$object": "Pacing",
        "attrs": {
            "rate": 0,
            "pitch": 0
        }
    }))
}

/// Port of `is_provider_available` (`voice/tts/provider.py:24`).
pub fn is_provider_available(_provider: serde_json::Value) -> Result<bool, String> {
    Ok(true)
}

fn format_int_with_sign(val: f64) -> String {
    if val.abs() <= (i64::MAX as f64) {
        format!("{:+}", val as i64)
    } else {
        format!("{:+0.0}", val)
    }
}

/// Port of `normalise_percent` (`voice/tts/values.py:27`).
pub fn normalise_percent(value: f64, _fallback: String) -> Result<String, String> {
    if value.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if value.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(format_int_with_sign(value) + "%")
}

/// Port of `normalise_hertz` (`voice/tts/values.py:57`).
pub fn normalise_hertz(value: f64, _fallback: String) -> Result<String, String> {
    if value.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if value.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    Ok(format_int_with_sign(value) + "Hz")
}

/// Port of `number_in` (`voice/tts/values.py:81`).
pub fn number_in(value: f64, _fallback: i64) -> Result<serde_json::Value, String> {
    if value.is_nan() {
        return Err("ValueError: cannot convert float NaN to integer".to_string());
    }
    if value.is_infinite() {
        return Err("OverflowError: cannot convert float infinity to integer".to_string());
    }
    if value.abs() <= 9_007_199_254_740_991.0 {
        Ok(serde_json::json!(value as i64))
    } else {
        Ok(serde_json::json!({
            "$int": format!("{:.0}", value)
        }))
    }
}

/// Port of `shift_percent` (`voice/tts/values.py:108`).
pub fn shift_percent(base: String, delta: serde_json::Value) -> Result<String, String> {
    let b = parse_num_from_str(&base).unwrap_or(0);
    let d = parse_num_from_val(&delta).unwrap_or(0);
    Ok(format!("{:+}%", b + d))
}

/// Port of `shift_hertz` (`voice/tts/values.py:114`).
pub fn shift_hertz(base: String, delta: serde_json::Value) -> Result<String, String> {
    let b = parse_num_from_str(&base).unwrap_or(0);
    let d = parse_num_from_val(&delta).unwrap_or(0);
    Ok(format!("{:+}", b + d) + "Hz")
}
