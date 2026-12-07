#![forbid(unsafe_code)]

use std::collections::{HashSet, VecDeque};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use thiserror::Error;
use tokio::sync::broadcast;

use crate::audio_dsp::{
    self, AudioDspConfig, AudioDspError, compute_lip_sync_envelope, encode_pcm16_wav,
    process_clause_pcm,
};
use crate::playback::PlaybackCancel;
use crate::tts_client::{ClauseSegmenter, ClauseSegmenterConfig, PadEmotionInput, TtsPacing};

const DEFAULT_LIP_SYNC_FRAME_MS: u32 = 20;
const MAX_CANCELLED_TURNS_HISTORY: usize = 256;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VoiceEngineState {
    #[default]
    Idle,
    Listening,
    Thinking,
    Speaking,
    Interrupted,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct WarudoMoodHint {
    pub mood: String,
    pub intensity: f32,
}

impl Default for WarudoMoodHint {
    fn default() -> Self {
        Self {
            mood: "neutral".to_string(),
            intensity: 0.0,
        }
    }
}

impl WarudoMoodHint {
    /// Map continuous PAD emotion (`[-1.0, 1.0]`) to a canonical Warudo mood
    /// preset (`happy`, `curious`, `focused`, `teasing`, `sleepy`, `neutral`)
    /// and normalized intensity (`[0.0, 1.0]`).
    pub fn from_pad(pad: PadEmotionInput) -> Self {
        let clamped = pad.clamped();
        let p = clamped.pleasure;
        let a = clamped.arousal;
        let d = clamped.dominance;

        let mood = if p.abs() < 0.18 && a.abs() < 0.18 && d.abs() < 0.18 {
            "neutral"
        } else if a <= -0.35 && p < 0.45 {
            "sleepy"
        } else if p >= 0.25 && a >= 0.25 && d >= 0.25 {
            "teasing"
        } else if p >= 0.30 && a > -0.35 {
            "happy"
        } else if a >= 0.20 && p >= -0.10 && d < 0.35 {
            "curious"
        } else if d >= 0.25 && a >= -0.20 && p > -0.35 {
            "focused"
        } else if a <= -0.20 {
            "sleepy"
        } else if p >= 0.18 {
            "happy"
        } else if a >= 0.18 {
            "curious"
        } else if d >= 0.18 {
            "focused"
        } else {
            "neutral"
        };

        let intensity = if mood == "neutral" {
            0.0
        } else {
            ((p * p + a * a + d * d) / 3.0).sqrt().clamp(0.0, 1.0)
        };

        Self {
            mood: mood.to_string(),
            intensity,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct VoicePacingProfile {
    pub pacing: TtsPacing,
    pub mood_hint: WarudoMoodHint,
}

impl VoicePacingProfile {
    pub fn from_pad(pad: PadEmotionInput) -> Self {
        Self {
            pacing: TtsPacing::from_pad(pad),
            mood_hint: WarudoMoodHint::from_pad(pad),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct PlannedVoiceClause {
    pub turn_id: u64,
    pub generation: u64,
    pub clause_index: usize,
    pub text: String,
    pub pacing: TtsPacing,
    pub mood_hint: WarudoMoodHint,
    pub pause_after_ms: u32,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ProcessedVoiceAudio {
    pub turn_id: u64,
    pub generation: u64,
    pub sample_rate: u32,
    pub processed_wav: Vec<u8>,
    pub lip_sync_frames: Vec<f32>,
    pub frame_ms: u32,
    pub duration_ms: u64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum VoiceEvent {
    StateChanged {
        from: VoiceEngineState,
        to: VoiceEngineState,
        generation: u64,
    },
    SttTranscript {
        speaker: String,
        text: String,
        generation: u64,
    },
    BargeIn {
        generation: u64,
        reason: String,
    },
    ClausePlanned {
        clause: PlannedVoiceClause,
    },
    LipSync {
        turn_id: u64,
        generation: u64,
        frame_ms: u32,
        frames: Vec<f32>,
    },
    MoodHint {
        hint: WarudoMoodHint,
    },
}

#[derive(Clone, Debug)]
pub struct VoiceEngineConfig {
    pub segmenter: ClauseSegmenterConfig,
    pub dsp: AudioDspConfig,
    pub lip_sync_frame_ms: u32,
    pub event_history_limit: usize,
}

impl Default for VoiceEngineConfig {
    fn default() -> Self {
        Self {
            segmenter: ClauseSegmenterConfig::default(),
            dsp: AudioDspConfig::default(),
            lip_sync_frame_ms: DEFAULT_LIP_SYNC_FRAME_MS,
            event_history_limit: 256,
        }
    }
}

#[derive(Debug, Error)]
pub enum VoiceEngineError {
    #[error("voice turn cancelled or stale")]
    Cancelled,
    #[error("audio DSP processing failed: {0}")]
    AudioDsp(#[from] AudioDspError),
}

/// Coordinates full-duplex voice state, immediate VAD/STT barge-in, streaming
/// clause planning, PAD emotion-to-pacing + Warudo mood sync, and DSP + 50 Hz
/// RMS lip-sync extraction.
pub struct VoiceEngine {
    config: VoiceEngineConfig,
    state: VoiceEngineState,
    generation: u64,
    cancel: Arc<PlaybackCancel>,
    active_turn_id: Option<u64>,
    next_clause_index: usize,
    cancelled_turns: HashSet<u64>,
    cancelled_turns_order: VecDeque<u64>,
    segmenter: ClauseSegmenter,
    pending_events: VecDeque<VoiceEvent>,
    event_tx: broadcast::Sender<VoiceEvent>,
    last_transcript: Option<(String, String)>,
    last_mood_hint: WarudoMoodHint,
}

impl Default for VoiceEngine {
    fn default() -> Self {
        Self::new(VoiceEngineConfig::default())
    }
}

impl VoiceEngine {
    pub fn new(config: VoiceEngineConfig) -> Self {
        let (event_tx, _) = broadcast::channel(128);
        let segmenter = ClauseSegmenter::new(config.segmenter);
        Self {
            config,
            state: VoiceEngineState::Idle,
            generation: 1,
            cancel: Arc::new(PlaybackCancel::default()),
            active_turn_id: None,
            next_clause_index: 0,
            cancelled_turns: HashSet::new(),
            cancelled_turns_order: VecDeque::new(),
            segmenter,
            pending_events: VecDeque::new(),
            event_tx,
            last_transcript: None,
            last_mood_hint: WarudoMoodHint::default(),
        }
    }

    pub fn state(&self) -> VoiceEngineState {
        self.state
    }

    pub fn generation(&self) -> u64 {
        self.generation
    }

    pub fn active_turn_id(&self) -> Option<u64> {
        self.active_turn_id
    }

    pub fn cancel_token(&self) -> Arc<PlaybackCancel> {
        Arc::clone(&self.cancel)
    }

    pub fn last_transcript(&self) -> Option<(&str, &str)> {
        self.last_transcript
            .as_ref()
            .map(|(s, t)| (s.as_str(), t.as_str()))
    }

    pub fn last_mood_hint(&self) -> &WarudoMoodHint {
        &self.last_mood_hint
    }

    pub fn map_emotion(pad: PadEmotionInput) -> VoicePacingProfile {
        VoicePacingProfile::from_pad(pad)
    }

    pub fn subscribe(&self) -> broadcast::Receiver<VoiceEvent> {
        self.event_tx.subscribe()
    }

    pub fn drain_events(&mut self) -> Vec<VoiceEvent> {
        self.pending_events.drain(..).collect()
    }

    pub fn begin_listening(&mut self) {
        self.set_state(VoiceEngineState::Listening);
    }

    pub fn begin_thinking(&mut self, turn_id: u64) {
        if self.cancelled_turns.contains(&turn_id) {
            return;
        }
        self.activate_turn(turn_id);
        self.set_state(VoiceEngineState::Thinking);
    }

    pub fn finish_speaking(&mut self) {
        self.active_turn_id = None;
        self.next_clause_index = 0;
        self.segmenter = ClauseSegmenter::new(self.config.segmenter);
        if self.state == VoiceEngineState::Speaking || self.state == VoiceEngineState::Thinking {
            self.set_state(VoiceEngineState::Idle);
        }
    }

    /// Handle microphone VAD speech onset. If Yuna is currently thinking or
    /// speaking, triggers immediate barge-in (`PlaybackCancel::stop()`, incremented
    /// `generation`, `VoiceEngineState::Interrupted`, and `VoiceEvent::BargeIn`).
    pub fn on_vad_speech_start(&mut self) -> Option<VoiceEvent> {
        if self.is_turn_active() {
            Some(self.trigger_barge_in("vad_speech_start"))
        } else {
            self.set_state(VoiceEngineState::Listening);
            None
        }
    }

    /// Handle incoming STT transcript from a user/speaker. If Yuna is currently
    /// thinking or speaking and the transcript is non-empty, triggers immediate
    /// barge-in before recording and emitting `VoiceEvent::SttTranscript`.
    pub fn on_stt_transcript(&mut self, speaker: &str, text: &str) -> Option<VoiceEvent> {
        let clean_text = text.trim();
        if clean_text.is_empty() {
            return None;
        }
        let clean_speaker = {
            let trimmed = speaker.trim();
            if trimmed.is_empty() { "user" } else { trimmed }
        };

        let mut barge_in = None;
        if self.is_turn_active() {
            barge_in = Some(self.trigger_barge_in("stt_transcript"));
        } else if self.state == VoiceEngineState::Idle || self.state == VoiceEngineState::Interrupted
        {
            self.set_state(VoiceEngineState::Listening);
        }

        self.last_transcript = Some((clean_speaker.to_string(), clean_text.to_string()));
        let event = VoiceEvent::SttTranscript {
            speaker: clean_speaker.to_string(),
            text: clean_text.to_string(),
            generation: self.generation,
        };
        self.emit_event(event.clone());
        barge_in.or(Some(event))
    }

    /// Ingest an incremental LLM text delta for `turn_id` and emit any complete
    /// clauses segmented via `ClauseSegmenter` with PAD-synced pacing and mood hint.
    /// Deltas belonging to a turn cancelled by barge-in are dropped immediately.
    pub fn push_llm_delta(
        &mut self,
        turn_id: u64,
        delta: &str,
        pad_emotion: PadEmotionInput,
    ) -> Vec<PlannedVoiceClause> {
        if delta.is_empty() || self.cancelled_turns.contains(&turn_id) {
            return Vec::new();
        }
        if self.active_turn_id != Some(turn_id) {
            self.activate_turn(turn_id);
            self.set_state(VoiceEngineState::Thinking);
        }

        let ready = self.segmenter.push_delta(delta);
        self.build_and_emit_clauses(turn_id, ready, pad_emotion)
    }

    /// Flush any remaining buffered text for `turn_id` at the end of generation.
    /// Returns an empty vector if the turn was already cancelled by barge-in.
    pub fn flush_turn(
        &mut self,
        turn_id: u64,
        pad_emotion: PadEmotionInput,
    ) -> Vec<PlannedVoiceClause> {
        if self.cancelled_turns.contains(&turn_id) || self.active_turn_id != Some(turn_id) {
            return Vec::new();
        }
        let remaining = self.segmenter.flush_all();
        let planned = self.build_and_emit_clauses(turn_id, remaining, pad_emotion);
        self.active_turn_id = None;
        self.next_clause_index = 0;
        planned
    }

    /// Decode a synthesized WAV chunk, apply pure-Rust DSP (`audio_dsp`),
    /// extract a 50 Hz (20 ms) RMS lip-sync envelope, and emit `VoiceEvent::LipSync`.
    pub fn process_audio_chunk(
        &mut self,
        turn_id: u64,
        generation: u64,
        wav_bytes: &[u8],
    ) -> Result<ProcessedVoiceAudio, VoiceEngineError> {
        self.ensure_not_cancelled(turn_id, generation)?;
        let decoded = audio_dsp::decode_wav(wav_bytes)?;
        self.process_pcm_chunk(turn_id, generation, &decoded.samples, decoded.sample_rate)
    }

    /// Process mono float32 PCM samples through `audio_dsp`, encode processed PCM16 WAV,
    /// compute 50 Hz RMS lip-sync frames, and emit `VoiceEvent::LipSync`.
    pub fn process_pcm_chunk(
        &mut self,
        turn_id: u64,
        generation: u64,
        samples: &[f32],
        sample_rate: u32,
    ) -> Result<ProcessedVoiceAudio, VoiceEngineError> {
        self.ensure_not_cancelled(turn_id, generation)?;
        if !(8_000..=192_000).contains(&sample_rate) {
            return Err(AudioDspError::InvalidStreamParams(sample_rate).into());
        }

        let processed_samples = process_clause_pcm(samples, sample_rate, &self.config.dsp);
        let frame_ms = self.config.lip_sync_frame_ms.clamp(5, 100);
        let lip_sync_frames = compute_lip_sync_envelope(&processed_samples, sample_rate, frame_ms);
        let processed_wav = encode_pcm16_wav(&processed_samples, sample_rate);
        let duration_ms =
            (processed_samples.len() as u64 * 1_000) / u64::from(sample_rate.max(1));

        if self.state == VoiceEngineState::Idle || self.state == VoiceEngineState::Thinking {
            self.set_state(VoiceEngineState::Speaking);
        }

        self.emit_event(VoiceEvent::LipSync {
            turn_id,
            generation,
            frame_ms,
            frames: lip_sync_frames.clone(),
        });

        Ok(ProcessedVoiceAudio {
            turn_id,
            generation,
            sample_rate,
            processed_wav,
            lip_sync_frames,
            frame_ms,
            duration_ms,
        })
    }

    fn is_turn_active(&self) -> bool {
        matches!(
            self.state,
            VoiceEngineState::Speaking | VoiceEngineState::Thinking
        ) || self.active_turn_id.is_some()
    }

    fn activate_turn(&mut self, turn_id: u64) {
        if self.cancel.stopped() {
            self.cancel = Arc::new(PlaybackCancel::default());
        }
        self.active_turn_id = Some(turn_id);
        self.next_clause_index = 0;
        self.segmenter = ClauseSegmenter::new(self.config.segmenter);
    }

    fn trigger_barge_in(&mut self, reason: &str) -> VoiceEvent {
        self.cancel.stop();
        self.generation = self.generation.saturating_add(1);
        if let Some(tid) = self.active_turn_id.take() {
            self.record_cancelled_turn(tid);
        }
        self.next_clause_index = 0;
        self.segmenter = ClauseSegmenter::new(self.config.segmenter);
        self.set_state(VoiceEngineState::Interrupted);

        let event = VoiceEvent::BargeIn {
            generation: self.generation,
            reason: reason.to_string(),
        };
        self.emit_event(event.clone());
        event
    }

    fn record_cancelled_turn(&mut self, turn_id: u64) {
        if self.cancelled_turns.insert(turn_id) {
            self.cancelled_turns_order.push_back(turn_id);
            while self.cancelled_turns_order.len() > MAX_CANCELLED_TURNS_HISTORY {
                if let Some(evicted) = self.cancelled_turns_order.pop_front() {
                    self.cancelled_turns.remove(&evicted);
                }
            }
        }
    }

    fn ensure_not_cancelled(&self, turn_id: u64, generation: u64) -> Result<(), VoiceEngineError> {
        if self.cancel.stopped()
            || generation != self.generation
            || self.cancelled_turns.contains(&turn_id)
        {
            return Err(VoiceEngineError::Cancelled);
        }
        Ok(())
    }

    fn build_and_emit_clauses(
        &mut self,
        turn_id: u64,
        clauses: Vec<String>,
        pad_emotion: PadEmotionInput,
    ) -> Vec<PlannedVoiceClause> {
        let profile = VoicePacingProfile::from_pad(pad_emotion);
        if profile.mood_hint != self.last_mood_hint {
            self.last_mood_hint = profile.mood_hint.clone();
            self.emit_event(VoiceEvent::MoodHint {
                hint: profile.mood_hint.clone(),
            });
        }

        if clauses.is_empty() {
            return Vec::new();
        }

        self.set_state(VoiceEngineState::Speaking);

        let mut planned = Vec::with_capacity(clauses.len());
        for text in clauses {
            let pause_after_ms = compute_pause_ms(&text, profile.pacing.pause_scale);
            let clause = PlannedVoiceClause {
                turn_id,
                generation: self.generation,
                clause_index: self.next_clause_index,
                text,
                pacing: profile.pacing,
                mood_hint: profile.mood_hint.clone(),
                pause_after_ms,
            };
            self.next_clause_index += 1;
            self.emit_event(VoiceEvent::ClausePlanned {
                clause: clause.clone(),
            });
            planned.push(clause);
        }
        planned
    }

    fn set_state(&mut self, next: VoiceEngineState) {
        if self.state != next {
            let prev = self.state;
            self.state = next;
            self.emit_event(VoiceEvent::StateChanged {
                from: prev,
                to: next,
                generation: self.generation,
            });
        }
    }

    fn emit_event(&mut self, event: VoiceEvent) {
        let limit = self.config.event_history_limit.max(1);
        while self.pending_events.len() >= limit {
            self.pending_events.pop_front();
        }
        self.pending_events.push_back(event.clone());
        let _ = self.event_tx.send(event);
    }
}

fn compute_pause_ms(clause: &str, pause_scale: f32) -> u32 {
    let base_ms = match clause.trim_end().chars().last() {
        Some('!' | '?' | '\n') => 160.0,
        Some('.' | '…' | ';') => 120.0,
        Some(',' | ':' | '—') => 60.0,
        _ => 40.0,
    };
    (base_ms * pause_scale).round().clamp(20.0, 400.0) as u32
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::f32::consts::TAU;

    #[test]
    fn emits_incremental_clauses_from_streaming_deltas_and_flushes_tail() {
        let mut engine = VoiceEngine::default();
        let pad = PadEmotionInput {
            pleasure: 0.7,
            arousal: 0.6,
            dominance: 0.1,
        };

        // Partial text stays buffered until punctuation boundary.
        let c1 = engine.push_llm_delta(10, "Chào anh, bản v2.2 ", pad);
        assert!(c1.is_empty());
        assert_eq!(engine.state(), VoiceEngineState::Thinking);

        // Exclamation completes first clause immediately; second partial remains buffered.
        let c2 = engine.push_llm_delta(10, "chạy mượt ghê! Hôm nay mình", pad);
        assert_eq!(c2.len(), 1);
        assert_eq!(c2[0].turn_id, 10);
        assert_eq!(c2[0].clause_index, 0);
        assert_eq!(c2[0].text, "Chào anh, bản v2.2 chạy mượt ghê!");
        assert_eq!(c2[0].mood_hint.mood, "happy");
        assert!(c2[0].pacing.speed > 1.05);
        assert_eq!(engine.state(), VoiceEngineState::Speaking);

        // Flush emits remaining buffered tail.
        let tail = engine.flush_turn(10, pad);
        assert_eq!(tail.len(), 1);
        assert_eq!(tail[0].clause_index, 1);
        assert_eq!(tail[0].text, "Hôm nay mình");
        assert_eq!(engine.active_turn_id(), None);
    }

    #[test]
    fn barge_in_cancels_playback_increments_generation_and_drops_stale_clauses() {
        let mut engine = VoiceEngine::default();
        let pad = PadEmotionInput::default();

        let emitted = engine.push_llm_delta(1, "Xin chào mọi người! Đang nói dở", pad);
        assert_eq!(emitted.len(), 1);
        assert_eq!(engine.state(), VoiceEngineState::Speaking);

        let initial_gen = engine.generation();
        let token = engine.cancel_token();
        assert!(!token.stopped());

        // User starts speaking over TTS -> immediate barge-in.
        let barge_event = engine.on_vad_speech_start().expect("expected BargeIn");
        assert!(matches!(barge_event, VoiceEvent::BargeIn { .. }));
        assert!(token.stopped());
        assert!(engine.cancel_token().stopped());
        assert_eq!(engine.generation(), initial_gen + 1);
        assert_eq!(engine.state(), VoiceEngineState::Interrupted);

        // Stale deltas or flush for cancelled turn 1 MUST be dropped completely.
        let stale_delta = engine.push_llm_delta(1, " câu này phải bị bỏ!", pad);
        assert!(stale_delta.is_empty());
        let stale_flush = engine.flush_turn(1, pad);
        assert!(stale_flush.is_empty());

        // Stale audio chunk from old generation MUST be rejected.
        let wav = encode_pcm16_wav(&[0.25f32; 1600], 16_000);
        assert!(matches!(
            engine.process_audio_chunk(1, initial_gen, &wav),
            Err(VoiceEngineError::Cancelled)
        ));

        // Recording STT transcript while another turn is active also triggers barge-in.
        let _ = engine.push_llm_delta(2, "Turn mới bắt đầu!", pad);
        let gen_before_stt = engine.generation();
        let stt_barge = engine
            .on_stt_transcript("Hoan Thien", "Khoan đã Yuna ơi")
            .expect("expected barge-in event");
        assert!(matches!(stt_barge, VoiceEvent::BargeIn { .. }));
        assert_eq!(engine.generation(), gen_before_stt + 1);
        assert!(engine.push_llm_delta(2, " phần thừa bị drop!", pad).is_empty());
    }

    #[test]
    fn processes_wav_chunk_and_emits_50hz_rms_lip_sync_frames() {
        let mut engine = VoiceEngine::default();
        let sr = 24_000u32;
        // 100 ms of 440 Hz tone -> 5 frames at 20 ms (50 Hz).
        let samples: Vec<f32> = (0..2_400)
            .map(|i| (i as f32 * TAU * 440.0 / sr as f32).sin() * 0.45)
            .collect();
        let wav = encode_pcm16_wav(&samples, sr);

        let current_gen = engine.generation();
        let out = engine.process_audio_chunk(7, current_gen, &wav).unwrap();
        assert_eq!(out.turn_id, 7);
        assert_eq!(out.generation, current_gen);
        assert_eq!(out.frame_ms, 20);
        assert_eq!(out.lip_sync_frames.len(), 5);
        assert!(
            out.lip_sync_frames
                .iter()
                .all(|&v| v > 0.3 && v <= 1.0)
        );
        assert_eq!(&out.processed_wav[0..4], b"RIFF");

        let events = engine.drain_events();
        assert!(events.iter().any(|ev| matches!(
            ev,
            VoiceEvent::LipSync {
                turn_id: 7,
                frame_ms: 20,
                frames,
                ..
            } if frames.len() == 5
        )));
    }

    #[test]
    fn emotion_to_pacing_and_warudo_mood_mapping_work() {
        let teasing = VoiceEngine::map_emotion(PadEmotionInput {
            pleasure: 0.6,
            arousal: 0.6,
            dominance: 0.5,
        });
        assert_eq!(teasing.mood_hint.mood, "teasing");
        assert!(teasing.mood_hint.intensity > 0.5);
        assert!(teasing.pacing.speed > 1.05);

        let sleepy = VoiceEngine::map_emotion(PadEmotionInput {
            pleasure: -0.1,
            arousal: -0.7,
            dominance: -0.2,
        });
        assert_eq!(sleepy.mood_hint.mood, "sleepy");
        assert!(sleepy.pacing.speed < 0.95);
        assert!(sleepy.pacing.pause_scale > 1.1);
    }
}
