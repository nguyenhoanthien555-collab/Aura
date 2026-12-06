//! Streaming clause-level TTS client (`tts_client.rs`).
//!
//! Supports both VieNeu-TTS and OpenAI-compatible HTTP audio streaming endpoints
//! with PAD (Pleasure-Arousal-Dominance) speech-rate and pitch pacing, incremental
//! Vietnamese/English clause segmentation, and immediate barge-in cancellation.

use std::sync::Arc;
use std::time::{Duration, Instant};

use bytes::Bytes;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::json;
use thiserror::Error;

use crate::playback::PlaybackCancel;

#[derive(Debug, Error)]
pub enum TtsError {
    #[error("invalid TTS configuration: {0}")]
    InvalidConfig(&'static str),
    #[error("empty clause provided for synthesis")]
    EmptyText,
    #[error("TTS HTTP transport error: {0}")]
    Http(#[from] reqwest::Error),
    #[error("TTS server returned HTTP {status}: {body}")]
    ServerStatus { status: u16, body: String },
    #[error("TTS synthesis cancelled due to barge-in")]
    Cancelled,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TtsBackend {
    #[default]
    VieNeuTts,
    OpenAiCompatible,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TtsAudioFormat {
    #[default]
    Pcm,
    Wav,
    Mp3,
    Opus,
}

impl TtsAudioFormat {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Pcm => "pcm",
            Self::Wav => "wav",
            Self::Mp3 => "mp3",
            Self::Opus => "opus",
        }
    }
}

/// Lightweight 3-axis PAD snapshot (`[-1.0, 1.0]`) driving vocal pacing without
/// coupling `yuna-voice` directly to `yuna-brain`.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct PadEmotionInput {
    pub pleasure: f32,
    pub arousal: f32,
    pub dominance: f32,
}

impl PadEmotionInput {
    pub fn clamped(self) -> Self {
        let clamp = |v: f32| {
            if v.is_finite() {
                v.clamp(-1.0, 1.0)
            } else {
                0.0
            }
        };
        Self {
            pleasure: clamp(self.pleasure),
            arousal: clamp(self.arousal),
            dominance: clamp(self.dominance),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct TtsPacing {
    /// Speech rate multiplier (`0.75..=1.35`).
    pub speed: f32,
    /// Pitch shift in semitones (`-3.0..=3.0`).
    pub pitch_semitones: f32,
    /// Pitch shift in percentage (`-15.0..=15.0`) for VieNeu/Edge-style backends.
    pub pitch_percent: f32,
    /// Vocal energy gain multiplier (`0.85..=1.20`).
    pub energy_gain: f32,
    /// Inter-clause pause scale (`0.65..=1.40`).
    pub pause_scale: f32,
}

impl Default for TtsPacing {
    fn default() -> Self {
        Self {
            speed: 1.0,
            pitch_semitones: 0.0,
            pitch_percent: 0.0,
            energy_gain: 1.0,
            pause_scale: 1.0,
        }
    }
}

impl TtsPacing {
    pub fn from_pad(pad: PadEmotionInput) -> Self {
        let p = pad.clamped();
        let speed = (1.0 + 0.16 * p.arousal + 0.04 * p.pleasure - 0.04 * p.dominance)
            .clamp(0.75, 1.35);
        let pitch_semitones = (1.6 * p.pleasure + 0.9 * p.arousal - 0.6 * p.dominance)
            .clamp(-3.0, 3.0);
        let pitch_percent = (pitch_semitones * 5.0).clamp(-15.0, 15.0);
        let energy_gain = (1.0 + 0.12 * p.arousal + 0.06 * p.pleasure).clamp(0.85, 1.20);
        let pause_scale = (1.0 - 0.25 * p.arousal - 0.08 * p.dominance).clamp(0.65, 1.40);
        Self {
            speed,
            pitch_semitones,
            pitch_percent,
            energy_gain,
            pause_scale,
        }
    }

    pub fn pitch_tag(&self) -> String {
        let rounded = self.pitch_percent.round() as i32;
        if rounded >= 0 {
            format!("+{rounded}%")
        } else {
            format!("{rounded}%")
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct ClauseSegmenterConfig {
    /// Minimum chars before splitting on soft comma/dash boundaries.
    pub min_soft_clause_chars: usize,
    /// Maximum chars before forcing a word-boundary split to preserve low TTFA.
    pub max_clause_chars: usize,
}

impl Default for ClauseSegmenterConfig {
    fn default() -> Self {
        Self {
            min_soft_clause_chars: 24,
            max_clause_chars: 140,
        }
    }
}

/// Incremental streaming clause splitter for Vietnamese and English LLM token streams.
pub struct ClauseSegmenter {
    config: ClauseSegmenterConfig,
    buffer: String,
}

impl Default for ClauseSegmenter {
    fn default() -> Self {
        Self::new(ClauseSegmenterConfig::default())
    }
}

impl ClauseSegmenter {
    pub fn new(config: ClauseSegmenterConfig) -> Self {
        Self {
            config,
            buffer: String::new(),
        }
    }

    pub fn push_delta(&mut self, delta: &str) -> Vec<String> {
        self.buffer.push_str(delta);
        self.extract_ready_clauses()
    }

    pub fn flush(&mut self) -> Option<String> {
        let mut out = self.extract_ready_clauses();
        let tail = self.buffer.trim().to_string();
        self.buffer.clear();
        if !tail.is_empty() {
            out.push(tail);
        }
        if out.is_empty() {
            None
        } else {
            Some(out.join(" "))
        }
    }

    pub fn flush_all(&mut self) -> Vec<String> {
        let mut out = self.extract_ready_clauses();
        let tail = self.buffer.trim().to_string();
        self.buffer.clear();
        if !tail.is_empty() {
            out.push(tail);
        }
        out
    }

    fn extract_ready_clauses(&mut self) -> Vec<String> {
        let mut clauses = Vec::new();
        loop {
            let split_idx = self.find_split_byte_index();
            let Some(idx) = split_idx else {
                break;
            };
            let head = self.buffer[..idx].trim().to_string();
            let rest = self.buffer[idx..].trim_start().to_string();
            self.buffer = rest;
            if !head.is_empty() {
                clauses.push(head);
            }
        }
        clauses
    }

    fn find_split_byte_index(&self) -> Option<usize> {
        let mut char_count = 0usize;
        let mut last_whitespace_byte = None;
        let bytes = self.buffer.as_bytes();

        for (byte_idx, ch) in self.buffer.char_indices() {
            char_count += 1;
            let next_byte = byte_idx + ch.len_utf8();

            if ch.is_whitespace() {
                last_whitespace_byte = Some(next_byte);
            }

            if ch == '\n' {
                return Some(next_byte);
            }

            if matches!(ch, '!' | '?' | '…' | ';') {
                return Some(next_byte);
            }

            if ch == '.' {
                // Skip decimals like `1.5` or `v2.2` and mid-token abbreviations like `TP.HCM`.
                let prev_digit = byte_idx > 0 && bytes[byte_idx - 1].is_ascii_digit();
                let next_char = self.buffer[next_byte..].chars().next();
                let looks_decimal_or_abbrev = (prev_digit
                    && next_char.is_some_and(|c| c.is_ascii_digit()))
                    || next_char.is_some_and(|c| c.is_alphanumeric());
                if !looks_decimal_or_abbrev {
                    return Some(next_byte);
                }
            }

            if matches!(ch, ',' | ':' | '—')
                && char_count >= self.config.min_soft_clause_chars
            {
                return Some(next_byte);
            }

            if char_count >= self.config.max_clause_chars
                && let Some(ws) = last_whitespace_byte
                && ws > 0
            {
                return Some(ws);
            }
        }

        None
    }
}

#[derive(Clone, Debug)]
pub struct TtsClientConfig {
    pub backend: TtsBackend,
    pub base_url: String,
    pub endpoint_path: Option<String>,
    pub api_key: Option<String>,
    pub model: String,
    pub voice: String,
    pub response_format: TtsAudioFormat,
    pub request_timeout: Duration,
}

impl Default for TtsClientConfig {
    fn default() -> Self {
        Self {
            backend: TtsBackend::VieNeuTts,
            base_url: "http://127.0.0.1:8089".into(),
            endpoint_path: None,
            api_key: None,
            model: "vieneu-tts".into(),
            voice: "yuna_vi".into(),
            response_format: TtsAudioFormat::Pcm,
            request_timeout: Duration::from_secs(15),
        }
    }
}

impl TtsClientConfig {
    pub fn validate(&self) -> Result<(), TtsError> {
        let url = self.base_url.trim();
        if !(url.starts_with("http://") || url.starts_with("https://")) {
            return Err(TtsError::InvalidConfig(
                "base_url must start with http:// or https://",
            ));
        }
        if self.voice.trim().is_empty() {
            return Err(TtsError::InvalidConfig("voice must be non-empty"));
        }
        if self.model.trim().is_empty() {
            return Err(TtsError::InvalidConfig("model must be non-empty"));
        }
        Ok(())
    }

    pub fn resolved_url(&self) -> String {
        let base = self.base_url.trim_end_matches('/');
        let path = match (&self.endpoint_path, self.backend) {
            (Some(custom), _) => custom.trim_start_matches('/'),
            (None, TtsBackend::OpenAiCompatible) => {
                if base.ends_with("/v1") {
                    "audio/speech"
                } else {
                    "v1/audio/speech"
                }
            }
            (None, TtsBackend::VieNeuTts) => {
                if base.ends_with("/v1") {
                    "audio/speech"
                } else {
                    "v1/audio/speech"
                }
            }
        };
        format!("{base}/{path}")
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct TtsStreamChunk {
    pub bytes: Bytes,
    pub chunk_index: usize,
    pub elapsed_ms: u64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct TtsSynthesizedClip {
    pub audio: Vec<u8>,
    pub ttfa_ms: Option<u64>,
    pub total_ms: u64,
    pub chunk_count: usize,
}

pub struct TtsAudioStream {
    response: reqwest::Response,
    started_at: Instant,
    chunk_index: usize,
    first_chunk_ms: Option<u64>,
    cancel: Option<Arc<PlaybackCancel>>,
}

impl TtsAudioStream {
    pub fn ttfa_ms(&self) -> Option<u64> {
        self.first_chunk_ms
    }

    pub async fn next_chunk(&mut self) -> Result<Option<TtsStreamChunk>, TtsError> {
        if self.cancel.as_ref().is_some_and(|c| c.stopped()) {
            return Err(TtsError::Cancelled);
        }
        let next = self.response.chunk().await?;
        if self.cancel.as_ref().is_some_and(|c| c.stopped()) {
            return Err(TtsError::Cancelled);
        }
        let Some(bytes) = next else {
            return Ok(None);
        };
        let elapsed_ms = self.started_at.elapsed().as_millis() as u64;
        if self.first_chunk_ms.is_none() {
            self.first_chunk_ms = Some(elapsed_ms);
        }
        let idx = self.chunk_index;
        self.chunk_index += 1;
        Ok(Some(TtsStreamChunk {
            bytes,
            chunk_index: idx,
            elapsed_ms,
        }))
    }

    pub async fn collect_all(mut self) -> Result<TtsSynthesizedClip, TtsError> {
        let mut audio = Vec::new();
        while let Some(chunk) = self.next_chunk().await? {
            audio.extend_from_slice(&chunk.bytes);
        }
        Ok(TtsSynthesizedClip {
            audio,
            ttfa_ms: self.first_chunk_ms,
            total_ms: self.started_at.elapsed().as_millis() as u64,
            chunk_count: self.chunk_index,
        })
    }
}

/// Async streaming clause-level HTTP TTS client.
#[derive(Clone)]
pub struct StreamingTtsClient {
    config: TtsClientConfig,
    http: Client,
}

impl StreamingTtsClient {
    pub fn new(config: TtsClientConfig) -> Result<Self, TtsError> {
        config.validate()?;
        let mut builder = Client::builder().timeout(config.request_timeout);
        if is_loopback_url(&config.base_url) {
            builder = builder.no_proxy();
        }
        let http = builder.build()?;
        Ok(Self { config, http })
    }

    pub fn config(&self) -> &TtsClientConfig {
        &self.config
    }

    pub fn build_request_body(&self, clause: &str, pacing: TtsPacing) -> serde_json::Value {
        match self.config.backend {
            TtsBackend::OpenAiCompatible => json!({
                "model": self.config.model,
                "input": clause,
                "voice": self.config.voice,
                "response_format": self.config.response_format.as_str(),
                "speed": pacing.speed,
            }),
            TtsBackend::VieNeuTts => json!({
                "model": self.config.model,
                "input": clause,
                "text": clause,
                "voice": self.config.voice,
                "response_format": self.config.response_format.as_str(),
                "speed": pacing.speed,
                "pitch": pacing.pitch_tag(),
                "pitch_semitones": pacing.pitch_semitones,
                "energy_gain": pacing.energy_gain,
                "stream": true,
            }),
        }
    }

    pub async fn synthesize_clause_stream(
        &self,
        clause: &str,
        pacing: TtsPacing,
        cancel: Option<Arc<PlaybackCancel>>,
    ) -> Result<TtsAudioStream, TtsError> {
        let trimmed = clause.trim();
        if trimmed.is_empty() {
            return Err(TtsError::EmptyText);
        }
        if cancel.as_ref().is_some_and(|c| c.stopped()) {
            return Err(TtsError::Cancelled);
        }

        let started_at = Instant::now();
        let url = self.config.resolved_url();
        let body = self.build_request_body(trimmed, pacing);
        let mut req = self.http.post(url).json(&body);
        if let Some(key) = &self.config.api_key
            && !key.trim().is_empty()
        {
            req = req.bearer_auth(key.trim());
        }

        let response = req.send().await?;
        let status = response.status();
        if !status.is_success() {
            let err_body = response.text().await.unwrap_or_default();
            return Err(TtsError::ServerStatus {
                status: status.as_u16(),
                body: err_body,
            });
        }

        Ok(TtsAudioStream {
            response,
            started_at,
            chunk_index: 0,
            first_chunk_ms: None,
            cancel,
        })
    }

    /// Split a full reply into clauses and stream each clause sequentially, returning
    /// synthesized audio clips in spoken order.
    pub async fn synthesize_text_clauses(
        &self,
        text: &str,
        pad: PadEmotionInput,
        cancel: Option<Arc<PlaybackCancel>>,
    ) -> Result<Vec<TtsSynthesizedClip>, TtsError> {
        let mut seg = ClauseSegmenter::default();
        let mut clauses = seg.push_delta(text);
        clauses.extend(seg.flush_all());
        if clauses.is_empty() {
            return Err(TtsError::EmptyText);
        }
        let pacing = TtsPacing::from_pad(pad);
        let mut clips = Vec::with_capacity(clauses.len());
        for clause in clauses {
            let stream = self
                .synthesize_clause_stream(&clause, pacing, cancel.clone())
                .await?;
            clips.push(stream.collect_all().await?);
        }
        Ok(clips)
    }
}

fn is_loopback_url(url: &str) -> bool {
    let trimmed = url.trim();
    let rest = trimmed
        .strip_prefix("http://")
        .or_else(|| trimmed.strip_prefix("https://"))
        .unwrap_or(trimmed);
    let host_port = rest.split('/').next().unwrap_or("");
    let host = if host_port.starts_with('[') {
        host_port.split(']').next().unwrap_or("").trim_start_matches('[')
    } else {
        host_port.split(':').next().unwrap_or("")
    };
    matches!(host, "127.0.0.1" | "localhost" | "::1")
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{Json, Router, body::Body, routing::post};
    use std::sync::Mutex;
    use tokio::net::TcpListener;

    #[test]
    fn clause_segmenter_splits_vietnamese_clauses_without_breaking_decimals() {
        let mut seg = ClauseSegmenter::default();
        let mut out = seg.push_delta("Bản v2.2 chạy rất mượt, ");
        // Short comma prefix (< 24 chars) stays buffered until next boundary!
        assert!(out.is_empty());
        out.extend(seg.push_delta("tốc độ khoảng 1.5 lần so với trước đây! Cậu thử ngay nhé."));
        out.extend(seg.flush_all());

        assert_eq!(
            out,
            vec![
                "Bản v2.2 chạy rất mượt, tốc độ khoảng 1.5 lần so với trước đây!",
                "Cậu thử ngay nhé."
            ]
        );
    }

    #[test]
    fn pad_pacing_maps_excited_vs_sleepy_states() {
        let excited = TtsPacing::from_pad(PadEmotionInput {
            pleasure: 0.8,
            arousal: 0.9,
            dominance: 0.2,
        });
        let sleepy = TtsPacing::from_pad(PadEmotionInput {
            pleasure: -0.3,
            arousal: -0.8,
            dominance: -0.4,
        });
        assert!(excited.speed > 1.1);
        assert!(excited.pitch_semitones > 1.5);
        assert!(excited.pause_scale < 0.85);

        assert!(sleepy.speed < 0.92);
        assert!(sleepy.pitch_semitones < 0.0);
        assert!(sleepy.pause_scale > 1.15);
    }

    #[tokio::test]
    async fn streams_clauses_from_local_vieneu_mock_and_honors_barge_in_cancel() {
        let recorded_bodies: Arc<Mutex<Vec<serde_json::Value>>> = Arc::new(Mutex::new(Vec::new()));
        let captured = Arc::clone(&recorded_bodies);

        let app = Router::new().route(
            "/v1/audio/speech",
            post(move |Json(payload): Json<serde_json::Value>| {
                let captured = Arc::clone(&captured);
                async move {
                    captured.lock().unwrap().push(payload);
                    let chunks = vec![
                        Ok::<Bytes, std::io::Error>(Bytes::from_static(&[1u8; 320])),
                        Ok::<Bytes, std::io::Error>(Bytes::from_static(&[2u8; 320])),
                    ];
                    Body::from_stream(futures_util::stream::iter(chunks))
                }
            }),
        );

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let server = tokio::spawn(async move {
            axum::serve(listener, app).await.unwrap();
        });

        let client = StreamingTtsClient::new(TtsClientConfig {
            backend: TtsBackend::VieNeuTts,
            base_url: format!("http://{addr}"),
            ..TtsClientConfig::default()
        })
        .unwrap();

        let clips = client
            .synthesize_text_clauses(
                "Chào cậu! Hôm nay mình đi chơi nhé?",
                PadEmotionInput {
                    pleasure: 0.6,
                    arousal: 0.5,
                    dominance: 0.1,
                },
                None,
            )
            .await
            .unwrap();

        assert_eq!(clips.len(), 2);
        assert_eq!(clips[0].audio.len(), 640);
        assert!(clips[0].ttfa_ms.is_some());

        {
            let bodies = recorded_bodies.lock().unwrap();
            assert_eq!(bodies.len(), 2);
            assert_eq!(bodies[0]["stream"], true);
            assert_eq!(bodies[0]["text"], "Chào cậu!");
            assert_eq!(bodies[1]["text"], "Hôm nay mình đi chơi nhé?");
            assert!(bodies[0]["speed"].as_f64().unwrap() > 1.05);
        }

        // Cancelled synthesis aborts immediately.
        let cancel = Arc::new(PlaybackCancel::default());
        cancel.stop();
        let err = client
            .synthesize_clause_stream("Ngừng ngay", TtsPacing::default(), Some(cancel))
            .await;
        assert!(matches!(err, Err(TtsError::Cancelled)));

        server.abort();
    }
}
