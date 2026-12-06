//! Voice Activity Detection (VAD) trait, deterministic adaptive acoustic/Silero-ready
//! detector (feature-gated `voice-onnx`), and semantic end-of-turn pause classifier.

use thiserror::Error;

use crate::pcm::WHISPER_SAMPLE_RATE;

/// 20 ms at 16 kHz mono (standard duplex frame).
pub const DEFAULT_VAD_FRAME_SAMPLES: usize = (WHISPER_SAMPLE_RATE / 50) as usize;
/// Silero v5 expects 512 samples (32 ms) at 16 kHz plus 64 samples of lookback context.
pub const SILERO_WINDOW_SAMPLES: usize = 512;
pub const SILERO_CONTEXT_SAMPLES: usize = 64;
pub const SILERO_STATE_LEN: usize = 2 * 128;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum VadError {
    #[error("invalid VAD configuration: {0}")]
    InvalidConfig(&'static str),
    #[error("inference backend failed: {0}")]
    Backend(String),
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct VadDecision {
    /// Speech likelihood in `[0.0, 1.0]`.
    pub speech_probability: f32,
    pub is_speech: bool,
    pub rms: f32,
    pub zcr: f32,
    /// Ratio of pre-emphasized speech-band energy to low-frequency DC/hum energy.
    pub spectral_tilt: f32,
}

pub trait VoiceDetector: Send {
    fn sample_rate(&self) -> u32;
    fn frame_samples(&self) -> usize;
    fn process_frame(&mut self, pcm: &[i16]) -> VadDecision;
    fn reset(&mut self);
}

#[derive(Clone, Copy, Debug)]
pub struct AcousticVadConfig {
    pub sample_rate: u32,
    pub frame_samples: usize,
    /// Minimum AC RMS energy before speech probability can rise above floor.
    pub min_speech_rms: f32,
    /// Probability threshold to enter active speech (`0.0..=1.0`).
    pub speech_threshold: f32,
    /// Lower probability threshold to leave active speech (hysteresis).
    pub release_threshold: f32,
    /// Minimum SNR ratio over the tracked adaptive noise floor.
    pub snr_trigger_ratio: f32,
    /// Consecutive quiet frames before releasing active speech state.
    pub hangover_frames: u8,
}

impl Default for AcousticVadConfig {
    fn default() -> Self {
        Self {
            sample_rate: WHISPER_SAMPLE_RATE,
            frame_samples: DEFAULT_VAD_FRAME_SAMPLES,
            min_speech_rms: 0.015,
            speech_threshold: 0.55,
            release_threshold: 0.35,
            snr_trigger_ratio: 2.2,
            hangover_frames: 4,
        }
    }
}

impl AcousticVadConfig {
    pub fn validate(&self) -> Result<(), VadError> {
        if self.sample_rate != WHISPER_SAMPLE_RATE {
            return Err(VadError::InvalidConfig("only 16 kHz mono is supported"));
        }
        if self.frame_samples == 0 || self.frame_samples > 1600 {
            return Err(VadError::InvalidConfig("frame_samples must be in 1..=1600"));
        }
        if !self.min_speech_rms.is_finite() || !(0.0001..=1.0).contains(&self.min_speech_rms) {
            return Err(VadError::InvalidConfig(
                "min_speech_rms must be in 0.0001..=1.0",
            ));
        }
        if !self.speech_threshold.is_finite()
            || !self.release_threshold.is_finite()
            || !(0.0..=1.0).contains(&self.release_threshold)
            || self.release_threshold > self.speech_threshold
            || self.speech_threshold > 1.0
        {
            return Err(VadError::InvalidConfig("invalid hysteresis thresholds"));
        }
        Ok(())
    }
}

/// Deterministic acoustic VAD with DC removal, speech-band pre-emphasis tilt,
/// zero-crossing bounds, and asymmetric noise-floor tracking.
pub struct AdaptiveAcousticVad {
    config: AcousticVadConfig,
    noise_floor_rms: f32,
    prev_sample: f32,
    lowpass_state: f32,
    speech_active: bool,
    hangover_left: u8,
}

impl AdaptiveAcousticVad {
    pub fn new(config: AcousticVadConfig) -> Result<Self, VadError> {
        config.validate()?;
        Ok(Self {
            config,
            noise_floor_rms: config.min_speech_rms * 0.5,
            prev_sample: 0.0,
            lowpass_state: 0.0,
            speech_active: false,
            hangover_left: 0,
        })
    }

    pub fn noise_floor_rms(&self) -> f32 {
        self.noise_floor_rms
    }
}

impl VoiceDetector for AdaptiveAcousticVad {
    fn sample_rate(&self) -> u32 {
        self.config.sample_rate
    }

    fn frame_samples(&self) -> usize {
        self.config.frame_samples
    }

    fn process_frame(&mut self, pcm: &[i16]) -> VadDecision {
        if pcm.is_empty() {
            return VadDecision {
                is_speech: self.speech_active,
                ..VadDecision::default()
            };
        }

        let n = pcm.len() as f64;
        let mean = pcm
            .iter()
            .map(|&s| f64::from(s) / 32768.0)
            .sum::<f64>()
            / n;

        let mut sum_sq = 0.0f64;
        let mut pre_sq = 0.0f64;
        let mut lp_sq = 0.0f64;
        let mut crossings = 0usize;
        let mut prev_centered = 0.0f32;

        for (idx, &raw) in pcm.iter().enumerate() {
            let x = (f64::from(raw) / 32768.0 - mean) as f32;
            sum_sq += f64::from(x * x);

            let pre = x - 0.95 * self.prev_sample;
            self.prev_sample = x;
            pre_sq += f64::from(pre * pre);

            self.lowpass_state = 0.85 * self.lowpass_state + 0.15 * x;
            lp_sq += f64::from(self.lowpass_state * self.lowpass_state);

            if idx > 0 && ((x >= 0.0 && prev_centered < 0.0) || (x < 0.0 && prev_centered >= 0.0)) {
                crossings += 1;
            }
            prev_centered = x;
        }

        let rms = (sum_sq / n).sqrt() as f32;
        let zcr = (crossings as f32) / (pcm.len() as f32);
        let spectral_tilt = ((pre_sq + 1e-9) / (lp_sq + 1e-9)).sqrt() as f32;

        // Track background noise floor asymmetrically (fast drop, slow rise when quiet).
        if rms < self.noise_floor_rms {
            self.noise_floor_rms = (0.7 * self.noise_floor_rms + 0.3 * rms).max(1e-4);
        } else if !self.speech_active && rms < self.noise_floor_rms * 2.0 {
            self.noise_floor_rms = 0.98 * self.noise_floor_rms + 0.02 * rms;
        }

        let snr = rms / self.noise_floor_rms.max(1e-4);
        let energy_gate = if rms >= self.config.min_speech_rms {
            let x = (snr - self.config.snr_trigger_ratio) * 1.4;
            1.0 / (1.0 + (-x).exp())
        } else {
            (rms / self.config.min_speech_rms).powi(2) * 0.25
        };

        // Speech typically sits in ZCR [0.015, 0.42] with healthy mid/high speech band tilt.
        let zcr_weight = if (0.012..=0.45).contains(&zcr) {
            1.0
        } else if zcr < 0.012 {
            0.55
        } else {
            0.45
        };
        let tilt_weight = if spectral_tilt >= 0.22 { 1.0 } else { 0.65 };
        let prob = (energy_gate * zcr_weight * tilt_weight).clamp(0.0, 1.0);

        if self.speech_active {
            if prob >= self.config.release_threshold {
                self.hangover_left = self.config.hangover_frames;
            } else if self.hangover_left > 0 {
                self.hangover_left -= 1;
            } else {
                self.speech_active = false;
            }
        } else if prob >= self.config.speech_threshold {
            self.speech_active = true;
            self.hangover_left = self.config.hangover_frames;
        }

        VadDecision {
            speech_probability: prob,
            is_speech: self.speech_active,
            rms,
            zcr,
            spectral_tilt,
        }
    }

    fn reset(&mut self) {
        self.noise_floor_rms = self.config.min_speech_rms * 0.5;
        self.prev_sample = 0.0;
        self.lowpass_state = 0.0;
        self.speech_active = false;
        self.hangover_left = 0;
    }
}

#[cfg(feature = "voice-onnx")]
#[derive(Clone, Debug, PartialEq)]
pub struct SileroModelSpec {
    pub sample_rate: u32,
    pub window_samples: usize,
    pub context_samples: usize,
    pub threshold: f32,
}

#[cfg(feature = "voice-onnx")]
impl Default for SileroModelSpec {
    fn default() -> Self {
        Self {
            sample_rate: WHISPER_SAMPLE_RATE,
            window_samples: SILERO_WINDOW_SAMPLES,
            context_samples: SILERO_CONTEXT_SAMPLES,
            threshold: 0.5,
        }
    }
}

/// Pluggable ONNX runtime inference backend for Silero VAD v5.
#[cfg(feature = "voice-onnx")]
pub trait SileroInferenceBackend: Send {
    fn infer(&mut self, input_576: &[f32], lstm_state: &mut [f32]) -> Result<f32, VadError>;
}

/// Deterministic acoustic fallback backend for Silero VAD when no `.onnx` weights are mounted.
#[cfg(feature = "voice-onnx")]
pub struct SileroAcousticFallbackBackend {
    inner: AdaptiveAcousticVad,
}

#[cfg(feature = "voice-onnx")]
impl Default for SileroAcousticFallbackBackend {
    fn default() -> Self {
        Self {
            inner: AdaptiveAcousticVad::new(AcousticVadConfig {
                frame_samples: SILERO_WINDOW_SAMPLES,
                ..AcousticVadConfig::default()
            })
            .expect("default acoustic config is valid"),
        }
    }
}

#[cfg(feature = "voice-onnx")]
impl SileroInferenceBackend for SileroAcousticFallbackBackend {
    fn infer(&mut self, input_576: &[f32], _lstm_state: &mut [f32]) -> Result<f32, VadError> {
        let window = &input_576[SILERO_CONTEXT_SAMPLES.min(input_576.len())..];
        let pcm: Vec<i16> = window
            .iter()
            .map(|&s| (s.clamp(-1.0, 1.0) * 32767.0).round() as i16)
            .collect();
        Ok(self.inner.process_frame(&pcm).speech_probability)
    }
}

/// Feature-gated Silero VAD wrapper managing the 64-sample lookback context,
/// 512-sample 16 kHz sliding window, and `[2, 1, 128]` LSTM hidden state.
#[cfg(feature = "voice-onnx")]
pub struct SileroVad<B: SileroInferenceBackend> {
    spec: SileroModelSpec,
    backend: B,
    context: [f32; SILERO_CONTEXT_SAMPLES],
    state: Vec<f32>,
    ring: Vec<f32>,
    last_prob: f32,
}

#[cfg(feature = "voice-onnx")]
impl SileroVad<SileroAcousticFallbackBackend> {
    pub fn new_with_fallback(spec: SileroModelSpec) -> Self {
        Self::new(spec, SileroAcousticFallbackBackend::default())
    }
}

#[cfg(feature = "voice-onnx")]
impl<B: SileroInferenceBackend> SileroVad<B> {
    pub fn new(spec: SileroModelSpec, backend: B) -> Self {
        Self {
            spec,
            backend,
            context: [0.0; SILERO_CONTEXT_SAMPLES],
            state: vec![0.0; SILERO_STATE_LEN],
            ring: Vec::with_capacity(SILERO_WINDOW_SAMPLES * 2),
            last_prob: 0.0,
        }
    }
}

#[cfg(feature = "voice-onnx")]
impl<B: SileroInferenceBackend> VoiceDetector for SileroVad<B> {
    fn sample_rate(&self) -> u32 {
        self.spec.sample_rate
    }

    fn frame_samples(&self) -> usize {
        self.spec.window_samples
    }

    fn process_frame(&mut self, pcm: &[i16]) -> VadDecision {
        for &s in pcm {
            self.ring.push(f32::from(s) / 32768.0);
        }
        while self.ring.len() >= self.spec.window_samples {
            let chunk: Vec<f32> = self.ring.drain(..self.spec.window_samples).collect();
            let mut input = Vec::with_capacity(self.spec.context_samples + self.spec.window_samples);
            input.extend_from_slice(&self.context);
            input.extend_from_slice(&chunk);
            if let Ok(prob) = self.backend.infer(&input, &mut self.state) {
                self.last_prob = prob.clamp(0.0, 1.0);
            }
            let tail_start = chunk.len().saturating_sub(SILERO_CONTEXT_SAMPLES);
            self.context.copy_from_slice(&chunk[tail_start..]);
        }

        let rms = crate::duplex::frame_rms(pcm);
        VadDecision {
            speech_probability: self.last_prob,
            is_speech: self.last_prob >= self.spec.threshold,
            rms,
            zcr: 0.0,
            spectral_tilt: 0.0,
        }
    }

    fn reset(&mut self) {
        self.context.fill(0.0);
        self.state.fill(0.0);
        self.ring.clear();
        self.last_prob = 0.0;
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum TurnSignal {
    Silence,
    OngoingSpeech,
    ShortThinkingPause { silence_ms: u32, confidence: f32 },
    SemanticTurnComplete { silence_ms: u32, confidence: f32 },
}

#[derive(Clone, Copy, Debug, Default)]
pub struct PartialTranscriptHint<'a> {
    pub text: &'a str,
    pub ends_with_terminal_punct: bool,
    pub has_trailing_conjunction: bool,
}

impl<'a> PartialTranscriptHint<'a> {
    /// Inspect Vietnamese & English partial transcript cues for semantic turn completion.
    pub fn from_text(text: &'a str) -> Self {
        let trimmed = text.trim();
        let ends_with_terminal_punct = trimmed.ends_with(['.', '?', '!', '…']);
        let lower = trimmed.to_lowercase();
        let last_word = lower
            .split_whitespace()
            .last()
            .unwrap_or("")
            .trim_matches(|c: char| !c.is_alphanumeric());

        let has_trailing_conjunction = matches!(
            last_word,
            "thì"
                | "nhưng"
                | "mà"
                | "và"
                | "vì"
                | "nên"
                | "hoặc"
                | "nếu"
                | "rồi"
                | "à"
                | "ừm"
                | "ờ"
                | "and"
                | "but"
                | "or"
                | "so"
                | "because"
                | "um"
                | "uh"
        );

        Self {
            text: trimmed,
            ends_with_terminal_punct,
            has_trailing_conjunction,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct TurnClassifierConfig {
    pub frame_ms: u32,
    pub min_speech_ms: u32,
    pub short_pause_ms: u32,
    pub semantic_complete_ms: u32,
    pub continuation_grace_ms: u32,
    pub hard_timeout_ms: u32,
}

impl Default for TurnClassifierConfig {
    fn default() -> Self {
        Self {
            frame_ms: 20,
            min_speech_ms: 140,
            short_pause_ms: 180,
            semantic_complete_ms: 480,
            continuation_grace_ms: 850,
            hard_timeout_ms: 1100,
        }
    }
}

/// Semantic end-of-turn pause classifier combining VAD speech cadence with
/// trailing energy slope and optional partial transcript continuation cues.
pub struct EndOfTurnClassifier {
    config: TurnClassifierConfig,
    speech_ms: u32,
    silence_ms: u32,
    active_utterance: bool,
    emitted_complete: bool,
    peak_rms: f32,
    trailing_rms: f32,
}

impl EndOfTurnClassifier {
    pub fn new(config: TurnClassifierConfig) -> Self {
        Self {
            config,
            speech_ms: 0,
            silence_ms: 0,
            active_utterance: false,
            emitted_complete: false,
            peak_rms: 0.0,
            trailing_rms: 0.0,
        }
    }

    pub fn reset(&mut self) {
        self.speech_ms = 0;
        self.silence_ms = 0;
        self.active_utterance = false;
        self.emitted_complete = false;
        self.peak_rms = 0.0;
        self.trailing_rms = 0.0;
    }

    pub fn update(
        &mut self,
        vad: VadDecision,
        hint: Option<PartialTranscriptHint<'_>>,
    ) -> TurnSignal {
        if vad.is_speech {
            self.active_utterance = true;
            self.emitted_complete = false;
            self.speech_ms = self.speech_ms.saturating_add(self.config.frame_ms);
            self.silence_ms = 0;
            self.peak_rms = self.peak_rms.max(vad.rms);
            self.trailing_rms = 0.65 * self.trailing_rms + 0.35 * vad.rms;
            return TurnSignal::OngoingSpeech;
        }

        if !self.active_utterance {
            return TurnSignal::Silence;
        }

        self.silence_ms = self.silence_ms.saturating_add(self.config.frame_ms);
        if self.speech_ms < self.config.min_speech_ms {
            if self.silence_ms >= self.config.short_pause_ms {
                self.reset();
                return TurnSignal::Silence;
            }
            return TurnSignal::ShortThinkingPause {
                silence_ms: self.silence_ms,
                confidence: 0.25,
            };
        }

        let hint = hint.unwrap_or_default();
        let target_ms = if hint.has_trailing_conjunction {
            self.config.continuation_grace_ms
        } else if hint.ends_with_terminal_punct {
            (self.config.semantic_complete_ms * 3) / 4
        } else {
            self.config.semantic_complete_ms
        };

        // Falling prosody (trailing RMS significantly softer than peak) supports turn end.
        let energy_dropped = self.peak_rms > 0.0 && self.trailing_rms < self.peak_rms * 0.72;
        let effective_target = if energy_dropped && !hint.has_trailing_conjunction {
            target_ms.saturating_sub(60)
        } else {
            target_ms
        };

        if !self.emitted_complete
            && (self.silence_ms >= effective_target || self.silence_ms >= self.config.hard_timeout_ms)
        {
            self.emitted_complete = true;
            let conf = if hint.ends_with_terminal_punct {
                0.95
            } else if hint.has_trailing_conjunction {
                0.78
            } else {
                0.88
            };
            return TurnSignal::SemanticTurnComplete {
                silence_ms: self.silence_ms,
                confidence: conf,
            };
        }

        if self.silence_ms >= self.config.short_pause_ms && !self.emitted_complete {
            let progress = (self.silence_ms as f32 / effective_target.max(1) as f32).min(0.95);
            return TurnSignal::ShortThinkingPause {
                silence_ms: self.silence_ms,
                confidence: progress,
            };
        }

        if self.emitted_complete {
            TurnSignal::Silence
        } else {
            TurnSignal::OngoingSpeech
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn speech_like_frame(amplitude: i16) -> Vec<i16> {
        (0..DEFAULT_VAD_FRAME_SAMPLES)
            .map(|i| {
                let s = ((i as f32 * 0.28).sin() + 0.45 * (i as f32 * 0.67).sin()) * 0.7;
                (s * f32::from(amplitude)) as i16
            })
            .collect()
    }

    #[test]
    fn adaptive_vad_rejects_dc_and_detects_speech_onset_fast() {
        let mut vad = AdaptiveAcousticVad::new(AcousticVadConfig::default()).unwrap();

        // Constant DC offset must produce ~0 probability.
        let dc = vec![9000i16; DEFAULT_VAD_FRAME_SAMPLES];
        for _ in 0..5 {
            let d = vad.process_frame(&dc);
            assert!(!d.is_speech);
            assert!(d.speech_probability < 0.25);
        }

        // Real speech-band signal triggers within 1-2 frames (<= 40 ms).
        let voice = speech_like_frame(11_000);
        let d1 = vad.process_frame(&voice);
        let d2 = vad.process_frame(&voice);
        assert!(d1.is_speech || d2.is_speech);
        assert!(d2.speech_probability > 0.7);
    }

    #[test]
    fn semantic_turn_classifier_respects_conjunctions_vs_terminal_punctuation() {
        let mut clf = EndOfTurnClassifier::new(TurnClassifierConfig::default());
        let active = VadDecision {
            speech_probability: 0.9,
            is_speech: true,
            rms: 0.25,
            zcr: 0.12,
            spectral_tilt: 0.8,
        };
        let quiet = VadDecision {
            speech_probability: 0.05,
            is_speech: false,
            rms: 0.002,
            zcr: 0.02,
            spectral_tilt: 0.1,
        };

        // 200 ms of speech.
        for _ in 0..10 {
            assert_eq!(clf.update(active, None), TurnSignal::OngoingSpeech);
        }

        // Trailing Vietnamese conjunction ("... nhưng") holds the floor past 500 ms.
        let conj_hint = PartialTranscriptHint::from_text("Tớ định làm cái này nhưng");
        assert!(conj_hint.has_trailing_conjunction);
        for _ in 0..25 {
            // 500 ms pause -> still ShortThinkingPause, not SemanticTurnComplete!
            let sig = clf.update(quiet, Some(conj_hint));
            assert!(!matches!(sig, TurnSignal::SemanticTurnComplete { .. }));
        }

        // Terminal punctuation completes promptly.
        clf.reset();
        for _ in 0..10 {
            clf.update(active, None);
        }
        let done_hint = PartialTranscriptHint::from_text("Cậu thấy ổn chưa?");
        assert!(done_hint.ends_with_terminal_punct);
        let mut completed_at = None;
        for step in 1..=25 {
            if let TurnSignal::SemanticTurnComplete { silence_ms, .. } =
                clf.update(quiet, Some(done_hint))
            {
                completed_at = Some((step, silence_ms));
                break;
            }
        }
        let (_, silence_ms) = completed_at.expect("expected SemanticTurnComplete");
        assert!(silence_ms <= 360);
    }

    #[cfg(feature = "voice-onnx")]
    #[test]
    fn silero_feature_wrapper_processes_512_sample_windows() {
        let mut silero = SileroVad::new_with_fallback(SileroModelSpec::default());
        let loud: Vec<i16> = (0..SILERO_WINDOW_SAMPLES)
            .map(|i| ((i as f32 * 0.31).sin() * 14_000.0) as i16)
            .collect();
        let dec = silero.process_frame(&loud);
        assert!(dec.speech_probability > 0.6);
        assert!(dec.is_speech);
        silero.reset();
    }
}
