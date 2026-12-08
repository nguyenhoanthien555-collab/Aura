use std::f64::consts::PI;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::game_engine::{
    event_summarizer::{GameEventSummarizer, GameSummaryEvent, SummarizerConfig},
    osu_actuator::{
        MockOsuActuator, OsuActuatorBackend, RecordedActuatorEvent, Win32OsuActuator, is_f9_pressed,
    },
    osu_beatmap::{
        HitObject, HitObjectKind, OSU_PLAYFIELD_HEIGHT, OSU_PLAYFIELD_WIDTH, OsuBeatmap,
        OsuBeatmapSummary, OsuPlayfieldTransform,
    },
    osu_input::{
        DEFAULT_MAX_FRAME_AGE_MS, DEFAULT_TAP_DURATION_MS, KillSwitch, OsuInputGuard,
        OsuNoteTiming, OsuTimingPlanner,
    },
    osu_state::{OsuGameplayState, OsuScene, OsuWindowState, Win32OsuWindowReader},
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

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuSkillTier {
    #[serde(rename = "casual_5_star")]
    Casual5Star,
    #[default]
    #[serde(rename = "expert_7_to_8_star")]
    Expert7To8Star,
    #[serde(rename = "challenge_8_plus")]
    Challenge8Plus,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OsuPlayOutcomeKind {
    #[default]
    Passed,
    ClutchPassed,
    Failed,
    Aborted,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuSkillProfile {
    pub tier: OsuSkillTier,
    pub mood: String,
    pub social_energy: f32,
    pub seed: u64,
    pub humanize: bool,
}

impl Default for OsuSkillProfile {
    fn default() -> Self {
        Self {
            tier: OsuSkillTier::Expert7To8Star,
            mood: "neutral".to_owned(),
            social_energy: 0.75,
            seed: 0,
            humanize: false,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuAimProfile {
    pub aim_lead_ms: u64,
    pub timing_offset_ms: i64,
    pub aim_jitter_px: f64,
    pub spinner_rpm: f64,
    pub tick_ms: u64,
    pub viewport: (i32, i32, i32, i32),
    #[serde(default)]
    pub skill: OsuSkillProfile,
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
            skill: OsuSkillProfile::default(),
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
    #[serde(default)]
    pub outcome: OsuPlayOutcomeKind,
    #[serde(default)]
    pub min_hp_pct: f32,
    #[serde(default)]
    pub final_hp_pct: f32,
    #[serde(default)]
    pub star_rating: f32,
    #[serde(default)]
    pub skill_tier: OsuSkillTier,
}

#[derive(Clone, Debug)]
pub struct LiveOsuPlaybackConfig {
    pub profile: OsuAimProfile,
    pub auto_focus_window: bool,
    pub start_delay_ms: u64,
    pub search_and_enter_title: Option<String>,
}

impl Default for LiveOsuPlaybackConfig {
    fn default() -> Self {
        Self {
            profile: OsuAimProfile::default(),
            auto_focus_window: true,
            start_delay_ms: 1_500,
            search_and_enter_title: None,
        }
    }
}

/// Deterministic zero-OS-input gameplay runner verifying `.osu` parsing,
/// minimum-jerk (or humanized curved) cursor trajectories, alternating Z/X timing,
/// real HP drain, guard enforcement, and rate-limited semantic brain summaries.
pub struct HeadlessOsuRunner;

impl HeadlessOsuRunner {
    pub fn run(
        beatmap: &OsuBeatmap,
        profile: &OsuAimProfile,
        fault: OsuFaultInjection,
    ) -> OsuSimulationReport {
        let beatmap_summary = beatmap.summary();
        let beatmap_title = beatmap.display_title();
        let star_rating = beatmap_summary.star_rating;
        let skill_tier = profile.skill.tier;

        let mut guard = OsuInputGuard::new(KillSwitch::new(), DEFAULT_MAX_FRAME_AGE_MS);
        let disarmed_by_default = !guard.armed;

        let mut window = OsuWindowState {
            hwnd: 0x0501_DEAD,
            pid: 9001,
            viewport: profile.viewport,
            focused: true,
            valid: true,
            minimized: false,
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
            return aborted_empty_report(
                beatmap_summary,
                star_rating,
                skill_tier,
                "invalid viewport dimensions".to_owned(),
                disarmed_by_default,
                false,
                true,
            );
        };

        if let Err(err) = guard.arm(&window) {
            return aborted_empty_report(
                beatmap_summary,
                star_rating,
                skill_tier,
                format!("failed to arm guard: {err}"),
                disarmed_by_default,
                true,
                true,
            );
        }

        let tick_ms = profile.tick_ms.clamp(2, 50);
        let aim_lead = profile.aim_lead_ms.max(20);
        let radius_px = beatmap.difficulty.circle_radius_osu_px();
        let w300 = beatmap.difficulty.hit_window_300_ms();
        let w100 = beatmap.difficulty.hit_window_100_ms();
        let w50 = beatmap.difficulty.hit_window_50_ms();
        let humanize = profile.skill.humanize;

        let mut human_engine = HumanPlayEngine::new(&profile.skill, star_rating, beatmap.difficulty.hp_drain_rate);

        let mut current_osu_pos = (OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5);
        let mut prev_note_end_pos = current_osu_pos;
        let mut prev_note_time_ms: Option<u64> = None;
        let mut clock_ms: u64 = 0;

        let mut hits_300 = 0u32;
        let mut hits_100 = 0u32;
        let mut hits_50 = 0u32;
        let mut misses = 0u32;
        let mut combo = 0u32;
        let mut max_combo = 0u32;
        let mut score = 0u64;
        let mut aborted_reason: Option<String> = None;
        let mut map_failed = false;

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
        collect_summaries(
            &mut summarizer,
            &initial_state,
            0,
            &mut summarized_events,
            &mut brain_prompts,
        );

        let total_notes = beatmap.hit_objects.len().max(1);

        for (idx, obj) in beatmap.hit_objects.iter().enumerate() {
            let dt_since_prev_ms = prev_note_time_ms
                .map(|prev_t| obj.time_ms.saturating_sub(prev_t))
                .unwrap_or(400);
            let jump_dist = ((obj.x - prev_note_end_pos.0).powi(2)
                + (obj.y - prev_note_end_pos.1).powi(2))
            .sqrt();

            let (note_press_ms, timing_err_ms, target_start, arc_sign, arc_mag) = if humanize {
                let sample = human_engine.sample_note_variance(
                    idx as u64,
                    dt_since_prev_ms,
                    jump_dist,
                    radius_px,
                    matches!(obj.kind, HitObjectKind::Spinner { .. }),
                );
                let signed_offset = profile.timing_offset_ms as f64 + sample.timing_jitter_ms;
                let press_ms = ((obj.time_ms as i64) + signed_offset.round() as i64)
                    .max(clock_ms as i64) as u64;
                let base_target = (
                    (obj.x + sample.aim_dx).clamp(0.0, OSU_PLAYFIELD_WIDTH),
                    (obj.y + sample.aim_dy).clamp(0.0, OSU_PLAYFIELD_HEIGHT),
                );
                let target = apply_deterministic_jitter(base_target, idx as u64, profile.aim_jitter_px);
                (
                    press_ms,
                    signed_offset.abs(),
                    target,
                    sample.arc_sign,
                    sample.arc_mag,
                )
            } else {
                let press_ms = ((obj.time_ms as i64) + profile.timing_offset_ms).max(0) as u64;
                let target = apply_deterministic_jitter(
                    (obj.x, obj.y),
                    idx as u64,
                    profile.aim_jitter_px,
                );
                (
                    press_ms,
                    (press_ms as f64 - obj.time_ms as f64).abs(),
                    target,
                    0.0,
                    0.0,
                )
            };

            let aim_start_ms = note_press_ms.saturating_sub(aim_lead).max(clock_ms);
            let from_pos = current_osu_pos;

            // 1. Cursor approach phase (smooth curved flow when humanized, minimum-jerk otherwise).
            let mut t_ms = aim_start_ms;
            loop {
                if let Err(reason) =
                    step_guard_check(t_ms, fault, &mut guard, &mut window, &mut actuator)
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
                let (ox, oy) = if humanize {
                    human_cursor_position(from_pos, target_start, frac, arc_sign, arc_mag)
                } else {
                    let ease = minimum_jerk(frac);
                    (
                        from_pos.0 + (target_start.0 - from_pos.0) * ease,
                        from_pos.1 + (target_start.1 - from_pos.1) * ease,
                    )
                };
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

            if matches!(
                obj.kind,
                HitObjectKind::Slider { .. } | HitObjectKind::Spinner { .. }
            ) && !matches!(judgement, OsuHitJudgement::Miss)
            {
                // Slider end / spinner bonus tick.
                score += 30;
            }

            prev_note_end_pos = note_end_position(obj, profile.spinner_rpm);
            prev_note_time_ms = Some(obj.time_ms);

            let acc_now = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);

            if humanize {
                let hp_step = human_engine.apply_hp_step(dt_since_prev_ms, judgement);
                if hp_step.clutch_saved {
                    let clutch_ev = GameSummaryEvent::ClutchSave {
                        beatmap_title: beatmap_title.clone(),
                        lowest_hp_pct: hp_step.clutch_lowest_hp_pct,
                        combo,
                        timestamp_ms: clock_ms,
                    };
                    brain_prompts.push(clutch_ev.format_for_brain());
                    summarized_events.push(clutch_ev);
                }
                if hp_step.failed {
                    map_failed = true;
                    let progress_pct = (((idx + 1) as f32 / total_notes as f32) * 100.0).clamp(0.0, 100.0);
                    let fail_ev = GameSummaryEvent::MapFailed {
                        beatmap_title: beatmap_title.clone(),
                        progress_pct,
                        max_combo,
                        misses,
                        accuracy: acc_now,
                        timestamp_ms: clock_ms,
                    };
                    brain_prompts.push(fail_ev.format_for_brain());
                    summarized_events.push(fail_ev);
                    break;
                }
            }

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

        let completed = aborted_reason.is_none() && !map_failed;
        let final_acc = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);

        if completed && humanize && human_engine.needs_finish_clutch_event() {
            let clutch_ev = GameSummaryEvent::ClutchSave {
                beatmap_title: beatmap_title.clone(),
                lowest_hp_pct: human_engine.min_hp_pct(),
                combo,
                timestamp_ms: clock_ms,
            };
            brain_prompts.push(clutch_ev.format_for_brain());
            summarized_events.push(clutch_ev);
        }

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

        let (min_hp_pct, final_hp_pct, outcome) = if aborted_reason.is_some() {
            (
                if humanize { human_engine.min_hp_pct() } else { 100.0 },
                if humanize { human_engine.hp_pct() } else { 100.0 },
                OsuPlayOutcomeKind::Aborted,
            )
        } else if map_failed {
            (0.0, 0.0, OsuPlayOutcomeKind::Failed)
        } else if humanize {
            let min_hp = human_engine.min_hp_pct();
            let outcome = if min_hp < 18.0 {
                OsuPlayOutcomeKind::ClutchPassed
            } else {
                OsuPlayOutcomeKind::Passed
            };
            (min_hp, human_engine.hp_pct(), outcome)
        } else {
            (100.0, 100.0, OsuPlayOutcomeKind::Passed)
        };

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
            outcome,
            min_hp_pct,
            final_hp_pct,
            star_rating,
            skill_tier,
        }
    }
}

/// Real-time Win32 `osu!` playback runner using [`Win32OsuWindowReader`] and [`Win32OsuActuator`].
/// Restores/focuses the `osu!` window when `cfg.auto_focus_window` is enabled, checks
/// `stop_flag`, `is_f9_pressed()`, `kill_switch`, and window focus on every tick, and
/// unconditionally calls `release_all()` before exiting.
pub fn run_live_playback(
    beatmap: &OsuBeatmap,
    cfg: &LiveOsuPlaybackConfig,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<OsuSimulationReport, String> {
    if stop_flag.load(Ordering::SeqCst) {
        return Err("live playback aborted: stop flag is set".to_owned());
    }
    if kill_switch.is_triggered() {
        return Err("live playback aborted: kill switch is active".to_owned());
    }
    if is_f9_pressed() {
        return Err("live playback aborted: F9 emergency stop is pressed".to_owned());
    }

    let reader = Win32OsuWindowReader::new();
    let mut window = reader.query_window();
    if !window.valid || window.hwnd == 0 || window.pid == 0 {
        return Err("osu! window not found; please open osu! before starting live playback".to_owned());
    }

    if (window.minimized || !window.focused) && cfg.auto_focus_window {
        let _ = Win32OsuWindowReader::restore_and_focus_window(window.hwnd);
        for _ in 0..10 {
            live_abort_signal_check(stop_flag, kill_switch)?;
            std::thread::sleep(Duration::from_millis(120));
            window = reader.query_window();
            if window.is_ready_for_input() {
                break;
            }
        }
    }

    if !window.is_ready_for_input() {
        return Err("osu! window is minimized or not focused; refusing live input".to_owned());
    }

    let Some(transform) = OsuPlayfieldTransform::from_viewport(window.viewport) else {
        return Err("osu! window reported invalid viewport bounds".to_owned());
    };

    let mut guard = OsuInputGuard::new(kill_switch.clone(), 120);
    let disarmed_by_default = !guard.armed;
    guard
        .arm(&window)
        .map_err(|err| format!("failed to arm live input guard: {err}"))?;

    let mut actuator = Win32OsuActuator::new();
    actuator
        .bind_viewport(window.viewport)
        .map_err(|err| format!("failed to bind Win32OsuActuator viewport: {err}"))?;

    if let Some(ref title) = cfg.search_and_enter_title {
        let trimmed = title.trim();
        if !trimmed.is_empty() {
            if let Err(reason) =
                live_guard_check(&reader, &mut guard, &mut actuator, stop_flag, kill_switch)
            {
                let _ = actuator.release_all();
                guard.disarm();
                return Err(reason);
            }
            if let Err(err) = actuator.send_search_and_enter(trimmed) {
                let _ = actuator.release_all();
                guard.disarm();
                return Err(format!("failed to send song search input: {err}"));
            }
        }
    }

    let beatmap_summary = beatmap.summary();
    let beatmap_title = beatmap.display_title();
    let star_rating = beatmap_summary.star_rating;
    let skill_tier = cfg.profile.skill.tier;

    let effective_start_delay_ms = if cfg.start_delay_ms > 0 {
        cfg.start_delay_ms
    } else if cfg
        .search_and_enter_title
        .as_deref()
        .is_some_and(|t| !t.trim().is_empty())
    {
        2_400
    } else {
        0
    };

    if effective_start_delay_ms > 0 {
        let delay_start = Instant::now();
        while (delay_start.elapsed().as_millis() as u64) < effective_start_delay_ms {
            if let Err(reason) =
                live_guard_check(&reader, &mut guard, &mut actuator, stop_flag, kill_switch)
            {
                let _ = actuator.release_all();
                guard.disarm();
                return Ok(aborted_empty_report(
                    beatmap_summary,
                    star_rating,
                    skill_tier,
                    reason,
                    disarmed_by_default,
                    true,
                    false,
                ));
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    let tick_ms = cfg.profile.tick_ms.clamp(2, 25);
    let aim_lead = cfg.profile.aim_lead_ms.max(20);
    let radius_px = beatmap.difficulty.circle_radius_osu_px();
    let w300 = beatmap.difficulty.hit_window_300_ms();
    let w100 = beatmap.difficulty.hit_window_100_ms();
    let w50 = beatmap.difficulty.hit_window_50_ms();
    let humanize = cfg.profile.skill.humanize;

    let mut human_engine = HumanPlayEngine::new(
        &cfg.profile.skill,
        star_rating,
        beatmap.difficulty.hp_drain_rate,
    );
    let mut planner = OsuTimingPlanner::new();
    let mut summarizer = GameEventSummarizer::new(SummarizerConfig {
        combo_step: 25,
        combo_cooldown_ms: 2_500,
        miss_cooldown_ms: 1_500,
        map_event_cooldown_ms: 500,
    });
    let mut summarized_events: Vec<GameSummaryEvent> = Vec::new();
    let mut brain_prompts: Vec<String> = Vec::new();

    let mut current_osu_pos = (OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5);
    let mut prev_note_end_pos = current_osu_pos;
    let mut prev_note_time_ms: Option<u64> = None;

    let mut hits_300 = 0u32;
    let mut hits_100 = 0u32;
    let mut hits_50 = 0u32;
    let mut misses = 0u32;
    let mut combo = 0u32;
    let mut max_combo = 0u32;
    let mut score = 0u64;
    let mut cursor_moves = 0usize;
    let mut key_presses = 0usize;
    let mut key_releases = 0usize;
    let mut aborted_reason: Option<String> = None;
    let mut map_failed = false;

    let origin = Instant::now();
    let mut clock_ms = 0u64;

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
    collect_summaries(
        &mut summarizer,
        &initial_state,
        0,
        &mut summarized_events,
        &mut brain_prompts,
    );

    let total_notes = beatmap.hit_objects.len().max(1);

    for (idx, obj) in beatmap.hit_objects.iter().enumerate() {
        let dt_since_prev_ms = prev_note_time_ms
            .map(|prev_t| obj.time_ms.saturating_sub(prev_t))
            .unwrap_or(400);
        let jump_dist = ((obj.x - prev_note_end_pos.0).powi(2)
            + (obj.y - prev_note_end_pos.1).powi(2))
        .sqrt();

        let (note_press_ms, timing_err_ms, target_start, arc_sign, arc_mag) = if humanize {
            let sample = human_engine.sample_note_variance(
                idx as u64,
                dt_since_prev_ms,
                jump_dist,
                radius_px,
                matches!(obj.kind, HitObjectKind::Spinner { .. }),
            );
            let signed_offset = cfg.profile.timing_offset_ms as f64 + sample.timing_jitter_ms;
            let press_ms = ((obj.time_ms as i64) + signed_offset.round() as i64)
                .max(clock_ms as i64) as u64;
            let base_target = (
                (obj.x + sample.aim_dx).clamp(0.0, OSU_PLAYFIELD_WIDTH),
                (obj.y + sample.aim_dy).clamp(0.0, OSU_PLAYFIELD_HEIGHT),
            );
            let target =
                apply_deterministic_jitter(base_target, idx as u64, cfg.profile.aim_jitter_px);
            (
                press_ms,
                signed_offset.abs(),
                target,
                sample.arc_sign,
                sample.arc_mag,
            )
        } else {
            let press_ms = ((obj.time_ms as i64) + cfg.profile.timing_offset_ms).max(0) as u64;
            let target =
                apply_deterministic_jitter((obj.x, obj.y), idx as u64, cfg.profile.aim_jitter_px);
            (
                press_ms,
                (press_ms as f64 - obj.time_ms as f64).abs(),
                target,
                0.0,
                0.0,
            )
        };

        let aim_start_ms = note_press_ms.saturating_sub(aim_lead).max(clock_ms);
        let from_pos = current_osu_pos;

        // 1. Real-time cursor approach phase.
        let mut t_ms = aim_start_ms;
        loop {
            if let Err(reason) = live_sleep_until(
                origin,
                t_ms,
                &reader,
                &mut guard,
                &mut actuator,
                stop_flag,
                kill_switch,
            ) {
                aborted_reason = Some(reason);
                break;
            }
            let span = note_press_ms.saturating_sub(aim_start_ms);
            let frac = if span == 0 {
                1.0
            } else {
                (t_ms.saturating_sub(aim_start_ms) as f64 / span as f64).clamp(0.0, 1.0)
            };
            let (ox, oy) = if humanize {
                human_cursor_position(from_pos, target_start, frac, arc_sign, arc_mag)
            } else {
                let ease = minimum_jerk(frac);
                (
                    from_pos.0 + (target_start.0 - from_pos.0) * ease,
                    from_pos.1 + (target_start.1 - from_pos.1) * ease,
                )
            };
            current_osu_pos = (ox, oy);
            let (sx, sy) = transform.osu_to_screen(ox, oy);
            if let Err(err) = actuator.move_cursor(sx, sy) {
                aborted_reason = Some(format!("win32 move_cursor failed: {err}"));
                break;
            }
            cursor_moves += 1;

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
            live_guard_check(&reader, &mut guard, &mut actuator, stop_flag, kill_switch)
        {
            aborted_reason = Some(reason);
            break;
        }
        if let Err(err) = actuator.send_key(key, true) {
            aborted_reason = Some(format!("win32 key_down failed: {err}"));
            break;
        }
        key_presses += 1;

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

        // 3. Real-time slider/spinner hold tracking or tap release.
        let next_note_start = beatmap
            .hit_objects
            .get(idx + 1)
            .map(|n| ((n.time_ms as i64) + cfg.profile.timing_offset_ms).max(0) as u64);
        let release_ms = if obj.is_hold() {
            let raw_end =
                ((obj.end_time_ms() as i64) + cfg.profile.timing_offset_ms).max(0) as u64;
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
                if let Err(reason) = live_sleep_until(
                    origin,
                    hold_t,
                    &reader,
                    &mut guard,
                    &mut actuator,
                    stop_flag,
                    kill_switch,
                ) {
                    aborted_reason = Some(reason);
                    break;
                }
                let follow_pos = obj.position_at_ms(hold_t, cfg.profile.spinner_rpm);
                let jittered = apply_deterministic_jitter(
                    follow_pos,
                    (idx as u64).wrapping_mul(31).wrapping_add(hold_t),
                    cfg.profile.aim_jitter_px,
                );
                current_osu_pos = jittered;
                let (sx, sy) = transform.osu_to_screen(jittered.0, jittered.1);
                if let Err(err) = actuator.move_cursor(sx, sy) {
                    aborted_reason = Some(format!("win32 move_cursor hold failed: {err}"));
                    break;
                }
                cursor_moves += 1;

                if hold_t >= release_ms {
                    break;
                }
                hold_t = hold_t.saturating_add(tick_ms).min(release_ms);
            }
        } else if let Err(reason) = live_sleep_until(
            origin,
            release_ms,
            &reader,
            &mut guard,
            &mut actuator,
            stop_flag,
            kill_switch,
        ) {
            aborted_reason = Some(reason);
        }

        if aborted_reason.is_some() {
            break;
        }

        if let Err(err) = actuator.send_key(key, false) {
            aborted_reason = Some(format!("win32 key_up failed: {err}"));
            break;
        }
        key_releases += 1;
        clock_ms = release_ms;

        if matches!(
            obj.kind,
            HitObjectKind::Slider { .. } | HitObjectKind::Spinner { .. }
        ) && !matches!(judgement, OsuHitJudgement::Miss)
        {
            score += 30;
        }

        prev_note_end_pos = note_end_position(obj, cfg.profile.spinner_rpm);
        prev_note_time_ms = Some(obj.time_ms);

        let acc_now = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);

        if humanize {
            let hp_step = human_engine.apply_hp_step(dt_since_prev_ms, judgement);
            if hp_step.clutch_saved {
                let clutch_ev = GameSummaryEvent::ClutchSave {
                    beatmap_title: beatmap_title.clone(),
                    lowest_hp_pct: hp_step.clutch_lowest_hp_pct,
                    combo,
                    timestamp_ms: clock_ms,
                };
                brain_prompts.push(clutch_ev.format_for_brain());
                summarized_events.push(clutch_ev);
            }
            if hp_step.failed {
                map_failed = true;
                let progress_pct =
                    (((idx + 1) as f32 / total_notes as f32) * 100.0).clamp(0.0, 100.0);
                let fail_ev = GameSummaryEvent::MapFailed {
                    beatmap_title: beatmap_title.clone(),
                    progress_pct,
                    max_combo,
                    misses,
                    accuracy: acc_now,
                    timestamp_ms: clock_ms,
                };
                brain_prompts.push(fail_ev.format_for_brain());
                summarized_events.push(fail_ev);
                break;
            }
        }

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

    // Always release held keys and disarm guard on exit.
    let release_ok = actuator.release_all().is_ok();
    guard.disarm();

    let completed = aborted_reason.is_none() && !map_failed;
    let final_acc = compute_accuracy_pct(hits_300, hits_100, hits_50, misses);

    if completed && humanize && human_engine.needs_finish_clutch_event() {
        let clutch_ev = GameSummaryEvent::ClutchSave {
            beatmap_title: beatmap_title.clone(),
            lowest_hp_pct: human_engine.min_hp_pct(),
            combo,
            timestamp_ms: clock_ms,
        };
        brain_prompts.push(clutch_ev.format_for_brain());
        summarized_events.push(clutch_ev);
    }

    if completed {
        let results_ts = clock_ms.max(beatmap_summary.duration_ms).saturating_add(120);
        clock_ms = results_ts;
        let end_state = OsuGameplayState {
            scene: OsuScene::Results,
            window,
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

    let (min_hp_pct, final_hp_pct, outcome) = if aborted_reason.is_some() {
        (
            if humanize { human_engine.min_hp_pct() } else { 100.0 },
            if humanize { human_engine.hp_pct() } else { 100.0 },
            OsuPlayOutcomeKind::Aborted,
        )
    } else if map_failed {
        (0.0, 0.0, OsuPlayOutcomeKind::Failed)
    } else if humanize {
        let min_hp = human_engine.min_hp_pct();
        let outcome = if min_hp < 18.0 {
            OsuPlayOutcomeKind::ClutchPassed
        } else {
            OsuPlayOutcomeKind::Passed
        };
        (min_hp, human_engine.hp_pct(), outcome)
    } else {
        (100.0, 100.0, OsuPlayOutcomeKind::Passed)
    };

    Ok(OsuSimulationReport {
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
        cursor_moves,
        key_presses,
        key_releases,
        simulated_duration_ms: clock_ms,
        safety_audit: OsuSafetyAudit {
            disarmed_by_default,
            kill_switch_checked: true,
            window_focus_checked: true,
            viewport_bound_checked: true,
            cursor_within_viewport: true,
            keys_released_on_exit: release_ok,
            zero_real_os_input: false,
        },
        summarized_events,
        brain_prompts,
        outcome,
        min_hp_pct,
        final_hp_pct,
        star_rating,
        skill_tier,
    })
}

fn live_abort_signal_check(stop_flag: &AtomicBool, kill_switch: &KillSwitch) -> Result<(), String> {
    if stop_flag.load(Ordering::SeqCst) {
        return Err("stop_flag_triggered".to_owned());
    }
    if kill_switch.is_triggered() {
        return Err("kill_switch_triggered".to_owned());
    }
    if is_f9_pressed() {
        return Err("f9_emergency_stop_triggered".to_owned());
    }
    Ok(())
}

fn live_guard_check(
    reader: &Win32OsuWindowReader,
    guard: &mut OsuInputGuard,
    actuator: &mut Win32OsuActuator,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<(), String> {
    if let Err(reason) = live_abort_signal_check(stop_flag, kill_switch) {
        let _ = actuator.release_all();
        guard.disarm();
        return Err(reason);
    }
    if actuator.emergency_stop_pressed() {
        let _ = actuator.release_all();
        guard.disarm();
        return Err("emergency_stop_hotkey_triggered".to_owned());
    }
    let live_window = reader.query_window();
    if live_window.minimized || !live_window.focused {
        let _ = actuator.release_all();
        guard.disarm();
        return Err("osu_window_unfocused_or_minimized".to_owned());
    }
    if let Err(reason) = guard.validate(&live_window, 0, 0) {
        let _ = actuator.release_all();
        guard.disarm();
        return Err(reason.to_string());
    }
    Ok(())
}

fn live_sleep_until(
    origin: Instant,
    target_ms: u64,
    reader: &Win32OsuWindowReader,
    guard: &mut OsuInputGuard,
    actuator: &mut Win32OsuActuator,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<(), String> {
    loop {
        live_guard_check(reader, guard, actuator, stop_flag, kill_switch)?;
        let elapsed_ms = origin.elapsed().as_millis() as u64;
        if elapsed_ms >= target_ms {
            return Ok(());
        }
        let remain = target_ms - elapsed_ms;
        std::thread::sleep(Duration::from_millis(remain.min(8)));
    }
}

fn aborted_empty_report(
    beatmap: OsuBeatmapSummary,
    star_rating: f32,
    skill_tier: OsuSkillTier,
    reason: String,
    disarmed_by_default: bool,
    viewport_bound_checked: bool,
    zero_real_os_input: bool,
) -> OsuSimulationReport {
    OsuSimulationReport {
        beatmap,
        completed: false,
        aborted_reason: Some(reason),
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
            viewport_bound_checked,
            cursor_within_viewport: true,
            keys_released_on_exit: true,
            zero_real_os_input,
        },
        summarized_events: Vec::new(),
        brain_prompts: Vec::new(),
        outcome: OsuPlayOutcomeKind::Aborted,
        min_hp_pct: 100.0,
        final_hp_pct: 100.0,
        star_rating,
        skill_tier,
    }
}

struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    fn new(seed: u64) -> Self {
        Self {
            state: seed ^ 0x9E37_79B9_7F4A_7C15,
        }
    }

    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn next_f64(&mut self) -> f64 {
        // Uniform in (0, 1)
        let bits = self.next_u64() >> 11;
        ((bits as f64) + 0.5) / ((1u64 << 53) as f64)
    }

    fn next_gaussian_pair(&mut self) -> (f64, f64) {
        let u1 = self.next_f64().clamp(1e-12, 1.0 - 1e-12);
        let u2 = self.next_f64();
        let r = (-2.0 * u1.ln()).sqrt();
        let theta = 2.0 * PI * u2;
        (r * theta.cos(), r * theta.sin())
    }
}

struct NoteVarianceSample {
    timing_jitter_ms: f64,
    aim_dx: f64,
    aim_dy: f64,
    arc_sign: f64,
    arc_mag: f64,
}

struct HpStepResult {
    failed: bool,
    clutch_saved: bool,
    clutch_lowest_hp_pct: f32,
}

struct HumanPlayEngine {
    rng: SplitMix64,
    star_rating: f64,
    hp_drain: f64,
    comfort_sr: f64,
    base_aim_px: f64,
    base_timing_ms: f64,
    vel_comfort: f64,
    stream_comfort_ms: f64,
    mood_mult: f64,
    energy_mult: f64,
    stamina: f64,
    hp: f64,
    min_hp: f64,
    clutch_dipped: bool,
    clutch_emitted: bool,
    clutch_lowest_hp: f64,
}

impl HumanPlayEngine {
    fn new(skill: &OsuSkillProfile, star_rating: f32, hp_drain_rate: f64) -> Self {
        let (comfort_sr, base_aim_px, base_timing_ms, vel_comfort, stream_comfort_ms) =
            match skill.tier {
                OsuSkillTier::Casual5Star => (5.0, 14.0, 18.0, 38.0, 125.0),
                OsuSkillTier::Expert7To8Star => (7.7, 10.2, 13.8, 66.0, 74.0),
                OsuSkillTier::Challenge8Plus => (8.7, 8.6, 11.2, 82.0, 62.0),
            };
        let mood_lower = skill.mood.trim().to_ascii_lowercase();
        let mood_mult = match mood_lower.as_str() {
            "focused" | "competitive" | "tryhard" => 0.86,
            "happy" | "energetic" | "excited" => 0.96,
            "chill" | "relaxed" | "cozy" => 1.12,
            "sleepy" | "tired" => 2.10,
            _ => 1.00,
        };
        let energy = f64::from(skill.social_energy.clamp(0.0, 1.0));
        let energy_mult = 1.0 + (0.75 - energy).max(0.0) * 0.95;

        Self {
            rng: SplitMix64::new(skill.seed),
            star_rating: f64::from(star_rating),
            hp_drain: hp_drain_rate.clamp(1.0, 10.0),
            comfort_sr,
            base_aim_px,
            base_timing_ms,
            vel_comfort,
            stream_comfort_ms,
            mood_mult,
            energy_mult,
            stamina: 1.0,
            hp: 100.0,
            min_hp: 100.0,
            clutch_dipped: false,
            clutch_emitted: false,
            clutch_lowest_hp: 100.0,
        }
    }

    fn sample_note_variance(
        &mut self,
        note_idx: u64,
        dt_ms: u64,
        jump_dist: f64,
        radius_px: f64,
        is_spinner: bool,
    ) -> NoteVarianceSample {
        let dt_s = (dt_ms.max(40) as f64) / 1000.0;
        let jump_vel = (jump_dist / radius_px.max(12.0)) / dt_s;

        // Update stamina: drains on fast streams and huge rapid jumps, recovers on slower sections.
        if !is_spinner {
            let mut drain = 0.0f64;
            if (dt_ms as f64) < self.stream_comfort_ms + 18.0 {
                drain += 0.018 * ((self.stream_comfort_ms + 22.0 - dt_ms as f64).max(0.0) / 30.0);
            }
            if jump_vel > self.vel_comfort * 0.85 {
                drain += 0.022 * ((jump_vel - self.vel_comfort * 0.85) / 25.0).min(2.2);
            }
            if drain > 0.0 {
                self.stamina = (self.stamina - drain).max(0.25);
            } else {
                let recover = (dt_s * 0.18).min(0.35);
                self.stamina = (self.stamina + recover).min(1.0);
            }
        }

        let fatigue_mult = 1.0 + (1.0 - self.stamina) * 0.55;
        let excess_sr = (self.star_rating - self.comfort_sr).max(0.0);
        let vel_spike = ((jump_vel - self.vel_comfort).max(0.0) / 22.0).min(2.4);
        let stream_spike =
            (((self.stream_comfort_ms - dt_ms as f64).max(0.0)) / 18.0).min(2.0);

        let diff_scale = self.mood_mult
            * self.energy_mult
            * fatigue_mult
            * (1.0 + excess_sr * 0.55 + vel_spike * 0.65 + stream_spike * 0.55);

        let (g_ax, g_ay) = self.rng.next_gaussian_pair();
        let (g_t, g_arc) = self.rng.next_gaussian_pair();

        let aim_sigma = if is_spinner {
            2.5
        } else {
            self.base_aim_px * diff_scale
        };
        let timing_sigma = if is_spinner {
            6.0
        } else {
            self.base_timing_ms * diff_scale
        };

        let arc_sign = if (note_idx ^ self.rng.next_u64()).is_multiple_of(2) {
            1.0
        } else {
            -1.0
        };
        let arc_mag = (jump_dist * (0.045 + 0.025 * g_arc.abs().min(1.5))).min(24.0);

        NoteVarianceSample {
            timing_jitter_ms: g_t * timing_sigma,
            aim_dx: g_ax * aim_sigma,
            aim_dy: g_ay * aim_sigma,
            arc_sign,
            arc_mag,
        }
    }

    fn apply_hp_step(&mut self, dt_ms: u64, judgement: OsuHitJudgement) -> HpStepResult {
        // Breaks (> 1.5s gap) do not passively drain HP.
        let active_dt_s = (dt_ms as f64 / 1000.0).min(1.5);
        let passive_drain = self.hp_drain * 1.10 * active_dt_s;
        self.hp = (self.hp - passive_drain).max(0.0);

        match judgement {
            OsuHitJudgement::Hit300 => {
                let gain = (4.8 - self.hp_drain * 0.28).max(1.8);
                self.hp = (self.hp + gain).min(100.0);
            }
            OsuHitJudgement::Hit100 => {
                let gain = (1.8 - self.hp_drain * 0.14).max(0.4);
                self.hp = (self.hp + gain).min(100.0);
            }
            OsuHitJudgement::Hit50 => {
                self.hp = (self.hp - self.hp_drain * 0.45).max(0.0);
            }
            OsuHitJudgement::Miss => {
                let loss = 6.5 + self.hp_drain * 2.1;
                self.hp = (self.hp - loss).max(0.0);
            }
        }

        self.min_hp = self.min_hp.min(self.hp);

        if self.hp <= 0.0 {
            return HpStepResult {
                failed: true,
                clutch_saved: false,
                clutch_lowest_hp_pct: 0.0,
            };
        }

        if self.hp < 18.0 {
            self.clutch_dipped = true;
            self.clutch_lowest_hp = self.clutch_lowest_hp.min(self.hp);
        }

        let mut clutch_saved = false;
        if self.clutch_dipped && !self.clutch_emitted && self.hp >= 28.0 {
            self.clutch_emitted = true;
            clutch_saved = true;
        }

        HpStepResult {
            failed: false,
            clutch_saved,
            clutch_lowest_hp_pct: self.clutch_lowest_hp as f32,
        }
    }

    fn needs_finish_clutch_event(&self) -> bool {
        self.clutch_dipped && !self.clutch_emitted
    }

    fn min_hp_pct(&self) -> f32 {
        self.min_hp as f32
    }

    fn hp_pct(&self) -> f32 {
        self.hp as f32
    }
}

fn note_end_position(obj: &HitObject, spinner_rpm: f64) -> (f64, f64) {
    match obj.kind {
        HitObjectKind::Circle => (obj.x, obj.y),
        HitObjectKind::Slider { .. } | HitObjectKind::Spinner { .. } => {
            obj.position_at_ms(obj.end_time_ms(), spinner_rpm)
        }
    }
}

fn human_cursor_position(
    from: (f64, f64),
    to: (f64, f64),
    frac: f64,
    arc_sign: f64,
    arc_mag: f64,
) -> (f64, f64) {
    let ease = minimum_jerk(frac);
    let dx = to.0 - from.0;
    let dy = to.1 - from.1;
    let dist = (dx * dx + dy * dy).sqrt();
    let mut x = from.0 + dx * ease;
    let mut y = from.1 + dy * ease;

    if dist > 4.0 && arc_mag > 0.0 {
        let perp_x = -dy / dist;
        let perp_y = dx / dist;
        let bell = (PI * ease).sin();
        x += perp_x * arc_sign * arc_mag * bell;
        y += perp_y * arc_sign * arc_mag * bell;
    }

    (
        x.clamp(0.0, OSU_PLAYFIELD_WIDTH),
        y.clamp(0.0, OSU_PLAYFIELD_HEIGHT),
    )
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
    let h1 = seed
        .wrapping_mul(6364136223846793005)
        .wrapping_add(1442695040888963407);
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

    fn build_7_star_jump_map(hp: f64, notes: u64) -> OsuBeatmap {
        let mut raw = format!(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Starlight Jumps\nArtist:Yuna Arena\nVersion:Expert 7.5\n[Difficulty]\nHPDrainRate:{hp}\nCircleSize:4.2\nOverallDifficulty:9\nApproachRate:9.6\nSliderMultiplier:1.8\nSliderTickRate:1\n[TimingPoints]\n0,300,4,2,0,100,1,0\n[HitObjects]\n"
        );
        for i in 0..notes {
            let (x, y) = match i % 4 {
                0 => (108, 92),
                1 => (404, 108),
                2 => (124, 296),
                _ => (392, 284),
            };
            raw.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 155));
        }
        OsuBeatmap::parse(&raw).expect("parse 7-star jump map")
    }

    fn build_7_8_star_clutch_spike_map() -> OsuBeatmap {
        let mut raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Crimson Clutch\nArtist:Yuna Arena\nVersion:Extra Spike\n[Difficulty]\nHPDrainRate:6.5\nCircleSize:4.3\nOverallDifficulty:9.0\nApproachRate:9.7\nSliderMultiplier:1.8\nSliderTickRate:1\n[TimingPoints]\n0,300,4,2,0,100,1,0\n[HitObjects]\n",
        );
        let mut t = 500u64;
        // Phase 1: 30 solid 7★ intro jumps
        for i in 0..30u64 {
            let (x, y) = if i % 2 == 0 { (130, 110) } else { (380, 270) };
            raw.push_str(&format!("{x},{y},{t},1,0\n"));
            t += 160;
        }
        // Phase 2: Short brutal cross-screen diffspike to push HP < 18% without guaranteed fail
        for i in 0..9u64 {
            let (x, y) = if i % 2 == 0 { (56, 48) } else { (456, 336) };
            raw.push_str(&format!("{x},{y},{t},1,0\n"));
            t += 108;
        }
        // Phase 3: 50 clean recovery jumps
        for i in 0..50u64 {
            let (x, y) = if i % 2 == 0 { (150, 140) } else { (360, 240) };
            raw.push_str(&format!("{x},{y},{t},1,0\n"));
            t += 170;
        }
        OsuBeatmap::parse(&raw).expect("parse clutch map")
    }

    fn build_brutal_9_star_map() -> OsuBeatmap {
        let mut raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Oblivion Overdrive\nArtist:Yuna Boss\nVersion:Cataclysm 9.5\n[Difficulty]\nHPDrainRate:7.5\nCircleSize:4.8\nOverallDifficulty:9.8\nApproachRate:10.0\nSliderMultiplier:2.0\nSliderTickRate:1\n[TimingPoints]\n0,220,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..90u64 {
            let (x, y) = if i % 2 == 0 { (36, 28) } else { (476, 356) };
            raw.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 95));
        }
        OsuBeatmap::parse(&raw).expect("parse brutal map")
    }

    #[test]
    fn headless_runner_completes_demo_beatmap_with_zero_os_input_and_clean_guards() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let report =
            HeadlessOsuRunner::run(&beatmap, &OsuAimProfile::default(), OsuFaultInjection::None);

        assert!(report.completed, "expected clean completion: {report:?}");
        assert_eq!(report.outcome, OsuPlayOutcomeKind::Passed);
        assert!(report.aborted_reason.is_none());
        assert_eq!(report.misses, 0);
        assert!(report.accuracy_pct >= 99.0);
        assert_eq!(report.max_combo, 18);
        assert!(report.cursor_moves > 40);
        assert_eq!(report.key_presses, 18);
        assert_eq!(report.key_releases, 18);
        assert_eq!(report.star_rating, beatmap.estimate_star_rating());
        assert_eq!(report.skill_tier, OsuSkillTier::Expert7To8Star);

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
            assert_eq!(report.outcome, OsuPlayOutcomeKind::Aborted);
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

    #[test]
    fn humanized_expert_passes_7_to_8_star_map_with_realistic_accuracy() {
        let beatmap = build_7_star_jump_map(5.5, 96);
        let sr = beatmap.estimate_star_rating();
        assert!((6.8..=8.2).contains(&sr), "expected 7-8★ map, got {sr}");

        let profile = OsuAimProfile {
            skill: OsuSkillProfile {
                tier: OsuSkillTier::Expert7To8Star,
                mood: "focused".to_owned(),
                social_energy: 0.85,
                seed: 42,
                humanize: true,
            },
            ..OsuAimProfile::default()
        };
        let report = HeadlessOsuRunner::run(&beatmap, &profile, OsuFaultInjection::None);
        assert!(report.completed, "expected pass on 7★ map: {report:?}");
        assert_eq!(report.outcome, OsuPlayOutcomeKind::Passed);
        assert!(
            (92.0..=99.2).contains(&report.accuracy_pct),
            "expected humanlike 92..99.2% acc, got {:.2}%",
            report.accuracy_pct
        );
        assert!(report.final_hp_pct > 50.0);
        assert!(report.safety_audit.cursor_within_viewport);
        assert!(report.safety_audit.keys_released_on_exit);
        assert!(report.safety_audit.zero_real_os_input);
    }

    #[test]
    fn humanized_expert_produces_clutch_passed_and_emits_clutch_save_event() {
        let beatmap = build_7_8_star_clutch_spike_map();
        let mut found_clutch: Option<OsuSimulationReport> = None;
        for seed in 1..=64u64 {
            let profile = OsuAimProfile {
                skill: OsuSkillProfile {
                    tier: OsuSkillTier::Expert7To8Star,
                    mood: "neutral".to_owned(),
                    social_energy: 0.70,
                    seed,
                    humanize: true,
                },
                ..OsuAimProfile::default()
            };
            let report = HeadlessOsuRunner::run(&beatmap, &profile, OsuFaultInjection::None);
            if report.outcome == OsuPlayOutcomeKind::ClutchPassed {
                found_clutch = Some(report);
                break;
            }
        }
        let report = found_clutch.expect("expected a ClutchPassed run across seeded trials");
        assert!(report.completed);
        assert!(report.min_hp_pct > 0.0 && report.min_hp_pct < 18.0);
        assert!(report.final_hp_pct > report.min_hp_pct);
        assert!(
            report
                .summarized_events
                .iter()
                .any(|ev| matches!(ev, GameSummaryEvent::ClutchSave { .. })),
            "ClutchPassed must emit ClutchSave event"
        );
    }

    #[test]
    fn humanized_runner_fails_on_brutal_8_plus_map_and_sleepy_mood_emitting_map_failed() {
        let brutal = build_brutal_9_star_map();
        assert!(
            brutal.estimate_star_rating() >= 8.5,
            "expected brutal >= 8.5★, got {}",
            brutal.estimate_star_rating()
        );
        let brutal_profile = OsuAimProfile {
            skill: OsuSkillProfile {
                tier: OsuSkillTier::Expert7To8Star,
                mood: "neutral".to_owned(),
                social_energy: 0.70,
                seed: 7,
                humanize: true,
            },
            ..OsuAimProfile::default()
        };
        let brutal_report =
            HeadlessOsuRunner::run(&brutal, &brutal_profile, OsuFaultInjection::None);
        assert!(!brutal_report.completed);
        assert_eq!(brutal_report.outcome, OsuPlayOutcomeKind::Failed);
        assert_eq!(brutal_report.final_hp_pct, 0.0);
        assert!(
            brutal_report
                .summarized_events
                .iter()
                .any(|ev| matches!(ev, GameSummaryEvent::MapFailed { .. })),
            "Failed run must emit MapFailed event"
        );
        assert!(brutal_report.safety_audit.keys_released_on_exit);

        let seven_star = build_7_star_jump_map(6.5, 96);
        let sleepy_profile = OsuAimProfile {
            skill: OsuSkillProfile {
                tier: OsuSkillTier::Expert7To8Star,
                mood: "sleepy".to_owned(),
                social_energy: 0.15,
                seed: 19,
                humanize: true,
            },
            ..OsuAimProfile::default()
        };
        let sleepy_report =
            HeadlessOsuRunner::run(&seven_star, &sleepy_profile, OsuFaultInjection::None);
        assert!(!sleepy_report.completed);
        assert_eq!(sleepy_report.outcome, OsuPlayOutcomeKind::Failed);
        assert_eq!(sleepy_report.final_hp_pct, 0.0);
        assert!(sleepy_report
            .summarized_events
            .iter()
            .any(|ev| matches!(ev, GameSummaryEvent::MapFailed { .. })));
    }

    #[test]
    fn live_playback_rejects_immediately_when_stop_flag_or_kill_switch_is_active() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let cfg = LiveOsuPlaybackConfig::default();

        let stop_flag = AtomicBool::new(true);
        let ks = KillSwitch::new();
        let err = run_live_playback(&beatmap, &cfg, &stop_flag, &ks)
            .expect_err("stop_flag must abort before touching OS");
        assert!(err.contains("stop flag"));

        let stop_clear = AtomicBool::new(false);
        ks.trigger();
        let err2 = run_live_playback(&beatmap, &cfg, &stop_clear, &ks)
            .expect_err("kill_switch must abort before touching OS");
        assert!(err2.contains("kill switch"));
    }

    #[test]
    fn skill_tier_and_outcome_serialize_to_exact_web_studio_contract() {
        assert_eq!(
            serde_json::to_string(&OsuSkillTier::Casual5Star).unwrap(),
            r#""casual_5_star""#
        );
        assert_eq!(
            serde_json::to_string(&OsuSkillTier::Expert7To8Star).unwrap(),
            r#""expert_7_to_8_star""#
        );
        assert_eq!(
            serde_json::to_string(&OsuSkillTier::Challenge8Plus).unwrap(),
            r#""challenge_8_plus""#
        );
        assert_eq!(
            serde_json::to_string(&OsuPlayOutcomeKind::Passed).unwrap(),
            r#""passed""#
        );
        assert_eq!(
            serde_json::to_string(&OsuPlayOutcomeKind::ClutchPassed).unwrap(),
            r#""clutch_passed""#
        );
        assert_eq!(
            serde_json::to_string(&OsuPlayOutcomeKind::Failed).unwrap(),
            r#""failed""#
        );
        assert_eq!(
            serde_json::to_string(&OsuPlayOutcomeKind::Aborted).unwrap(),
            r#""aborted""#
        );
    }
}
