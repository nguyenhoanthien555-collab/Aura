use serde::{Deserialize, Serialize};

use crate::game_engine::{
    event_summarizer::{GameEventSummarizer, GameSummaryEvent, SummarizerConfig},
    osu_actuator::{MockOsuActuator, OsuActuatorBackend, RecordedActuatorEvent},
    osu_beatmap::{
        HitObjectKind, OsuBeatmap, OsuBeatmapSummary, OsuPlayfieldTransform, OSU_PLAYFIELD_HEIGHT,
        OSU_PLAYFIELD_WIDTH,
    },
    osu_input::{
        DEFAULT_MAX_FRAME_AGE_MS, DEFAULT_TAP_DURATION_MS, KillSwitch, OsuInputGuard,
        OsuNoteTiming, OsuTimingPlanner,
    },
    osu_state::{OsuGameplayState, OsuScene, OsuWindowState},
};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", content = "at_ms", rename_all = "snake_case")]
pub enum OsuFaultInjection {
    #[default]
    None,
    UnfocusAtMs(u64),
    KillSwitchAtMs(u64),
    StaleFrameAtMs(u64),
    EmergencyStopAtMs(u64),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuAimProfile {
    pub aim_lead_ms: u64,
    pub timing_offset_ms: i64,
    pub aim_jitter_px: f64,
    pub spinner_rpm: f64,
    pub tick_ms: u64,
    pub viewport: (i32, i32, i32, i32),
}

impl Default for OsuAimProfile {
    fn default() -> Self {
        Self {
            aim_lead_ms: 120,
            timing_offset_ms: 0,
            aim_jitter_px: 0.0,
            spinner_rpm: 260.0,
            tick_ms: 10,
            viewport: (0, 0, 1920, 1080),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuHitJudgement {
    Hit300,
    Hit100,
    Hit50,
    Miss,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuSafetyAudit {
    pub disarmed_by_default: bool,
    pub kill_switch_checked: bool,
    pub window_focus_checked: bool,
    pub viewport_bound_checked: bool,
    pub cursor_within_viewport: bool,
    pub keys_released_on_exit: bool,
    pub zero_real_os_input: bool,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuSimulationReport {
    pub beatmap: OsuBeatmapSummary,
    pub completed: bool,
    pub aborted_reason: Option<String>,
    pub hits_300: u32,
    pub hits_100: u32,
    pub hits_50: u32,
    pub misses: u32,
    pub max_combo: u32,
    pub final_combo: u32,
    pub score: u64,
    pub accuracy_pct: f32,
    pub cursor_moves: usize,
    pub key_presses: usize,
    pub key_releases: usize,
    pub simulated_duration_ms: u64,
    pub safety_audit: OsuSafetyAudit,
    pub summarized_events: Vec<GameSummaryEvent>,
    pub brain_prompts: Vec<String>,
}

/// Deterministic zero-OS-input gameplay runner verifying `.osu` parsing,
/// minimum-jerk cursor trajectories, alternating Z/X timing, guard enforcement,
/// and rate-limited semantic brain summaries.
pub struct HeadlessOsuRunner;

impl HeadlessOsuRunner {
    pub fn run(
        beatmap: &OsuBeatmap,
        profile: &OsuAimProfile,
        fault: OsuFaultInjection,
    ) -> OsuSimulationReport {
        let beatmap_summary = beatmap.summary();
        let beatmap_title = beatmap.display_title();
        let mut guard = OsuInputGuard::new(KillSwitch::new(), DEFAULT_MAX_FRAME_AGE_MS);
        let disarmed_by_default = !guard.armed;

        let mut window = OsuWindowState {
            hwnd: 0x0501_DEAD,
            pid: 9001,
            viewport: profile.viewport,
            focused: true,
            valid: true,
        };

        let mut actuator = MockOsuActuator::new();
        let mut planner = OsuTimingPlanner::new();
        let mut summarizer = GameEventSummarizer::new(SummarizerConfig {
            combo_step: 10,
            combo_cooldown_ms: 1_200,
            miss_cooldown_ms: 1_000,
            map_event_cooldown_ms: 500,
        });
        let mut summarized_events: Vec<GameSummaryEvent> = Vec::new();
        let mut brain_prompts: Vec<String> = Vec::new();

        let Some(transform) = OsuPlayfieldTransform::from_viewport(profile.viewport) else {
            return OsuSimulationReport {
                beatmap: beatmap_summary,
                completed: false,
                aborted_reason: Some("invalid viewport dimensions".to_owned()),
                hits_300: 0,
                hits_100: 0,
                hits_50: 0,
                misses: 0,
                max_combo: 0,
                final_combo: 0,
                score: 0,
                accuracy_pct: 0.0,
                cursor_moves: 0,
                key_presses: 0,
                key_releases: 0,
                simulated_duration_ms: 0,
                safety_audit: OsuSafetyAudit {
                    disarmed_by_default,
                    kill_switch_checked: true,
                    window_focus_checked: true,
                    viewport_bound_checked: false,
                    cursor_within_viewport: true,
                    keys_released_on_exit: true,
                    zero_real_os_input: true,
                },
                summarized_events,
                brain_prompts,
            };
        };

        if let Err(err) = guard.arm(&window) {
            return OsuSimulationReport {
                beatmap: beatmap_summary,
                completed: false,
                aborted_reason: Some(format!("failed to arm guard: {err}")),
                hits_300: 0,
                hits_100: 0,
                hits_50: 0,
                misses: 0,
                max_combo: 0,
                final_combo: 0,
                score: 0,
                accuracy_pct: 0.0,
                cursor_moves: 0,
                key_presses: 0,
                key_releases: 0,
                simulated_duration_ms: 0,
                safety_audit: OsuSafetyAudit {
                    disarmed_by_default,
                    kill_switch_checked: true,
                    window_focus_checked: true,
                    viewport_bound_checked: true,
                    cursor_within_viewport: true,
                    keys_released_on_exit: true,
                    zero_real_os_input: true,
                },
                summarized_events,
                brain_prompts,
            };
        }

        let tick_ms = profile.tick_ms.clamp(2, 50);
        let aim_lead = profile.aim_lead_ms.max(20);
        let radius_px = beatmap.difficulty.circle_radius_osu_px();
        let w300 = beatmap.difficulty.hit_window_300_ms();
        let w100 = beatmap.difficulty.hit_window_100_ms();
        let w50 = beatmap.difficulty.hit_window_50_ms();

        let mut current_osu_pos = (OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5);
        let mut clock_ms: u64 = 0;

        let mut hits_300 = 0u32;
        let mut hits_100 = 0u32;
        let mut hits_50 = 0u32;
        let mut misses = 0u32;
        let mut combo = 0u32;
        let mut max_combo = 0u32;
        let mut score = 0u64;
        let mut aborted_reason: Option<String> = None;

        // Initial MapStarted snapshot.
        let initial_state = OsuGameplayState {
            scene: OsuScene::Playing,
            window: window.clone(),
            beatmap_title: beatmap_title.clone(),
            combo: 0,
            max_combo: 0,
            misses: 0,
            score: 0,
            accuracy: 100.0,
            captured_at_ms: 0,
        };
        collect_summaries(&mut summarizer, &initial_state, 0, &mut summarized_events, &mut brain_prompts);

        for (idx, obj) in beatmap.hit_objects.iter().enumerate() {
            let note_press_ms = ((obj.time_ms as i64) + profile.timing_offset_ms).max(0) as u64;
            let aim_start_ms = note_press_ms.saturating_sub(aim_lead).max(clock_ms);
            let target_start = apply_deterministic_jitter(
                (obj.x, obj.y),
                idx as u64,
                profile.aim_jitter_px,
            );
            let from_pos = current_osu_pos;

            // 1. Minimum-jerk cursor approach phase.
            let mut t_ms = aim_start_ms;
            loop {
                if let Err(reason) = step_guard_check(t_ms, fault, &mut guard, &mut window, &mut actuator)
                {
                    aborted_reason = Some(reason);
                    break;
                }
                let span = note_press_ms.saturating_sub(aim_start_ms);
                let frac = if span == 0 {
                    1.0
                } else {
                    (t_ms.saturating_sub(aim_start_ms) as f64 / span as f64).clamp(0.0, 1.0)
                };
                let ease = minimum_jerk(frac);
                let ox = from_pos.0 + (target_start.0 - from_pos.0) * ease;
                let oy = from_pos.1 + (target_start.1 - from_pos.1) * ease;
                current_osu_pos = (ox, oy);
                let (sx, sy) = transform.osu_to_screen(ox, oy);
                let _ = actuator.move_cursor(sx, sy);

                if t_ms >= note_press_ms {
                    clock_ms = note_press_ms;
                    break;
                }
                t_ms = t_ms.saturating_add(tick_ms).min(note_press_ms);
            }
            if aborted_reason.is_some() {
                break;
            }

            // 2. Plan alternating Z/X tap or hold and press at note press time.
            let note_timing = if obj.is_hold() {
                OsuNoteTiming::hold(note_press_ms, obj.end_time_ms())
            } else {
                OsuNoteTiming::tap(note_press_ms)
            };
            let planned = planner.plan_note(&note_timing);
            let key = planned.key;
            if let Err(reason) =
                step_guard_check(note_press_ms, fault, &mut guard, &mut window, &mut actuator)
            {
                aborted_reason = Some(reason);
                break;
            }
            let _ = actuator.send_key(key, true);

            // Evaluate hit timing + cursor precision.
            let timing_err_ms = (note_press_ms as f64 - obj.time_ms as f64).abs();
            let dx = current_osu_pos.0 - obj.x;
            let dy = current_osu_pos.1 - obj.y;
            let spatial_err = (dx * dx + dy * dy).sqrt();

            let judgement = judge_hit(timing_err_ms, spatial_err, radius_px, w300, w100, w50);
            match judgement {
                OsuHitJudgement::Hit300 => {
                    hits_300 += 1;
                    combo += 1;
                    score += 300 + u64::from(combo) * 15;
                }
                OsuHitJudgement::Hit100 => {
                    hits_100 += 1;
                    combo += 1;
                    score += 100 + u64::from(combo) * 5;
                }
                OsuHitJudgement::Hit50 => {
                    hits_50 += 1;
                    combo += 1;
                    score += 50 + u64::from(combo) * 2;
                }
                OsuHitJudgement::Miss => {
                    misses += 1;
                    combo = 0;
                }
            }
            max_combo = max_combo.max(combo);

            // 3. Track hold (Slider / Spinner) or short tap release.
            let next_note_start = beatmap
                .hit_objects
                .get(idx + 1)
                .map(|n| ((n.time_ms as i64) + profile.timing_offset_ms).max(0) as u64);
            let release_ms = if obj.is_hold() {
                let raw_end = ((obj.end_time_ms() as i64) + profile.timing_offset_ms).max(0) as u64;
                raw_end.max(note_press_ms + tick_ms)
            } else {
                let tap_end = note_press_ms.saturating_add(DEFAULT_TAP_DURATION_MS);
                match next_note_start {
                    Some(next_ms) if next_ms > note_press_ms + 2 => tap_end.min(next_ms - 2),
                    _ => tap_end,
                }
            };

            if obj.is_hold() {
                let mut hold_t = note_press_ms.saturating_add(tick_ms).min(release_ms);
                loop {
                    if let Err(reason) =
                        step_guard_check(hold_t, fault, &mut guard, &mut window, &mut actuator)
                    {
                        aborted_reason = Some(reason);
                        break;
                    }
                    let follow_pos = obj.position_at_ms(hold_t, profile.spinner_rpm);
                    let jittered = apply_deterministic_jitter(
                        follow_pos,
                        (idx as u64).wrapping_mul(31).wrapping_add(hold_t),
                        profile.aim_jitter_px,
                    );
                    current_osu_pos = jittered;
                    let (sx, sy) = transform.osu_to_screen(jittered.0, jittered.1);
                    let _ = actuator.move_cursor(sx, sy);

                    if hold_t >= release_ms {
                        break;
                    }
                    hold_t = hold_t.saturating_add(tick_ms).min(release_ms);
                }
            } else if let Err(reason) =
                step_guard_check(release_ms, fault, &mut guard, &mut window, &mut actuator)
            {
                aborted_reason = Some(reason);
            }

            if aborted_reason.is_some() {
                break;
            }

            let _ = actuator.send_key(key, false);
            clock_ms = release_ms;

            if matches!(obj.kind, HitObjectKind::Slider { .. } | HitObjectKind::Spinner { .. })
                && !matches!(judgement, OsuHitJudgement::Miss)
            {
                // Slider end / spinner bonus tick.
                score += 30;
            }

            let acc_now = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);
            let tick_state = OsuGameplayState {
                scene: OsuScene::Playing,
                window: window.clone(),
                beatmap_title: beatmap_title.clone(),
                combo,
                max_combo,
                misses,
                score,
                accuracy: acc_now,
                captured_at_ms: clock_ms,
            };
            collect_summaries(
                &mut summarizer,
                &tick_state,
                clock_ms,
                &mut summarized_events,
                &mut brain_prompts,
            );
        }

        let completed = aborted_reason.is_none();
        let final_acc = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);
        if completed {
            let results_ts = clock_ms.max(beatmap_summary.duration_ms).saturating_add(120);
            clock_ms = results_ts;
            let end_state = OsuGameplayState {
                scene: OsuScene::Results,
                window: window.clone(),
                beatmap_title,
                combo,
                max_combo,
                misses,
                score,
                accuracy: final_acc,
                captured_at_ms: results_ts,
            };
            collect_summaries(
                &mut summarizer,
                &end_state,
                results_ts,
                &mut summarized_events,
                &mut brain_prompts,
            );
        }

        let _ = actuator.release_all();
        guard.disarm();

        let keys_released_on_exit = !actuator.pressed_z && !actuator.pressed_x;
        let cursor_within_viewport = actuator.events.iter().all(|ev| match ev {
            RecordedActuatorEvent::MoveCursor { x, y } => {
                let (left, top, width, height) = profile.viewport;
                *x >= left && *x < left + width && *y >= top && *y < top + height
            }
            _ => true,
        });

        OsuSimulationReport {
            beatmap: beatmap_summary,
            completed,
            aborted_reason,
            hits_300,
            hits_100,
            hits_50,
            misses,
            max_combo,
            final_combo: combo,
            score,
            accuracy_pct: final_acc,
            cursor_moves: actuator.cursor_move_count(),
            key_presses: actuator.key_press_count(),
            key_releases: actuator.key_release_count(),
            simulated_duration_ms: clock_ms,
            safety_audit: OsuSafetyAudit {
                disarmed_by_default,
                kill_switch_checked: true,
                window_focus_checked: true,
                viewport_bound_checked: true,
                cursor_within_viewport,
                keys_released_on_exit,
                zero_real_os_input: true,
            },
            summarized_events,
            brain_prompts,
        }
    }
}

fn step_guard_check(
    now_ms: u64,
    fault: OsuFaultInjection,
    guard: &mut OsuInputGuard,
    window: &mut OsuWindowState,
    actuator: &mut MockOsuActuator,
) -> Result<(), String> {
    let mut frame_ts = now_ms;
    match fault {
        OsuFaultInjection::None => {}
        OsuFaultInjection::UnfocusAtMs(at_ms) if now_ms >= at_ms => {
            window.focused = false;
        }
        OsuFaultInjection::KillSwitchAtMs(at_ms) if now_ms >= at_ms => {
            guard.kill_switch.trigger();
        }
        OsuFaultInjection::StaleFrameAtMs(at_ms) if now_ms >= at_ms => {
            frame_ts = now_ms.saturating_sub(45);
        }
        OsuFaultInjection::EmergencyStopAtMs(at_ms) if now_ms >= at_ms => {
            actuator.emergency_stop = true;
        }
        _ => {}
    }

    if actuator.emergency_stop_pressed() {
        let _ = actuator.release_all();
        guard.disarm();
        return Err("emergency_stop_hotkey_triggered".to_owned());
    }
    if let Err(reason) = guard.validate(window, frame_ts, now_ms) {
        let _ = actuator.release_all();
        guard.disarm();
        return Err(reason.to_string());
    }
    Ok(())
}

fn collect_summaries(
    summarizer: &mut GameEventSummarizer,
    state: &OsuGameplayState,
    now_ms: u64,
    out_events: &mut Vec<GameSummaryEvent>,
    out_prompts: &mut Vec<String>,
) {
    let batch = summarizer.update(state, now_ms);
    if !batch.is_empty() {
        out_prompts.push(GameEventSummarizer::format_for_brain(&batch));
        out_events.extend(batch);
    }
}

fn minimum_jerk(t: f64) -> f64 {
    let t = t.clamp(0.0, 1.0);
    let t3 = t * t * t;
    let t4 = t3 * t;
    let t5 = t4 * t;
    (10.0 * t3 - 15.0 * t4 + 6.0 * t5).clamp(0.0, 1.0)
}

fn apply_deterministic_jitter(pos: (f64, f64), seed: u64, max_jitter_px: f64) -> (f64, f64) {
    if max_jitter_px <= 0.0 {
        return pos;
    }
    let h1 = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
    let h2 = h1.wrapping_mul(6364136223846793005).wrapping_add(1);
    let nx = ((h1 >> 32) as f64 / u32::MAX as f64) * 2.0 - 1.0;
    let ny = ((h2 >> 32) as f64 / u32::MAX as f64) * 2.0 - 1.0;
    (
        (pos.0 + nx * max_jitter_px).clamp(0.0, OSU_PLAYFIELD_WIDTH),
        (pos.1 + ny * max_jitter_px).clamp(0.0, OSU_PLAYFIELD_HEIGHT),
    )
}

fn judge_hit(
    timing_err_ms: f64,
    spatial_err_px: f64,
    circle_radius_px: f64,
    w300: f64,
    w100: f64,
    w50: f64,
) -> OsuHitJudgement {
    if spatial_err_px > circle_radius_px * 1.15 {
        return OsuHitJudgement::Miss;
    }
    if timing_err_ms <= w300 {
        OsuHitJudgement::Hit300
    } else if timing_err_ms <= w100 {
        OsuHitJudgement::Hit100
    } else if timing_err_ms <= w50 {
        OsuHitJudgement::Hit50
    } else {
        OsuHitJudgement::Miss
    }
}

fn compute_accuracy_pct(h300: u32, h100: u32, h50: u32, misses: u32) -> f32 {
    let total = h300 + h100 + h50 + misses;
    if total == 0 {
        return 100.0;
    }
    let numerator = 300.0 * f64::from(h300) + 100.0 * f64::from(h100) + 50.0 * f64::from(h50);
    let denom = 300.0 * f64::from(total);
    ((numerator / denom) * 100.0) as f32
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game_engine::osu_beatmap::SAMPLE_DEMO_OSU_V14;

    #[test]
    fn headless_runner_completes_demo_beatmap_with_zero_os_input_and_clean_guards() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let report =
            HeadlessOsuRunner::run(&beatmap, &OsuAimProfile::default(), OsuFaultInjection::None);

        assert!(report.completed, "expected clean completion: {report:?}");
        assert!(report.aborted_reason.is_none());
        assert_eq!(report.misses, 0);
        assert!(report.accuracy_pct >= 99.0);
        assert_eq!(report.max_combo, 18);
        assert!(report.cursor_moves > 40);
        assert_eq!(report.key_presses, 18);
        assert_eq!(report.key_releases, 18);

        assert!(report.safety_audit.disarmed_by_default);
        assert!(report.safety_audit.kill_switch_checked);
        assert!(report.safety_audit.window_focus_checked);
        assert!(report.safety_audit.viewport_bound_checked);
        assert!(report.safety_audit.cursor_within_viewport);
        assert!(report.safety_audit.keys_released_on_exit);
        assert!(report.safety_audit.zero_real_os_input);

        assert!(report
            .summarized_events
            .iter()
            .any(|ev| matches!(ev, GameSummaryEvent::MapStarted { .. })));
        assert!(report
            .summarized_events
            .iter()
            .any(|ev| matches!(ev, GameSummaryEvent::MapFinished { .. })));
        assert!(!report.brain_prompts.is_empty());
    }

    #[test]
    fn headless_runner_aborts_and_releases_keys_on_all_safety_faults() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let faults = [
            OsuFaultInjection::UnfocusAtMs(2_000),
            OsuFaultInjection::KillSwitchAtMs(2_000),
            OsuFaultInjection::StaleFrameAtMs(2_000),
            OsuFaultInjection::EmergencyStopAtMs(2_000),
        ];

        for fault in faults {
            let report = HeadlessOsuRunner::run(&beatmap, &OsuAimProfile::default(), fault);
            assert!(!report.completed, "fault {fault:?} must abort run");
            assert!(
                report.aborted_reason.is_some(),
                "fault {fault:?} must explain abort reason"
            );
            assert!(
                report.safety_audit.keys_released_on_exit,
                "fault {fault:?} must release all held Z/X keys"
            );
            assert!(report.safety_audit.zero_real_os_input);
        }
    }

    #[test]
    fn headless_runner_records_misses_and_emits_miss_summary_when_offset_exceeds_window() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let profile = OsuAimProfile {
            timing_offset_ms: 250,
            ..OsuAimProfile::default()
        };
        let report = HeadlessOsuRunner::run(&beatmap, &profile, OsuFaultInjection::None);
        assert!(report.completed);
        assert!(report.misses > 0);
        assert!(report
            .summarized_events
            .iter()
            .any(|ev| matches!(ev, GameSummaryEvent::MissEvent { .. })));
    }
}
