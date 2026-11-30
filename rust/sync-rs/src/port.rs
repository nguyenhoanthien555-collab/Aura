//! Serialization and hashing for values safe to encode as native JSON.

#![forbid(unsafe_code)]

use serde::Serialize;
use serde_json::Value;
use serde_json::ser::Formatter;
use sha2::{Digest, Sha256};
use std::io;

/// Formatter matching Python's default json.dumps separators `(', ', ': ')`.
struct PythonDefaultFormatter;

impl Formatter for PythonDefaultFormatter {
    #[inline]
    fn begin_array_value<W: ?Sized + io::Write>(
        &mut self,
        writer: &mut W,
        first: bool,
    ) -> io::Result<()> {
        if !first {
            writer.write_all(b", ")
        } else {
            Ok(())
        }
    }

    #[inline]
    fn begin_object_key<W: ?Sized + io::Write>(
        &mut self,
        writer: &mut W,
        first: bool,
    ) -> io::Result<()> {
        if !first {
            writer.write_all(b", ")
        } else {
            Ok(())
        }
    }

    #[inline]
    fn begin_object_value<W: ?Sized + io::Write>(&mut self, writer: &mut W) -> io::Result<()> {
        writer.write_all(b": ")
    }
}

pub(crate) fn sha256_hex(data: &str) -> String {
    format!("{:x}", Sha256::digest(data.as_bytes()))
}

/// Port of `canonical_request_hash` (`core/sync/invocation_ledger.py:18`).
pub fn canonical_request_hash(
    tool: String,
    arguments: serde_json::Value,
) -> Result<String, String> {
    let mut map = serde_json::Map::new();
    map.insert("arguments".to_string(), arguments);
    map.insert("tool".to_string(), Value::String(tool));
    let val = Value::Object(map);

    let mut buf = Vec::new();
    let mut ser = serde_json::Serializer::with_formatter(&mut buf, PythonDefaultFormatter);
    val.serialize(&mut ser).map_err(|e| e.to_string())?;

    let serialized = String::from_utf8(buf).map_err(|e| e.to_string())?;
    Ok(sha256_hex(&serialized))
}

/// Port of `canonical_json` (`core/sync/models.py:56`).
pub fn canonical_json(data: serde_json::Value) -> Result<String, String> {
    // serde_json's default object map sorts keys as they're inserted.
    serde_json::to_string(&data).map_err(|e| e.to_string())
}

/// Port of `compute_payload_hash` (`core/sync/models.py:61`).
pub fn compute_payload_hash(payload: serde_json::Value) -> Result<String, String> {
    let canonical = canonical_json(payload)?;
    Ok(sha256_hex(&canonical))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_canonical_json_sorting() {
        let input = json!({
            "zebra": 1,
            "apple": 2,
            "10": 3,
            "2": 4,
            "é": 5,
            "Apple": 6
        });
        let result = canonical_json(input).expect("serialize");
        assert_eq!(
            result,
            r#"{"10":3,"2":4,"Apple":6,"apple":2,"zebra":1,"é":5}"#
        );
    }

    #[test]
    fn test_compute_payload_hash() {
        let input = json!({"a": "b"});
        let hash = compute_payload_hash(input).expect("hash");
        assert_eq!(
            hash,
            "db4a7ecb114bc66c623a06c4ff6fe8daa2f49cc270ebbf7a1f81e22ab061c837"
        );
    }

    #[test]
    fn test_canonical_request_hash() {
        let hash = canonical_request_hash("abc".to_string(), json!({})).expect("hash");
        assert_eq!(
            hash,
            "7a61671a632fd9603e63901ad23250c924e8d981b4f1fb11b446989c822aab7c"
        );
    }
}
