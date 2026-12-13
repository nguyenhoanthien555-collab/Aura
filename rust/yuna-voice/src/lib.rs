pub mod activity;
pub mod aec;
pub mod audio_dsp;
pub mod duplex;
pub mod filler_bank;
pub mod loopback;
pub mod pcm;
pub mod playback;
pub mod tts_client;
pub mod vad_silero;
pub mod voice_engine;
pub mod winmm_output;

pub use voice_engine::{
    PlannedVoiceClause, ProcessedVoiceAudio, VoiceEngine, VoiceEngineConfig, VoiceEngineError,
    VoiceEngineState, VoiceEvent, VoicePacingProfile, WarudoMoodHint,
};

#[cfg(all(windows, feature = "python"))]
mod mp3;

#[cfg(all(windows, feature = "wasapi"))]
pub mod wasapi;

#[cfg(all(windows, feature = "wasapi"))]
pub mod wasapi_output;

#[cfg(all(windows, feature = "python"))]
mod python;

#[cfg(all(windows, feature = "python"))]
mod world_playback;
