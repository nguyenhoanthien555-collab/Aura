use crate::pcm::WHISPER_SAMPLE_RATE;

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
    /// Consecutive active 20 ms frames to confirm onset / barge-in.
    pub onset_frames: u8,
    /// Consecutive quiet 20 ms frames to close an utterance.
    pub release_frames: u8,
}

impl Default for DuplexConfig {
    fn default() -> Self {
        Self {
            base_threshold: 0.03,
            echo_margin_ratio: 1.8,
            echo_tail_decay: 0.75,
            onset_frames: 2,
            release_frames: 8,
        }
    }
}

/// Continuous full-duplex voice controller with reference-envelope echo gating.
///
/// While TTS is playing (`Speaking`), microphone energy is compared against
/// `max(base_threshold, playback_envelope * echo_margin_ratio)`. Acoustic
/// bleed from speakers stays below that adaptive floor, while real user speech
/// crossing the floor for `onset_frames` emits `DuplexEvent::BargeIn`.
pub struct DuplexController {
    config: DuplexConfig,
    state: DuplexState,
    playback_envelope: f32,
    active_streak: u8,
    quiet_streak: u8,
}

impl DuplexController {
    pub fn new(config: DuplexConfig) -> Self {
        Self {
            config,
            state: DuplexState::Idle,
            playback_envelope: 0.0,
            active_streak: 0,
            quiet_streak: 0,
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
    }

    pub fn start_speaking(&mut self) {
        self.state = DuplexState::Speaking;
        self.active_streak = 0;
        self.quiet_streak = 0;
    }

    pub fn finish_speaking(&mut self) {
        if self.state == DuplexState::Speaking {
            self.state = DuplexState::Idle;
        }
        self.active_streak = 0;
        self.quiet_streak = 0;
    }

    /// Update the acoustic reference envelope from outbound TTS PCM samples.
    pub fn push_playback_reference(&mut self, pcm: &[i16]) {
        let rms = frame_rms(pcm);
        self.playback_envelope = self.playback_envelope.max(rms);
    }

    /// Process one 20 ms microphone frame and return any state transition event.
    pub fn process_mic_frame(&mut self, pcm: &[i16]) -> Option<DuplexEvent> {
        let mic_rms = frame_rms(pcm);
        let floor = if self.state == DuplexState::Speaking || self.playback_envelope > 0.001 {
            self.config
                .base_threshold
                .max(self.playback_envelope * self.config.echo_margin_ratio)
        } else {
            self.config.base_threshold
        };

        // Decay playback echo tail smoothly each frame.
        self.playback_envelope *= self.config.echo_tail_decay;
        if self.playback_envelope < 1e-4 {
            self.playback_envelope = 0.0;
        }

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
}
