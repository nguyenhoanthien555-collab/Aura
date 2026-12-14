use std::f64::consts::PI;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::game_engine::{
    event_summarizer::{GameEventSummarizer, GameSummaryEvent, SummarizerConfig},
    osu_actuator::{
        MockOsuActuator, OsuActuatorBackend, RecordedActuatorEvent, Win32HighResTimer,
        Win32OsuActuator, is_f9_pressed, is_global_kill_hotkey_pressed,
    },
    osu_beatmap::{
        HitObject, HitObjectKind, OSU_PLAYFIELD_HEIGHT, OSU_PLAYFIELD_WIDTH, OsuActiveMods,
        OsuBeatmap, OsuBeatmapSummary, OsuPlayfieldTransform, SliderPath,
    },
    osu_input::{
        DEFAULT_MAX_FRAME_AGE_MS, DEFAULT_TAP_DURATION_MS, KillSwitch, OsuInputGuard, OsuKey,
        OsuNoteTiming, OsuTimingPlanner,
    },
    osu_preflight::OsuCalibrationConfig,
    osu_state::{
        OsuGameplayState, OsuScene, OsuTelemetrySource, OsuWindowState, SharedOsuTelemetry,
        Win32OsuWindowReader, is_bound_window_focused, query_client_viewport,
    },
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
    #[serde(default)]
    pub telemetry_source: OsuTelemetrySource,
}

#[derive(Clone, Debug)]
pub struct LiveOsuPlaybackConfig {
    pub profile: OsuAimProfile,
    pub auto_focus_window: bool,
    pub start_delay_ms: u64,
    pub search_and_enter_title: Option<String>,
    pub calibration: OsuCalibrationConfig,
    pub active_mods: OsuActiveMods,
    /// When true (e.g. Auto-Takeover), immediately skips notes earlier than current song clock.
    pub allow_mid_song_join: bool,
    /// Initial song clock (ms) when running without `tosu` WebSocket telemetry.
    pub fallback_start_song_ms: i64,
}

impl Default for LiveOsuPlaybackConfig {
    fn default() -> Self {
        Self {
            profile: OsuAimProfile::default(),
            auto_focus_window: true,
            start_delay_ms: 1_500,
            search_and_enter_title: None,
            calibration: OsuCalibrationConfig::default(),
            active_mods: OsuActiveMods::default(),
            allow_mid_song_join: true,
            fallback_start_song_ms: 0,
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
            elevated_mismatch: false,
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
            telemetry_source: OsuTelemetrySource::None,
        }
    }
}

/// Independent chronological key transition for decoupled 500 Hz live playback.
/// Allows alternating `Z`/`X` overlap on 180-260 BPM streams while the cursor moves continuously.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PlannedKeyEvent {
    pub at_ms: f64,
    pub key: OsuKey,
    pub is_down: bool,
    pub note_index: usize,
}

#[derive(Clone, Debug)]
enum CursorSegment {
    /// Holds steady at `pos` until `end_ms`.
    Hold {
        start_ms: f64,
        end_ms: f64,
        pos: (f64, f64),
    },
    /// Smoothly travels from `from` to `to` across `[start_ms, end_ms]` with optional human curve.
    Approach {
        start_ms: f64,
        end_ms: f64,
        from: (f64, f64),
        to: (f64, f64),
        humanize: bool,
        arc_sign: f64,
        arc_mag: f64,
    },
    /// Continuously tracks a Slider or Spinner object across `[start_ms, end_ms]`.
    TrackObject {
        start_ms: f64,
        end_ms: f64,
        object: HitObject,
        path: Option<SliderPath>,
        timing_offset_ms: i64,
        spinner_rpm: f64,
        aim_jitter_px: f64,
        note_index: usize,
    },
}

impl CursorSegment {
    fn start_ms(&self) -> f64 {
        match self {
            Self::Hold { start_ms, .. }
            | Self::Approach { start_ms, .. }
            | Self::TrackObject { start_ms, .. } => *start_ms,
        }
    }

    fn end_ms(&self) -> f64 {
        match self {
            Self::Hold { end_ms, .. }
            | Self::Approach { end_ms, .. }
            | Self::TrackObject { end_ms, .. } => *end_ms,
        }
    }

    fn eval(&self, t_ms: f64) -> (f64, f64) {
        match self {
            Self::Hold { pos, .. } => *pos,
            Self::Approach {
                start_ms,
                end_ms,
                from,
                to,
                humanize,
                arc_sign,
                arc_mag,
            } => {
                let span = (end_ms - start_ms).max(1e-6);
                let frac = ((t_ms - start_ms) / span).clamp(0.0, 1.0);
                if *humanize {
                    human_cursor_position(*from, *to, frac, *arc_sign, *arc_mag)
                } else {
                    let ease = minimum_jerk(frac);
                    (
                        (from.0 + (to.0 - from.0) * ease).clamp(0.0, OSU_PLAYFIELD_WIDTH),
                        (from.1 + (to.1 - from.1) * ease).clamp(0.0, OSU_PLAYFIELD_HEIGHT),
                    )
                }
            }
            Self::TrackObject {
                object,
                path,
                start_ms,
                timing_offset_ms,
                spinner_rpm,
                aim_jitter_px,
                note_index,
                ..
            } => {
                // Meet a late slider press at its head, then converge to actual slider time.
                let start = object.time_ms as f64 + *timing_offset_ms as f64;
                let lag = (*start_ms - start).max(0.0);
                let recovery = (object.end_time_ms() as f64 + *timing_offset_ms as f64 - start_ms)
                    .clamp(1.0, 45.0);
                let correction = lag * (1.0 - (t_ms - start_ms) / recovery).clamp(0.0, 1.0);
                let clamped_ms = (t_ms - *timing_offset_ms as f64 - correction).max(0.0).round() as u64;
                let follow = object.position_on_path(clamped_ms, *spinner_rpm, path.as_ref());
                if *aim_jitter_px > 0.0 {
                    apply_deterministic_jitter(
                        follow,
                        (*note_index as u64)
                            .wrapping_mul(31)
                            .wrapping_add(clamped_ms / 8),
                        *aim_jitter_px,
                    )
                } else {
                    follow
                }
            }
        }
    }
}

/// Precomputed decoupled timeline for live `osu!lazer` playback:
/// cursor motion (`cursor_segments`) and `Z`/`X` keystroke events (`key_events`) advance
/// independently on the same song clock so fast streams never freeze the cursor during taps.
#[derive(Clone, Debug)]
pub struct LiveTimelinePlan {
    cursor_segments: Vec<CursorSegment>,
    key_events: Vec<PlannedKeyEvent>,
    initial_pos: (f64, f64),
    final_pos: (f64, f64),
    first_note_ms: f64,
    end_song_ms: f64,
}

impl LiveTimelinePlan {
    pub fn build(
        beatmap: &OsuBeatmap,
        profile: &OsuAimProfile,
        active_mods: OsuActiveMods,
    ) -> Self {
        let prepared = beatmap.prepared_for_play(active_mods);
        let center = (OSU_PLAYFIELD_WIDTH * 0.5, OSU_PLAYFIELD_HEIGHT * 0.5);
        if prepared.hit_objects.is_empty() {
            return Self {
                cursor_segments: Vec::new(),
                key_events: Vec::new(),
                initial_pos: center,
                final_pos: center,
                first_note_ms: 0.0,
                end_song_ms: 0.0,
            };
        }

        let aim_lead = profile.aim_lead_ms.max(40) as f64;
        let radius_px = prepared.difficulty.circle_radius_osu_px();
        let humanize = profile.skill.humanize;
        let star_rating = prepared.estimate_star_rating();
        let mut human_engine =
            HumanPlayEngine::new(&profile.skill, star_rating, prepared.difficulty.hp_drain_rate);
        let mut planner = OsuTimingPlanner::new();

        let mut cursor_segments: Vec<CursorSegment> =
            Vec::with_capacity(prepared.hit_objects.len() * 2 + 2);
        let mut raw_key_events: Vec<PlannedKeyEvent> =
            Vec::with_capacity(prepared.hit_objects.len() * 2);

        // Precompute note press times & humanized target offsets so cursor and keys share targets.
        struct PlannedNoteMeta {
            press_ms: f64,
            end_ms: f64,
            target: (f64, f64),
            arc_sign: f64,
            arc_mag: f64,
            is_hold: bool,
        }

        let mut metas: Vec<PlannedNoteMeta> = Vec::with_capacity(prepared.hit_objects.len());
        let mut prev_pos = center;
        let mut prev_time_ms: Option<u64> = None;

        for (idx, obj) in prepared.hit_objects.iter().enumerate() {
            let dt_since_prev_ms = prev_time_ms
                .map(|p| obj.time_ms.saturating_sub(p))
                .unwrap_or(400);
            let jump_dist = ((obj.x - prev_pos.0).powi(2) + (obj.y - prev_pos.1).powi(2)).sqrt();

            let (press_ms, target, arc_sign, arc_mag) = if humanize {
                let sample = human_engine.sample_note_variance(
                    idx as u64,
                    dt_since_prev_ms,
                    jump_dist,
                    radius_px,
                    matches!(obj.kind, HitObjectKind::Spinner { .. }),
                );
                // Reserve timing and spatial margin for input latency. Dense streams and
                // small circles need tighter bounds than isolated, low-OD jumps.
                let next_gap = prepared.hit_objects.get(idx + 1)
                    .map_or(400, |next| next.time_ms.saturating_sub(obj.time_ms));
                let spacing = dt_since_prev_ms.min(next_gap) as f64;
                let window = prepared.difficulty.hit_window_300_ms();
                let budget = (window * 0.63).min(spacing * 0.16).min(18.0);
                let jitter = (sample.timing_jitter_ms * 0.6).clamp(-budget, budget);
                let press = (obj.time_ms as f64 + profile.timing_offset_ms as f64 + jitter).max(0.0);
                let distance = sample.aim_dx.hypot(sample.aim_dy);
                let gain = (radius_px * 0.45 / distance.max(0.001)).min(0.65);
                let base_target = (
                    (obj.x + sample.aim_dx * gain).clamp(0.0, OSU_PLAYFIELD_WIDTH),
                    (obj.y + sample.aim_dy * gain).clamp(0.0, OSU_PLAYFIELD_HEIGHT),
                );
                let target =
                    apply_deterministic_jitter(base_target, idx as u64, profile.aim_jitter_px);
                (press, target, sample.arc_sign, sample.arc_mag)
            } else {
                let press = (obj.time_ms as f64 + profile.timing_offset_ms as f64).max(0.0);
                let target =
                    apply_deterministic_jitter((obj.x, obj.y), idx as u64, profile.aim_jitter_px);
                (press, target, 0.0, 0.0)
            };

            let target = if obj.is_hold() {
                obj.position_at_ms(obj.time_ms, profile.spinner_rpm)
            } else {
                target
            };
            let end_ms = if obj.is_hold() {
                (obj.end_time_ms() as f64 + profile.timing_offset_ms as f64).max(press_ms + 24.0)
            } else {
                press_ms
            };

            metas.push(PlannedNoteMeta {
                press_ms,
                end_ms,
                target,
                arc_sign,
                arc_mag,
                is_hold: obj.is_hold(),
            });

            prev_pos = note_end_position(obj, profile.spinner_rpm);
            prev_time_ms = Some(obj.time_ms);
        }

        // Build continuous cursor segments (never frozen by tap release durations!).
        let mut cursor_time = 0.0f64;
        let mut cursor_pos = center;

        for (idx, (obj, meta)) in prepared.hit_objects.iter().zip(metas.iter()).enumerate() {
            let approach_start = if idx == 0 {
                (meta.press_ms - aim_lead.max(180.0)).max(0.0)
            } else {
                let gap = (meta.press_ms - cursor_time).max(0.0);
                if gap <= aim_lead {
                    cursor_time
                } else {
                    meta.press_ms - aim_lead
                }
            };

            if approach_start > cursor_time + 0.5 {
                cursor_segments.push(CursorSegment::Hold {
                    start_ms: cursor_time,
                    end_ms: approach_start,
                    pos: cursor_pos,
                });
            }

            let seg_start = approach_start.max(cursor_time);
            if meta.press_ms > seg_start + 0.5 {
                cursor_segments.push(CursorSegment::Approach {
                    start_ms: seg_start,
                    end_ms: meta.press_ms,
                    from: cursor_pos,
                    to: meta.target,
                    humanize,
                    arc_sign: meta.arc_sign,
                    arc_mag: meta.arc_mag,
                });
            }

            if meta.is_hold {
                // Keep the key down through the tail while allowing a short exit into
                // a close following jump. Never insert overlapping, out-of-order segments.
                let exit_ms = metas.get(idx + 1).map_or(meta.end_ms, |next| {
                    let travel = ((next.press_ms - meta.press_ms) * 0.2).clamp(0.0, 22.0);
                    meta.end_ms.min(next.press_ms - travel).max(meta.press_ms)
                });
                let track = CursorSegment::TrackObject {
                    start_ms: meta.press_ms,
                    end_ms: exit_ms,
                    object: obj.clone(),
                    path: obj.slider_path(),
                    timing_offset_ms: profile.timing_offset_ms,
                    spinner_rpm: profile.spinner_rpm,
                    aim_jitter_px: profile.aim_jitter_px,
                    note_index: idx,
                };
                cursor_time = exit_ms;
                cursor_pos = track.eval(exit_ms);
                cursor_segments.push(track);
            } else {
                // On fast streams (gap <= 105ms), move immediately from press_ms to next note with 0 dwell!
                // On slower jumps, briefly rest on the hit circle for 6-12ms for crisp hit registration.
                let next_press = metas.get(idx + 1).map(|m| m.press_ms);
                let dwell_ms = match next_press {
                    Some(next_p) => {
                        let gap = (next_p - meta.press_ms).max(0.0);
                        if gap <= 105.0 {
                            0.0
                        } else {
                            (gap * 0.12).min(12.0)
                        }
                    }
                    None => 30.0,
                };
                if dwell_ms > 0.5 {
                    cursor_segments.push(CursorSegment::Hold {
                        start_ms: meta.press_ms,
                        end_ms: meta.press_ms + dwell_ms,
                        pos: meta.target,
                    });
                    cursor_time = meta.press_ms + dwell_ms;
                } else {
                    cursor_time = meta.press_ms;
                }
                cursor_pos = meta.target;
            }
        }

        // Build independent alternating Z/X key events with natural hold duration (38-50ms)
        // and clean per-key release clamping (alternate key can overlap on streams!).
        let mut last_release_for_z: Option<usize> = None;
        let mut last_release_for_x: Option<usize> = None;

        for (idx, (obj, meta)) in prepared.hit_objects.iter().zip(metas.iter()).enumerate() {
            let timing = if meta.is_hold {
                OsuNoteTiming::hold(
                    meta.press_ms.round() as u64,
                    obj.end_time_ms().max(meta.press_ms.round() as u64 + 24),
                )
            } else {
                OsuNoteTiming::tap(meta.press_ms.round() as u64)
            };
            let key = planner.plan_note(&timing).key;

            // Ensure same-key previous release happens strictly before this press.
            let prev_rel_slot = match key {
                OsuKey::Z => &mut last_release_for_z,
                OsuKey::X => &mut last_release_for_x,
            };
            if let Some(prev_idx) = *prev_rel_slot {
                let prev_rel = &mut raw_key_events[prev_idx];
                if prev_rel.at_ms >= meta.press_ms - 8.0 {
                    prev_rel.at_ms = (meta.press_ms - 8.0).max(0.0);
                }
            }

            // Natural tap hold duration (38..50ms) varies slightly by note index; sliders/spinners hold full duration.
            let natural_tap_ms = 38.0 + ((idx % 5) as f64) * 3.0;
            let release_ms = if meta.is_hold {
                meta.end_ms.max(meta.press_ms + 24.0)
            } else {
                meta.press_ms + natural_tap_ms
            };

            raw_key_events.push(PlannedKeyEvent {
                at_ms: meta.press_ms,
                key,
                is_down: true,
                note_index: idx,
            });
            let rel_idx = raw_key_events.len();
            raw_key_events.push(PlannedKeyEvent {
                at_ms: release_ms,
                key,
                is_down: false,
                note_index: idx,
            });
            *prev_rel_slot = Some(rel_idx);
        }

        // Chronological sort: if timestamps tie, process key-up before key-down to keep keys crisp.
        raw_key_events.sort_by(|a, b| {
            a.at_ms
                .total_cmp(&b.at_ms)
                .then_with(|| a.is_down.cmp(&b.is_down))
                .then_with(|| a.note_index.cmp(&b.note_index))
        });

        let first_note_ms = metas.first().map(|m| m.press_ms).unwrap_or(0.0);
        let last_key_ms = raw_key_events.last().map(|e| e.at_ms).unwrap_or(0.0);
        let end_song_ms = last_key_ms.max(cursor_time) + 250.0;

        Self {
            cursor_segments,
            key_events: raw_key_events,
            initial_pos: center,
            final_pos: cursor_pos,
            first_note_ms,
            end_song_ms,
        }
    }

    pub fn key_events(&self) -> &[PlannedKeyEvent] {
        &self.key_events
    }

    pub fn first_note_ms(&self) -> f64 {
        self.first_note_ms
    }

    pub fn end_song_ms(&self) -> f64 {
        self.end_song_ms
    }

    pub fn cursor_position_at(&self, t_ms: f64) -> (f64, f64) {
        if self.cursor_segments.is_empty() {
            return self.initial_pos;
        }
        if t_ms <= self.cursor_segments[0].start_ms() {
            return self.cursor_segments[0].eval(self.cursor_segments[0].start_ms());
        }
        // Binary search the last segment whose start_ms <= t_ms.
        let idx = self
            .cursor_segments
            .partition_point(|seg| seg.start_ms() <= t_ms)
            .saturating_sub(1);
        let seg = &self.cursor_segments[idx];
        if t_ms > seg.end_ms() && idx + 1 >= self.cursor_segments.len() {
            return self.final_pos;
        }
        seg.eval(t_ms.clamp(seg.start_ms(), seg.end_ms()))
    }
}

/// All transitions for the current song instant, shared by the real and mock actuators.
#[derive(Default)]
struct LiveDispatch {
    next: usize,
    held: [Option<usize>; 2],
    last_move: Option<((i32, i32), Instant)>,
    moves: usize,
    presses: usize,
    releases: usize,
}

impl LiveDispatch {
    fn release<A: OsuActuatorBackend>(&mut self, actuator: &mut A) -> Result<(), String> {
        actuator.release_all().map_err(|e| format!("key release failed: {e:?}"))?;
        self.releases += self.held.iter().flatten().count();
        self.held = [None; 2];
        self.last_move = None;
        Ok(())
    }

    fn tick<A: OsuActuatorBackend>(
        &mut self,
        plan: &LiveTimelinePlan,
        transform: &OsuPlayfieldTransform,
        actuator: &mut A,
        song_ms: f64,
        rejoin: bool,
    ) -> Result<(), String> {
        let events = plan.key_events();
        if rejoin {
            self.next = events.partition_point(|e| e.at_ms < song_ms - 12.0);
        }
        let first = self.next;
        while self.next < events.len() && events[self.next].at_ms <= song_ms {
            self.next += 1;
        }
        let due = &events[first..self.next];
        // A seek can cross many taps. Only the newest still-playable head can be hit.
        let mut press = due.iter().rev().find(|e| e.is_down).copied().filter(|e| {
            song_ms - e.at_ms <= 32.0
                && !due.iter().any(|up| !up.is_down && up.note_index == e.note_index)
        });
        for ev in due.iter().filter(|e| !e.is_down) {
            let slot = &mut self.held[ev.key as usize];
            if *slot == Some(ev.note_index) {
                actuator.send_key(ev.key, false).map_err(|e| format!("key up failed: {e:?}"))?;
                *slot = None;
                self.releases += 1;
            }
        }

        // Resume a hold at its current path position instead of replaying its head.
        let mut aim_ms = press.map_or(song_ms, |e| e.at_ms);
        if rejoin && press.is_none() {
            let i = plan.cursor_segments.partition_point(|s| s.start_ms() <= song_ms);
            if let Some(CursorSegment::TrackObject { note_index, end_ms, .. }) =
                plan.cursor_segments[..i].last()
                && *end_ms > song_ms + 12.0
            {
                press = events[..self.next].iter().rev()
                    .find(|e| e.note_index == *note_index)
                    .filter(|e| e.is_down)
                    .copied();
                aim_ms = song_ms;
            }
        }

        // Position the cursor BEFORE key-down, even on a late OS wakeup.
        let (x, y) = plan.cursor_position_at(aim_ms);
        let pos = transform.osu_to_screen(x, y);
        if press.is_some() || self.last_move.is_none_or(|(old, at)| {
            old != pos || at.elapsed() >= Duration::from_millis(8)
        }) {
            actuator.move_cursor(pos.0, pos.1).map_err(|e| format!("cursor move failed: {e:?}"))?;
            self.last_move = Some((pos, Instant::now()));
            self.moves += 1;
        }
        if let Some(ev) = press {
            actuator.send_key(ev.key, true).map_err(|e| format!("key down failed: {e:?}"))?;
            self.held[ev.key as usize] = Some(ev.note_index);
            self.presses += 1;
        }
        Ok(())
    }
}

/// Real-time Win32 `osu!` playback runner using [`Win32OsuWindowReader`] and [`Win32OsuActuator`].
/// Thin backward-compatible entry point delegating to [`run_live_playback_closed_loop`].
pub fn run_live_playback(
    beatmap: &OsuBeatmap,
    cfg: &LiveOsuPlaybackConfig,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
) -> Result<OsuSimulationReport, String> {
    run_live_playback_closed_loop(beatmap, cfg, None, stop_flag, kill_switch, |_| {})
}

/// Decoupled 500 Hz closed-loop Win32 `osu!lazer` playback engine.
///
/// - Acquires 1ms Windows system timer resolution ([`Win32HighResTimer`]).
/// - Runs continuous cursor tracking and independent alternating `Z`/`X` keystroke scheduling
///   so streams never pause the cursor during tap holds.
/// - Synchronizes tightly against `tosu` WebSocket v2 audio clock when available (handling
///   lead-in, Pause, Quick Retry, Mods, Bancho online guard, and real Pass/Fail/Results metrics),
///   and degrades cleanly to the calibrated local clock when `tosu` is absent.
/// - Performs O(1) bound-HWND focus verification on every tick (zero `EnumWindows` inside loop)
///   and unconditionally releases all held keys before returning.
pub fn run_live_playback_closed_loop<F>(
    beatmap: &OsuBeatmap,
    cfg: &LiveOsuPlaybackConfig,
    telemetry: Option<&SharedOsuTelemetry>,
    stop_flag: &AtomicBool,
    kill_switch: &KillSwitch,
    mut on_event: F,
) -> Result<OsuSimulationReport, String>
where
    F: FnMut(&GameSummaryEvent),
{
    let setup_started = Instant::now();
    if stop_flag.load(Ordering::SeqCst) {
        return Err("live playback aborted: stop flag is set".to_owned());
    }
    if kill_switch.is_triggered() {
        return Err("live playback aborted: kill switch is active".to_owned());
    }
    if is_f9_pressed() || is_global_kill_hotkey_pressed() {
        return Err("live playback aborted: emergency stop hotkey is pressed".to_owned());
    }
    if let Some(telem) = telemetry {
        let snap = telem.current();
        if snap.connected && snap.bancho_logged_in {
            return Err(
                "live playback blocked: Bancho online account detected; switch to Guest / Offline"
                    .to_owned(),
            );
        }
    }

    let reader = Win32OsuWindowReader::new();
    let mut window = reader.query_window();
    if !window.valid || window.hwnd == 0 || window.pid == 0 {
        return Err(
            "osu! window not found; please open osu!lazer before starting live playback".to_owned(),
        );
    }
    if window.elevated_mismatch {
        return Err(
            "osu!lazer is running as Administrator while Yuna is not; restart osu!lazer without Admin"
                .to_owned(),
        );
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

    let calibration = cfg.calibration.sanitized();
    let mut transform = OsuPlayfieldTransform::from_viewport_with_calibration(
        window.viewport,
        calibration.offset_x_px,
        calibration.offset_y_px,
        calibration.scale_mult,
    )
    .ok_or_else(|| "osu! window reported invalid viewport bounds".to_owned())?;

    let mut guard = OsuInputGuard::new(kill_switch.clone(), 120);
    let disarmed_by_default = !guard.armed;
    guard
        .arm(&window)
        .map_err(|err| format!("failed to arm live input guard: {err}"))?;

    let mut actuator = Win32OsuActuator::new();
    actuator
        .bind_viewport(window.viewport)
        .map_err(|err| format!("failed to bind Win32OsuActuator viewport: {err}"))?;

    let bound_hwnd = window.hwnd;
    let _high_res_timer = Win32HighResTimer::acquire();

    // Legacy quick search hook (kept for callers that pass `search_and_enter_title` directly).
    if let Some(ref title) = cfg.search_and_enter_title {
        let trimmed = title.trim();
        if !trimmed.is_empty() {
            live_fast_guard_check(bound_hwnd, &mut guard, &mut actuator, stop_flag, kill_switch)?;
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

    // Resolve active mods from telemetry if live `tosu` is connected, else config.
    let active_mods = telemetry
        .map(SharedOsuTelemetry::current)
        .filter(|s| s.connected && (!s.mods_name.is_empty() || s.mods_bitmask != 0))
        .map(|s| {
            if s.mods_bitmask != 0 {
                OsuActiveMods::from_bitmask(s.mods_bitmask)
            } else {
                OsuActiveMods::from_acronym_str(&s.mods_name)
            }
        })
        .unwrap_or(cfg.active_mods);
    let speed_mult = active_mods.speed_multiplier();

    let plan = LiveTimelinePlan::build(beatmap, &cfg.profile, active_mods);

    // Optional pre-start delay when running without `tosu` closed-loop sync.
    let using_tosu_initial = telemetry
        .and_then(|t| t.projected_audio_time_ms(speed_mult, calibration.audio_offset_ms))
        .is_some();

    let effective_start_delay_ms = if using_tosu_initial {
        0
    } else if cfg.start_delay_ms > 0 {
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
                live_fast_guard_check(bound_hwnd, &mut guard, &mut actuator, stop_flag, kill_switch)
            {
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
            std::thread::sleep(Duration::from_millis(8));
        }
    }

    let mut summarizer = GameEventSummarizer::new(SummarizerConfig {
        combo_step: 25,
        combo_cooldown_ms: 2_500,
        miss_cooldown_ms: 1_500,
        map_event_cooldown_ms: 500,
    });
    let mut summarized_events: Vec<GameSummaryEvent> = Vec::new();
    let mut brain_prompts: Vec<String> = Vec::new();

    let emit_summaries = |summarizer: &mut GameEventSummarizer,
                          state: &OsuGameplayState,
                          now_ms: u64,
                          out_events: &mut Vec<GameSummaryEvent>,
                          out_prompts: &mut Vec<String>,
                          cb: &mut F| {
        let batch = summarizer.update(state, now_ms);
        if !batch.is_empty() {
            out_prompts.push(GameEventSummarizer::format_for_brain(&batch));
            for ev in &batch {
                cb(ev);
            }
            out_events.extend(batch);
        }
    };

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
    emit_summaries(
        &mut summarizer,
        &initial_state,
        0,
        &mut summarized_events,
        &mut brain_prompts,
        &mut on_event,
    );

    let key_events = plan.key_events();
    let mut dispatch = LiveDispatch::default();
    let mut rejoin = false;
    let mut aborted_reason: Option<String> = None;
    let mut map_failed = false;
    let mut telemetry_source = if using_tosu_initial {
        OsuTelemetrySource::TosuWebsocket
    } else if telemetry.is_some_and(|t| {
        let s = t.current();
        s.connected && s.source == OsuTelemetrySource::VisualFallback
    }) {
        OsuTelemetrySource::VisualFallback
    } else {
        OsuTelemetrySource::None
    };

    // Real telemetry accumulators (only trusted when `tosu` is live).
    let mut real_hits_300 = 0u32;
    let mut real_hits_100 = 0u32;
    let mut real_hits_50 = 0u32;
    let mut real_misses = 0u32;
    let mut real_combo = 0u32;
    let mut real_max_combo = 0u32;
    let mut real_score = 0u64;
    let mut real_accuracy = 100.0f32;
    let mut real_hp = 100.0f32;
    let mut real_min_hp = 100.0f32;
    let mut clutch_dipped = false;
    let mut clutch_emitted = false;
    let mut clutch_lowest_hp = 100.0f32;

    let loop_started = Instant::now();
    let mut fallback_origin = Instant::now();
    let mut fallback_base_song_ms =
        cfg.fallback_start_song_ms as f64 - calibration.audio_offset_ms as f64;
    if cfg.fallback_start_song_ms != 0 && effective_start_delay_ms == 0 {
        // The fallback timestamp was sampled before building the timeline.
        fallback_base_song_ms += setup_started.elapsed().as_secs_f64() * 1000.0 * speed_mult;
    }
    let mut prev_song_ms: Option<f64> = None;
    let mut saw_playing_in_tosu = false;
    let mut last_viewport_poll = Instant::now();
    let mut last_telemetry_summary_at = Instant::now();
    let mut last_song_ms_u64 = 0u64;

    // If joining mid-song (Auto-Takeover), fast-forward past stale notes without key burst.
    if cfg.allow_mid_song_join
        && let Some(now_song_ms) = telemetry
            .and_then(|t| t.projected_audio_time_ms(speed_mult, calibration.audio_offset_ms))
    {
        rejoin = true;
        fallback_origin = Instant::now();
        fallback_base_song_ms = now_song_ms;
        prev_song_ms = Some(now_song_ms);
    }

    // 500 Hz decoupled closed-loop execution loop (2ms target frame).
    const TICK_PERIOD: Duration = Duration::from_millis(2);
    loop {
        if let Err(reason) =
            live_fast_guard_check(bound_hwnd, &mut guard, &mut actuator, stop_flag, kill_switch)
        {
            aborted_reason = Some(reason);
            break;
        }

        // Refresh window client viewport every 250ms in case window moved/resized.
        if last_viewport_poll.elapsed() >= Duration::from_millis(250) {
            last_viewport_poll = Instant::now();
            if let Some(vp) = query_client_viewport(bound_hwnd)
                && vp != window.viewport
            {
                window.viewport = vp;
                if let Some(t) = OsuPlayfieldTransform::from_viewport_with_calibration(
                    vp,
                    calibration.offset_x_px,
                    calibration.offset_y_px,
                    calibration.scale_mult,
                ) {
                    transform = t;
                    let _ = actuator.bind_viewport(vp);
                }
            }
        }

        // Pull live telemetry if connected.
        let mut tosu_song_ms: Option<f64> = None;
        if let Some(telem) = telemetry {
            let (snap, received_at) = telem.snapshot();
            if snap.connected && snap.bancho_logged_in {
                aborted_reason = Some("bancho_online_account_detected".to_owned());
                break;
            }
            if snap.source == OsuTelemetrySource::TosuWebsocket && snap.connected {
                telemetry_source = OsuTelemetrySource::TosuWebsocket;
                if snap.scene == OsuScene::Playing {
                    saw_playing_in_tosu = true;
                }
                if snap.paused {
                    if received_at.is_none_or(|at| at.elapsed() >= Duration::from_secs(3)) {
                        aborted_reason = Some("stale_paused_clock".to_owned());
                        break;
                    }
                    if !rejoin && let Err(reason) = dispatch.release(&mut actuator) {
                        aborted_reason = Some(reason);
                        break;
                    }
                    fallback_origin = Instant::now();
                    fallback_base_song_ms = snap.audio_time_ms as f64 - calibration.audio_offset_ms as f64;
                    rejoin = true;
                    std::thread::sleep(Duration::from_millis(16));
                    continue;
                }
                if saw_playing_in_tosu {
                    match snap.scene {
                        OsuScene::Fail => {
                            map_failed = true;
                            real_hits_300 = snap.hits_300;
                            real_hits_100 = snap.hits_100;
                            real_hits_50 = snap.hits_50;
                            real_misses = snap.misses;
                            real_combo = snap.combo;
                            real_max_combo = real_max_combo.max(snap.max_combo);
                            real_score = snap.score;
                            real_accuracy = snap.accuracy_pct;
                            real_hp = 0.0;
                            real_min_hp = 0.0;
                            break;
                        }
                        OsuScene::Results => {
                            real_hits_300 = snap.hits_300;
                            real_hits_100 = snap.hits_100;
                            real_hits_50 = snap.hits_50;
                            real_misses = snap.misses;
                            real_combo = snap.combo;
                            real_max_combo = real_max_combo.max(snap.max_combo);
                            real_score = snap.score;
                            real_accuracy = snap.accuracy_pct;
                            real_hp = snap.hp_pct;
                            real_min_hp = real_min_hp.min(snap.hp_pct);
                            break;
                        }
                        OsuScene::SongSelect | OsuScene::Menu
                            if loop_started.elapsed() >= Duration::from_millis(1_500) =>
                        {
                            aborted_reason = Some("exited_to_menu_or_song_select".to_owned());
                            break;
                        }
                        _ => {}
                    }
                }

                // Update real gameplay metrics from `tosu`.
                real_hits_300 = snap.hits_300;
                real_hits_100 = snap.hits_100;
                real_hits_50 = snap.hits_50;
                real_misses = snap.misses;
                real_combo = snap.combo;
                real_max_combo = real_max_combo.max(snap.max_combo.max(snap.combo));
                real_score = snap.score;
                real_accuracy = snap.accuracy_pct;
                real_hp = snap.hp_pct;
                if snap.hp_pct > 0.0 {
                    real_min_hp = real_min_hp.min(snap.hp_pct);
                }

                if snap.hp_pct > 0.0 && snap.hp_pct < 18.0 {
                    clutch_dipped = true;
                    clutch_lowest_hp = clutch_lowest_hp.min(snap.hp_pct);
                } else if clutch_dipped && !clutch_emitted && snap.hp_pct >= 28.0 {
                    clutch_emitted = true;
                    let clutch_ev = GameSummaryEvent::ClutchSave {
                        beatmap_title: beatmap_title.clone(),
                        lowest_hp_pct: clutch_lowest_hp,
                        combo: real_combo,
                        timestamp_ms: snap.audio_time_ms.max(0) as u64,
                    };
                    on_event(&clutch_ev);
                    brain_prompts.push(clutch_ev.format_for_brain());
                    summarized_events.push(clutch_ev);
                }

                if last_telemetry_summary_at.elapsed() >= Duration::from_millis(120) {
                    last_telemetry_summary_at = Instant::now();
                    let now_u64 = snap.audio_time_ms.max(0) as u64;
                    let tick_state = OsuGameplayState {
                        scene: OsuScene::Playing,
                        window: window.clone(),
                        beatmap_title: beatmap_title.clone(),
                        combo: real_combo,
                        max_combo: real_max_combo,
                        misses: real_misses,
                        score: real_score,
                        accuracy: real_accuracy,
                        captured_at_ms: now_u64,
                    };
                    emit_summaries(
                        &mut summarizer,
                        &tick_state,
                        now_u64,
                        &mut summarized_events,
                        &mut brain_prompts,
                        &mut on_event,
                    );
                }

                tosu_song_ms =
                    telem.projected_audio_time_ms(speed_mult, calibration.audio_offset_ms);
            } else if snap.source == OsuTelemetrySource::VisualFallback
                && snap.connected
                && loop_started.elapsed() >= Duration::from_millis(3_500)
                && matches!(snap.scene, OsuScene::Results | OsuScene::SongSelect | OsuScene::Menu | OsuScene::Fail)
            {
                telemetry_source = OsuTelemetrySource::VisualFallback;
                match snap.scene {
                    OsuScene::Results => break,
                    OsuScene::Fail => {
                        map_failed = true;
                        break;
                    }
                    _ if snap.beatmap_title.is_empty() => {
                        aborted_reason = Some("exited_to_menu_or_song_select".to_owned());
                        break;
                    }
                    _ => {}
                }
            }
        }

        let song_ms = if let Some(t) = tosu_song_ms {
            // Re-anchor fallback clock seamlessly in case `tosu` briefly disconnects mid-song.
            fallback_origin = Instant::now();
            fallback_base_song_ms = t;
            t
        } else {
            fallback_base_song_ms + (fallback_origin.elapsed().as_secs_f64() * 1000.0) * speed_mult
        };

        // Release held keys and reposition on retries and forward seeks.
        if prev_song_ms.is_some_and(|prev| prev - song_ms > 350.0 || song_ms - prev > 100.0) {
            if let Err(reason) = dispatch.release(&mut actuator) {
                aborted_reason = Some(reason);
                break;
            }
            rejoin = true;
        }
        prev_song_ms = Some(song_ms);
        last_song_ms_u64 = song_ms.max(0.0).round() as u64;

        if let Err(reason) = dispatch.tick(&plan, &transform, &mut actuator, song_ms, rejoin) {
            aborted_reason = Some(reason);
            break;
        }
        rejoin = false;

        // Exit once all scheduled events and beatmap duration have completed.
        if dispatch.next >= key_events.len() && song_ms >= plan.end_song_ms() {
            // If `tosu` is live, wait briefly up to 2.5s for osu!lazer Results screen to register final score.
            if telemetry_source == OsuTelemetrySource::TosuWebsocket
                && song_ms < plan.end_song_ms() + 2_500.0
            {
                std::thread::sleep(Duration::from_millis(12));
                continue;
            }
            break;
        }

        // Hybrid sleep + sub-ms spin-wait to the earlier of next key event or 2ms cursor tick.
        let wait_to_key_ms = key_events
            .get(dispatch.next)
            .map(|e| ((e.at_ms - song_ms) / speed_mult).max(0.0))
            .unwrap_or(2.0);
        let target_wait_ms = wait_to_key_ms.min(TICK_PERIOD.as_secs_f64() * 1000.0);
        let wake_at = Instant::now() + Duration::from_secs_f64((target_wait_ms / 1000.0).max(0.0));

        // A 2 ms tick can never reach a 2.5 ms sleep threshold. Yield the first
        // millisecond and reserve the final fraction for precise key timing.
        if target_wait_ms >= 1.8 {
            std::thread::sleep(Duration::from_millis(1));
        }
        while Instant::now() < wake_at {
            std::hint::spin_loop();
        }
    }

    // Unconditionally release all held Z/X keys and disarm guard before returning.
    let release_ok = dispatch.release(&mut actuator).is_ok();
    guard.disarm();

    let completed = aborted_reason.is_none() && !map_failed;

    if map_failed {
        let progress_pct = if beatmap_summary.duration_ms > 0 {
            ((last_song_ms_u64 as f32 / beatmap_summary.duration_ms as f32) * 100.0)
                .clamp(0.0, 100.0)
        } else {
            0.0
        };
        let fail_ev = GameSummaryEvent::MapFailed {
            beatmap_title: beatmap_title.clone(),
            progress_pct,
            max_combo: real_max_combo,
            misses: real_misses,
            accuracy: real_accuracy,
            timestamp_ms: last_song_ms_u64,
        };
        on_event(&fail_ev);
        brain_prompts.push(fail_ev.format_for_brain());
        summarized_events.push(fail_ev);
    } else if completed {
        if clutch_dipped && !clutch_emitted {
            let clutch_ev = GameSummaryEvent::ClutchSave {
                beatmap_title: beatmap_title.clone(),
                lowest_hp_pct: clutch_lowest_hp,
                combo: real_combo,
                timestamp_ms: last_song_ms_u64,
            };
            on_event(&clutch_ev);
            brain_prompts.push(clutch_ev.format_for_brain());
            summarized_events.push(clutch_ev);
        }

        let results_ts = last_song_ms_u64
            .max(beatmap_summary.duration_ms)
            .saturating_add(120);
        let end_state = OsuGameplayState {
            scene: OsuScene::Results,
            window,
            beatmap_title,
            combo: real_combo,
            max_combo: real_max_combo,
            misses: real_misses,
            score: real_score,
            accuracy: real_accuracy,
            captured_at_ms: results_ts,
        };
        emit_summaries(
            &mut summarizer,
            &end_state,
            results_ts,
            &mut summarized_events,
            &mut brain_prompts,
            &mut on_event,
        );
    }

    let (hits_300, hits_100, hits_50, misses, max_combo, final_combo, score, accuracy_pct, min_hp_pct, final_hp_pct) =
        if telemetry_source == OsuTelemetrySource::TosuWebsocket {
            (
                real_hits_300,
                real_hits_100,
                real_hits_50,
                real_misses,
                real_max_combo,
                real_combo,
                real_score,
                real_accuracy,
                real_min_hp,
                real_hp,
            )
        } else {
            // Honest fallback telemetry: do not fabricate fake 300s/score when `tosu` is offline.
            (0, 0, 0, 0, 0, 0, 0, 0.0, 100.0, 100.0)
        };

    let outcome = if aborted_reason.is_some() {
        OsuPlayOutcomeKind::Aborted
    } else if map_failed {
        OsuPlayOutcomeKind::Failed
    } else if telemetry_source == OsuTelemetrySource::TosuWebsocket && min_hp_pct < 18.0 {
        OsuPlayOutcomeKind::ClutchPassed
    } else {
        OsuPlayOutcomeKind::Passed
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
        final_combo,
        score,
        accuracy_pct,
        cursor_moves: dispatch.moves,
        key_presses: dispatch.presses,
        key_releases: dispatch.releases,
        simulated_duration_ms: last_song_ms_u64,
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
        telemetry_source,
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
    if is_global_kill_hotkey_pressed() {
        return Err("emergency_stop_hotkey_triggered".to_owned());
    }
    Ok(())
}

/// O(1) microsecond guard check executed on every 500 Hz gameplay tick (zero `EnumWindows`).
fn live_fast_guard_check(
    bound_hwnd: u64,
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
    if !is_bound_window_focused(bound_hwnd) {
        let _ = actuator.release_all();
        guard.disarm();
        return Err("osu_window_unfocused_or_minimized".to_owned());
    }
    Ok(())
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
        telemetry_source: OsuTelemetrySource::None,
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

    #[test]
    fn live_tick_moves_before_press_and_drops_expired_taps_on_late_wakeup() {
        let map = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).unwrap();
        let plan = LiveTimelinePlan::build(&map, &OsuAimProfile::default(), OsuActiveMods::default());
        let transform = OsuPlayfieldTransform::from_viewport((0, 0, 1920, 1080)).unwrap();
        let mut sink = MockOsuActuator::new();
        let mut input = LiveDispatch::default();
        input.tick(&plan, &transform, &mut sink, 511.0, false).unwrap();
        let (x, y) = transform.osu_to_screen(120.0, 120.0);
        assert_eq!(sink.events, [
            RecordedActuatorEvent::MoveCursor { x, y },
            RecordedActuatorEvent::Key { key: OsuKey::Z, down: true },
        ]);
        // Skip an entire note and arrive late for the third. No burst of stale taps.
        input.tick(&plan, &transform, &mut sink, 1175.0, false).unwrap();
        assert_eq!(sink.cursor, transform.osu_to_screen(320.0, 160.0));
        assert_eq!((input.presses, input.releases), (2, 1));
        assert!(sink.pressed_z && !sink.pressed_x);
        input.release(&mut sink).unwrap();
        assert_eq!(input.releases, 2);
        assert!(!sink.pressed_z && !sink.pressed_x);
    }

    #[test]
    fn live_rejoin_recovers_slider_and_spinner_without_replaying_old_notes() {
        let map = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).unwrap();
        let plan = LiveTimelinePlan::build(&map, &OsuAimProfile::default(), OsuActiveMods::default());
        let transform = OsuPlayfieldTransform::from_viewport((0, 0, 1280, 720)).unwrap();
        let mut sink = MockOsuActuator::new();
        let mut input = LiveDispatch::default();
        for time in [2800.0, 2950.0, 5710.0, 2830.0] {
            input.tick(&plan, &transform, &mut sink, time, true).unwrap();
            let (x, y) = plan.cursor_position_at(time);
            assert_eq!(sink.cursor, transform.osu_to_screen(x, y));
            assert_ne!(sink.pressed_z, sink.pressed_x);
            input.release(&mut sink).unwrap();
        }
        input.tick(&plan, &transform, &mut sink, 6350.0, true).unwrap();
        assert_eq!((input.presses, input.releases), (4, 4));
        assert_eq!(sink.key_press_count(), 4);
    }

    #[test]
    fn cached_tracks_follow_offset_and_repeats_including_hard_rock() {
        let map = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).unwrap();
        let mods = OsuActiveMods::from_acronym_str("HR");
        let prepared = map.prepared_for_play(mods);
        for offset in [-65, 85] {
            let profile = OsuAimProfile { timing_offset_ms: offset, ..Default::default() };
            let plan = LiveTimelinePlan::build(&map, &profile, mods);
            for obj in prepared.hit_objects.iter().filter(|o| o.is_hold()) {
                for ms in (obj.time_ms..=obj.end_time_ms()).step_by(7) {
                    let expected = obj.position_at_ms(ms, profile.spinner_rpm);
                    let actual = plan.cursor_position_at(ms as f64 + offset as f64);
                    assert!((actual.0 - expected.0).hypot(actual.1 - expected.1) < 0.01);
                }
            }
        }
    }

    #[test]
    fn fast_streams_survive_irregular_ticks_without_losing_taps_or_sticking_keys() {
        let mut map = build_7_star_jump_map(6.0, 1000);
        for (i, obj) in map.hit_objects.iter_mut().enumerate() {
            obj.time_ms = 500 + i as u64 * 55;
        }
        let mut profile = OsuAimProfile::default();
        profile.skill.humanize = true;
        profile.skill.seed = 20261214;
        let transform = OsuPlayfieldTransform::from_viewport((160, 90, 1280, 720)).unwrap();
        for mods in [
            OsuActiveMods::default(),
            OsuActiveMods::from_bitmask(16 | 64), // Hard Rock + Double Time
        ] {
            let plan = LiveTimelinePlan::build(&map, &profile, mods);
            let prepared = map.prepared_for_play(mods);
            let mut sink = MockOsuActuator::new();
            let mut dispatch = LiveDispatch::default();
            let mut time = 0.0;
            let mut ticks = 0;
            while time <= plan.end_song_ms() {
                let before = dispatch.presses;
                dispatch.tick(&plan, &transform, &mut sink, time, false).unwrap();
                if before != dispatch.presses {
                    let obj = &prepared.hit_objects[before];
                    let (x, y) = transform.osu_to_screen(obj.x, obj.y);
                    let delta = (sink.cursor.0 - x) as f64;
                    let distance = delta.hypot((sink.cursor.1 - y) as f64);
                    assert!(distance < prepared.difficulty.circle_radius_osu_px() * transform.scale);
                    assert!((time - obj.time_ms as f64).abs() <= prepared.difficulty.hit_window_300_ms());
                }
                ticks += 1;
                let elapsed = if ticks % 37 == 0 { 6.0 } else { 2.0 };
                time += elapsed * mods.speed_multiplier();
            }
            assert_eq!(dispatch.presses, 1000);
            assert_eq!(dispatch.releases, 1000);
            assert!(!sink.pressed_z && !sink.pressed_x);
        }
    }

    #[test]
    fn tight_streams_respect_circle_radius_and_keep_timing_variation() {
        let mut map = build_7_star_jump_map(6.0, 100);
        map.difficulty.circle_size = 7.0;
        map.difficulty.overall_difficulty = 10.0;
        for (i, obj) in map.hit_objects.iter_mut().enumerate() {
            obj.time_ms = 500 + i as u64 * 55;
        }
        let mut profile = OsuAimProfile::default();
        profile.skill.humanize = true;
        let plan = LiveTimelinePlan::build(&map, &profile, OsuActiveMods::default());
        // The repeated jump pattern is stacked. Judge against the rendered positions.
        let prepared = map.prepared_for_play(OsuActiveMods::default());
        let mut varied = false;
        for e in plan.key_events().iter().filter(|e| e.is_down) {
            let obj = &prepared.hit_objects[e.note_index];
            let (x, y) = plan.cursor_position_at(e.at_ms);
            assert!((obj.x - x).hypot(obj.y - y) < map.difficulty.circle_radius_osu_px() * 0.5);
            let error = (e.at_ms - obj.time_ms as f64).abs();
            varied |= error > 0.5;
            assert!(error < 9.0);
        }
        assert!(varied);
    }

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

    #[test]
    fn decoupled_timeline_keeps_cursor_moving_during_fast_200bpm_stream_tap_holds() {
        // 16-note 200 BPM stream (75ms spacing): cursor MUST travel continuously while Z/X alternate!
        let mut raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Stream Test\nArtist:Yuna\nVersion:200BPM\n[Difficulty]\nHPDrainRate:5\nCircleSize:4\nOverallDifficulty:8\nApproachRate:9.5\nSliderMultiplier:1.6\nSliderTickRate:1\n[TimingPoints]\n0,300,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..16u64 {
            let x = 100 + i * 24;
            let y = 192;
            raw.push_str(&format!("{x},{y},{},1,0\n", 1000 + i * 75));
        }
        let beatmap = OsuBeatmap::parse(&raw).expect("parse stream map");
        let plan = LiveTimelinePlan::build(&beatmap, &OsuAimProfile::default(), OsuActiveMods::default());

        assert_eq!(plan.key_events().len(), 32);

        // At t = 1020ms (while Z is STILL held from note 0 at 1000ms!), cursor must already be
        // actively moving away from x=100 toward note 1 at x=124 (zero tap-freeze bug).
        let pos_start = plan.cursor_position_at(1000.0);
        let pos_mid = plan.cursor_position_at(1037.5);
        let pos_next = plan.cursor_position_at(1075.0);
        assert!((pos_start.0 - 100.0).abs() < 0.5);
        assert!(
            pos_mid.0 > 105.0 && pos_mid.0 < 119.0,
            "cursor must glide continuously mid-stream instead of freezing during tap hold: {pos_mid:?}"
        );
        assert!((pos_next.0 - 124.0).abs() < 0.5);

        // Verify same key is never pressed twice while still held down.
        let mut z_down = false;
        let mut x_down = false;
        for ev in plan.key_events() {
            match (ev.key, ev.is_down) {
                (OsuKey::Z, true) => {
                    assert!(!z_down, "Z double-pressed before release at {}", ev.at_ms);
                    z_down = true;
                }
                (OsuKey::Z, false) => {
                    assert!(z_down, "Z released without press at {}", ev.at_ms);
                    z_down = false;
                }
                (OsuKey::X, true) => {
                    assert!(!x_down, "X double-pressed before release at {}", ev.at_ms);
                    x_down = true;
                }
                (OsuKey::X, false) => {
                    assert!(x_down, "X released without press at {}", ev.at_ms);
                    x_down = false;
                }
            }
        }
        assert!(!z_down && !x_down);
    }

    #[test]
    fn decoupled_timeline_applies_hard_rock_vertical_flip_and_bancho_guard_aborts() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse demo");
        let first_y = beatmap.hit_objects[0].y;
        let first_t = beatmap.hit_objects[0].time_ms as f64;

        let hr_mods = OsuActiveMods::from_acronym_str("HDHR");
        let plan = LiveTimelinePlan::build(&beatmap, &OsuAimProfile::default(), hr_mods);
        let pos = plan.cursor_position_at(first_t);
        assert!(
            (pos.1 - (OSU_PLAYFIELD_HEIGHT - first_y)).abs() < 1.0,
            "HR must flip Y coordinate: expected {}, got {}",
            OSU_PLAYFIELD_HEIGHT - first_y,
            pos.1
        );

        let telem = SharedOsuTelemetry::new();
        telem.update(crate::game_engine::osu_state::OsuLiveTelemetrySnapshot {
            source: OsuTelemetrySource::TosuWebsocket,
            connected: true,
            bancho_logged_in: true,
            ..Default::default()
        });
        let stop_flag = AtomicBool::new(false);
        let ks = KillSwitch::new();
        let err = run_live_playback_closed_loop(
            &beatmap,
            &LiveOsuPlaybackConfig::default(),
            Some(&telem),
            &stop_flag,
            &ks,
            |_| {},
        )
        .expect_err("Bancho online session must be hard-blocked before touching OS input");
        assert!(err.contains("Bancho"));
    }
}
