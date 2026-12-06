//! WASAPI loopback audio energy and beat detector (`loopback.rs`).
//!
//! Analyzes system output loopback PCM frames (music, game SFX, video audio) to
//! detect audio activity, onset beats, and estimated tempo (BPM), emitting
//! compact [`LoopbackStimulus`] summaries with `silent_context` strings.

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::duplex::frame_rms;
use crate::pcm::WHISPER_SAMPLE_RATE;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum LoopbackError {
    #[error("invalid loopback configuration: {0}")]
    InvalidConfig(&'static str),
}

#[derive(Clone, Copy, Debug)]
pub struct LoopbackConfig {
    pub sample_rate: u32,
    pub frame_samples: usize,
    pub activity_rms_threshold: f32,
    pub beat_flux_multiplier: f32,
    pub beat_cooldown_ms: u64,
    pub summary_interval_ms: u64,
}

impl Default for LoopbackConfig {
    fn default() -> Self {
        Self {
            sample_rate: WHISPER_SAMPLE_RATE,
            frame_samples: (WHISPER_SAMPLE_RATE / 50) as usize, // 20 ms
            activity_rms_threshold: 0.015,
            beat_flux_multiplier: 1.65,
            beat_cooldown_ms: 180,
            summary_interval_ms: 1000,
        }
    }
}

impl LoopbackConfig {
    pub fn validate(&self) -> Result<(), LoopbackError> {
        if !(8_000..=192_000).contains(&self.sample_rate) {
            return Err(LoopbackError::InvalidConfig(
                "sample_rate must be in 8000..=192000",
            ));
        }
        if self.frame_samples == 0 {
            return Err(LoopbackError::InvalidConfig("frame_samples must be > 0"));
        }
        if !self.activity_rms_threshold.is_finite()
            || !(0.0001..=1.0).contains(&self.activity_rms_threshold)
        {
            return Err(LoopbackError::InvalidConfig(
                "activity_rms_threshold must be in 0.0001..=1.0",
            ));
        }
        if !self.beat_flux_multiplier.is_finite() || self.beat_flux_multiplier < 1.05 {
            return Err(LoopbackError::InvalidConfig(
                "beat_flux_multiplier must be >= 1.05",
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct LoopbackStimulus {
    pub rms: f32,
    pub peak: f32,
    pub active: bool,
    pub beat_detected: bool,
    pub estimated_bpm: Option<f32>,
    pub timestamp_ms: u64,
    pub silent_context: String,
}

#[derive(Clone, Debug, PartialEq)]
pub enum LoopbackEvent {
    AudioStarted { timestamp_ms: u64, rms: f32 },
    AudioStopped { timestamp_ms: u64 },
    BeatDetected {
        timestamp_ms: u64,
        flux_ratio: f32,
        estimated_bpm: Option<f32>,
        rms: f32,
    },
    Summary(LoopbackStimulus),
}

/// Streaming WASAPI loopback energy & beat analyzer.
pub struct LoopbackAnalyzer {
    config: LoopbackConfig,
    active: bool,
    prev_energy: f32,
    avg_flux: f32,
    last_beat_ms: Option<u64>,
    smoothed_ibi_ms: Option<f32>,
    last_summary_ms: Option<u64>,
    beats_since_summary: u32,
    max_rms_since_summary: f32,
}

impl LoopbackAnalyzer {
    pub fn new(config: LoopbackConfig) -> Result<Self, LoopbackError> {
        config.validate()?;
        Ok(Self {
            config,
            active: false,
            prev_energy: 0.0,
            avg_flux: 0.0,
            last_beat_ms: None,
            smoothed_ibi_ms: None,
            last_summary_ms: None,
            beats_since_summary: 0,
            max_rms_since_summary: 0.0,
        })
    }

    pub fn is_active(&self) -> bool {
        self.active
    }

    pub fn estimated_bpm(&self) -> Option<f32> {
        self.smoothed_ibi_ms
            .filter(|&ibi| ibi > 0.0)
            .map(|ibi| (60_000.0 / ibi).clamp(40.0, 240.0))
    }

    /// Analyze one mono PCM16 loopback frame and emit activity, beat, or summary events.
    pub fn push_pcm16(&mut self, pcm: &[i16], timestamp_ms: u64) -> Vec<LoopbackEvent> {
        if pcm.is_empty() {
            return Vec::new();
        }
        let mut events = Vec::new();
        let rms = frame_rms(pcm);
        let peak = pcm
            .iter()
            .map(|&s| (f32::from(s) / 32768.0).abs())
            .fold(0.0f32, f32::max);

        self.max_rms_since_summary = self.max_rms_since_summary.max(rms);

        let now_active = rms >= self.config.activity_rms_threshold;
        if now_active && !self.active {
            self.active = true;
            events.push(LoopbackEvent::AudioStarted { timestamp_ms, rms });
        } else if !now_active && self.active && self.prev_energy < self.config.activity_rms_threshold * 0.5 {
            self.active = false;
            events.push(LoopbackEvent::AudioStopped { timestamp_ms });
        }

        // Half-wave rectified energy flux onset detector.
        let flux = (rms - self.prev_energy).max(0.0);
        self.prev_energy = 0.7 * self.prev_energy + 0.3 * rms;
        self.avg_flux = 0.9 * self.avg_flux + 0.1 * flux;

        let mut beat_detected = false;
        let cooldown_ok = self
            .last_beat_ms
            .is_none_or(|last| timestamp_ms.saturating_sub(last) >= self.config.beat_cooldown_ms);

        if now_active
            && cooldown_ok
            && flux > self.config.activity_rms_threshold * 0.65
            && flux > self.avg_flux * self.config.beat_flux_multiplier
        {
            beat_detected = true;
            if let Some(prev_beat) = self.last_beat_ms {
                let ibi = timestamp_ms.saturating_sub(prev_beat) as f32;
                if (250.0..=1500.0).contains(&ibi) {
                    self.smoothed_ibi_ms = Some(match self.smoothed_ibi_ms {
                        Some(cur) => 0.7 * cur + 0.3 * ibi,
                        None => ibi,
                    });
                }
            }
            self.last_beat_ms = Some(timestamp_ms);
            self.beats_since_summary = self.beats_since_summary.saturating_add(1);

            let flux_ratio = flux / self.avg_flux.max(1e-5);
            events.push(LoopbackEvent::BeatDetected {
                timestamp_ms,
                flux_ratio,
                estimated_bpm: self.estimated_bpm(),
                rms,
            });
        }

        let summary_due = self
            .last_summary_ms
            .is_none_or(|last| timestamp_ms.saturating_sub(last) >= self.config.summary_interval_ms);
        if summary_due {
            let bpm = self.estimated_bpm();
            let silent_context = match (self.active, bpm) {
                (true, Some(bpm)) => format!(
                    "[AudioLoopback] System audio active (rms {:.3}, ~{:.0} BPM, {} beats)",
                    self.max_rms_since_summary, bpm, self.beats_since_summary
                ),
                (true, None) => format!(
                    "[AudioLoopback] System audio active (rms {:.3})",
                    self.max_rms_since_summary
                ),
                (false, _) => "[AudioLoopback] System audio silent".into(),
            };
            events.push(LoopbackEvent::Summary(LoopbackStimulus {
                rms: self.max_rms_since_summary,
                peak,
                active: self.active,
                beat_detected,
                estimated_bpm: bpm,
                timestamp_ms,
                silent_context,
            }));
            self.last_summary_ms = Some(timestamp_ms);
            self.beats_since_summary = 0;
            self.max_rms_since_summary = 0.0;
        }

        events
    }

    /// Downmix interleaved `f32` loopback buffers (e.g. WASAPI stereo output) to mono PCM16
    /// and run the energy/beat detector.
    pub fn push_interleaved_f32(
        &mut self,
        interleaved: &[f32],
        channels: u16,
        timestamp_ms: u64,
    ) -> Vec<LoopbackEvent> {
        if channels == 0 || interleaved.is_empty() {
            return Vec::new();
        }
        let ch = usize::from(channels);
        let mono: Vec<i16> = interleaved
            .chunks_exact(ch)
            .map(|frame| {
                let sum: f32 = frame
                    .iter()
                    .copied()
                    .map(|s| if s.is_finite() { s.clamp(-1.0, 1.0) } else { 0.0 })
                    .sum();
                ((sum / ch as f32) * 32767.0).round() as i16
            })
            .collect();
        self.push_pcm16(&mono, timestamp_ms)
    }
}

#[cfg(all(windows, feature = "wasapi"))]
pub mod wasapi_loopback {
    use cpal::traits::{DeviceTrait, HostTrait};

    /// Query whether a default Windows output endpoint exists for WASAPI loopback capture.
    pub fn output_loopback_available() -> bool {
        cpal::default_host()
            .default_output_device()
            .and_then(|dev| dev.default_output_config().ok())
            .is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_beats_and_estimates_120_bpm_from_loopback_pulses() {
        let mut analyzer = LoopbackAnalyzer::new(LoopbackConfig::default()).unwrap();

        let quiet = vec![0i16; 320];
        let kick: Vec<i16> = (0..320)
            .map(|i| ((i as f32 * 0.12).sin() * 18_000.0) as i16)
            .collect();

        let mut detected_beats = 0usize;
        // 120 BPM = 1 beat every 500 ms (25 frames of 20 ms each), over 3 seconds.
        for frame_idx in 0..150u64 {
            let ts = frame_idx * 20;
            let frame = if frame_idx % 25 == 0 { &kick } else { &quiet };
            for ev in analyzer.push_pcm16(frame, ts) {
                if matches!(ev, LoopbackEvent::BeatDetected { .. }) {
                    detected_beats += 1;
                }
            }
        }

        assert!(detected_beats >= 5, "detected only {detected_beats} beats");
        let bpm = analyzer.estimated_bpm().expect("expected BPM estimate");
        assert!(
            (110.0..=130.0).contains(&bpm),
            "expected ~120 BPM, got {bpm}"
        );
    }

    #[test]
    fn downmixes_stereo_f32_loopback_buffers() {
        let mut analyzer = LoopbackAnalyzer::new(LoopbackConfig::default()).unwrap();
        let stereo = vec![0.4f32, -0.4, 0.5, 0.5, 0.5, 0.5];
        let events = analyzer.push_interleaved_f32(&stereo, 2, 100);
        assert!(events
            .iter()
            .any(|e| matches!(e, LoopbackEvent::AudioStarted { .. })));
    }
}
