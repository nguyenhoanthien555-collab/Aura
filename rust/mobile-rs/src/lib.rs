//! Android Mobile Native Bridge for Yuna Companion App (JNI / NDK).

#![allow(non_snake_case)]

use std::collections::BTreeMap;
use std::sync::atomic::{AtomicI64, Ordering};
use std::sync::{Mutex, OnceLock};

use jni::JNIEnv;
use jni::objects::{JByteArray, JClass, JString};
use jni::sys::{jbyteArray, jfloat, jfloatArray, jint, jlong, jstring};
use serde_json::Value;
use sha2::{Digest, Sha256};

const MIN_RING_CAPACITY_SAMPLES: usize = 160;
const MAX_RING_CAPACITY_SAMPLES: usize = 480_000;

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
// Frame-level VAD & Bounded PCM16 Ring Buffer (S5.3 AuraVoiceManager recovery)
// -----------------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct MobileVadResult {
    pub rms_db: f32,
    pub zcr: f32,
    pub speech_prob: f32,
    pub is_speech: bool,
    pub speech_started: bool,
    pub speech_ended: bool,
    pub noise_floor_db: f32,
}

/// Stateful frame-level VAD optimized for mobile 16 kHz PCM16 recovery.
#[derive(Debug)]
pub struct MobileFrameVad {
    threshold_db: f32,
    onset_frames: u8,
    hangover_frames: u8,
    noise_floor_db: f32,
    speech_active: bool,
    active_streak: u8,
    hangover_left: u8,
}

impl Default for MobileFrameVad {
    fn default() -> Self {
        Self::new(-38.0, 2, 8)
    }
}

impl MobileFrameVad {
    pub fn new(threshold_db: f32, onset_frames: u8, hangover_frames: u8) -> Self {
        let clamped_db = if threshold_db.is_finite() {
            threshold_db.clamp(-80.0, -5.0)
        } else {
            -38.0
        };
        Self {
            threshold_db: clamped_db,
            onset_frames: onset_frames.max(1),
            hangover_frames: hangover_frames.max(1),
            noise_floor_db: (clamped_db - 12.0).max(-90.0),
            speech_active: false,
            active_streak: 0,
            hangover_left: 0,
        }
    }

    pub fn reset(&mut self) {
        self.noise_floor_db = (self.threshold_db - 12.0).max(-90.0);
        self.speech_active = false;
        self.active_streak = 0;
        self.hangover_left = 0;
    }

    pub fn process_pcm16_le(&mut self, bytes: &[u8]) -> MobileVadResult {
        let num_samples = bytes.len() / 2;
        if num_samples == 0 {
            return MobileVadResult {
                rms_db: -96.0,
                zcr: 0.0,
                speech_prob: 0.0,
                is_speech: self.speech_active,
                speech_started: false,
                speech_ended: false,
                noise_floor_db: self.noise_floor_db,
            };
        }

        // Remove DC offset so microphone bias/plops do not falsely trigger VAD.
        let mut mean = 0.0f64;
        for &chunk in bytes.as_chunks::<2>().0 {
            mean += f64::from(i16::from_le_bytes(chunk));
        }
        mean /= num_samples as f64;

        let mut sum_sq = 0.0f64;
        let mut crossings = 0usize;
        let mut prev_centered = 0.0f64;
        for (idx, &chunk) in bytes.as_chunks::<2>().0.iter().enumerate() {
            let centered = f64::from(i16::from_le_bytes(chunk)) - mean;
            sum_sq += centered * centered;
            if idx > 0
                && ((centered >= 0.0 && prev_centered < 0.0)
                    || (centered < 0.0 && prev_centered >= 0.0))
            {
                crossings += 1;
            }
            prev_centered = centered;
        }

        let rms = (sum_sq / num_samples as f64).sqrt();
        let rms_db = if rms > 0.0 {
            (20.0 * (rms / 32768.0).log10() as f32).clamp(-96.0, 0.0)
        } else {
            -96.0
        };
        let zcr = (crossings as f32) / (num_samples as f32);

        if rms_db < self.noise_floor_db {
            self.noise_floor_db = (0.75 * self.noise_floor_db + 0.25 * rms_db).max(-96.0);
        } else if !self.speech_active && rms_db < self.noise_floor_db + 6.0 {
            self.noise_floor_db = 0.98 * self.noise_floor_db + 0.02 * rms_db;
        }

        let dynamic_floor = self.threshold_db.max(self.noise_floor_db + 8.0);
        let margin_db = rms_db - dynamic_floor;
        let zcr_ok = (0.01..=0.45).contains(&zcr);
        let raw_prob = 1.0 / (1.0 + (-0.35 * margin_db).exp());
        let speech_prob = (if zcr_ok { raw_prob } else { raw_prob * 0.5 }).clamp(0.0, 1.0);

        let frame_speech = rms_db >= dynamic_floor && speech_prob >= 0.5;
        let mut speech_started = false;
        let mut speech_ended = false;

        if self.speech_active {
            if frame_speech || rms_db >= dynamic_floor - 4.0 {
                self.hangover_left = self.hangover_frames;
            } else if self.hangover_left > 0 {
                self.hangover_left -= 1;
            } else {
                self.speech_active = false;
                self.active_streak = 0;
                speech_ended = true;
            }
        } else if frame_speech {
            self.active_streak = self.active_streak.saturating_add(1);
            if self.active_streak >= self.onset_frames {
                self.speech_active = true;
                self.active_streak = 0;
                self.hangover_left = self.hangover_frames;
                speech_started = true;
            }
        } else {
            self.active_streak = 0;
        }

        MobileVadResult {
            rms_db,
            zcr,
            speech_prob,
            is_speech: self.speech_active,
            speech_started,
            speech_ended,
            noise_floor_db: self.noise_floor_db,
        }
    }
}

/// Bounded circular PCM16 sample ring buffer for glitch-free Android STT/AudioRecord recovery.
#[derive(Debug)]
pub struct Pcm16RingBuffer {
    buf: Vec<i16>,
    head: usize,
    tail: usize,
    len: usize,
    dropped_samples: u64,
}

impl Pcm16RingBuffer {
    pub fn new(capacity_samples: usize) -> Self {
        let cap = capacity_samples.clamp(MIN_RING_CAPACITY_SAMPLES, MAX_RING_CAPACITY_SAMPLES);
        Self {
            buf: vec![0i16; cap],
            head: 0,
            tail: 0,
            len: 0,
            dropped_samples: 0,
        }
    }

    pub fn capacity(&self) -> usize {
        self.buf.len()
    }

    pub fn available(&self) -> usize {
        self.len
    }

    pub fn dropped_samples(&self) -> u64 {
        self.dropped_samples
    }

    pub fn clear(&mut self) {
        self.head = 0;
        self.tail = 0;
        self.len = 0;
    }

    pub fn write_samples(&mut self, samples: &[i16]) -> usize {
        let cap = self.buf.len();
        for &sample in samples {
            if self.len == cap {
                self.head = (self.head + 1) % cap;
                self.len -= 1;
                self.dropped_samples = self.dropped_samples.saturating_add(1);
            }
            self.buf[self.tail] = sample;
            self.tail = (self.tail + 1) % cap;
            self.len += 1;
        }
        samples.len()
    }

    pub fn write_le_bytes(&mut self, bytes: &[u8]) -> usize {
        let count = bytes.len() / 2;
        for &chunk in bytes.as_chunks::<2>().0 {
            let sample = i16::from_le_bytes(chunk);
            self.write_samples(&[sample]);
        }
        count
    }

    pub fn read_samples(&mut self, out: &mut [i16]) -> usize {
        let cap = self.buf.len();
        let to_read = out.len().min(self.len);
        for slot in out.iter_mut().take(to_read) {
            *slot = self.buf[self.head];
            self.head = (self.head + 1) % cap;
            self.len -= 1;
        }
        to_read
    }

    pub fn read_le_bytes(&mut self, max_samples: usize) -> Vec<u8> {
        let count = max_samples.min(self.len);
        let mut samples = vec![0i16; count];
        let read = self.read_samples(&mut samples);
        let mut bytes = Vec::with_capacity(read * 2);
        for s in &samples[..read] {
            bytes.extend_from_slice(&s.to_le_bytes());
        }
        bytes
    }
}

static NEXT_HANDLE_ID: AtomicI64 = AtomicI64::new(1);

fn vad_registry() -> &'static Mutex<BTreeMap<i64, MobileFrameVad>> {
    static REG: OnceLock<Mutex<BTreeMap<i64, MobileFrameVad>>> = OnceLock::new();
    REG.get_or_init(|| Mutex::new(BTreeMap::new()))
}

fn ring_registry() -> &'static Mutex<BTreeMap<i64, Pcm16RingBuffer>> {
    static REG: OnceLock<Mutex<BTreeMap<i64, Pcm16RingBuffer>>> = OnceLock::new();
    REG.get_or_init(|| Mutex::new(BTreeMap::new()))
}

fn make_float_array(env: &JNIEnv, values: &[f32]) -> jfloatArray {
    match env.new_float_array(values.len() as i32) {
        Ok(arr) => {
            let _ = env.set_float_array_region(&arr, 0, values);
            arr.into_raw()
        }
        Err(_) => std::ptr::null_mut(),
    }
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

/// Stateless frame VAD classification: returns `[rms_db, zcr, speech_prob, is_speech]`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_classifyFrameVadNative(
    env: JNIEnv,
    _class: JClass,
    pcm_bytes: JByteArray,
    threshold_db: jfloat,
) -> jfloatArray {
    let bytes: Vec<u8> = match env.convert_byte_array(&pcm_bytes) {
        Ok(b) => b,
        Err(_) => return make_float_array(&env, &[]),
    };
    let mut vad = MobileFrameVad::new(threshold_db, 1, 1);
    let res = vad.process_pcm16_le(&bytes);
    make_float_array(
        &env,
        &[
            res.rms_db,
            res.zcr,
            res.speech_prob,
            if res.is_speech { 1.0 } else { 0.0 },
        ],
    )
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_createVadSessionNative(
    _env: JNIEnv,
    _class: JClass,
    threshold_db: jfloat,
    onset_frames: jint,
    hangover_frames: jint,
) -> jlong {
    let onset = onset_frames.clamp(1, 25) as u8;
    let hangover = hangover_frames.clamp(1, 100) as u8;
    let id = NEXT_HANDLE_ID.fetch_add(1, Ordering::Relaxed);
    if let Ok(mut guard) = vad_registry().lock() {
        guard.insert(id, MobileFrameVad::new(threshold_db, onset, hangover));
        id
    } else {
        0
    }
}

/// Stateful frame VAD: returns `[rms_db, zcr, speech_prob, is_speech, edge, noise_floor_db]`.
#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_processVadFrameNative(
    env: JNIEnv,
    _class: JClass,
    handle: jlong,
    pcm_bytes: JByteArray,
) -> jfloatArray {
    let bytes: Vec<u8> = match env.convert_byte_array(&pcm_bytes) {
        Ok(b) => b,
        Err(_) => return make_float_array(&env, &[]),
    };
    let res = {
        let Ok(mut guard) = vad_registry().lock() else {
            return make_float_array(&env, &[]);
        };
        let Some(vad) = guard.get_mut(&handle) else {
            return make_float_array(&env, &[]);
        };
        vad.process_pcm16_le(&bytes)
    };
    let edge = if res.speech_started {
        1.0
    } else if res.speech_ended {
        -1.0
    } else {
        0.0
    };
    make_float_array(
        &env,
        &[
            res.rms_db,
            res.zcr,
            res.speech_prob,
            if res.is_speech { 1.0 } else { 0.0 },
            edge,
            res.noise_floor_db,
        ],
    )
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_resetVadSessionNative(
    _env: JNIEnv,
    _class: JClass,
    handle: jlong,
) {
    if let Ok(mut guard) = vad_registry().lock()
        && let Some(vad) = guard.get_mut(&handle)
    {
        vad.reset();
    }
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_destroyVadSessionNative(
    _env: JNIEnv,
    _class: JClass,
    handle: jlong,
) {
    if let Ok(mut guard) = vad_registry().lock() {
        guard.remove(&handle);
    }
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_createPcmRingBufferNative(
    _env: JNIEnv,
    _class: JClass,
    capacity_samples: jint,
) -> jlong {
    let cap = capacity_samples.max(0) as usize;
    let id = NEXT_HANDLE_ID.fetch_add(1, Ordering::Relaxed);
    if let Ok(mut guard) = ring_registry().lock() {
        guard.insert(id, Pcm16RingBuffer::new(cap));
        id
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_writePcmRingBufferNative(
    env: JNIEnv,
    _class: JClass,
    handle: jlong,
    pcm_bytes: JByteArray,
) -> jint {
    let bytes: Vec<u8> = match env.convert_byte_array(&pcm_bytes) {
        Ok(b) => b,
        Err(_) => return 0,
    };
    if let Ok(mut guard) = ring_registry().lock()
        && let Some(ring) = guard.get_mut(&handle)
    {
        return ring.write_le_bytes(&bytes) as jint;
    }
    0
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_readPcmRingBufferNative(
    env: JNIEnv,
    _class: JClass,
    handle: jlong,
    max_samples: jint,
) -> jbyteArray {
    let max_s = max_samples.max(0) as usize;
    let data = {
        let Ok(mut guard) = ring_registry().lock() else {
            return env
                .byte_array_from_slice(&[])
                .map(|a| a.into_raw())
                .unwrap_or(std::ptr::null_mut());
        };
        let Some(ring) = guard.get_mut(&handle) else {
            return env
                .byte_array_from_slice(&[])
                .map(|a| a.into_raw())
                .unwrap_or(std::ptr::null_mut());
        };
        ring.read_le_bytes(max_s)
    };
    env.byte_array_from_slice(&data)
        .map(|a| a.into_raw())
        .unwrap_or(std::ptr::null_mut())
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_availablePcmRingBufferNative(
    _env: JNIEnv,
    _class: JClass,
    handle: jlong,
) -> jint {
    if let Ok(guard) = ring_registry().lock()
        && let Some(ring) = guard.get(&handle)
    {
        return ring.available() as jint;
    }
    0
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_clearPcmRingBufferNative(
    _env: JNIEnv,
    _class: JClass,
    handle: jlong,
) {
    if let Ok(mut guard) = ring_registry().lock()
        && let Some(ring) = guard.get_mut(&handle)
    {
        ring.clear();
    }
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_aura_companion_voice_VoiceNativeBridge_destroyPcmRingBufferNative(
    _env: JNIEnv,
    _class: JClass,
    handle: jlong,
) {
    if let Ok(mut guard) = ring_registry().lock() {
        guard.remove(&handle);
    }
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

    #[test]
    fn test_mobile_frame_vad_onset_and_hangover_release() {
        let mut vad = MobileFrameVad::new(-38.0, 2, 3);
        let dc_bytes: Vec<u8> = vec![4000i16; 320]
            .into_iter()
            .flat_map(i16::to_le_bytes)
            .collect();
        let dc_res = vad.process_pcm16_le(&dc_bytes);
        assert!(!dc_res.is_speech);

        let speech_bytes: Vec<u8> = (0..320)
            .map(|i| ((i as f32 * 0.3).sin() * 9000.0) as i16)
            .flat_map(i16::to_le_bytes)
            .collect();

        let r1 = vad.process_pcm16_le(&speech_bytes);
        assert!(!r1.is_speech);
        let r2 = vad.process_pcm16_le(&speech_bytes);
        assert!(r2.is_speech);
        assert!(r2.speech_started);

        let silence = vec![0u8; 640];
        for _ in 0..3 {
            let r = vad.process_pcm16_le(&silence);
            assert!(r.is_speech);
        }
        let end = vad.process_pcm16_le(&silence);
        assert!(!end.is_speech);
        assert!(end.speech_ended);
    }

    #[test]
    fn test_pcm16_ring_buffer_wraparound_and_bytes_roundtrip() {
        let mut ring = Pcm16RingBuffer::new(160);
        let samples: Vec<i16> = (0..200).collect();
        let bytes: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();

        assert_eq!(ring.write_le_bytes(&bytes), 200);
        assert_eq!(ring.available(), 160);
        assert_eq!(ring.dropped_samples(), 40);

        let out_bytes = ring.read_le_bytes(4);
        let out_samples: Vec<i16> = out_bytes
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&c| i16::from_le_bytes(c))
            .collect();
        assert_eq!(out_samples, vec![40, 41, 42, 43]);
        assert_eq!(ring.available(), 156);
    }
}
