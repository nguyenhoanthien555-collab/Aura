//! Adaptive NLMS / WebRTC-compatible acoustic echo canceller (`aec.rs`).
//!
//! Cancels loudspeaker playback bleed from the microphone stream without
//! requiring headphones, using a Normalized Least Mean Squares (NLMS) adaptive
//! filter with double-talk freeze so user barge-in is preserved cleanly.

use thiserror::Error;

use crate::duplex::frame_rms;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum AecError {
    #[error("invalid AEC configuration: {0}")]
    InvalidConfig(&'static str),
}

#[derive(Clone, Copy, Debug)]
pub struct AecConfig {
    /// Adaptive FIR tap count (e.g. 256 taps = 16 ms @ 16 kHz, 512 = 32 ms).
    pub filter_len: usize,
    /// NLMS adaptation step size `mu` in `(0.0, 1.0]`.
    pub step_size: f32,
    /// Regularization constant preventing divide-by-zero in silence.
    pub regularization: f32,
    /// Double-talk freeze ratio: when near-end energy exceeds `double_talk_ratio * far_energy`,
    /// adaptation pauses so near-end user speech does not corrupt filter weights.
    pub double_talk_ratio: f32,
    /// Residual echo attenuation factor (`0.0` = disabled, `0.65` = moderate suppression).
    pub residual_suppression: f32,
}

impl Default for AecConfig {
    fn default() -> Self {
        Self {
            filter_len: 256,
            step_size: 0.45,
            regularization: 1e-4,
            double_talk_ratio: 1.35,
            residual_suppression: 0.0,
        }
    }
}

impl AecConfig {
    pub fn validate(&self) -> Result<(), AecError> {
        if !(16..=2048).contains(&self.filter_len) {
            return Err(AecError::InvalidConfig("filter_len must be in 16..=2048"));
        }
        if !self.step_size.is_finite() || !(0.01..=1.0).contains(&self.step_size) {
            return Err(AecError::InvalidConfig("step_size must be in 0.01..=1.0"));
        }
        if !self.regularization.is_finite() || self.regularization <= 0.0 {
            return Err(AecError::InvalidConfig("regularization must be > 0"));
        }
        if !self.double_talk_ratio.is_finite() || self.double_talk_ratio < 0.5 {
            return Err(AecError::InvalidConfig(
                "double_talk_ratio must be >= 0.5",
            ));
        }
        if !self.residual_suppression.is_finite()
            || !(0.0..=0.95).contains(&self.residual_suppression)
        {
            return Err(AecError::InvalidConfig(
                "residual_suppression must be in 0.0..=0.95",
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct AecMetrics {
    pub input_rms: f32,
    pub output_rms: f32,
    pub ref_rms: f32,
    /// Echo Return Loss Enhancement in dB (`20 * log10(input_rms / output_rms)`).
    pub erle_db: f32,
    pub double_talk_detected: bool,
}

pub trait EchoCanceller: Send {
    fn process_frame(
        &mut self,
        near_mic: &[i16],
        far_ref: &[i16],
        out_clean: &mut [i16],
    ) -> AecMetrics;
    fn reset(&mut self);
}

/// Time-domain Normalized Least Mean Squares (NLMS) acoustic echo canceller.
pub struct NlmsEchoCanceller {
    config: AecConfig,
    weights: Vec<f32>,
    ref_history: Vec<f32>,
    head: usize,
    ref_energy_sq: f32,
}

impl NlmsEchoCanceller {
    pub fn new(config: AecConfig) -> Result<Self, AecError> {
        config.validate()?;
        Ok(Self {
            config,
            weights: vec![0.0; config.filter_len],
            ref_history: vec![0.0; config.filter_len],
            head: 0,
            ref_energy_sq: 0.0,
        })
    }

    pub fn weights(&self) -> &[f32] {
        &self.weights
    }

    #[inline]
    fn push_ref_sample(&mut self, x: f32) {
        let oldest = self.ref_history[self.head];
        self.ref_energy_sq = (self.ref_energy_sq - oldest * oldest + x * x).max(0.0);
        self.ref_history[self.head] = x;
        self.head = (self.head + 1) % self.config.filter_len;
    }

    #[inline]
    fn predict_echo(&self) -> f32 {
        let len = self.config.filter_len;
        let mut acc = 0.0f32;
        for (tap, &w) in self.weights.iter().enumerate() {
            // `head` points to the oldest slot (just overwritten next), so `head - 1 - tap`
            // walks from newest sample to oldest.
            let idx = (self.head + len - 1 - tap) % len;
            acc += w * self.ref_history[idx];
        }
        acc
    }

    #[inline]
    fn update_weights(&mut self, err: f32) {
        let len = self.config.filter_len;
        let step = self.config.step_size * err / (self.ref_energy_sq + self.config.regularization);
        for (tap, w) in self.weights.iter_mut().enumerate() {
            let idx = (self.head + len - 1 - tap) % len;
            *w = (*w + step * self.ref_history[idx]).clamp(-4.0, 4.0);
        }
    }
}

impl EchoCanceller for NlmsEchoCanceller {
    fn process_frame(
        &mut self,
        near_mic: &[i16],
        far_ref: &[i16],
        out_clean: &mut [i16],
    ) -> AecMetrics {
        let n = near_mic.len().min(out_clean.len());
        if n == 0 {
            return AecMetrics::default();
        }

        let input_rms = frame_rms(&near_mic[..n]);
        let ref_slice = &far_ref[..far_ref.len().min(n)];
        let ref_rms = frame_rms(ref_slice);
        let double_talk = ref_rms > 0.005 && input_rms > ref_rms * self.config.double_talk_ratio;

        for i in 0..n {
            let far = far_ref
                .get(i)
                .map_or(0.0, |&s| f32::from(s) / 32768.0);
            let near = f32::from(near_mic[i]) / 32768.0;

            self.push_ref_sample(far);
            let echo_est = self.predict_echo();
            let mut clean = near - echo_est;

            if !double_talk && self.ref_energy_sq > 1e-5 {
                self.update_weights(clean);
            }

            if !double_talk && self.config.residual_suppression > 0.0 && ref_rms > 0.005 {
                clean *= 1.0 - self.config.residual_suppression;
            }

            out_clean[i] = (clean.clamp(-1.0, 1.0) * 32767.0).round() as i16;
        }

        let output_rms = frame_rms(&out_clean[..n]);
        let erle_db = if input_rms > 1e-6 && output_rms > 1e-6 {
            20.0 * (input_rms / output_rms).log10()
        } else if input_rms > 1e-6 && output_rms <= 1e-6 {
            60.0
        } else {
            0.0
        };

        AecMetrics {
            input_rms,
            output_rms,
            ref_rms,
            erle_db,
            double_talk_detected: double_talk,
        }
    }

    fn reset(&mut self) {
        self.weights.fill(0.0);
        self.ref_history.fill(0.0);
        self.head = 0;
        self.ref_energy_sq = 0.0;
    }
}

/// Feature-gated WebRTC-compatible two-stage echo canceller with shadow divergence guard
/// and residual non-linear processor (NLP) attenuation.
#[cfg(feature = "voice-aec")]
pub struct WebRtcCompatibleAec {
    primary: NlmsEchoCanceller,
    shadow: NlmsEchoCanceller,
}

#[cfg(feature = "voice-aec")]
impl WebRtcCompatibleAec {
    pub fn new(config: AecConfig) -> Result<Self, AecError> {
        let mut primary_cfg = config;
        if primary_cfg.residual_suppression == 0.0 {
            primary_cfg.residual_suppression = 0.35;
        }
        let mut shadow_cfg = config;
        shadow_cfg.step_size = (config.step_size * 1.4).min(0.95);
        shadow_cfg.residual_suppression = 0.0;
        Ok(Self {
            primary: NlmsEchoCanceller::new(primary_cfg)?,
            shadow: NlmsEchoCanceller::new(shadow_cfg)?,
        })
    }
}

#[cfg(feature = "voice-aec")]
impl EchoCanceller for WebRtcCompatibleAec {
    fn process_frame(
        &mut self,
        near_mic: &[i16],
        far_ref: &[i16],
        out_clean: &mut [i16],
    ) -> AecMetrics {
        let n = near_mic.len().min(out_clean.len());
        let mut shadow_buf = vec![0i16; n];
        let m_primary = self.primary.process_frame(near_mic, far_ref, &mut out_clean[..n]);
        let m_shadow = self.shadow.process_frame(near_mic, far_ref, &mut shadow_buf);

        // Adopt shadow filter weights if shadow achieves noticeably better echo cancellation
        // during single-talk without double-talk corruption.
        if !m_primary.double_talk_detected && m_shadow.erle_db > m_primary.erle_db + 3.0 {
            self.primary.weights.copy_from_slice(&self.shadow.weights);
            out_clean[..n].copy_from_slice(&shadow_buf);
            return m_shadow;
        }
        m_primary
    }

    fn reset(&mut self) {
        self.primary.reset();
        self.shadow.reset();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn synthetic_speech_signal(len: usize) -> Vec<i16> {
        (0..len)
            .map(|i| {
                let t = i as f32;
                let s = 0.55 * (t * 0.13).sin()
                    + 0.30 * (t * 0.37).cos()
                    + 0.15 * (t * 0.71).sin();
                (s * 12_000.0) as i16
            })
            .collect()
    }

    #[test]
    fn nlms_converges_on_delayed_speaker_echo_and_preserves_double_talk() {
        let mut aec = NlmsEchoCanceller::new(AecConfig {
            filter_len: 128,
            step_size: 0.65,
            ..AecConfig::default()
        })
        .unwrap();

        let total = 320 * 40; // 800 ms @ 16 kHz
        let spk = synthetic_speech_signal(total);

        // Room impulse response: 0.55 * spk[n - 8] + 0.25 * spk[n - 20]
        let mut mic_echo = vec![0i16; total];
        for n in 20..total {
            let e = 0.55 * f32::from(spk[n - 8]) + 0.25 * f32::from(spk[n - 20]);
            mic_echo[n] = e.clamp(-32767.0, 32767.0) as i16;
        }

        let mut clean = vec![0i16; 320];
        let mut last_metrics = AecMetrics::default();
        for (mic_chunk, ref_chunk) in mic_echo.as_chunks::<320>().0.iter().zip(spk.as_chunks::<320>().0.iter()) {
            last_metrics = aec.process_frame(mic_chunk, ref_chunk, &mut clean);
        }

        assert!(
            last_metrics.erle_db > 12.0,
            "expected > 12 dB echo cancellation, got {:.2} dB",
            last_metrics.erle_db
        );

        // Now inject loud user double-talk on top of echo -> double_talk_detected & voice preserved!
        let user_voice: Vec<i16> = (0..320)
            .map(|i| ((i as f32 * 0.41).sin() * 18_000.0) as i16)
            .collect();
        let mixed: Vec<i16> = mic_echo[total - 320..]
            .iter()
            .zip(user_voice.iter())
            .map(|(&e, &u)| (i32::from(e) + i32::from(u)).clamp(-32767, 32767) as i16)
            .collect();
        let dt_metrics = aec.process_frame(&mixed, &spk[total - 320..], &mut clean);
        assert!(dt_metrics.double_talk_detected);
        assert!(dt_metrics.output_rms > 0.25);
    }

    #[cfg(feature = "voice-aec")]
    #[test]
    fn webrtc_compatible_aec_feature_compiles_and_cancels_echo() {
        let mut aec = WebRtcCompatibleAec::new(AecConfig::default()).unwrap();
        let spk = synthetic_speech_signal(320 * 25);
        let mut mic = vec![0i16; spk.len()];
        for n in 10..spk.len() {
            mic[n] = (0.5 * f32::from(spk[n - 10])) as i16;
        }
        let mut out = vec![0i16; 320];
        let mut metrics = AecMetrics::default();
        for (m, r) in mic.as_chunks::<320>().0.iter().zip(spk.as_chunks::<320>().0.iter()) {
            metrics = aec.process_frame(m, r, &mut out);
        }
        assert!(metrics.erle_db > 10.0);
    }
}
