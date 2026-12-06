#[cfg(not(feature = "voice-aec"))]
use crate::aec::NlmsEchoCanceller;
#[cfg(feature = "voice-aec")]
use crate::aec::WebRtcCompatibleAec;
use crate::aec::{AecConfig, AecMetrics, EchoCanceller};
use crate::pcm::WHISPER_SAMPLE_RATE;
#[cfg(not(feature = "voice-onnx"))]
use crate::vad_silero::{AcousticVadConfig, AdaptiveAcousticVad};
#[cfg(feature = "voice-onnx")]
use crate::vad_silero::{SileroModelSpec, SileroVad};
use crate::vad_silero::{
    EndOfTurnClassifier, PartialTranscriptHint, TurnClassifierConfig, TurnSignal, VadDecision,
    VoiceDetector,
};

/// 20 ms frame at 16 kHz mono.
pub const DUPLEX_FRAME_SAMPLES: usize = (WHISPER_SAMPLE_RATE / 50) as usize;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DuplexState {
    Idle,
    Listening,
    Thinking,
    Speaking,
    Interrupted,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DuplexEvent {
    SpeechStarted,
    SpeechEnded,
    BargeIn,
}

#[derive(Clone, Copy, Debug)]
pub struct DuplexConfig {
    /// Minimum RMS amplitude (0..=1) for normal speech onset when not speaking.
    pub base_threshold: f32,
    /// Multiplier over playback reference RMS required to trigger barge-in
    /// while TTS audio is playing (acoustic echo suppression margin).
    pub echo_margin_ratio: f32,
    /// Per-frame decay factor for playback echo tail (e.g. 0.75 = ~100ms room tail).
    pub echo_tail_decay: f32,
    /// Consecutive active 20 ms frames to confirm onset / barge-in (`2` = 40 ms < 120 ms).
    pub onset_frames: u8,
    /// Consecutive quiet 20 ms frames to close an utterance.
    pub release_frames: u8,
    /// Minimum VAD speech probability to accept speech/barge-in in duplex pipeline mode.
    pub vad_probability_threshold: f32,
}

impl Default for DuplexConfig {
    fn default() -> Self {
        Self {
            base_threshold: 0.03,
            echo_margin_ratio: 1.8,
            echo_tail_decay: 0.75,
            onset_frames: 2,
            release_frames: 8,
            vad_probability_threshold: 0.5,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct DuplexFrameOutcome {
    pub event: Option<DuplexEvent>,
    pub cleaned_pcm: Vec<i16>,
    pub vad: VadDecision,
    pub aec: Option<AecMetrics>,
    pub turn_signal: TurnSignal,
}

/// Continuous full-duplex voice controller with adaptive NLMS AEC, Silero/acoustic VAD,
/// semantic end-of-turn pause classification, and reference-envelope echo gating.
///
/// While TTS is playing (`Speaking`), microphone audio first passes through the adaptive
/// echo canceller (when a reference frame is provided), and residual energy is compared
/// against `max(base_threshold, playback_envelope * echo_margin_ratio)`. Real user speech
/// crossing both the adaptive floor and VAD triggers `DuplexEvent::BargeIn` in `<= 40-80 ms`
/// (`< 120 ms` budget).
pub struct DuplexController {
    config: DuplexConfig,
    state: DuplexState,
    playback_envelope: f32,
    active_streak: u8,
    quiet_streak: u8,
    vad: Box<dyn VoiceDetector>,
    aec: Box<dyn EchoCanceller>,
    turn_classifier: EndOfTurnClassifier,
    pending_ref: Vec<i16>,
}

impl DuplexController {
    pub fn new(config: DuplexConfig) -> Self {
        Self::with_components(
            config,
            default_vad(),
            default_aec(),
            EndOfTurnClassifier::new(TurnClassifierConfig::default()),
        )
    }

    pub fn with_components(
        config: DuplexConfig,
        vad: Box<dyn VoiceDetector>,
        aec: Box<dyn EchoCanceller>,
        turn_classifier: EndOfTurnClassifier,
    ) -> Self {
        Self {
            config,
            state: DuplexState::Idle,
            playback_envelope: 0.0,
            active_streak: 0,
            quiet_streak: 0,
            vad,
            aec,
            turn_classifier,
            pending_ref: Vec::new(),
        }
    }

    pub fn state(&self) -> DuplexState {
        self.state
    }

    pub fn playback_envelope(&self) -> f32 {
        self.playback_envelope
    }

    pub fn start_thinking(&mut self) {
        self.state = DuplexState::Thinking;
        self.active_streak = 0;
        self.quiet_streak = 0;
        self.turn_classifier.reset();
    }

    pub fn start_speaking(&mut self) {
        self.state = DuplexState::Speaking;
        self.active_streak = 0;
        self.quiet_streak = 0;
        self.turn_classifier.reset();
    }

    pub fn finish_speaking(&mut self) {
        if self.state == DuplexState::Speaking {
            self.state = DuplexState::Idle;
        }
        self.active_streak = 0;
        self.quiet_streak = 0;
        self.pending_ref.clear();
    }

    /// Update the acoustic reference envelope and AEC reference buffer from outbound TTS PCM samples.
    pub fn push_playback_reference(&mut self, pcm: &[i16]) {
        let rms = frame_rms(pcm);
        self.playback_envelope = self.playback_envelope.max(rms);
        self.pending_ref.clear();
        self.pending_ref.extend_from_slice(pcm);
    }

    /// Process one 20 ms microphone frame using energy/envelope gating (backwards-compatible).
    pub fn process_mic_frame(&mut self, pcm: &[i16]) -> Option<DuplexEvent> {
        let mic_rms = frame_rms(pcm);
        let floor = self.current_floor();
        self.decay_playback_envelope();
        self.advance_state_machine(mic_rms, floor, None)
    }

    /// Full S5.1 pipeline: run NLMS/WebRTC AEC against speaker reference -> VAD ->
    /// semantic end-of-turn classifier -> `< 120 ms` barge-in state machine.
    pub fn process_duplex_frame(
        &mut self,
        mic_pcm: &[i16],
        ref_pcm: Option<&[i16]>,
        partial_hint: Option<PartialTranscriptHint<'_>>,
    ) -> DuplexFrameOutcome {
        let effective_ref =
            ref_pcm.or((!self.pending_ref.is_empty()).then_some(self.pending_ref.as_slice()));

        let mut cleaned_pcm = vec![0i16; mic_pcm.len()];
        let aec_metrics = if let Some(far) = effective_ref {
            if ref_pcm.is_some() {
                let ref_rms = frame_rms(far);
                self.playback_envelope = self.playback_envelope.max(ref_rms);
            }
            Some(self.aec.process_frame(mic_pcm, far, &mut cleaned_pcm))
        } else {
            cleaned_pcm.copy_from_slice(mic_pcm);
            None
        };

        let vad = self.vad.process_frame(&cleaned_pcm);
        let turn_signal = self.turn_classifier.update(vad, partial_hint);
        let cleaned_rms = frame_rms(&cleaned_pcm);

        // When AEC was applied and reduced residual echo, scale down envelope margin slightly
        // while preserving conservative protection against uncancelled non-linear speaker echo.
        let floor = if aec_metrics.is_some() {
            self.config
                .base_threshold
                .max(self.playback_envelope * (self.config.echo_margin_ratio * 0.5))
        } else {
            self.current_floor()
        };
        self.decay_playback_envelope();

        let vad_active =
            vad.is_speech || vad.speech_probability >= self.config.vad_probability_threshold;
        let active_signal = cleaned_rms >= floor && vad_active;
        let event = self.advance_pipeline_state(active_signal, cleaned_rms, turn_signal);

        DuplexFrameOutcome {
            event,
            cleaned_pcm,
            vad,
            aec: aec_metrics,
            turn_signal,
        }
    }

    fn current_floor(&self) -> f32 {
        if self.state == DuplexState::Speaking || self.playback_envelope > 0.001 {
            self.config
                .base_threshold
                .max(self.playback_envelope * self.config.echo_margin_ratio)
        } else {
            self.config.base_threshold
        }
    }

    fn decay_playback_envelope(&mut self) {
        self.playback_envelope *= self.config.echo_tail_decay;
        if self.playback_envelope < 1e-4 {
            self.playback_envelope = 0.0;
        }
    }

    fn advance_state_machine(
        &mut self,
        mic_rms: f32,
        floor: f32,
        turn_signal: Option<TurnSignal>,
    ) -> Option<DuplexEvent> {
        match self.state {
            DuplexState::Idle | DuplexState::Thinking | DuplexState::Interrupted => {
                if mic_rms >= floor {
                    self.active_streak = self.active_streak.saturating_add(1);
                    self.quiet_streak = 0;
                    if self.active_streak >= self.config.onset_frames {
                        self.state = DuplexState::Listening;
                        self.active_streak = 0;
                        return Some(DuplexEvent::SpeechStarted);
                    }
                } else {
                    self.active_streak = 0;
                }
                None
            }
            DuplexState::Speaking => {
                if mic_rms >= floor {
                    self.active_streak = self.active_streak.saturating_add(1);
                    if self.active_streak >= self.config.onset_frames {
                        self.state = DuplexState::Interrupted;
                        self.playback_envelope = 0.0;
                        self.active_streak = 0;
                        self.quiet_streak = 0;
                        return Some(DuplexEvent::BargeIn);
                    }
                } else {
                    self.active_streak = 0;
                }
                None
            }
            DuplexState::Listening => {
                if matches!(turn_signal, Some(TurnSignal::SemanticTurnComplete { .. })) {
                    self.state = DuplexState::Idle;
                    self.quiet_streak = 0;
                    return Some(DuplexEvent::SpeechEnded);
                }
                let release_floor = self.config.base_threshold * 0.5;
                if mic_rms < release_floor {
                    self.quiet_streak = self.quiet_streak.saturating_add(1);
                    if self.quiet_streak >= self.config.release_frames {
                        self.state = DuplexState::Idle;
                        self.quiet_streak = 0;
                        return Some(DuplexEvent::SpeechEnded);
                    }
                } else {
                    self.quiet_streak = 0;
                }
                None
            }
        }
    }

    fn advance_pipeline_state(
        &mut self,
        active_signal: bool,
        cleaned_rms: f32,
        turn_signal: TurnSignal,
    ) -> Option<DuplexEvent> {
        match self.state {
            DuplexState::Idle | DuplexState::Thinking | DuplexState::Interrupted => {
                if active_signal {
                    self.active_streak = self.active_streak.saturating_add(1);
                    self.quiet_streak = 0;
                    if self.active_streak >= self.config.onset_frames {
                        self.state = DuplexState::Listening;
                        self.active_streak = 0;
                        return Some(DuplexEvent::SpeechStarted);
                    }
                } else {
                    self.active_streak = 0;
                }
                None
            }
            DuplexState::Speaking => {
                if active_signal {
                    self.active_streak = self.active_streak.saturating_add(1);
                    if self.active_streak >= self.config.onset_frames {
                        self.state = DuplexState::Interrupted;
                        self.playback_envelope = 0.0;
                        self.active_streak = 0;
                        self.quiet_streak = 0;
                        self.turn_classifier.reset();
                        return Some(DuplexEvent::BargeIn);
                    }
                } else {
                    self.active_streak = 0;
                }
                None
            }
            DuplexState::Listening => {
                if matches!(turn_signal, TurnSignal::SemanticTurnComplete { .. }) {
                    self.state = DuplexState::Idle;
                    self.quiet_streak = 0;
                    return Some(DuplexEvent::SpeechEnded);
                }
                let release_floor = self.config.base_threshold * 0.5;
                if cleaned_rms < release_floor && !active_signal {
                    self.quiet_streak = self.quiet_streak.saturating_add(1);
                    if self.quiet_streak >= self.config.release_frames {
                        self.state = DuplexState::Idle;
                        self.quiet_streak = 0;
                        return Some(DuplexEvent::SpeechEnded);
                    }
                } else {
                    self.quiet_streak = 0;
                }
                None
            }
        }
    }
}

fn default_vad() -> Box<dyn VoiceDetector> {
    #[cfg(feature = "voice-onnx")]
    {
        Box::new(SileroVad::new_with_fallback(SileroModelSpec::default()))
    }
    #[cfg(not(feature = "voice-onnx"))]
    {
        Box::new(
            AdaptiveAcousticVad::new(AcousticVadConfig::default())
                .expect("default acoustic VAD config is valid"),
        )
    }
}

fn default_aec() -> Box<dyn EchoCanceller> {
    #[cfg(feature = "voice-aec")]
    {
        Box::new(WebRtcCompatibleAec::new(AecConfig::default()).expect("default AEC config is valid"))
    }
    #[cfg(not(feature = "voice-aec"))]
    {
        Box::new(NlmsEchoCanceller::new(AecConfig::default()).expect("default AEC config is valid"))
    }
}

pub fn frame_rms(pcm: &[i16]) -> f32 {
    if pcm.is_empty() {
        return 0.0;
    }
    let sum_sq: f64 = pcm
        .iter()
        .map(|&s| {
            let v = f64::from(s) / 32768.0;
            v * v
        })
        .sum();
    (sum_sq / pcm.len() as f64).sqrt() as f32
}

#[cfg(test)]
mod tests {
    use super::*;

    fn constant_frame(amplitude: i16) -> Vec<i16> {
        vec![amplitude; DUPLEX_FRAME_SAMPLES]
    }

    fn speech_tone(len: usize, freq_step: f32, amp: f32) -> Vec<i16> {
        (0..len)
            .map(|i| {
                let t = i as f32;
                let v = (t * freq_step).sin() + 0.35 * (t * freq_step * 2.1).cos();
                ((v * 0.7) * amp).clamp(-32767.0, 32767.0) as i16
            })
            .collect()
    }

    #[test]
    fn suppresses_speaker_echo_and_triggers_barge_in_on_real_user_speech() {
        let mut ctrl = DuplexController::new(DuplexConfig::default());
        ctrl.start_speaking();

        // Speaker outputs 0.15 RMS (~4915), mic picks up attenuated echo ~0.12 (~3932) -> MUST NOT barge-in.
        let speaker = constant_frame(4915);
        let echo = constant_frame(3932);
        for _ in 0..10 {
            ctrl.push_playback_reference(&speaker);
            assert_eq!(ctrl.process_mic_frame(&echo), None);
        }
        assert_eq!(ctrl.state(), DuplexState::Speaking);

        // User speaks loudly above echo margin (0.45 RMS ~14745) -> barge-in on 2nd frame (40 ms).
        let user_voice = constant_frame(14_745);
        ctrl.push_playback_reference(&speaker);
        assert_eq!(ctrl.process_mic_frame(&user_voice), None);
        ctrl.push_playback_reference(&speaker);
        assert_eq!(
            ctrl.process_mic_frame(&user_voice),
            Some(DuplexEvent::BargeIn)
        );
        assert_eq!(ctrl.state(), DuplexState::Interrupted);

        // After interruption, normal listening + silence closes cleanly.
        assert_eq!(ctrl.process_mic_frame(&user_voice), None);
        assert_eq!(
            ctrl.process_mic_frame(&user_voice),
            Some(DuplexEvent::SpeechStarted)
        );
        let silence = constant_frame(0);
        for _ in 0..7 {
            assert_eq!(ctrl.process_mic_frame(&silence), None);
        }
        assert_eq!(
            ctrl.process_mic_frame(&silence),
            Some(DuplexEvent::SpeechEnded)
        );
        assert_eq!(ctrl.state(), DuplexState::Idle);
    }

    #[test]
    fn duplex_aec_vad_pipeline_cancels_echo_and_barges_in_under_120ms() {
        let mut ctrl = DuplexController::new(DuplexConfig::default());
        ctrl.start_speaking();

        // 25 frames (500 ms) of TTS playback with 0.45x room echo in mic -> zero false barge-in.
        let total = DUPLEX_FRAME_SAMPLES * 25;
        let speaker_pcm = speech_tone(total, 0.21, 9_000.0);
        let mut echo_mic = vec![0i16; total];
        for i in 10..total {
            echo_mic[i] = (0.45 * f32::from(speaker_pcm[i - 10])) as i16;
        }

        for (m, r) in echo_mic
            .as_chunks::<DUPLEX_FRAME_SAMPLES>()
            .0
            .iter()
            .zip(speaker_pcm.as_chunks::<DUPLEX_FRAME_SAMPLES>().0.iter())
        {
            let outcome = ctrl.process_duplex_frame(m, Some(r), None);
            assert_ne!(outcome.event, Some(DuplexEvent::BargeIn));
        }
        assert_eq!(ctrl.state(), DuplexState::Speaking);

        // User interrupts over active TTS -> must trigger BargeIn within <= 6 frames (120 ms).
        let user = speech_tone(DUPLEX_FRAME_SAMPLES, 0.37, 16_000.0);
        let spk_tail = &speaker_pcm[total - DUPLEX_FRAME_SAMPLES..];
        let mixed: Vec<i16> = echo_mic[total - DUPLEX_FRAME_SAMPLES..]
            .iter()
            .zip(user.iter())
            .map(|(&e, &u)| (i32::from(e) + i32::from(u)).clamp(-32767, 32767) as i16)
            .collect();

        let mut barge_in_ms = None;
        for frame_idx in 1..=6u32 {
            let outcome = ctrl.process_duplex_frame(&mixed, Some(spk_tail), None);
            if outcome.event == Some(DuplexEvent::BargeIn) {
                barge_in_ms = Some(frame_idx * 20);
                break;
            }
        }
        let elapsed_ms = barge_in_ms.expect("expected BargeIn");
        assert!(
            elapsed_ms < 120,
            "barge-in took {elapsed_ms}ms, expected < 120ms"
        );
    }
}
