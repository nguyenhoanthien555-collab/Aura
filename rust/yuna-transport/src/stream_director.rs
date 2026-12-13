//! Live VTuber Stream Director (`stream_director.rs`).
//!
//! Bridges real `osu!lazer` gameplay events and TikTok Live viewer chat (`MindHub::chat_queue`)
//! into spoken Vietnamese commentary via local TTS (`scripts/yuna_tts_server.py` or VieNeu-TTS),
//! real 50 Hz RMS lip-sync broadcasts to `YUNA Live Stage`, and Windows WASAPI speaker playback.

use std::{
    env,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use futures_util::StreamExt;
use reqwest::Client;
use serde::Serialize;
use tokio::sync::{Mutex, RwLock, mpsc};
use tokio_util::sync::CancellationToken;
use yuna_autonomy::chat_queue::{ChatEventKind, QueuedChatEvent};
use yuna_voice::{
    audio_dsp::{AudioDspConfig, compute_lip_sync_envelope, decode_wav, process_clause_pcm},
    playback::PlaybackCancel,
    tts_client::{PadEmotionInput, StreamingTtsClient, TtsAudioFormat, TtsBackend, TtsClientConfig},
};
use yuna_world::game_engine::event_summarizer::GameSummaryEvent;

use crate::{
    Provider, Turn,
    acp_provider::AgyAcpProvider,
    mind_routes::{LipSyncBroadcast, MindHub},
    sanitize_vietnamese_reply,
};

pub const DEFAULT_TTS_BASE_URL: &str = "http://127.0.0.1:8089";

#[derive(Clone, Debug, Default, Serialize)]
pub struct StreamDirectorStatus {
    pub live_commentary_enabled: bool,
    pub tts_url: String,
    pub tts_ready: bool,
    pub tts_backend: String,
    pub tts_managed_pid: Option<u32>,
    pub speaking: bool,
    pub last_spoken_text: Option<String>,
    pub last_spoken_at_ms: Option<u64>,
    pub events_handled: u64,
    pub chat_replies_spoken: u64,
    pub last_error: Option<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct SpeakResult {
    pub spoken_text: String,
    pub audio_played: bool,
    pub tts_used: bool,
    pub lip_sync_frames: usize,
    pub duration_ms: u64,
    pub error: Option<String>,
}

pub struct StreamDirector {
    mind: Arc<MindHub>,
    tts_base_url: String,
    http: Client,
    tts_child: Arc<Mutex<Option<Child>>>,
    active_cancel: Arc<Mutex<Option<Arc<PlaybackCancel>>>>,
    acp: Arc<std::sync::RwLock<Option<Arc<AgyAcpProvider>>>>,
    event_tx: mpsc::Sender<GameSummaryEvent>,
    event_rx: Arc<Mutex<Option<mpsc::Receiver<GameSummaryEvent>>>>,
    live_commentary_enabled: Arc<AtomicBool>,
    status: Arc<RwLock<StreamDirectorStatus>>,
}

impl StreamDirector {
    pub fn new(mind: Arc<MindHub>) -> Self {
        let tts_base_url = env::var("YUNA_TTS_URL")
            .ok()
            .map(|s| s.trim().trim_end_matches('/').to_owned())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| DEFAULT_TTS_BASE_URL.to_owned());
        Self::with_tts_url(mind, tts_base_url)
    }

    pub fn with_tts_url(mind: Arc<MindHub>, tts_base_url: String) -> Self {
        let base = tts_base_url.trim().trim_end_matches('/').to_owned();
        let http = Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(3))
            .build()
            .unwrap_or_else(|_| Client::new());
        let (event_tx, event_rx) = mpsc::channel(64);
        let initial = StreamDirectorStatus {
            tts_url: base.clone(),
            ..StreamDirectorStatus::default()
        };
        Self {
            mind,
            tts_base_url: base,
            http,
            tts_child: Arc::new(Mutex::new(None)),
            active_cancel: Arc::new(Mutex::new(None)),
            acp: Arc::new(std::sync::RwLock::new(None)),
            event_tx,
            event_rx: Arc::new(Mutex::new(Some(event_rx))),
            live_commentary_enabled: Arc::new(AtomicBool::new(false)),
            status: Arc::new(RwLock::new(initial)),
        }
    }

    pub fn attach_acp_sync(&self, acp: Arc<AgyAcpProvider>) {
        if let Ok(mut guard) = self.acp.write() {
            *guard = Some(acp);
        }
    }

    fn current_acp(&self) -> Option<Arc<AgyAcpProvider>> {
        self.acp.read().ok().and_then(|g| g.clone())
    }

    pub fn set_live_commentary_enabled(&self, enabled: bool) {
        self.live_commentary_enabled.store(enabled, Ordering::SeqCst);
        let status = Arc::clone(&self.status);
        tokio::spawn(async move {
            status.write().await.live_commentary_enabled = enabled;
        });
    }

    pub fn is_live_commentary_enabled(&self) -> bool {
        self.live_commentary_enabled.load(Ordering::SeqCst)
    }

    pub fn emit_game_event(&self, event: GameSummaryEvent) {
        let _ = self.event_tx.try_send(event);
    }

    pub async fn status(&self) -> StreamDirectorStatus {
        self.status.read().await.clone()
    }

    /// Probes `{tts_base_url}/health` with a short timeout.
    pub async fn probe_tts_health(&self) -> (bool, String) {
        let url = format!("{}/health", self.tts_base_url);
        let resp = match tokio::time::timeout(Duration::from_millis(900), self.http.get(&url).send())
            .await
        {
            Ok(Ok(r)) if r.status().is_success() => r,
            _ => {
                let mut st = self.status.write().await;
                st.tts_ready = false;
                return (false, "offline".to_owned());
            }
        };
        let backend = resp
            .json::<serde_json::Value>()
            .await
            .ok()
            .and_then(|v| {
                v.get("backend")
                    .and_then(|b| b.as_str())
                    .map(str::to_owned)
            })
            .unwrap_or_else(|| "http-tts".to_owned());
        let mut st = self.status.write().await;
        st.tts_ready = true;
        st.tts_backend = backend.clone();
        (true, backend)
    }

    /// Ensures a local TTS server is healthy; spawns `scripts/yuna_tts_server.py` if needed.
    pub async fn ensure_tts_running(&self) -> (bool, String) {
        let (ok, backend) = self.probe_tts_health().await;
        if ok {
            return (true, backend);
        }

        // Check if we already spawned a child that is still starting up.
        let mut child_guard = self.tts_child.lock().await;
        if let Some(child) = child_guard.as_mut() {
            match child.try_wait() {
                Ok(None) => {
                    drop(child_guard);
                    return self.wait_for_tts_ready(Duration::from_secs(4)).await;
                }
                _ => {
                    *child_guard = None;
                }
            }
        }

        let Some(script_path) = resolve_tts_script_path() else {
            let mut st = self.status.write().await;
            st.last_error = Some("scripts/yuna_tts_server.py not found".to_owned());
            return (false, "script_missing".to_owned());
        };
        let python_bin = resolve_python_bin();
        let port = extract_port_from_url(&self.tts_base_url).unwrap_or(8089);

        let mut cmd = Command::new(&python_bin);
        cmd.arg(&script_path)
            .env("YUNA_TTS_PORT", port.to_string())
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        match cmd.spawn() {
            Ok(child) => {
                let pid = child.id();
                tracing::info!(pid, script = %script_path.display(), port, "started local Yuna TTS worker");
                *child_guard = Some(child);
                drop(child_guard);
                self.status.write().await.tts_managed_pid = Some(pid);
                self.wait_for_tts_ready(Duration::from_secs(6)).await
            }
            Err(err) => {
                let msg = format!("failed to launch local TTS worker ({python_bin}): {err}");
                tracing::warn!("{msg}");
                self.status.write().await.last_error = Some(msg);
                (false, "spawn_failed".to_owned())
            }
        }
    }

    async fn wait_for_tts_ready(&self, max_wait: Duration) -> (bool, String) {
        let deadline = Instant::now() + max_wait;
        while Instant::now() < deadline {
            let (ok, backend) = self.probe_tts_health().await;
            if ok {
                return (true, backend);
            }
            tokio::time::sleep(Duration::from_millis(250)).await;
        }
        (false, "startup_timeout".to_owned())
    }

    /// Immediately cancels active WASAPI audio playback (barge-in / KillSwitch).
    pub async fn cancel_speech(&self) {
        if let Some(cancel) = self.active_cancel.lock().await.as_ref() {
            cancel.stop();
        }
        self.status.write().await.speaking = false;
    }

    /// Stops speech and terminates the managed TTS child worker if we spawned it.
    pub async fn shutdown(&self) {
        self.set_live_commentary_enabled(false);
        self.cancel_speech().await;
        let mut child_guard = self.tts_child.lock().await;
        if let Some(mut child) = child_guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        let mut st = self.status.write().await;
        st.tts_managed_pid = None;
        st.speaking = false;
    }

    /// Synthesizes Vietnamese speech via HTTP TTS, broadcasts real 50 Hz RMS lip-sync
    /// to `YUNA Live Stage`, and plays audio out loud on Windows WASAPI speakers.
    pub async fn speak_text(
        &self,
        raw_text: &str,
        pad: PadEmotionInput,
        source: &str,
    ) -> SpeakResult {
        self.speak_text_internal(raw_text, pad, source, true).await
    }

    pub async fn speak_text_internal(
        &self,
        raw_text: &str,
        pad: PadEmotionInput,
        source: &str,
        play_speakers: bool,
    ) -> SpeakResult {
        let cleaned = sanitize_vietnamese_reply(raw_text).trim().to_owned();
        if cleaned.is_empty() || self.mind.kill_switch().is_triggered() {
            return SpeakResult {
                spoken_text: cleaned,
                audio_played: false,
                tts_used: false,
                lip_sync_frames: 0,
                duration_ms: 0,
                error: None,
            };
        }

        let cancel = Arc::new(PlaybackCancel::default());
        {
            let mut active = self.active_cancel.lock().await;
            if let Some(prev) = active.replace(Arc::clone(&cancel)) {
                prev.stop();
            }
        }
        {
            let mut st = self.status.write().await;
            st.speaking = true;
            st.last_spoken_text = Some(cleaned.clone());
            st.last_spoken_at_ms = Some(now_unix_ms());
        }

        let tts_cfg = TtsClientConfig {
            backend: TtsBackend::VieNeuTts,
            base_url: self.tts_base_url.clone(),
            response_format: TtsAudioFormat::Wav,
            request_timeout: Duration::from_secs(14),
            ..TtsClientConfig::default()
        };

        let synth_res = match StreamingTtsClient::new(tts_cfg) {
            Ok(client) => client
                .synthesize_text_clauses(&cleaned, pad, Some(Arc::clone(&cancel)))
                .await
                .map_err(|e| e.to_string()),
            Err(e) => Err(e.to_string()),
        };

        match synth_res {
            Ok(clips) if !clips.is_empty() => {
                let mut total_frames = 0usize;
                let mut total_duration_ms = 0u64;
                let mut audio_played = false;
                let mut last_err: Option<String> = None;

                for clip in clips {
                    if cancel.stopped() || self.mind.kill_switch().is_triggered() {
                        break;
                    }
                    match decode_wav(&clip.audio) {
                        Ok(wav) => {
                            let processed = process_clause_pcm(
                                &wav.samples,
                                wav.sample_rate,
                                &AudioDspConfig::default(),
                            );
                            let frames = compute_lip_sync_envelope(&processed, wav.sample_rate, 20);
                            let dur_ms = (frames.len() as u64) * 20;
                            total_frames += frames.len();
                            total_duration_ms += dur_ms;

                            if !frames.is_empty() {
                                let _ = self.mind.publish_lip_sync(LipSyncBroadcast {
                                    frames,
                                    frame_ms: 20,
                                    duration_ms: dur_ms,
                                    source: source.to_owned(),
                                });
                            }

                            if play_speakers && !processed.is_empty() {
                                #[cfg(windows)]
                                {
                                    let pcm16: Vec<i16> = processed
                                        .iter()
                                        .map(|s| (s.clamp(-1.0, 1.0) * f32::from(i16::MAX)).round() as i16)
                                        .collect();
                                    let sr = wav.sample_rate;
                                    let cancel_clone = Arc::clone(&cancel);
                                    let play_res = tokio::task::spawn_blocking(move || {
                                        yuna_voice::winmm_output::play_pcm16(pcm16, sr, cancel_clone)
                                    })
                                    .await;
                                    match play_res {
                                        Ok(Ok(_)) => {
                                            audio_played = true;
                                        }
                                        Ok(Err(err)) => {
                                            last_err = Some(format!("WASAPI playback error: {err}"));
                                        }
                                        Err(err) => {
                                            last_err = Some(format!("WASAPI worker panicked: {err}"));
                                        }
                                    }
                                }
                                #[cfg(not(windows))]
                                {
                                    let _ = dur_ms;
                                }
                            }
                        }
                        Err(err) => {
                            last_err = Some(format!("TTS WAV decode failed: {err}"));
                        }
                    }
                }

                let mut st = self.status.write().await;
                st.speaking = false;
                st.tts_ready = true;
                st.last_error = last_err.clone();

                SpeakResult {
                    spoken_text: cleaned,
                    audio_played,
                    tts_used: true,
                    lip_sync_frames: total_frames,
                    duration_ms: total_duration_ms,
                    error: last_err,
                }
            }
            Ok(_) | Err(_) => {
                // Graceful fallback when TTS worker is offline: still drive visual Stage mouth
                // so the avatar never freezes silently, and report `tts_used = false` honestly.
                let err_msg = synth_res
                    .err()
                    .unwrap_or_else(|| "TTS returned empty audio".to_owned());
                let fallback = estimate_fallback_lip_sync(&cleaned, source);
                let frame_count = fallback.frames.len();
                let duration_ms = fallback.duration_ms;
                let _ = self.mind.publish_lip_sync(fallback);

                let mut st = self.status.write().await;
                st.speaking = false;
                st.tts_ready = false;
                st.last_error = Some(err_msg.clone());

                SpeakResult {
                    spoken_text: cleaned,
                    audio_played: false,
                    tts_used: false,
                    lip_sync_frames: frame_count,
                    duration_ms,
                    error: Some(err_msg),
                }
            }
        }
    }

    /// Spawns the background Live Stream Director loop consuming live osu! events & viewer chat.
    pub fn spawn_loop(self: Arc<Self>, shutdown: CancellationToken) -> tokio::task::JoinHandle<()> {
        tokio::spawn(async move {
            let Some(mut rx) = self.event_rx.lock().await.take() else {
                return;
            };
            let mut chat_tick = tokio::time::interval(Duration::from_millis(900));
            let mut last_gameplay_comment_at = Instant::now() - Duration::from_secs(30);
            let mut last_chat_reply_at = Instant::now() - Duration::from_secs(30);

            loop {
                tokio::select! {
                    _ = shutdown.cancelled() => {
                        self.shutdown().await;
                        break;
                    }
                    maybe_ev = rx.recv() => {
                        let Some(ev) = maybe_ev else { break };
                        if !self.is_live_commentary_enabled() || self.mind.kill_switch().is_triggered() {
                            continue;
                        }
                        let high_priority = matches!(
                            ev,
                            GameSummaryEvent::MapFinished { .. }
                                | GameSummaryEvent::MapFailed { .. }
                                | GameSummaryEvent::ClutchSave { .. }
                        );
                        if !high_priority && last_gameplay_comment_at.elapsed() < Duration::from_secs(6) {
                            continue;
                        }
                        last_gameplay_comment_at = Instant::now();
                        self.status.write().await.events_handled += 1;

                        let line = self.compose_game_commentary(&ev, high_priority).await;
                        let pad = pad_for_game_event(&ev);
                        let _ = self.speak_text(&line, pad, "stream_director_game").await;
                    }
                    _ = chat_tick.tick() => {
                        if self.mind.kill_switch().is_triggered() {
                            self.cancel_speech().await;
                            continue;
                        }
                        if !self.is_live_commentary_enabled() {
                            continue;
                        }
                        if last_chat_reply_at.elapsed() < Duration::from_secs(4) {
                            continue;
                        }
                        if let Some(chat_ev) = self.mind.pop_next_chat_event().await {
                            // During intense osu! focus mode, only speak immediately for Gifts / OperatorVoice;
                            // regular chat waits until SongSelect / Results breaks.
                            let in_focus = self.mind.snapshot().await.in_focus_mode;
                            if in_focus && !matches!(chat_ev.kind, ChatEventKind::Gift | ChatEventKind::OperatorVoice) {
                                continue;
                            }
                            last_chat_reply_at = Instant::now();
                            let reply = self.compose_chat_reply(&chat_ev).await;
                            let pad = if chat_ev.kind == ChatEventKind::Gift {
                                PadEmotionInput { pleasure: 0.85, arousal: 0.75, dominance: 0.2 }
                            } else {
                                PadEmotionInput { pleasure: 0.55, arousal: 0.35, dominance: 0.1 }
                            };
                            let _ = self.speak_text(&reply, pad, "stream_director_chat").await;
                            self.status.write().await.chat_replies_spoken += 1;
                        }
                    }
                }
            }
        })
    }

    async fn compose_game_commentary(&self, ev: &GameSummaryEvent, allow_acp: bool) -> String {
        if allow_acp
            && let Some(acp) = self.current_acp()
        {
            let prompt = format!(
                "Bạn là Yuna (VTuber Việt Nam năng động, tự nhiên, xưng em/mọi người) đang livestream chơi osu!lazer. \
                 Hãy nói đúng 1 câu tiếng Việt ngắn gọn (< 22 từ), tự nhiên không đọc ký hiệu kỹ thuật, phản ứng với sự kiện: {}",
                ev.format_for_brain()
            );
            if let Some(reply) = try_short_acp_reply(&acp, &prompt).await {
                return reply;
            }
        }
        default_vietnamese_game_line(ev)
    }

    async fn compose_chat_reply(&self, ev: &QueuedChatEvent) -> String {
        let user = if !ev.name.trim().is_empty() {
            ev.name.trim()
        } else if !ev.user.trim().is_empty() {
            ev.user.trim()
        } else {
            "bạn"
        };
        if let Some(acp) = self.current_acp() {
            let prompt = if ev.kind == ChatEventKind::Gift {
                format!(
                    "Bạn là Yuna đang livestream chơi osu!lazer. Khán giả '{user}' vừa tặng quà ({} x{}). \
                     Hãy cảm ơn ngắn gọn 1 câu tiếng Việt siêu dễ thương (< 20 từ).",
                    ev.text, ev.count
                )
            } else {
                format!(
                    "Bạn là Yuna đang livestream chơi osu!lazer. Khán giả '{user}' vừa bình luận: \"{}\". \
                     Hãy trả lời ngắn gọn 1 câu tiếng Việt tự nhiên (< 24 từ).",
                    ev.text
                )
            };
            if let Some(reply) = try_short_acp_reply(&acp, &prompt).await {
                return reply;
            }
        }
        if ev.kind == ChatEventKind::Gift {
            format!("Yaa cảm ơn {user} nhiều lắm luôn nha, tiếp thêm mana cho Yuna cày osu nè!")
        } else if ev.text.to_lowercase().contains("!req") {
            format!("Yuna thấy yêu cầu bài của {user} rồi nha, để mình cho vào hàng chờ chiến ngay!")
        } else {
            format!("Chào {user} nha, cảm ơn mọi người đang xem Yuna chơi osu nè!")
        }
    }
}

pub fn default_vietnamese_game_line(ev: &GameSummaryEvent) -> String {
    match ev {
        GameSummaryEvent::MapStarted { beatmap_title, .. } => {
            format!("Lên nhạc thôi mọi người ơi! Bài tiếp theo là {beatmap_title} nha!")
        }
        GameSummaryEvent::ComboMilestone { combo, .. } => {
            format!("Woa {combo} combo rồi nè, tay Yuna đang vào form quá trời luôn!")
        }
        GameSummaryEvent::MissEvent { prev_combo, .. } => {
            if *prev_combo >= 40 {
                format!("Á hụt mất chuỗi {prev_combo} combo rồi, tiếc quá đi, giữ bình tĩnh nào!")
            } else {
                "Úi suýt nữa trượt rồi, tập trung lại nè!".to_owned()
            }
        }
        GameSummaryEvent::ClutchSave { lowest_hp_pct, .. } => {
            format!(
                "Trời ơi máu còn có {:.0} phần trăm mà Yuna vẫn cứu kịp luôn á, tim đập thình thịch!",
                lowest_hp_pct
            )
        }
        GameSummaryEvent::MapFinished {
            beatmap_title,
            accuracy,
            max_combo,
            ..
        } => {
            if *accuracy > 0.1 {
                format!(
                    "Xong bài {beatmap_title} rồi nè! Độ chính xác {accuracy:.1} phần trăm, max {max_combo} combo, mọi người thấy sao?"
                )
            } else {
                format!("Hoàn thành bài {beatmap_title} rồi mọi người ơi! Quá đã tay luôn!")
            }
        }
        GameSummaryEvent::MapFailed {
            beatmap_title,
            progress_pct,
            ..
        } => {
            format!(
                "Huhu gãy bài {beatmap_title} ở {progress_pct:.0} phần trăm rồi, map này căng quá, để Yuna chọn bài khác phục thù nha!"
            )
        }
    }
}

fn pad_for_game_event(ev: &GameSummaryEvent) -> PadEmotionInput {
    match ev {
        GameSummaryEvent::MapStarted { .. } => PadEmotionInput {
            pleasure: 0.6,
            arousal: 0.55,
            dominance: 0.35,
        },
        GameSummaryEvent::ComboMilestone { .. } => PadEmotionInput {
            pleasure: 0.85,
            arousal: 0.78,
            dominance: 0.5,
        },
        GameSummaryEvent::MissEvent { .. } => PadEmotionInput {
            pleasure: -0.25,
            arousal: 0.65,
            dominance: -0.1,
        },
        GameSummaryEvent::ClutchSave { .. } => PadEmotionInput {
            pleasure: 0.8,
            arousal: 0.9,
            dominance: 0.4,
        },
        GameSummaryEvent::MapFinished { .. } => PadEmotionInput {
            pleasure: 0.75,
            arousal: 0.5,
            dominance: 0.4,
        },
        GameSummaryEvent::MapFailed { .. } => PadEmotionInput {
            pleasure: -0.35,
            arousal: 0.45,
            dominance: -0.2,
        },
    }
}

async fn try_short_acp_reply(acp: &Arc<AgyAcpProvider>, prompt: &str) -> Option<String> {
    if !acp.readiness().await {
        return None;
    }
    let req_id = format!("director-{}", now_unix_ms());
    let turn = Turn {
        text: prompt.to_owned(),
        session_id: "yuna_stream_director".to_owned(),
        message_id: req_id.clone(),
        request_id: req_id,
        conversation_id: "yuna_stream_director".to_owned(),
        persona_version: "v2".to_owned(),
        context: serde_json::Map::new(),
        history: Vec::new(),
        system_prompt_override: None,
    };
    let mut stream = acp.stream(turn);
    let mut out = String::new();
    let collect = async {
        while let Some(chunk) = stream.next().await {
            if let Ok(piece) = chunk {
                out.push_str(&piece);
                if out.len() > 260 {
                    break;
                }
            }
        }
    };
    let _ = tokio::time::timeout(Duration::from_secs(4), collect).await;
    let cleaned = sanitize_vietnamese_reply(&out).trim().to_owned();
    (!cleaned.is_empty()).then_some(cleaned)
}

fn estimate_fallback_lip_sync(text: &str, source: &str) -> LipSyncBroadcast {
    let words = text.split_whitespace().count().max(3);
    let duration_ms = ((words as u64) * 300).clamp(1_200, 9_000);
    let count = ((duration_ms / 20) as usize).max(12);
    let mut frames = Vec::with_capacity(count);
    for i in 0..count {
        let phase = (i as f32 * 0.36).sin().abs();
        let envelope = if i < 3 || i + 4 >= count { 0.2 } else { 0.85 };
        frames.push((0.12 + 0.68 * phase * envelope).clamp(0.0, 1.0));
    }
    LipSyncBroadcast {
        frames,
        frame_ms: 20,
        duration_ms,
        source: format!("{source}_fallback"),
    }
}

fn resolve_tts_script_path() -> Option<PathBuf> {
    if let Ok(explicit) = env::var("YUNA_TTS_SCRIPT") {
        let p = PathBuf::from(explicit.trim());
        if p.is_file() {
            return Some(p);
        }
    }
    let candidates = [
        PathBuf::from("scripts/yuna_tts_server.py"),
        PathBuf::from("D:/YUNA/scripts/yuna_tts_server.py"),
    ];
    candidates.into_iter().find(|p| p.is_file())
}

fn resolve_python_bin() -> String {
    if let Ok(explicit) = env::var("YUNA_PYTHON")
        && !explicit.trim().is_empty()
    {
        return explicit.trim().to_owned();
    }
    for candidate in [".venv/Scripts/python.exe", "D:/YUNA/.venv/Scripts/python.exe"] {
        if PathBuf::from(candidate).is_file() {
            return candidate.to_owned();
        }
    }
    "python".to_owned()
}

fn extract_port_from_url(url: &str) -> Option<u16> {
    let without_scheme = url
        .strip_prefix("http://")
        .or_else(|| url.strip_prefix("https://"))
        .unwrap_or(url);
    let host_port = without_scheme.split('/').next()?;
    let (_, port_str) = host_port.rsplit_once(':')?;
    port_str.parse::<u16>().ok()
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{Router, response::IntoResponse, routing::post};
    use yuna_agent::autonomy_dial::AutonomyLevel;
    use yuna_voice::audio_dsp::encode_pcm16_wav;

    #[test]
    fn formats_natural_vietnamese_commentary_for_real_game_events() {
        let start = default_vietnamese_game_line(&GameSummaryEvent::MapStarted {
            beatmap_title: "Harumachi Clover".to_owned(),
            timestamp_ms: 0,
        });
        assert!(start.contains("Harumachi Clover"));

        let finish = default_vietnamese_game_line(&GameSummaryEvent::MapFinished {
            beatmap_title: "Blue Zenith".to_owned(),
            score: 123_456,
            max_combo: 727,
            misses: 1,
            accuracy: 98.4,
            timestamp_ms: 180_000,
        });
        assert!(finish.contains("727"));
        assert!(finish.contains("98.4"));
    }

    #[tokio::test]
    async fn speak_text_decodes_real_wav_and_broadcasts_50hz_lip_sync_envelope() {
        // Build a synthetic 24 kHz 0.4s 440 Hz sine-wave WAV clip.
        let sr = 24_000u32;
        let samples: Vec<f32> = (0..(sr * 2 / 5))
            .map(|i| 0.5 * (2.0 * std::f32::consts::PI * 440.0 * (i as f32) / (sr as f32)).sin())
            .collect();
        let wav_bytes = encode_pcm16_wav(&samples, sr);

        let app = Router::new().route(
            "/v1/audio/speech",
            post(move || {
                let bytes = wav_bytes.clone();
                async move {
                    (
                        [(axum::http::header::CONTENT_TYPE, "audio/wav")],
                        bytes,
                    )
                        .into_response()
                }
            }),
        );

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let server = tokio::spawn(async move {
            let _ = axum::serve(listener, app).await;
        });

        let mind = Arc::new(MindHub::new(AutonomyLevel::L1));
        let mut lip_rx = mind.subscribe_lip_sync();
        let director = StreamDirector::with_tts_url(mind, format!("http://{addr}"));

        // Run with `play_speakers = false` so unit tests never make sound on test runners.
        let res = director
            .speak_text_internal("Xin chào mọi người nha!", PadEmotionInput::default(), "test", false)
            .await;
        assert!(res.tts_used, "expected mock HTTP TTS to succeed: {res:?}");
        assert!(res.lip_sync_frames >= 10, "expected 50Hz RMS frames: {res:?}");

        let broadcast = lip_rx.try_recv().expect("expected lip-sync broadcast on MindHub");
        assert_eq!(broadcast.frame_ms, 20);
        assert!(broadcast.frames.iter().any(|&v| v > 0.1));

        server.abort();
    }
}
