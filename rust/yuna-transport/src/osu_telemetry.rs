//! Async closed-loop `osu!lazer` telemetry hub:
//! - Primary: `tosu` WebSocket v2 (`ws://127.0.0.1:24050/websocket/v2`) delivering ±2ms audio clock,
//!   exact `.osu` MD5 checksum, real scene/pause/mods/combo/HP/misses/accuracy, and Bancho login status.
//! - Fallback: Pure-Rust Win32 GDI ROI visual scene detector (`osu_visual_sync`) whenever `tosu` is offline.

use std::{
    env,
    path::PathBuf,
    process::Stdio,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use futures_util::StreamExt;
use serde_json::Value;
use tokio_tungstenite::{connect_async, tungstenite::Message};
use tokio_util::sync::CancellationToken;
use yuna_world::game_engine::{
    osu_state::{
        OsuLiveTelemetrySnapshot, OsuScene, OsuTelemetrySource, SharedOsuTelemetry,
        Win32OsuWindowReader, parse_osu_playing_title, query_window_title,
    },
    osu_visual_sync::{classify_visual_scene, sample_window_visual_signature},
};

pub const DEFAULT_TOSU_WS_URL: &str = "ws://127.0.0.1:24050/websocket/v2";

/// Resolves the configured `tosu` WebSocket v2 endpoint (`YUNA_TOSU_WS_URL` or default loopback).
pub fn tosu_ws_url() -> String {
    env::var("YUNA_TOSU_WS_URL")
        .ok()
        .map(|s| s.trim().to_owned())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| DEFAULT_TOSU_WS_URL.to_owned())
}

/// Detects an installed `tosu.exe` binary if present on the machine.
pub fn detect_tosu_binary() -> Option<PathBuf> {
    if let Ok(explicit) = env::var("YUNA_TOSU_PATH") {
        let p = PathBuf::from(explicit.trim());
        if p.is_file() {
            return Some(p);
        }
    }
    let mut candidates = vec![
        PathBuf::from("tools/tosu/tosu.exe"),
        PathBuf::from("D:/YUNA/tools/tosu/tosu.exe"),
        PathBuf::from("D:/tools/tosu/tosu.exe"),
    ];
    if let Ok(local_app_data) = env::var("LOCALAPPDATA") {
        candidates.push(PathBuf::from(&local_app_data).join("tosu").join("tosu.exe"));
    }
    if let Ok(user_profile) = env::var("USERPROFILE") {
        candidates.push(PathBuf::from(&user_profile).join("tosu").join("tosu.exe"));
    }
    candidates.into_iter().find(|p| p.is_file())
}

/// Best-effort spawns `tosu.exe` quietly if installed and not already connected.
pub fn try_spawn_tosu_if_installed() -> Option<String> {
    let exe = detect_tosu_binary()?;
    let mut cmd = std::process::Command::new(&exe);
    if let Some(parent) = exe.parent() {
        cmd.current_dir(parent);
    }
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    match cmd.spawn() {
        Ok(_) => {
            tracing::info!(path = %exe.display(), "spawned tosu telemetry companion");
            Some(exe.display().to_string())
        }
        Err(err) => {
            tracing::warn!(path = %exe.display(), error = %err, "failed to spawn tosu");
            None
        }
    }
}

/// Spawns the background telemetry hub task updating `shared` until `shutdown` cancels.
pub fn spawn_osu_telemetry_monitor(
    shared: SharedOsuTelemetry,
    shutdown: CancellationToken,
) -> tokio::task::JoinHandle<()> {
    let ws_url = tosu_ws_url();
    tokio::spawn(async move {
        let mut visual_luma: Option<Vec<u8>> = None;
        let mut visual_scene = OsuScene::Unknown;
        let mut reconnect_delay = Duration::from_millis(500);

        loop {
            if shutdown.is_cancelled() {
                break;
            }

            // Attempt WebSocket connection to `tosu` v2 with short timeout so fallback stays responsive.
            let connect_res = tokio::select! {
                _ = shutdown.cancelled() => break,
                res = tokio::time::timeout(Duration::from_millis(900), connect_async(&ws_url)) => res,
            };

            match connect_res {
                Ok(Ok((mut ws_stream, _))) => {
                    tracing::info!(url = %ws_url, "connected to tosu WebSocket v2 telemetry");
                    reconnect_delay = Duration::from_millis(500);

                    let mut last_audio_ms: Option<i64> = None;
                    let mut stale_audio_since = Instant::now();
                    let mut stale_audio_frames = 0u32;

                    loop {
                        let next_msg = tokio::select! {
                            _ = shutdown.cancelled() => {
                                shared.mark_disconnected(OsuTelemetrySource::TosuWebsocket);
                                return;
                            }
                            msg = ws_stream.next() => msg,
                        };
                        match next_msg {
                            Some(Ok(Message::Text(txt))) => {
                                if let Some(mut snap) = parse_tosu_v2_message(&txt) {
                                    // Detect implicit osu!lazer pause when `scene == Playing` and
                                    // `beatmap.time.live` freezes for >= 450ms mid-song.
                                    if snap.scene == OsuScene::Playing && !snap.paused {
                                        if last_audio_ms == Some(snap.audio_time_ms)
                                            && snap.audio_time_ms > snap.first_object_ms - 500
                                        {
                                            stale_audio_frames = stale_audio_frames.saturating_add(1);
                                            if stale_audio_frames >= 5
                                                && stale_audio_since.elapsed()
                                                    >= Duration::from_millis(450)
                                            {
                                                snap.paused = true;
                                            }
                                        } else {
                                            last_audio_ms = Some(snap.audio_time_ms);
                                            stale_audio_since = Instant::now();
                                            stale_audio_frames = 0;
                                        }
                                    } else {
                                        last_audio_ms = Some(snap.audio_time_ms);
                                        stale_audio_since = Instant::now();
                                        stale_audio_frames = 0;
                                    }
                                    shared.update(snap);
                                }
                            }
                            Some(Ok(Message::Ping(_))) | Some(Ok(Message::Pong(_))) => {}
                            Some(Ok(Message::Close(_))) | Some(Err(_)) | None => {
                                tracing::warn!("tosu WebSocket v2 disconnected; falling back to visual monitor");
                                shared.mark_disconnected(OsuTelemetrySource::TosuWebsocket);
                                break;
                            }
                            _ => {}
                        }
                    }
                }
                _ => {
                    // `tosu` offline: run lightweight visual fallback probe while waiting to retry.
                    let prev_luma = visual_luma.take();
                    let prev_scene = visual_scene;
                    let probed = tokio::task::spawn_blocking(move || {
                        let win = Win32OsuWindowReader::new().query_window();
                        if !win.valid || win.minimized {
                            return None;
                        }
                        let playing_title = query_window_title(win.hwnd)
                            .and_then(|t| parse_osu_playing_title(&t));
                        let sampled =
                            sample_window_visual_signature(win.viewport, prev_luma.as_deref());
                        match (sampled, playing_title) {
                            (Some((sig, next_luma)), Some((artist, title, version))) => {
                                let vis_scene = classify_visual_scene(&sig, prev_scene);
                                let scene = if matches!(vis_scene, OsuScene::Fail | OsuScene::Results)
                                {
                                    vis_scene
                                } else {
                                    OsuScene::Playing
                                };
                                Some((scene, Some(next_luma), artist, title, version))
                            }
                            (Some((sig, next_luma)), None) => {
                                let scene = classify_visual_scene(&sig, prev_scene);
                                Some((
                                    scene,
                                    Some(next_luma),
                                    String::new(),
                                    String::new(),
                                    String::new(),
                                ))
                            }
                            (None, Some((artist, title, version))) => {
                                Some((OsuScene::Playing, None, artist, title, version))
                            }
                            (None, None) => None,
                        }
                    })
                    .await
                    .ok()
                    .flatten();

                    if let Some((
                        scene,
                        next_luma,
                        beatmap_artist,
                        beatmap_title,
                        beatmap_version,
                    )) = probed
                    {
                        visual_scene = scene;
                        if let Some(luma) = next_luma {
                            visual_luma = Some(luma);
                        }
                        shared.update(OsuLiveTelemetrySnapshot {
                            source: OsuTelemetrySource::VisualFallback,
                            connected: true,
                            scene,
                            beatmap_artist,
                            beatmap_title,
                            beatmap_version,
                            updated_at_epoch_ms: now_unix_ms(),
                            ..OsuLiveTelemetrySnapshot::default()
                        });
                    } else {
                        shared.mark_disconnected(OsuTelemetrySource::VisualFallback);
                    }

                    tokio::select! {
                        _ = shutdown.cancelled() => break,
                        _ = tokio::time::sleep(reconnect_delay) => {}
                    }
                    reconnect_delay = (reconnect_delay + Duration::from_millis(250))
                        .min(Duration::from_millis(1_500));
                }
            }
        }
    })
}

/// Parses a `tosu` `/websocket/v2` JSON frame into an [`OsuLiveTelemetrySnapshot`].
pub fn parse_tosu_v2_message(raw: &str) -> Option<OsuLiveTelemetrySnapshot> {
    let v: Value = serde_json::from_str(raw).ok()?;
    if !v.is_object() {
        return None;
    }

    let state_num = v
        .pointer("/state/number")
        .and_then(Value::as_i64)
        .unwrap_or(-1);
    let state_name = v
        .pointer("/state/name")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_ascii_lowercase();

    let mut scene = match state_num {
        0 => OsuScene::Menu,
        2 => OsuScene::Playing,
        4 | 5 | 11 | 12 | 13 => OsuScene::SongSelect,
        7 | 14 => OsuScene::Results,
        _ => match state_name.as_str() {
            "menu" => OsuScene::Menu,
            "play" | "playing" => OsuScene::Playing,
            "selectplay" | "select_play" | "songselect" | "edit" => OsuScene::SongSelect,
            "resultscreen" | "results" | "resultmulti" => OsuScene::Results,
            "fail" | "failed" => OsuScene::Fail,
            _ => OsuScene::Unknown,
        },
    };

    let play_failed = v
        .pointer("/play/failed")
        .and_then(Value::as_bool)
        .unwrap_or(false)
        || state_name.contains("fail");

    let hp_raw = v
        .pointer("/play/healthBar/normal")
        .and_then(Value::as_f64)
        .or_else(|| v.pointer("/play/healthBar/smooth").and_then(Value::as_f64))
        .unwrap_or(100.0);
    let hp_pct = if hp_raw > 100.0 {
        (hp_raw / 2.0).clamp(0.0, 100.0) as f32
    } else {
        hp_raw.clamp(0.0, 100.0) as f32
    };

    if scene == OsuScene::Playing && play_failed {
        scene = OsuScene::Fail;
    }

    let paused = v
        .pointer("/play/paused")
        .and_then(Value::as_bool)
        .unwrap_or(false)
        || state_name == "paused";

    let audio_time_ms = v
        .pointer("/beatmap/time/live")
        .and_then(Value::as_f64)
        .map(|ms| ms.round() as i64)
        .unwrap_or(0);
    let first_object_ms = v
        .pointer("/beatmap/time/firstObject")
        .and_then(Value::as_i64)
        .unwrap_or(0);
    let full_duration_ms = v
        .pointer("/beatmap/time/lastObject")
        .and_then(Value::as_i64)
        .or_else(|| v.pointer("/beatmap/time/mp3Length").and_then(Value::as_i64))
        .unwrap_or(0);

    let beatmap_md5 = v
        .pointer("/beatmap/checksum")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_owned();
    let beatmap_id = v.pointer("/beatmap/id").and_then(Value::as_i64).unwrap_or(0);
    let beatmapset_id = v
        .pointer("/beatmap/set")
        .and_then(Value::as_i64)
        .unwrap_or(0);
    let beatmap_title = v
        .pointer("/beatmap/title")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_owned();
    let beatmap_artist = v
        .pointer("/beatmap/artist")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_owned();
    let beatmap_version = v
        .pointer("/beatmap/version")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_owned();

    let mods_name = v
        .pointer("/play/mods/name")
        .and_then(Value::as_str)
        .or_else(|| v.pointer("/resultsScreen/mods/name").and_then(Value::as_str))
        .unwrap_or("")
        .trim()
        .to_owned();
    let mods_bitmask = v
        .pointer("/play/mods/number")
        .and_then(Value::as_u64)
        .or_else(|| v.pointer("/resultsScreen/mods/number").and_then(Value::as_u64))
        .unwrap_or(0) as u32;

    let (combo, max_combo, hits_300, hits_100, hits_50, misses, score, accuracy_pct) =
        if scene == OsuScene::Results && v.pointer("/resultsScreen/score").is_some() {
            (
                v.pointer("/resultsScreen/maxCombo")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/maxCombo")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/hits/300")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/hits/100")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/hits/50")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/hits/0")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/resultsScreen/score")
                    .and_then(Value::as_u64)
                    .unwrap_or(0),
                v.pointer("/resultsScreen/accuracy")
                    .and_then(Value::as_f64)
                    .unwrap_or(0.0) as f32,
            )
        } else {
            (
                v.pointer("/play/combo/current")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/combo/max")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/hits/300")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/hits/100")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/hits/50")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/hits/0")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as u32,
                v.pointer("/play/score")
                    .and_then(Value::as_u64)
                    .unwrap_or(0),
                v.pointer("/play/accuracy")
                    .and_then(Value::as_f64)
                    .unwrap_or(100.0) as f32,
            )
        };

    // Detect Bancho online login conservatively so Guest / Offline always passes while online accounts are blocked.
    let profile_id = v.pointer("/profile/id").and_then(Value::as_i64).unwrap_or(0);
    let profile_name = v
        .pointer("/profile/name")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_owned();
    let bancho_status_name = v
        .pointer("/profile/banchoStatus/name")
        .and_then(Value::as_str)
        .or_else(|| v.pointer("/profile/userStatus/name").and_then(Value::as_str))
        .unwrap_or("")
        .to_ascii_lowercase();
    let explicitly_offline = bancho_status_name.contains("offline")
        || bancho_status_name.contains("disconnect")
        || bancho_status_name == "unknown";
    let guest_like_name = profile_name.is_empty()
        || profile_name.eq_ignore_ascii_case("guest")
        || profile_name.eq_ignore_ascii_case("offline")
        || profile_name.eq_ignore_ascii_case("player");
    let bancho_logged_in = !explicitly_offline && (profile_id > 0 || !guest_like_name);

    Some(OsuLiveTelemetrySnapshot {
        source: OsuTelemetrySource::TosuWebsocket,
        connected: true,
        scene,
        paused,
        audio_time_ms,
        first_object_ms,
        full_duration_ms,
        updated_at_epoch_ms: now_unix_ms(),
        mods_name,
        mods_bitmask,
        beatmap_md5,
        beatmap_id,
        beatmapset_id,
        beatmap_title,
        beatmap_artist,
        beatmap_version,
        combo,
        max_combo,
        hits_300,
        hits_100,
        hits_50,
        misses,
        score,
        accuracy_pct,
        hp_pct,
        bancho_logged_in,
        profile_name,
    })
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

    #[test]
    fn parses_tosu_v2_playing_guest_payload_accurately() {
        let sample = r#"{
            "state": { "number": 2, "name": "play" },
            "beatmap": {
                "checksum": "a1b2c3d4e5f60708090a0b0c0d0e0f10",
                "id": 123456,
                "set": 65432,
                "title": "Harumachi Clover",
                "artist": "Will Stetson",
                "version": "Oh no!",
                "time": { "live": 14820, "firstObject": 1200, "lastObject": 36500 }
            },
            "play": {
                "mods": { "number": 80, "name": "HRDT" },
                "combo": { "current": 84, "max": 84 },
                "hits": { "300": 72, "100": 4, "50": 0, "0": 1 },
                "score": 412900,
                "accuracy": 96.42,
                "healthBar": { "normal": 82.5, "smooth": 84.0 }
            },
            "profile": {
                "id": 0,
                "name": "Guest",
                "banchoStatus": { "number": 0, "name": "offline" }
            }
        }"#;

        let snap = parse_tosu_v2_message(sample).expect("parse tosu payload");
        assert_eq!(snap.source, OsuTelemetrySource::TosuWebsocket);
        assert!(snap.connected);
        assert_eq!(snap.scene, OsuScene::Playing);
        assert!(!snap.paused);
        assert_eq!(snap.audio_time_ms, 14820);
        let decimal = parse_tosu_v2_message(&sample.replace("14820", "-354.75")).unwrap();
        assert_eq!(decimal.audio_time_ms, -355);
        assert_eq!(snap.beatmap_md5, "a1b2c3d4e5f60708090a0b0c0d0e0f10");
        assert_eq!(snap.mods_name, "HRDT");
        assert_eq!(snap.mods_bitmask, 80);
        assert_eq!(snap.combo, 84);
        assert_eq!(snap.hits_300, 72);
        assert_eq!(snap.misses, 1);
        assert!((snap.hp_pct - 82.5).abs() < 0.1);
        assert!(!snap.bancho_logged_in);
    }

    #[test]
    fn detects_logged_in_bancho_user_and_results_screen() {
        let online_results = r#"{
            "state": { "number": 7, "name": "resultScreen" },
            "beatmap": {
                "checksum": "deadbeef",
                "title": "Blue Zenith",
                "version": "FOUR DIMENSIONS",
                "time": { "live": 240000, "firstObject": 1000, "lastObject": 240000 }
            },
            "resultsScreen": {
                "score": 98765432,
                "maxCombo": 2345,
                "accuracy": 99.12,
                "hits": { "300": 1800, "100": 12, "50": 0, "0": 1 },
                "mods": { "number": 16, "name": "HR" }
            },
            "profile": {
                "id": 9912345,
                "name": "RealBanchoPlayer",
                "banchoStatus": { "number": 2, "name": "playing" }
            }
        }"#;

        let snap = parse_tosu_v2_message(online_results).expect("parse online results");
        assert_eq!(snap.scene, OsuScene::Results);
        assert_eq!(snap.score, 98_765_432);
        assert_eq!(snap.max_combo, 2345);
        assert_eq!(snap.misses, 1);
        assert!(snap.bancho_logged_in);
    }
}
