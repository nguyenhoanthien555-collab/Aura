use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::game_engine::{
    osu_actuator::{
        OsuNavKey, Win32OsuActuator, is_f9_pressed, is_global_kill_hotkey_pressed,
    },
    osu_input::KillSwitch,
    osu_library::{OsuCatalogEntry, same_map_field},
    osu_state::{
        OsuLiveTelemetrySnapshot, OsuScene, OsuTelemetrySource, SharedOsuTelemetry,
        Win32OsuWindowReader, is_bound_window_focused, parse_osu_playing_title,
        query_window_title,
    },
    osu_visual_sync::{
        classify_visual_scene, detect_song_start_transition, sample_window_visual_signature,
    },
};

/// Outcome returned by [`navigate_and_start_beatmap`] before handing off to the 500 Hz player.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuNavigationResult {
    pub started: bool,
    pub verified_by_tosu: bool,
    pub matched_md5: Option<String>,
    pub scene_at_exit: OsuScene,
    pub fallback_start_song_ms: i64,
    pub detail: String,
}

/// Checks whether the currently highlighted beatmap in `tosu` telemetry matches `entry`
/// by exact `.osu` MD5 checksum first, falling back to normalized title + difficulty version.
pub fn telemetry_matches_entry(
    snap: &OsuLiveTelemetrySnapshot,
    entry: &OsuCatalogEntry,
) -> bool {
    if !snap.connected || snap.source != OsuTelemetrySource::TosuWebsocket {
        return false;
    }
    if let Some(hash) = entry.md5.as_deref()
        && !snap.beatmap_md5.trim().is_empty()
    {
        return hash.eq_ignore_ascii_case(snap.beatmap_md5.trim());
    }
    same_map_field(&snap.beatmap_title, &entry.title)
        && same_map_field(&snap.beatmap_version, &entry.version)
        && (snap.beatmap_artist.is_empty() || same_map_field(&snap.beatmap_artist, &entry.artist))
}

/// Existing title-transition calibration shared by navigation and manual takeover.
pub const TITLE_LEAD_IN_MS: i64 = 1_450;

/// Navigates `osu!lazer` cleanly from Main Menu / Results / Fail / Song Select to `entry`,
/// disambiguates difficulty using `tosu` telemetry when available, presses Enter, and waits
/// for the actual gameplay transition before returning.
pub fn navigate_and_start_beatmap(
    entry: &OsuCatalogEntry,
    telemetry: Option<&SharedOsuTelemetry>,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<OsuNavigationResult, String> {
    check_nav_abort(stop_flag, kill_switch, telemetry)?;

    let reader = Win32OsuWindowReader::new();
    let mut window = reader.query_window();
    if !window.valid || window.hwnd == 0 || window.pid == 0 {
        return Err("osu!lazer window not found; please open osu!lazer first".to_owned());
    }
    if window.elevated_mismatch {
        return Err(
            "osu!lazer is elevated (Administrator); restart osu!lazer normally so Yuna can control it"
                .to_owned(),
        );
    }

    if !window.is_ready_for_input() {
        let _ = Win32OsuWindowReader::restore_and_focus_window(window.hwnd);
        for _ in 0..12 {
            check_nav_abort(stop_flag, kill_switch, telemetry)?;
            std::thread::sleep(Duration::from_millis(120));
            window = reader.query_window();
            if window.is_ready_for_input() {
                break;
            }
        }
    }
    if !window.is_ready_for_input() {
        return Err("osu!lazer window could not be focused for navigation".to_owned());
    }

    let bound_hwnd = window.hwnd;
    let viewport = window.viewport;
    let mut actuator = Win32OsuActuator::new();
    actuator
        .bind_viewport(viewport)
        .map_err(|e| format!("failed to bind viewport for osu! navigation: {e}"))?;

    let mut visual_luma: Option<Vec<u8>> = None;
    let mut current_scene = resolve_scene(telemetry, viewport, OsuScene::Unknown, &mut visual_luma);

    // If already playing this exact map, return immediately (Auto-Takeover).
    if current_scene == OsuScene::Playing
        && telemetry.is_some_and(|t| telemetry_matches_entry(&t.current(), entry))
    {
        let snap = telemetry.map(SharedOsuTelemetry::current).unwrap_or_default();
        return Ok(OsuNavigationResult {
            started: true,
            verified_by_tosu: true,
            matched_md5: (!snap.beatmap_md5.is_empty()).then_some(snap.beatmap_md5),
            scene_at_exit: OsuScene::Playing,
            fallback_start_song_ms: snap.audio_time_ms,
            detail: "already playing target beatmap (seamless takeover)".to_owned(),
        });
    }

    // Step 1 & 2: Ensure we cleanly reach Solo SongSelect (dismissing Results/Fail/LoginOverlay).
    for attempt in 0..3 {
        if current_scene == OsuScene::SongSelect {
            break;
        }
        // Exit Results / Fail / Paused / active Playing back to SongSelect or Menu.
        if matches!(
            current_scene,
            OsuScene::Results | OsuScene::Fail | OsuScene::Paused | OsuScene::Playing
        ) {
            for _ in 0..3 {
                ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
                let _ = actuator.send_nav_key(OsuNavKey::Escape);
                sleep_checked(550, bound_hwnd, stop_flag, kill_switch, telemetry)?;
                current_scene = resolve_scene(telemetry, viewport, current_scene, &mut visual_luma);
                if matches!(current_scene, OsuScene::SongSelect | OsuScene::Menu) {
                    break;
                }
            }
        }
        if current_scene == OsuScene::SongSelect {
            break;
        }

        // From Main Menu / Splash / LoginOverlay -> dismiss overlay -> P -> P (Play -> Solo).
        if matches!(current_scene, OsuScene::Menu | OsuScene::Unknown) {
            ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
            let cx = viewport.0 + viewport.2 / 2;
            let cy = viewport.1 + viewport.3 / 2;
            if attempt == 0 {
                // Click playfield center once to dismiss intro splash / wake Main Menu logo.
                let _ = actuator.click_at(cx, cy);
                sleep_checked(800, bound_hwnd, stop_flag, kill_switch, telemetry)?;
            }
            // Press P once to expand the Main Menu strip (this may pop open ACCOUNT LoginOverlay offline).
            let _ = actuator.send_nav_key(OsuNavKey::KeyP);
            sleep_checked(750, bound_hwnd, stop_flag, kill_switch, telemetry)?;
            // Click neutral empty top-left area (15%, 30%) to cleanly close ACCOUNT LoginOverlay if open.
            let dismiss_x = viewport.0 + (viewport.2 as f64 * 0.15).round() as i32;
            let dismiss_y = viewport.1 + (viewport.3 as f64 * 0.30).round() as i32;
            let _ = actuator.click_at(dismiss_x, dismiss_y);
            sleep_checked(500, bound_hwnd, stop_flag, kill_switch, telemetry)?;

            current_scene = resolve_scene(telemetry, viewport, current_scene, &mut visual_luma);
            if current_scene == OsuScene::SongSelect {
                break;
            }

            // Now press P -> P (Play -> Solo Song Select) with LoginOverlay cleanly dismissed.
            let _ = actuator.send_nav_key(OsuNavKey::KeyP);
            sleep_checked(520, bound_hwnd, stop_flag, kill_switch, telemetry)?;
            let _ = actuator.send_nav_key(OsuNavKey::KeyP);
            // Wait up to 2.6s for SongSelect to open.
            let wait_deadline = Instant::now() + Duration::from_millis(2_600);
            while Instant::now() < wait_deadline {
                sleep_checked(140, bound_hwnd, stop_flag, kill_switch, telemetry)?;
                current_scene = resolve_scene(telemetry, viewport, current_scene, &mut visual_luma);
                if current_scene == OsuScene::SongSelect {
                    break;
                }
            }
        }
    }

    if current_scene != OsuScene::SongSelect {
        return Err(format!(
            "không thể vào màn hình Song Select trong osu!lazer (scene hiện tại: {:?}) — đã dừng an toàn, không bấm mù trên Menu",
            current_scene
        ));
    }

    // Step 3: Search beatmap in osu!lazer Song Select with disambiguation.
    let full_query = entry.lazer_search_query();
    let title_only = entry.title.trim().to_owned();
    let mut queries = vec![full_query.clone()];
    if !title_only.is_empty() && title_only != full_query {
        queries.push(title_only);
    }

    let tosu_connected = telemetry.is_some_and(|t| {
        let s = t.current();
        s.connected && s.source == OsuTelemetrySource::TosuWebsocket
    });

    let mut matched = false;
    for query in &queries {
        ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
        // Click directly inside the Song Select `search...` box (72%, 9.5%) so focus is guaranteed
        // regardless of SongSelectTextSearchStartsActive, then replace text via Ctrl+A + Backspace.
        let search_x = viewport.0 + (viewport.2 as f64 * 0.72).round() as i32;
        let search_y = viewport.1 + (viewport.3 as f64 * 0.095).round() as i32;
        let _ = actuator.click_at(search_x, search_y);
        sleep_checked(140, bound_hwnd, stop_flag, kill_switch, telemetry)?;
        actuator
            .send_search_text(query)
            .map_err(|e| format!("failed to type osu!lazer search query: {e}"))?;
        sleep_checked(850, bound_hwnd, stop_flag, kill_switch, telemetry)?;

        if !tosu_connected {
            matched = true;
            break;
        }

        if let Some(telem) = telemetry {
            if telemetry_matches_entry(&telem.current(), entry) {
                matched = true;
                break;
            }
            // Step down up to 8 carousel rows to locate exact difficulty version / MD5.
            for _ in 0..8 {
                ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
                let _ = actuator.send_nav_key(OsuNavKey::ArrowDown);
                sleep_checked(190, bound_hwnd, stop_flag, kill_switch, telemetry)?;
                if telemetry_matches_entry(&telem.current(), entry) {
                    matched = true;
                    break;
                }
            }
            if matched {
                break;
            }
        }
    }

    if tosu_connected && !matched {
        return Err("Không tìm thấy đúng độ khó trong osu!lazer, đã dừng trước khi bấm Enter.".into());
    }

    // Capture baseline visual frame right before pressing Enter for fallback transition detection.
    let pre_enter_sig =
        sample_window_visual_signature(viewport, visual_luma.as_deref()).map(|(sig, luma)| {
            visual_luma = Some(luma);
            sig
        });

    // Step 4: Press Enter to start the selected beatmap!
    ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
    actuator
        .send_nav_key(OsuNavKey::Enter)
        .map_err(|e| format!("failed to press Enter to start map: {e}"))?;

    // Step 5: Wait for real gameplay transition.
    if tosu_connected {
        let start_deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < start_deadline {
            sleep_checked(45, bound_hwnd, stop_flag, kill_switch, telemetry)?;
            if let Some(telem) = telemetry {
                let snap = telem.current();
                if snap.scene == OsuScene::Playing {
                    if !telemetry_matches_entry(&snap, entry) {
                        return Err("Beatmap đang chạy khác bản đã chọn.".into());
                    }
                    let md5 = (!snap.beatmap_md5.trim().is_empty())
                        .then_some(snap.beatmap_md5.clone());
                    return Ok(OsuNavigationResult {
                        started: true,
                        verified_by_tosu: true,
                        matched_md5: md5,
                        scene_at_exit: OsuScene::Playing,
                        fallback_start_song_ms: snap.audio_time_ms,
                        detail: format!("verified start via tosu: {} [{}]",
                            snap.beatmap_title, snap.beatmap_version),
                    });
                }
            }
        }
        return Err(
            "pressed Enter in osu!lazer but did not observe Playing scene via tosu within 10s"
                .to_owned(),
        );
    }

    // Pure-Rust visual + window-title fallback wait: verify real SongSelect -> Playing transition (max 6.0s).
    let fallback_deadline = Instant::now() + Duration::from_millis(6_000);
    while Instant::now() < fallback_deadline {
        sleep_checked(60, bound_hwnd, stop_flag, kill_switch, telemetry)?;
        let playing = query_window_title(bound_hwnd).and_then(|t| parse_osu_playing_title(&t));
        if let Some((_, title, version)) = &playing
            && (!same_map_field(title, &entry.title) || !same_map_field(version, &entry.version))
        {
            return Err(format!("Sai beatmap khi bắt đầu: {title} [{version}]"));
        }
        let title_playing = playing.is_some();
        if let Some((curr_sig, next_luma)) =
            sample_window_visual_signature(viewport, visual_luma.as_deref())
        {
            visual_luma = Some(next_luma);
            let transitioned = pre_enter_sig
                .as_ref()
                .is_some_and(|pre| detect_song_start_transition(pre, &curr_sig));
            if title_playing
                || transitioned
                || classify_visual_scene(&curr_sig, OsuScene::SongSelect) == OsuScene::Playing
            {
                return Ok(OsuNavigationResult {
                    started: true,
                    verified_by_tosu: false,
                    matched_md5: entry.md5.clone(),
                    scene_at_exit: OsuScene::Playing,
                    // Empirically calibrated on osu!lazer: window title switches to
                    // "osu! - Artist - Title [Diff]" ~1.45s before song_ms=0 (vs ~1.10s for visual fade).
                    fallback_start_song_ms: if title_playing { -TITLE_LEAD_IN_MS } else { -1_100 },
                    detail: if title_playing {
                        "detected SongSelect -> Playing transition via osu!lazer window title"
                            .to_owned()
                    } else {
                        "detected SongSelect -> Playing transition via visual fallback".to_owned()
                    },
                });
            }
        } else if title_playing {
            return Ok(OsuNavigationResult {
                started: true,
                verified_by_tosu: false,
                matched_md5: entry.md5.clone(),
                scene_at_exit: OsuScene::Playing,
                fallback_start_song_ms: -TITLE_LEAD_IN_MS,
                detail: "detected SongSelect -> Playing transition via osu!lazer window title"
                    .to_owned(),
            });
        }
    }

    Err(
        "đã nhấn Enter trên Song Select nhưng osu!lazer chưa chuyển vào màn chơi (Playing) trong 6 giây — đã dừng an toàn"
            .to_owned(),
    )
}

/// Sends clean `Escape` navigation after Results/Fail so the next Auto-DJ song starts from Song Select.
pub fn return_to_song_select(
    telemetry: Option<&SharedOsuTelemetry>,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<(), String> {
    check_nav_abort(stop_flag, kill_switch, telemetry)?;
    let reader = Win32OsuWindowReader::new();
    let window = reader.query_window();
    if !window.is_ready_for_input() {
        return Ok(());
    }
    let mut actuator = Win32OsuActuator::new();
    actuator
        .bind_viewport(window.viewport)
        .map_err(|e| format!("failed to bind viewport for return_to_song_select: {e}"))?;
    let mut visual_luma = None;
    for _ in 0..3 {
        let scene = resolve_scene(telemetry, window.viewport, OsuScene::Results, &mut visual_luma);
        if scene == OsuScene::SongSelect {
            break;
        }
        ensure_focused_and_safe(window.hwnd, stop_flag, kill_switch, telemetry)?;
        let _ = actuator.send_nav_key(OsuNavKey::Escape);
        sleep_checked(550, window.hwnd, stop_flag, kill_switch, telemetry)?;
    }
    Ok(())
}

fn resolve_scene(
    telemetry: Option<&SharedOsuTelemetry>,
    viewport: (i32, i32, i32, i32),
    prev_scene: OsuScene,
    prev_luma: &mut Option<Vec<u8>>,
) -> OsuScene {
    if let Some(telem) = telemetry {
        let snap = telem.current();
        if snap.connected && snap.source == OsuTelemetrySource::TosuWebsocket {
            return snap.scene;
        }
    }
    if let Some((sig, luma)) = sample_window_visual_signature(viewport, prev_luma.as_deref()) {
        *prev_luma = Some(luma);
        return classify_visual_scene(&sig, prev_scene);
    }
    prev_scene
}

fn check_nav_abort(
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
    telemetry: Option<&SharedOsuTelemetry>,
) -> Result<(), String> {
    if stop_flag.load(Ordering::SeqCst) {
        return Err("navigation aborted: stop flag is set".to_owned());
    }
    if kill_switch.is_triggered() {
        return Err("navigation aborted: kill switch active".to_owned());
    }
    if is_f9_pressed() || is_global_kill_hotkey_pressed() {
        return Err("navigation aborted: emergency stop hotkey pressed".to_owned());
    }
    if let Some(telem) = telemetry {
        let snap = telem.current();
        if snap.connected && snap.bancho_logged_in {
            return Err(
                "navigation blocked: Bancho online account detected; switch to Guest / Offline"
                    .to_owned(),
            );
        }
    }
    Ok(())
}

fn ensure_focused_and_safe(
    bound_hwnd: u64,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
    telemetry: Option<&SharedOsuTelemetry>,
) -> Result<(), String> {
    check_nav_abort(stop_flag, kill_switch, telemetry)?;
    if !is_bound_window_focused(bound_hwnd) {
        return Err("navigation aborted: osu!lazer window lost focus".to_owned());
    }
    Ok(())
}

fn sleep_checked(
    total_ms: u64,
    bound_hwnd: u64,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
    telemetry: Option<&SharedOsuTelemetry>,
) -> Result<(), String> {
    let deadline = Instant::now() + Duration::from_millis(total_ms);
    while Instant::now() < deadline {
        ensure_focused_and_safe(bound_hwnd, stop_flag, kill_switch, telemetry)?;
        let remain = deadline.saturating_duration_since(Instant::now());
        std::thread::sleep(remain.min(Duration::from_millis(25)));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game_engine::osu_library::OsuCatalogSource;

    fn sample_entry() -> OsuCatalogEntry {
        OsuCatalogEntry {
            id: "local:test".to_owned(),
            title: "Freedom Dive".to_owned(),
            artist: "xi".to_owned(),
            version: "Four Dimensions".to_owned(),
            creator: "Nakagawa-Kanon".to_owned(),
            source: OsuCatalogSource::LocalFile,
            path: Some("freedom.osu".to_owned()),
            beatmapset_id: None,
            download_url: None,
            md5: Some("abcdef0123456789abcdef0123456789".to_owned()),
            cs: 4.0,
            ar: 9.0,
            od: 8.0,
            hp: 6.0,
            duration_ms: 260_000,
            total_objects: 2000,
            circles: 1600,
            sliders: 398,
            spinners: 2,
            star_rating: Some(7.6),
            tags: vec![],
        }
    }

    #[test]
    fn telemetry_matches_entry_by_exact_md5_or_title_and_version() {
        let entry = sample_entry();

        let md5_snap = OsuLiveTelemetrySnapshot {
            source: OsuTelemetrySource::TosuWebsocket,
            connected: true,
            beatmap_md5: "ABCDEF0123456789ABCDEF0123456789".to_owned(),
            beatmap_title: "Different Unicode Title".to_owned(),
            beatmap_version: "Other".to_owned(),
            ..Default::default()
        };
        assert!(telemetry_matches_entry(&md5_snap, &entry));

        let tv_snap = OsuLiveTelemetrySnapshot {
            source: OsuTelemetrySource::TosuWebsocket,
            connected: true,
            beatmap_md5: String::new(),
            beatmap_title: "FREEDOM DiVE".to_owned(),
            beatmap_version: "FOUR DIMENSIONS".to_owned(),
            ..Default::default()
        };
        assert!(telemetry_matches_entry(&tv_snap, &entry));
        assert!(!telemetry_matches_entry(&OsuLiveTelemetrySnapshot {
            beatmap_md5: "different-checksum".into(), ..tv_snap.clone()
        }, &entry));
        assert!(!telemetry_matches_entry(&OsuLiveTelemetrySnapshot {
            beatmap_version: "DIMENSIONS".into(), ..tv_snap
        }, &entry));

        let wrong_diff = OsuLiveTelemetrySnapshot {
            source: OsuTelemetrySource::TosuWebsocket,
            connected: true,
            beatmap_md5: "00000000000000000000000000000000".to_owned(),
            beatmap_title: "FREEDOM DiVE".to_owned(),
            beatmap_version: "Another".to_owned(),
            ..Default::default()
        };
        assert!(!telemetry_matches_entry(&wrong_diff, &entry));
    }
}
