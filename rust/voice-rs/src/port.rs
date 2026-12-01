//! The Rust port of `voice/`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

/// Port of `create_tts_provider` (`voice/factory.py:25`).
///
/// `name` defaults to `"auto"` in the source.
///
/// `options` defaults to `None` in the source.
pub fn create_tts_provider(
    name: String,
    options: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let _ = (&name, &options);
    unimplemented!("port `create_tts_provider` from voice/factory.py")
}

/// Port of `create_stt_provider` (`voice/factory.py:261`).
///
/// `name` defaults to `"auto"` in the source.
///
/// `options` defaults to `None` in the source.
pub fn create_stt_provider(
    name: String,
    options: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let _ = (&name, &options);
    unimplemented!("port `create_stt_provider` from voice/factory.py")
}

/// Port of `create_microphone` (`voice/factory.py:326`).
///
/// `options` defaults to `None` in the source.
pub fn create_microphone(options: Option<serde_json::Value>) -> Result<serde_json::Value, String> {
    let _ = &options;
    unimplemented!("port `create_microphone` from voice/factory.py")
}
