#![forbid(unsafe_code)]

use std::f32::consts::TAU;

use serde::{Deserialize, Serialize};
use thiserror::Error;

const MIN_SAMPLE_RATE: u32 = 8_000;
const MAX_SAMPLE_RATE: u32 = 192_000;
const MAX_AUDIO_SECONDS: u32 = 180;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum AudioDspError {
    #[error("invalid WAV container or truncated header")]
    InvalidWav,
    #[error("unsupported WAV audio format {0} (expected PCM16=1 or IEEE float32=3)")]
    UnsupportedFormat(u16),
    #[error("unsupported WAV bit depth {0}")]
    UnsupportedBitsPerSample(u16),
    #[error("invalid sample rate {0} Hz or channel count")]
    InvalidStreamParams(u32),
    #[error("audio clip exceeds maximum {MAX_AUDIO_SECONDS}s bound")]
    ClipTooLong,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct AudioDspConfig {
    pub warmth_db: f32,
    pub gain_db: f32,
    pub limiter_ceiling: f32,
    pub trim_threshold: f32,
    pub trim_pad_ms: u32,
    pub crossfade_ms: u32,
}

impl Default for AudioDspConfig {
    fn default() -> Self {
        Self {
            warmth_db: 0.0,
            gain_db: 0.0,
            limiter_ceiling: 0.95,
            trim_threshold: 0.004,
            trim_pad_ms: 20,
            crossfade_ms: 20,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct WavAudio {
    pub sample_rate: u32,
    pub samples: Vec<f32>,
}

impl WavAudio {
    pub fn duration_ms(&self) -> u64 {
        if self.sample_rate == 0 || self.samples.is_empty() {
            return 0;
        }
        (self.samples.len() as u64 * 1_000) / u64::from(self.sample_rate)
    }
}

/// Parse a RIFF/WAVE byte buffer supporting PCM 16-bit (`fmt=1`) and IEEE Float 32-bit (`fmt=3`),
/// downmixing multi-channel audio cleanly into mono `f32` samples in `[-1.0, 1.0]`.
pub fn decode_wav(bytes: &[u8]) -> Result<WavAudio, AudioDspError> {
    if bytes.len() < 44 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return Err(AudioDspError::InvalidWav);
    }

    let mut pos = 12usize;
    let mut audio_format: Option<u16> = None;
    let mut channels: Option<u16> = None;
    let mut sample_rate: Option<u32> = None;
    let mut bits_per_sample: Option<u16> = None;
    let mut data_slice: Option<&[u8]> = None;

    while pos + 8 <= bytes.len() {
        let chunk_id = &bytes[pos..pos + 4];
        let chunk_len = u32::from_le_bytes([
            bytes[pos + 4],
            bytes[pos + 5],
            bytes[pos + 6],
            bytes[pos + 7],
        ]) as usize;
        pos += 8;
        if pos + chunk_len > bytes.len() {
            return Err(AudioDspError::InvalidWav);
        }
        let payload = &bytes[pos..pos + chunk_len];
        if chunk_id == b"fmt " {
            if payload.len() < 16 {
                return Err(AudioDspError::InvalidWav);
            }
            audio_format = Some(u16::from_le_bytes([payload[0], payload[1]]));
            channels = Some(u16::from_le_bytes([payload[2], payload[3]]));
            sample_rate = Some(u32::from_le_bytes([
                payload[4], payload[5], payload[6], payload[7],
            ]));
            bits_per_sample = Some(u16::from_le_bytes([payload[14], payload[15]]));
        } else if chunk_id == b"data" {
            data_slice = Some(payload);
            break;
        }
        // RIFF chunks are word-aligned (even offset).
        pos += chunk_len + (chunk_len & 1);
    }

    let fmt = audio_format.ok_or(AudioDspError::InvalidWav)?;
    let ch = channels.ok_or(AudioDspError::InvalidWav)?;
    let sr = sample_rate.ok_or(AudioDspError::InvalidWav)?;
    let bps = bits_per_sample.ok_or(AudioDspError::InvalidWav)?;
    let data = data_slice.ok_or(AudioDspError::InvalidWav)?;

    if !(MIN_SAMPLE_RATE..=MAX_SAMPLE_RATE).contains(&sr) || !(1..=8).contains(&ch) {
        return Err(AudioDspError::InvalidStreamParams(sr));
    }

    let ch_usize = usize::from(ch);
    let max_samples = sr as usize * MAX_AUDIO_SECONDS as usize;

    let samples = match (fmt, bps) {
        (1, 16) => {
            let bytes_per_frame = ch_usize * 2;
            let frames = data.len() / bytes_per_frame;
            if frames > max_samples {
                return Err(AudioDspError::ClipTooLong);
            }
            let mut out = Vec::with_capacity(frames);
            for frame in data.chunks_exact(bytes_per_frame) {
                let mut sum = 0.0f32;
                for &[b0, b1] in frame.as_chunks::<2>().0 {
                    let s = i16::from_le_bytes([b0, b1]);
                    sum += f32::from(s) / 32_768.0;
                }
                out.push((sum / ch_usize as f32).clamp(-1.0, 1.0));
            }
            out
        }
        (3, 32) => {
            let bytes_per_frame = ch_usize * 4;
            let frames = data.len() / bytes_per_frame;
            if frames > max_samples {
                return Err(AudioDspError::ClipTooLong);
            }
            let mut out = Vec::with_capacity(frames);
            for frame in data.chunks_exact(bytes_per_frame) {
                let mut sum = 0.0f32;
                for &[b0, b1, b2, b3] in frame.as_chunks::<4>().0 {
                    let s = f32::from_le_bytes([b0, b1, b2, b3]);
                    sum += if s.is_finite() { s.clamp(-1.0, 1.0) } else { 0.0 };
                }
                out.push((sum / ch_usize as f32).clamp(-1.0, 1.0));
            }
            out
        }
        (1, other) | (3, other) => return Err(AudioDspError::UnsupportedBitsPerSample(other)),
        (other, _) => return Err(AudioDspError::UnsupportedFormat(other)),
    };

    Ok(WavAudio {
        sample_rate: sr,
        samples,
    })
}

/// Encode mono `f32` audio samples as a canonical 44-byte RIFF/WAVE PCM 16-bit LE byte stream.
pub fn encode_pcm16_wav(samples: &[f32], sample_rate: u32) -> Vec<u8> {
    let sr = sample_rate.clamp(MIN_SAMPLE_RATE, MAX_SAMPLE_RATE);
    let data_bytes = (samples.len() * 2) as u32;
    let riff_size = 36u32.saturating_add(data_bytes);
    let byte_rate = sr.saturating_mul(2);

    let mut out = Vec::with_capacity(44 + data_bytes as usize);
    out.extend_from_slice(b"RIFF");
    out.extend_from_slice(&riff_size.to_le_bytes());
    out.extend_from_slice(b"WAVE");
    out.extend_from_slice(b"fmt ");
    out.extend_from_slice(&16u32.to_le_bytes()); // PCM fmt chunk size
    out.extend_from_slice(&1u16.to_le_bytes()); // PCM format
    out.extend_from_slice(&1u16.to_le_bytes()); // mono
    out.extend_from_slice(&sr.to_le_bytes());
    out.extend_from_slice(&byte_rate.to_le_bytes());
    out.extend_from_slice(&2u16.to_le_bytes()); // block align
    out.extend_from_slice(&16u16.to_le_bytes()); // bits per sample
    out.extend_from_slice(b"data");
    out.extend_from_slice(&data_bytes.to_le_bytes());

    for &s in samples {
        let clamped = if s.is_finite() { s.clamp(-1.0, 1.0) } else { 0.0 };
        let q = (clamped * 32_767.0).round() as i16;
        out.extend_from_slice(&q.to_le_bytes());
    }
    out
}

/// Trim excess leading/trailing silence beyond `pad_ms` so adjacent streaming clauses join crisply.
pub fn trim_silence_edges(
    samples: &[f32],
    sample_rate: u32,
    threshold: f32,
    pad_ms: u32,
) -> Vec<f32> {
    if samples.is_empty() {
        return Vec::new();
    }
    let thresh = threshold.max(0.0);
    let first_active = samples.iter().position(|&s| s.abs() >= thresh);
    let Some(first) = first_active else {
        let keep = ((u64::from(sample_rate) * 80) / 1_000) as usize;
        return samples[..samples.len().min(keep)].to_vec();
    };
    let last = samples
        .iter()
        .rposition(|&s| s.abs() >= thresh)
        .unwrap_or(first);
    let pad = ((u64::from(sample_rate) * u64::from(pad_ms.min(500))) / 1_000) as usize;
    let start = first.saturating_sub(pad);
    let end = (last + 1 + pad).min(samples.len());
    samples[start..end].to_vec()
}

/// 2nd-order Audio EQ Cookbook low-shelf biquad (`f0 = 180 Hz`, `S = 0.6`).
pub fn apply_warmth_low_shelf(samples: &mut [f32], sample_rate: u32, warmth_db: f32) {
    if samples.is_empty() || warmth_db.abs() < 1e-4 || sample_rate == 0 {
        return;
    }
    let db = warmth_db.clamp(-12.0, 12.0);
    let f0 = 180.0f32.min(sample_rate as f32 * 0.4);
    let slope = 0.6f32;
    let a = 10.0f32.powf(db / 40.0);
    let w0 = TAU * f0 / sample_rate as f32;
    let (sin_w0, cos_w0) = w0.sin_cos();
    let alpha = (sin_w0 / 2.0) * ((a + 1.0 / a) * (1.0 / slope - 1.0) + 2.0).max(0.0).sqrt();
    let two_sqrt_a_alpha = 2.0 * a.sqrt() * alpha;

    let b0 = a * ((a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha);
    let b1 = 2.0 * a * ((a - 1.0) - (a + 1.0) * cos_w0);
    let b2 = a * ((a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha);
    let a0 = (a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha;
    let a1 = -2.0 * ((a - 1.0) + (a + 1.0) * cos_w0);
    let a2 = (a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha;

    let nb0 = b0 / a0;
    let nb1 = b1 / a0;
    let nb2 = b2 / a0;
    let na1 = a1 / a0;
    let na2 = a2 / a0;

    let mut x1 = 0.0f32;
    let mut x2 = 0.0f32;
    let mut y1 = 0.0f32;
    let mut y2 = 0.0f32;

    for sample in samples.iter_mut() {
        let x0 = if sample.is_finite() { *sample } else { 0.0 };
        let y0 = nb0 * x0 + nb1 * x1 + nb2 * x2 - na1 * y1 - na2 * y2;
        x2 = x1;
        x1 = x0;
        y2 = y1;
        y1 = y0;
        *sample = y0;
    }
}

/// Apply linear dB gain followed by smooth `tanh` soft-knee peak limiting bounded by `ceiling`.
pub fn apply_gain_and_soft_limiter(samples: &mut [f32], gain_db: f32, ceiling: f32) {
    let limit = ceiling.clamp(0.5, 0.99);
    let linear_gain = 10.0f32.powf(gain_db.clamp(-24.0, 18.0) / 20.0);
    for sample in samples.iter_mut() {
        let s = if sample.is_finite() { *sample } else { 0.0 } * linear_gain;
        // Soft-knee tanh limiting above 75% of ceiling prevents harsh digital clipping.
        let knee = limit * 0.75;
        let abs_s = s.abs();
        *sample = if abs_s <= knee {
            s
        } else {
            let excess = (abs_s - knee) / (limit - knee).max(1e-4);
            let shaped = knee + (limit - knee) * excess.tanh();
            shaped.min(limit) * s.signum()
        };
    }
}

/// End-to-end pure-Rust DSP pass for a single TTS clause: silence-edge trim, warmth shelf, gain & soft limiter.
pub fn process_clause_pcm(samples: &[f32], sample_rate: u32, cfg: &AudioDspConfig) -> Vec<f32> {
    let mut processed = trim_silence_edges(samples, sample_rate, cfg.trim_threshold, cfg.trim_pad_ms);
    apply_warmth_low_shelf(&mut processed, sample_rate, cfg.warmth_db);
    apply_gain_and_soft_limiter(&mut processed, cfg.gain_db, cfg.limiter_ceiling);
    processed
}

/// Join synthesized `(samples, pause_ms_after)` clauses seamlessly with either equal-power crossfades
/// (`pause_ms == 0`) or click-free short fade ramps around silence (`pause_ms > 0`).
pub fn stitch_clauses(
    clauses: &[(Vec<f32>, u32)],
    sample_rate: u32,
    crossfade_ms: u32,
) -> Vec<f32> {
    if clauses.is_empty() {
        return Vec::new();
    }
    let fade_samples = ((u64::from(sample_rate) * u64::from(crossfade_ms.min(200))) / 1_000) as usize;
    let ramp_samples = ((u64::from(sample_rate) * 8) / 1_000).max(1) as usize;

    let mut out = Vec::new();
    for (idx, (chunk, pause_ms)) in clauses.iter().enumerate() {
        if chunk.is_empty() {
            continue;
        }
        let mut current = chunk.clone();
        let is_last = idx + 1 == clauses.len();

        if out.is_empty() {
            let edge = ramp_samples.min(current.len());
            for (i, s) in current.iter_mut().take(edge).enumerate() {
                *s *= (i + 1) as f32 / edge as f32;
            }
            out.extend_from_slice(&current);
        } else {
            // Check whether previous clause requested zero gap -> equal-power crossfade.
            let prev_pause = clauses[idx - 1].1;
            if prev_pause == 0 && fade_samples > 1 {
                let overlap = fade_samples.min(out.len()).min(current.len());
                let out_start = out.len() - overlap;
                for i in 0..overlap {
                    let t = (i as f32 + 0.5) / overlap as f32;
                    let fade_out = (t * std::f32::consts::FRAC_PI_2).cos();
                    let fade_in = (t * std::f32::consts::FRAC_PI_2).sin();
                    out[out_start + i] = out[out_start + i] * fade_out + current[i] * fade_in;
                }
                out.extend_from_slice(&current[overlap..]);
            } else {
                let edge_in = ramp_samples.min(current.len());
                for (i, s) in current.iter_mut().take(edge_in).enumerate() {
                    *s *= (i + 1) as f32 / edge_in as f32;
                }
                out.extend_from_slice(&current);
            }
        }

        if !is_last && *pause_ms > 0 {
            let tail_fade = ramp_samples.min(out.len());
            let tail_start = out.len() - tail_fade;
            for i in 0..tail_fade {
                let scale = 1.0 - ((i + 1) as f32 / (tail_fade + 1) as f32);
                out[tail_start + i] *= scale;
            }
            let silence = ((u64::from(sample_rate) * u64::from((*pause_ms).min(2_000))) / 1_000) as usize;
            out.resize(out.len() + silence, 0.0);
        }
    }
    out
}

/// Extract normalized `[0.0, 1.0]` RMS amplitude frames every `frame_ms` (default 20ms = 50 Hz)
/// for real-time VRM mouth blendshape lip-sync.
pub fn compute_lip_sync_envelope(
    samples: &[f32],
    sample_rate: u32,
    frame_ms: u32,
) -> Vec<f32> {
    if samples.is_empty() || sample_rate == 0 {
        return Vec::new();
    }
    let window = ((u64::from(sample_rate) * u64::from(frame_ms.clamp(5, 100))) / 1_000).max(1) as usize;
    let mut frames = Vec::with_capacity(samples.len().div_ceil(window));
    for chunk in samples.chunks(window) {
        let sum_sq: f32 = chunk.iter().map(|&s| s * s).sum();
        let rms = (sum_sq / chunk.len() as f32).sqrt();
        // Scale speech RMS (~0.05..0.28) smoothly into [0.0, 1.0] VRM mouth openness.
        frames.push((rms * 3.8).clamp(0.0, 1.0));
    }
    frames
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wav_pcm16_roundtrip_and_rms_lip_sync_work() {
        let sr = 24_000u32;
        let samples: Vec<f32> = (0..2_400)
            .map(|i| (i as f32 * TAU * 440.0 / sr as f32).sin() * 0.5)
            .collect();
        let encoded = encode_pcm16_wav(&samples, sr);
        assert_eq!(&encoded[0..4], b"RIFF");
        assert_eq!(&encoded[8..12], b"WAVE");

        let decoded = decode_wav(&encoded).unwrap();
        assert_eq!(decoded.sample_rate, sr);
        assert_eq!(decoded.samples.len(), samples.len());
        assert_eq!(decoded.duration_ms(), 100);

        let frames = compute_lip_sync_envelope(&decoded.samples, sr, 20);
        assert_eq!(frames.len(), 5);
        assert!(frames.iter().all(|&v| v > 0.5 && v <= 1.0));
    }

    #[test]
    fn silence_trim_limiter_and_warmth_keep_bounds() {
        let sr = 24_000u32;
        let mut raw = vec![0.0f32; 4_800]; // 200ms leading silence
        raw.extend((0..2_400).map(|i| (i as f32 * 0.08).sin() * 1.6));
        raw.extend(vec![0.0f32; 4_800]); // 200ms trailing silence

        let cfg = AudioDspConfig {
            warmth_db: 2.0,
            gain_db: 3.0,
            limiter_ceiling: 0.95,
            trim_threshold: 0.004,
            trim_pad_ms: 20,
            crossfade_ms: 20,
        };
        let processed = process_clause_pcm(&raw, sr, &cfg);
        assert!(processed.len() < raw.len());
        let peak = processed.iter().fold(0.0f32, |m, &s| m.max(s.abs()));
        assert!(peak <= 0.951, "limiter ceiling violated: {peak}");
    }

    #[test]
    fn stitch_clauses_crossfades_and_inserts_pauses() {
        let sr = 16_000u32;
        let a = vec![0.4f32; 800]; // 50ms
        let b = vec![0.4f32; 800]; // 50ms
        let c = vec![0.4f32; 800]; // 50ms
        let joined = stitch_clauses(&[(a, 0), (b, 50), (c, 0)], sr, 10);
        // Zero-pause seam crossfades 10ms (160 samples); 50ms pause inserts 800 zeros.
        let expected_len = 800 + 800 - 160 + 800 + 800;
        assert_eq!(joined.len(), expected_len);
    }
}
