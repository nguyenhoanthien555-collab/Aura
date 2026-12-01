//! The Rust port of `voice/duplex/`.
//!
//! Provides high-performance audio DSP routines:
//! - `compute_energy_and_zcr`: RMS dBFS & Zero-Crossing Rate on 16-bit PCM audio frames.
//! - `AudioRingBuffer`: Thread-safe circular audio buffer accepting arbitrary byte chunks,
//!   popping fixed-size frames (e.g. 20ms = 640 bytes / 320 samples @ 16kHz), with streaming VAD analysis.

#![forbid(unsafe_code)]

use serde_json::json;
use std::collections::VecDeque;
use std::sync::Mutex;

fn extract_bytes(val: &serde_json::Value) -> Result<Option<Vec<u8>>, String> {
    match val {
        serde_json::Value::Null => {
            Err("TypeError: object of type 'NoneType' has no len()".to_string())
        }
        serde_json::Value::Bool(_) => {
            Err("TypeError: object of type 'bool' has no len()".to_string())
        }
        serde_json::Value::Number(_) => {
            Err("TypeError: object of type 'int' has no len()".to_string())
        }
        serde_json::Value::Object(map) => {
            if let Some(arr) = map.get("$bytes").and_then(|v| v.as_array()) {
                let bytes: Vec<u8> = arr
                    .iter()
                    .filter_map(|v| v.as_u64().map(|b| b as u8))
                    .collect();
                return Ok(Some(bytes));
            }
            if map.len() < 2 {
                Ok(None)
            } else {
                Err("TypeError: a bytes-like object is required, not 'dict'".to_string())
            }
        }
        serde_json::Value::Array(arr) => {
            if arr.len() < 2 {
                Ok(None)
            } else {
                Err("TypeError: a bytes-like object is required, not 'list'".to_string())
            }
        }
        serde_json::Value::String(s) => {
            if s.len() < 2 {
                Ok(None)
            } else {
                Err("TypeError: a bytes-like object is required, not 'str'".to_string())
            }
        }
    }
}

/// Compute RMS energy in dBFS and Zero-Crossing Rate (ZCR) directly from raw 16-bit PCM LE bytes.
pub fn compute_energy_and_zcr_from_bytes(bytes: &[u8]) -> (f64, f64) {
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
        20.0 * (rms / 32768.0).log10()
    } else {
        -96.0
    };

    let zcr = (crossings as f64) / (num_samples as f64);

    (rms_db, zcr)
}

/// Port of `compute_energy_and_zcr` (`voice/duplex/vad.py:39`).
pub fn compute_energy_and_zcr(pcm_bytes: serde_json::Value) -> Result<serde_json::Value, String> {
    let bytes_opt = extract_bytes(&pcm_bytes)?;
    let bytes = match bytes_opt {
        Some(b) => b,
        None => return Ok(json!({"$tuple": [-96.0, 0.0]})),
    };

    let (rms_db, zcr) = compute_energy_and_zcr_from_bytes(&bytes);
    Ok(json!({"$tuple": [rms_db, zcr]}))
}

/// Thread-safe circular audio buffer for streaming 16-bit PCM audio.
/// Holds 16-bit PCM samples, accepts arbitrary byte chunks, pops fixed-size frames,
/// and provides streaming VAD analysis.
#[derive(Debug)]
pub struct AudioRingBuffer {
    inner: Mutex<AudioRingBufferInner>,
}

#[derive(Debug)]
pub struct AudioRingBufferInner {
    samples: VecDeque<i16>,
    capacity_samples: usize,
    default_frame_samples: usize,
    sample_rate: u32,
    residual_byte: Option<u8>,

    // Streaming VAD parameters
    speech_threshold_db: f64,
    zcr_speech_min: f64,
    zcr_speech_max: f64,
    onset_frames: usize,
    hangover_frames: usize,
    noise_adapt_rate: f64,

    // Streaming VAD state
    noise_floor_db: f64,
    consecutive_speech_frames: usize,
    hangover_counter: usize,
    current_state: String,
    total_frames_processed: usize,
}

impl AudioRingBuffer {
    pub fn new(capacity_samples: usize, default_frame_samples: usize, sample_rate: u32) -> Self {
        AudioRingBuffer {
            inner: Mutex::new(AudioRingBufferInner {
                samples: VecDeque::with_capacity(capacity_samples.min(1024 * 1024)),
                capacity_samples,
                default_frame_samples,
                sample_rate,
                residual_byte: None,
                speech_threshold_db: -38.0,
                zcr_speech_min: 0.03,
                zcr_speech_max: 0.65,
                onset_frames: 3,
                hangover_frames: 15,
                noise_adapt_rate: 0.05,
                noise_floor_db: -55.0,
                consecutive_speech_frames: 0,
                hangover_counter: 0,
                current_state: "SILENCE".to_string(),
                total_frames_processed: 0,
            }),
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn with_vad_config(
        capacity_samples: usize,
        default_frame_samples: usize,
        sample_rate: u32,
        speech_threshold_db: f64,
        zcr_speech_min: f64,
        zcr_speech_max: f64,
        onset_frames: usize,
        hangover_frames: usize,
        noise_adapt_rate: f64,
    ) -> Self {
        AudioRingBuffer {
            inner: Mutex::new(AudioRingBufferInner {
                samples: VecDeque::with_capacity(capacity_samples.min(1024 * 1024)),
                capacity_samples,
                default_frame_samples,
                sample_rate,
                residual_byte: None,
                speech_threshold_db,
                zcr_speech_min,
                zcr_speech_max,
                onset_frames,
                hangover_frames,
                noise_adapt_rate,
                noise_floor_db: -55.0,
                consecutive_speech_frames: 0,
                hangover_counter: 0,
                current_state: "SILENCE".to_string(),
                total_frames_processed: 0,
            }),
        }
    }

    pub fn push_bytes(&self, bytes: &[u8]) -> usize {
        let mut inner = self.inner.lock().unwrap();
        inner.push_bytes(bytes)
    }

    pub fn pop_frame(&self, frame_samples: Option<usize>) -> Option<Vec<u8>> {
        let mut inner = self.inner.lock().unwrap();
        inner.pop_frame(frame_samples)
    }

    pub fn peek_frame(&self, frame_samples: Option<usize>) -> Option<Vec<u8>> {
        let inner = self.inner.lock().unwrap();
        inner.peek_frame(frame_samples)
    }

    pub fn pop_frame_and_analyze(
        &self,
        frame_samples: Option<usize>,
    ) -> Option<(Vec<u8>, f64, f64)> {
        let mut inner = self.inner.lock().unwrap();
        inner.pop_frame_and_analyze(frame_samples)
    }

    pub fn process_vad_frame(
        &self,
        frame_samples: Option<usize>,
        timestamp_ms: Option<f64>,
    ) -> Option<(Vec<u8>, f64, f64, bool, String)> {
        let mut inner = self.inner.lock().unwrap();
        inner.process_vad_frame(frame_samples, timestamp_ms)
    }

    pub fn buffered_samples(&self) -> usize {
        self.inner.lock().unwrap().samples.len()
    }

    pub fn buffered_bytes(&self) -> usize {
        self.inner.lock().unwrap().samples.len() * 2
    }

    pub fn buffered_frames(&self, frame_samples: Option<usize>) -> usize {
        let inner = self.inner.lock().unwrap();
        let fs = frame_samples.unwrap_or(inner.default_frame_samples);
        inner.samples.len().checked_div(fs).unwrap_or(0)
    }

    pub fn clear(&self) {
        let mut inner = self.inner.lock().unwrap();
        inner.samples.clear();
        inner.residual_byte = None;
    }

    pub fn is_empty(&self) -> bool {
        self.inner.lock().unwrap().samples.is_empty()
    }

    pub fn capacity(&self) -> usize {
        self.inner.lock().unwrap().capacity_samples
    }

    pub fn sample_rate(&self) -> u32 {
        self.inner.lock().unwrap().sample_rate
    }

    pub fn reset_vad(&self) {
        let mut inner = self.inner.lock().unwrap();
        inner.reset_vad();
    }

    pub fn vad_state(&self) -> String {
        self.inner.lock().unwrap().current_state.clone()
    }
}

impl AudioRingBufferInner {
    pub fn push_bytes(&mut self, bytes: &[u8]) -> usize {
        if bytes.is_empty() {
            return 0;
        }

        let mut samples_pushed = 0;
        let mut i = 0;

        // If there is a residual byte from previous push, combine with first byte
        if let Some(prev_byte) = self.residual_byte.take() {
            let sample = i16::from_le_bytes([prev_byte, bytes[0]]);
            self.samples.push_back(sample);
            samples_pushed += 1;
            i = 1;
        }

        let remaining = bytes.len() - i;
        let pairs = remaining / 2;

        for _ in 0..pairs {
            let sample = i16::from_le_bytes([bytes[i], bytes[i + 1]]);
            self.samples.push_back(sample);
            samples_pushed += 1;
            i += 2;
        }

        // If an odd byte remains, store it as residual
        if i < bytes.len() {
            self.residual_byte = Some(bytes[i]);
        }

        // Enforce capacity: discard oldest samples if exceeded
        if self.samples.len() > self.capacity_samples {
            let excess = self.samples.len() - self.capacity_samples;
            for _ in 0..excess {
                self.samples.pop_front();
            }
        }

        samples_pushed
    }

    pub fn pop_frame(&mut self, frame_samples: Option<usize>) -> Option<Vec<u8>> {
        let needed = frame_samples.unwrap_or(self.default_frame_samples);
        if needed == 0 || self.samples.len() < needed {
            return None;
        }

        let mut out = Vec::with_capacity(needed * 2);
        for _ in 0..needed {
            let s = self.samples.pop_front().unwrap();
            out.extend_from_slice(&s.to_le_bytes());
        }
        Some(out)
    }

    pub fn peek_frame(&self, frame_samples: Option<usize>) -> Option<Vec<u8>> {
        let needed = frame_samples.unwrap_or(self.default_frame_samples);
        if needed == 0 || self.samples.len() < needed {
            return None;
        }

        let mut out = Vec::with_capacity(needed * 2);
        for i in 0..needed {
            let s = self.samples[i];
            out.extend_from_slice(&s.to_le_bytes());
        }
        Some(out)
    }

    pub fn pop_frame_and_analyze(
        &mut self,
        frame_samples: Option<usize>,
    ) -> Option<(Vec<u8>, f64, f64)> {
        let frame = self.pop_frame(frame_samples)?;
        let (rms_db, zcr) = compute_energy_and_zcr_from_bytes(&frame);
        Some((frame, rms_db, zcr))
    }

    pub fn process_vad_frame(
        &mut self,
        frame_samples: Option<usize>,
        _timestamp_ms: Option<f64>,
    ) -> Option<(Vec<u8>, f64, f64, bool, String)> {
        let frame = self.pop_frame(frame_samples)?;
        let (rms_db, zcr) = compute_energy_and_zcr_from_bytes(&frame);

        self.total_frames_processed += 1;

        // Dynamic threshold based on adaptive noise floor
        let dynamic_threshold = self.speech_threshold_db.max(self.noise_floor_db + 12.0);
        let has_energy = rms_db > dynamic_threshold;
        let has_vocal_zcr = self.zcr_speech_min <= zcr && zcr <= self.zcr_speech_max;
        let frame_is_voice = has_energy && has_vocal_zcr;

        match self.current_state.as_str() {
            "SILENCE" => {
                if frame_is_voice {
                    self.consecutive_speech_frames += 1;
                    if self.consecutive_speech_frames >= self.onset_frames {
                        self.current_state = "ACTIVE_SPEECH".to_string();
                    } else {
                        self.current_state = "SPEECH_ONSET".to_string();
                    }
                } else {
                    self.consecutive_speech_frames = 0;
                    self.noise_floor_db = (1.0 - self.noise_adapt_rate) * self.noise_floor_db
                        + self.noise_adapt_rate * rms_db;
                }
            }
            "SPEECH_ONSET" => {
                if frame_is_voice {
                    self.consecutive_speech_frames += 1;
                    if self.consecutive_speech_frames >= self.onset_frames {
                        self.current_state = "ACTIVE_SPEECH".to_string();
                    }
                } else {
                    self.consecutive_speech_frames = 0;
                    self.current_state = "SILENCE".to_string();
                }
            }
            "ACTIVE_SPEECH" => {
                if frame_is_voice {
                    self.hangover_counter = 0;
                } else {
                    self.current_state = "HANGOVER".to_string();
                    self.hangover_counter = 1;
                }
            }
            "HANGOVER" => {
                if frame_is_voice {
                    self.current_state = "ACTIVE_SPEECH".to_string();
                    self.hangover_counter = 0;
                } else {
                    self.hangover_counter += 1;
                    if self.hangover_counter >= self.hangover_frames {
                        self.current_state = "SILENCE".to_string();
                        self.consecutive_speech_frames = 0;
                        self.hangover_counter = 0;
                    }
                }
            }
            _ => {
                self.current_state = "SILENCE".to_string();
            }
        }

        let is_speech = matches!(
            self.current_state.as_str(),
            "SPEECH_ONSET" | "ACTIVE_SPEECH" | "HANGOVER"
        );

        let rounded_rms = (rms_db * 100.0).round() / 100.0;
        let rounded_zcr = (zcr * 1000.0).round() / 1000.0;

        Some((
            frame,
            rounded_rms,
            rounded_zcr,
            is_speech,
            self.current_state.clone(),
        ))
    }

    pub fn reset_vad(&mut self) {
        self.current_state = "SILENCE".to_string();
        self.consecutive_speech_frames = 0;
        self.hangover_counter = 0;
        self.total_frames_processed = 0;
        self.noise_floor_db = -55.0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use std::thread;

    #[test]
    fn test_silence_frame() {
        let zeros = vec![0u8; 640];
        let input = json!({"$bytes": zeros});
        let res = compute_energy_and_zcr(input).expect("compute");
        assert_eq!(res["$tuple"][0], -96.0);
        assert_eq!(res["$tuple"][1], 0.0);
    }

    #[test]
    fn test_alternating_tone() {
        // Alternating +10000 and -10000 -> 100% zero crossings
        let mut bytes = Vec::new();
        for i in 0..100 {
            let val: i16 = if i % 2 == 0 { 10000 } else { -10000 };
            bytes.extend_from_slice(&val.to_le_bytes());
        }
        let input = json!({"$bytes": bytes});
        let res = compute_energy_and_zcr(input).expect("compute");
        let rms_db = res["$tuple"][0].as_f64().unwrap();
        let zcr = res["$tuple"][1].as_f64().unwrap();

        assert!((rms_db - (-10.3)).abs() < 0.1);
        assert_eq!(zcr, 0.99);
    }

    #[test]
    fn test_error_inputs() {
        assert!(compute_energy_and_zcr(json!(null)).is_err());
        assert!(compute_energy_and_zcr(json!(true)).is_err());
        assert!(compute_energy_and_zcr(json!(0)).is_err());
        assert!(compute_energy_and_zcr(json!(["a", 1])).is_err());
    }

    #[test]
    fn test_ring_buffer_arbitrary_chunks_and_residual_bytes() {
        let ring = AudioRingBuffer::new(1000, 320, 16000);
        assert_eq!(ring.buffered_samples(), 0);
        assert_eq!(ring.buffered_bytes(), 0);
        assert_eq!(ring.buffered_frames(None), 0);
        assert!(ring.is_empty());

        // Push 3 bytes: 1 sample + 1 residual byte
        let pushed = ring.push_bytes(&[0x01, 0x02, 0x03]);
        assert_eq!(pushed, 1);
        assert_eq!(ring.buffered_samples(), 1);
        assert_eq!(ring.buffered_bytes(), 2);

        // Push 3 more bytes: [0x04, 0x05, 0x06]
        // [0x03, 0x04] -> sample 2
        // [0x05, 0x06] -> sample 3
        // residual = None
        let pushed2 = ring.push_bytes(&[0x04, 0x05, 0x06]);
        assert_eq!(pushed2, 2);
        assert_eq!(ring.buffered_samples(), 3);
        assert_eq!(ring.buffered_bytes(), 6);

        // Pop 2 samples (4 bytes)
        let frame = ring.pop_frame(Some(2)).expect("pop 2 samples");
        assert_eq!(frame, vec![0x01, 0x02, 0x03, 0x04]);
        assert_eq!(ring.buffered_samples(), 1);

        // Remaining 1 sample
        let last = ring.pop_frame(Some(1)).expect("pop 1 sample");
        assert_eq!(last, vec![0x05, 0x06]);
        assert_eq!(ring.buffered_samples(), 0);
        assert!(ring.pop_frame(Some(1)).is_none());
    }

    #[test]
    fn test_ring_buffer_pop_fixed_20ms_frames() {
        let ring = AudioRingBuffer::new(1000, 320, 16000); // 320 samples = 640 bytes

        // Push 1000 bytes (500 samples)
        let data = vec![0x42u8; 1000];
        ring.push_bytes(&data);

        assert_eq!(ring.buffered_samples(), 500);
        assert_eq!(ring.buffered_frames(None), 1);

        // Pop 1 frame (320 samples = 640 bytes)
        let frame1 = ring.pop_frame(None).expect("frame 1");
        assert_eq!(frame1.len(), 640);
        assert_eq!(ring.buffered_samples(), 180);
        assert_eq!(ring.buffered_frames(None), 0);

        // Not enough for second frame
        assert!(ring.pop_frame(None).is_none());

        // Push 280 more bytes (140 samples) -> total 320 samples
        let data2 = vec![0x42u8; 280];
        ring.push_bytes(&data2);
        assert_eq!(ring.buffered_samples(), 320);

        let frame2 = ring.pop_frame(None).expect("frame 2");
        assert_eq!(frame2.len(), 640);
        assert_eq!(ring.buffered_samples(), 0);
    }

    #[test]
    fn test_ring_buffer_capacity_eviction() {
        // Buffer capacity 4 samples (8 bytes)
        let ring = AudioRingBuffer::new(4, 2, 16000);

        // Push 6 samples (12 bytes)
        let mut data = Vec::new();
        for i in 1..=6i16 {
            data.extend_from_slice(&i.to_le_bytes());
        }
        ring.push_bytes(&data);

        // Oldest 2 samples (1, 2) should have been dropped. Samples remaining: [3, 4, 5, 6]
        assert_eq!(ring.buffered_samples(), 4);
        let popped = ring.pop_frame(Some(4)).unwrap();
        let s0 = i16::from_le_bytes([popped[0], popped[1]]);
        let s1 = i16::from_le_bytes([popped[2], popped[3]]);
        let s2 = i16::from_le_bytes([popped[4], popped[5]]);
        let s3 = i16::from_le_bytes([popped[6], popped[7]]);
        assert_eq!((s0, s1, s2, s3), (3, 4, 5, 6));
    }

    #[test]
    fn test_ring_buffer_streaming_vad_transitions() {
        // Configure VAD: 3 onset frames, 3 hangover frames
        let ring =
            AudioRingBuffer::with_vad_config(10000, 320, 16000, -38.0, 0.03, 0.65, 3, 3, 0.05);

        let silence_frame = vec![0u8; 640];

        // Synthesize high-energy vocal tone frame (440Hz sine wave approx)
        let mut tone_frame = Vec::new();
        for i in 0..320 {
            let val = if i % 10 < 5 { 12000i16 } else { -12000i16 };
            tone_frame.extend_from_slice(&val.to_le_bytes());
        }

        // 1. Initial silence
        ring.push_bytes(&silence_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "SILENCE");
        assert!(!res.3);

        // 2. Tone frame 1 -> SPEECH_ONSET
        ring.push_bytes(&tone_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "SPEECH_ONSET");

        // 3. Tone frame 2 -> SPEECH_ONSET
        ring.push_bytes(&tone_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "SPEECH_ONSET");

        // 4. Tone frame 3 -> ACTIVE_SPEECH (onset reached)
        ring.push_bytes(&tone_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "ACTIVE_SPEECH");
        assert!(res.3);

        // 5. Silence frame 1 -> HANGOVER
        ring.push_bytes(&silence_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "HANGOVER");
        assert!(res.3);

        // 6. Silence frame 2 -> HANGOVER
        ring.push_bytes(&silence_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "HANGOVER");

        // 7. Silence frame 3 -> Expired -> back to SILENCE
        ring.push_bytes(&silence_frame);
        let res = ring.process_vad_frame(None, None).expect("res");
        assert_eq!(res.4, "SILENCE");
        assert!(!res.3);
    }

    #[test]
    fn test_ring_buffer_thread_safety() {
        let ring = Arc::new(AudioRingBuffer::new(50000, 320, 16000));
        let ring_producer = Arc::clone(&ring);
        let ring_consumer = Arc::clone(&ring);

        let producer = thread::spawn(move || {
            let chunk = vec![0x12u8; 100];
            for _ in 0..100 {
                ring_producer.push_bytes(&chunk);
                thread::yield_now();
            }
        });

        let consumer = thread::spawn(move || {
            let mut frames_popped = 0;
            for _ in 0..100 {
                if let Some(frame) = ring_consumer.pop_frame(Some(100)) {
                    assert_eq!(frame.len(), 200);
                    frames_popped += 1;
                }
                thread::yield_now();
            }
            frames_popped
        });

        producer.join().unwrap();
        let _ = consumer.join().unwrap();
        // Completed without panic or deadlock
        assert!(ring.capacity() == 50000);
    }
}
