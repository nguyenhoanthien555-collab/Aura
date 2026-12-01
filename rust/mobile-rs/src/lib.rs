//! Android Mobile Native Bridge for Yuna Companion App (JNI / NDK).

#![allow(non_snake_case)]

use jni::objects::{JByteArray, JClass, JString};
use jni::sys::{jfloatArray, jstring};
use jni::JNIEnv;
use serde_json::Value;
use sha2::{Digest, Sha256};

/// Recursively sort JSON object keys lexicographically.
fn sort_value(val: &Value) -> Value {
    match val {
        Value::Object(map) => {
            let mut entries: Vec<(&String, &Value)> = map.iter().collect();
            entries.sort_by_key(|&(k, _)| k);
            let mut sorted_map = serde_json::Map::new();
            for (k, v) in entries {
                sorted_map.insert(k.clone(), sort_value(v));
            }
            Value::Object(sorted_map)
        }
        Value::Array(arr) => Value::Array(arr.iter().map(sort_value).collect()),
        other => other.clone(),
    }
}

/// Deterministic JSON canonicalization.
pub fn canonical_json(data: &Value) -> Result<String, String> {
    let sorted = sort_value(data);
    serde_json::to_string(&sorted).map_err(|e| e.to_string())
}

/// Compute SHA-256 hash of canonically serialized JSON.
pub fn compute_payload_hash(data: &Value) -> Result<String, String> {
    let canonical = canonical_json(data)?;
    let mut hasher = Sha256::new();
    hasher.update(canonical.as_bytes());
    let hash = hasher.finalize();
    Ok(hash.iter().map(|b| format!("{b:02x}")).collect())
}

/// Streaming VAD RMS Energy and Zero-Crossing Rate.
pub fn compute_energy_and_zcr(bytes: &[u8]) -> (f32, f32) {
    let num_samples = bytes.len() / 2;
    if num_samples == 0 {
        return (-96.0, 0.0);
    }

    let mut sum_sq: f64 = 0.0;
    let mut prev_sample: i16 = 0;
    let mut crossings: usize = 0;

    for i in 0..num_samples {
        let sample = i16::from_le_bytes([bytes[i * 2], bytes[i * 2 + 1]]);
        let sf = sample as f64;
        sum_sq += sf * sf;

        if i > 0 && ((sample >= 0 && prev_sample < 0) || (sample < 0 && prev_sample >= 0)) {
            crossings += 1;
        }
        prev_sample = sample;
    }

    let mean_sq = sum_sq / (num_samples as f64);
    let rms = mean_sq.sqrt();

    let rms_db = if rms > 0.0 {
        20.0 * (rms / 32768.0).log10() as f32
    } else {
        -96.0
    };

    let zcr = (crossings as f32) / (num_samples as f32);

    (rms_db, zcr)
}

// -----------------------------------------------------------------------------
// JNI Exported Functions for Android
// -----------------------------------------------------------------------------

/// JNI binding for `CanonicalJson.canonicalizeNative(jsonString: String): String`
#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_sync_CanonicalJson_canonicalizeNative(
    mut env: JNIEnv,
    _class: JClass,
    input: JString,
) -> jstring {
    let input_str: String = match env.get_string(&input) {
        Ok(s) => s.into(),
        Err(_) => return env.new_string("").unwrap().into_raw(),
    };

    let parsed: Value = match serde_json::from_str(&input_str) {
        Ok(v) => v,
        Err(_) => return env.new_string(&input_str).unwrap().into_raw(),
    };

    let canonical = canonical_json(&parsed).unwrap_or(input_str);
    env.new_string(canonical).unwrap().into_raw()
}

/// JNI binding for `CanonicalJson.computeHashNative(jsonString: String): String`
#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_sync_CanonicalJson_computeHashNative(
    mut env: JNIEnv,
    _class: JClass,
    input: JString,
) -> jstring {
    let input_str: String = match env.get_string(&input) {
        Ok(s) => s.into(),
        Err(_) => return env.new_string("").unwrap().into_raw(),
    };

    let parsed: Value = match serde_json::from_str(&input_str) {
        Ok(v) => v,
        Err(_) => return env.new_string("").unwrap().into_raw(),
    };

    let hash = compute_payload_hash(&parsed).unwrap_or_default();
    env.new_string(hash).unwrap().into_raw()
}

/// JNI binding for `VoiceNativeBridge.computeEnergyAndZcrNative(pcmBytes: ByteArray): FloatArray`
#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_computeEnergyAndZcrNative(
    env: JNIEnv,
    _class: JClass,
    pcm_bytes: JByteArray,
) -> jfloatArray {
    let bytes: Vec<u8> = match env.convert_byte_array(&pcm_bytes) {
        Ok(b) => b,
        Err(_) => return env.new_float_array(0).unwrap().into_raw(),
    };

    let (rms_db, zcr) = compute_energy_and_zcr(&bytes);
    let output = [rms_db, zcr];

    let result = match env.new_float_array(2) {
        Ok(arr) => arr,
        Err(_) => return env.new_float_array(0).unwrap().into_raw(),
    };
    let _ = env.set_float_array_region(&result, 0, &output);
    result.into_raw()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_canonical_json() {
        let input = json!({"z": 1, "a": 2, "m": {"b": 3, "a": 4}});
        let canon = canonical_json(&input).unwrap();
        assert_eq!(canon, r#"{"a":2,"m":{"a":4,"b":3},"z":1}"#);
    }

    #[test]
    fn test_compute_payload_hash() {
        let input = json!({"hello": "world"});
        let hash = compute_payload_hash(&input).unwrap();
        assert_eq!(
            hash,
            "93a23971a914e5eacbf0a8d25154cda309c3c1c72fbb9914d47c60f3cb681588"
        );
    }

    #[test]
    fn test_compute_energy_and_zcr_silence() {
        let zeros = vec![0u8; 640];
        let (rms, zcr) = compute_energy_and_zcr(&zeros);
        assert_eq!(rms, -96.0);
        assert_eq!(zcr, 0.0);
    }
}
