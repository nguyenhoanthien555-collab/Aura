use serde::{Deserialize, Serialize};

use crate::game_engine::osu_state::{OsuGameplayState, OsuScene};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum GameSummaryEvent {
    MapStarted {
        beatmap_title: String,
        timestamp_ms: u64,
    },
    ComboMilestone {
        beatmap_title: String,
        combo: u32,
        accuracy: f32,
        timestamp_ms: u64,
    },
    MissEvent {
        beatmap_title: String,
        prev_combo: u32,
        total_misses: u32,
        timestamp_ms: u64,
    },
    MapFinished {
        beatmap_title: String,
        score: u64,
        max_combo: u32,
        misses: u32,
        accuracy: f32,
        timestamp_ms: u64,
    },
    ClutchSave {
        beatmap_title: String,
        lowest_hp_pct: f32,
        combo: u32,
        timestamp_ms: u64,
    },
    MapFailed {
        beatmap_title: String,
        progress_pct: f32,
        max_combo: u32,
        misses: u32,
        accuracy: f32,
        timestamp_ms: u64,
    },
}

impl GameSummaryEvent {
    /// Render a concise semantic summary for the LLM/brain without any raw pixel frames.
    pub fn format_for_brain(&self) -> String {
        match self {
            Self::MapStarted { beatmap_title, .. } => {
                let title = display_map_title(beatmap_title);
                format!("[osu!] Map started: \"{title}\"")
            }
            Self::ComboMilestone {
                beatmap_title,
                combo,
                accuracy,
                ..
            } => {
                let title = display_map_title(beatmap_title);
                format!("[osu!] {combo}x combo on \"{title}\" (acc {accuracy:.1}%)")
            }
            Self::MissEvent {
                beatmap_title,
                prev_combo,
                total_misses,
                ..
            } => {
                let title = display_map_title(beatmap_title);
                format!(
                    "[osu!] Miss on \"{title}\" (broke {prev_combo}x combo, total misses: {total_misses})"
                )
            }
            Self::MapFinished {
                beatmap_title,
                score,
                max_combo,
                misses,
                accuracy,
                ..
            } => {
                let title = display_map_title(beatmap_title);
                format!(
                    "[osu!] Map finished: \"{title}\" (score {score}, max combo {max_combo}x, misses {misses}, acc {accuracy:.1}%)"
                )
            }
            Self::ClutchSave {
                beatmap_title,
                lowest_hp_pct,
                combo,
                ..
            } => {
                let title = display_map_title(beatmap_title);
                format!(
                    "[osu!] Clutch save on \"{title}\" (survived at {lowest_hp_pct:.1}% HP, {combo}x combo)"
                )
            }
            Self::MapFailed {
                beatmap_title,
                progress_pct,
                max_combo,
                misses,
                accuracy,
                ..
            } => {
                let title = display_map_title(beatmap_title);
                format!(
                    "[osu!] Map failed: \"{title}\" at {progress_pct:.1}% (max combo {max_combo}x, misses {misses}, acc {accuracy:.1}%)"
                )
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SummarizerConfig {
    pub combo_step: u32,
    pub combo_cooldown_ms: u64,
    pub miss_cooldown_ms: u64,
    pub map_event_cooldown_ms: u64,
}

impl Default for SummarizerConfig {
    fn default() -> Self {
        Self {
            combo_step: 50,
            combo_cooldown_ms: 4_000,
            miss_cooldown_ms: 3_000,
            map_event_cooldown_ms: 1_500,
        }
    }
}

/// Converts raw `OsuGameplayState` ticks into rate-limited semantic events.
#[derive(Clone, Debug)]
pub struct GameEventSummarizer {
    config: SummarizerConfig,
    prev_scene: OsuScene,
    prev_map: String,
    prev_combo: u32,
    prev_misses: u32,
    last_combo_milestone: u32,
    last_combo_event_ms: Option<u64>,
    last_miss_event_ms: Option<u64>,
    last_map_started_ms: Option<u64>,
    last_map_finished_ms: Option<u64>,
}

impl Default for GameEventSummarizer {
    fn default() -> Self {
        Self::new(SummarizerConfig::default())
    }
}

impl GameEventSummarizer {
    pub fn new(config: SummarizerConfig) -> Self {
        Self {
            config: SummarizerConfig {
                combo_step: config.combo_step.max(1),
                ..config
            },
            prev_scene: OsuScene::Unknown,
            prev_map: String::new(),
            prev_combo: 0,
            prev_misses: 0,
            last_combo_milestone: 0,
            last_combo_event_ms: None,
            last_miss_event_ms: None,
            last_map_started_ms: None,
            last_map_finished_ms: None,
        }
    }

    pub fn config(&self) -> &SummarizerConfig {
        &self.config
    }

    /// Format a batch of summarized events into a single prompt-ready string.
    pub fn format_for_brain(events: &[GameSummaryEvent]) -> String {
        events
            .iter()
            .map(GameSummaryEvent::format_for_brain)
            .collect::<Vec<_>>()
            .join("\n")
    }

    pub fn update(&mut self, state: &OsuGameplayState, now_ms: u64) -> Vec<GameSummaryEvent> {
        let mut events = Vec::new();
        let current_map = state.beatmap_title.trim().to_owned();
        let map_changed = !current_map.is_empty() && current_map != self.prev_map;

        // 1. MapStarted when entering Playing from a non-playing/non-paused state, or on map change.
        let entering_play = state.scene == OsuScene::Playing
            && !matches!(self.prev_scene, OsuScene::Playing | OsuScene::Paused);
        if (entering_play || (state.scene == OsuScene::Playing && map_changed))
            && cooldown_elapsed(
                self.last_map_started_ms,
                now_ms,
                self.config.map_event_cooldown_ms,
            )
        {
            self.last_map_started_ms = Some(now_ms);
            self.last_combo_milestone = 0;
            self.prev_combo = 0;
            self.prev_misses = state.misses;
            events.push(GameSummaryEvent::MapStarted {
                beatmap_title: current_map.clone(),
                timestamp_ms: now_ms,
            });
        }

        // 2. Gameplay events while Playing.
        if state.scene == OsuScene::Playing {
            if state.misses > self.prev_misses
                && cooldown_elapsed(self.last_miss_event_ms, now_ms, self.config.miss_cooldown_ms)
            {
                self.last_miss_event_ms = Some(now_ms);
                events.push(GameSummaryEvent::MissEvent {
                    beatmap_title: current_map.clone(),
                    prev_combo: self.prev_combo,
                    total_misses: state.misses,
                    timestamp_ms: now_ms,
                });
            }

            if state.combo < self.prev_combo {
                self.last_combo_milestone =
                    (state.combo / self.config.combo_step) * self.config.combo_step;
            }

            let step = self.config.combo_step;
            let milestone = (state.combo / step) * step;
            if milestone >= step
                && milestone > self.last_combo_milestone
                && cooldown_elapsed(
                    self.last_combo_event_ms,
                    now_ms,
                    self.config.combo_cooldown_ms,
                )
            {
                self.last_combo_milestone = milestone;
                self.last_combo_event_ms = Some(now_ms);
                events.push(GameSummaryEvent::ComboMilestone {
                    beatmap_title: current_map.clone(),
                    combo: milestone,
                    accuracy: state.accuracy,
                    timestamp_ms: now_ms,
                });
            }
        }

        // 3. MapFinished when transitioning from Playing/Paused into Results.
        if state.scene == OsuScene::Results
            && matches!(self.prev_scene, OsuScene::Playing | OsuScene::Paused)
            && cooldown_elapsed(
                self.last_map_finished_ms,
                now_ms,
                self.config.map_event_cooldown_ms,
            )
        {
            self.last_map_finished_ms = Some(now_ms);
            events.push(GameSummaryEvent::MapFinished {
                beatmap_title: current_map.clone(),
                score: state.score,
                max_combo: state.max_combo.max(self.prev_combo),
                misses: state.misses,
                accuracy: state.accuracy,
                timestamp_ms: now_ms,
            });
        }

        self.prev_scene = state.scene;
        if !current_map.is_empty() {
            self.prev_map = current_map;
        }
        self.prev_combo = state.combo;
        self.prev_misses = state.misses;

        events
    }
}

fn cooldown_elapsed(last_ms: Option<u64>, now_ms: u64, cooldown_ms: u64) -> bool {
    last_ms.is_none_or(|prev| now_ms.saturating_sub(prev) >= cooldown_ms)
}

fn display_map_title(raw: &str) -> &str {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        "Unknown Beatmap"
    } else {
        trimmed
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game_engine::osu_state::OsuWindowState;

    fn playing_state(combo: u32, max_combo: u32, misses: u32, acc: f32) -> OsuGameplayState {
        OsuGameplayState {
            scene: OsuScene::Playing,
            window: OsuWindowState {
                hwnd: 1,
                pid: 1,
                viewport: (0, 0, 1920, 1080),
                focused: true,
                valid: true,
                minimized: false,
                elevated_mismatch: false,
            },
            beatmap_title: "xi - FREEDOM DiVE [FOUR DIMENSIONS]".into(),
            combo,
            max_combo,
            misses,
            score: u64::from(combo) * 300,
            accuracy: acc,
            captured_at_ms: 100,
        }
    }

    #[test]
    fn summarizes_lifecycle_and_enforces_cooldown_rate_limiting() {
        let mut summarizer = GameEventSummarizer::new(SummarizerConfig {
            combo_step: 50,
            combo_cooldown_ms: 4_000,
            miss_cooldown_ms: 3_000,
            map_event_cooldown_ms: 1_000,
        });

        // Start map at t=100ms
        let ev1 = summarizer.update(&playing_state(0, 0, 0, 100.0), 100);
        assert_eq!(ev1.len(), 1);
        assert!(matches!(ev1[0], GameSummaryEvent::MapStarted { .. }));

        // Cross 50x combo at t=1000ms -> emitted
        let ev2 = summarizer.update(&playing_state(54, 54, 0, 99.4), 1_000);
        assert_eq!(
            ev2,
            vec![GameSummaryEvent::ComboMilestone {
                beatmap_title: "xi - FREEDOM DiVE [FOUR DIMENSIONS]".into(),
                combo: 50,
                accuracy: 99.4,
                timestamp_ms: 1_000,
            }]
        );

        // Cross 100x combo inside 4000ms cooldown (t=2500ms) -> rate-limited!
        let ev3 = summarizer.update(&playing_state(105, 105, 0, 99.1), 2_500);
        assert!(ev3.is_empty());

        // Cross 150x combo after cooldown (t=5100ms) -> emitted!
        let ev4 = summarizer.update(&playing_state(152, 152, 0, 98.8), 5_100);
        assert_eq!(ev4.len(), 1);
        assert!(matches!(
            ev4[0],
            GameSummaryEvent::ComboMilestone { combo: 150, .. }
        ));

        // Miss at t=6000ms -> emitted, second miss inside 3000ms cooldown (t=7000ms) -> suppressed!
        let ev5 = summarizer.update(&playing_state(0, 152, 1, 97.5), 6_000);
        assert_eq!(
            ev5,
            vec![GameSummaryEvent::MissEvent {
                beatmap_title: "xi - FREEDOM DiVE [FOUR DIMENSIONS]".into(),
                prev_combo: 152,
                total_misses: 1,
                timestamp_ms: 6_000,
            }]
        );
        let ev6 = summarizer.update(&playing_state(0, 152, 2, 96.2), 7_000);
        assert!(ev6.is_empty());

        // Finish map -> MapFinished
        let mut finished = playing_state(40, 152, 2, 96.8);
        finished.scene = OsuScene::Results;
        finished.score = 987_654;
        let ev7 = summarizer.update(&finished, 10_000);
        assert_eq!(ev7.len(), 1);
        assert!(matches!(
            ev7[0],
            GameSummaryEvent::MapFinished {
                score: 987_654,
                max_combo: 152,
                misses: 2,
                ..
            }
        ));

        let brain_text = GameEventSummarizer::format_for_brain(&ev7);
        assert!(brain_text.contains("Map finished"));
        assert!(brain_text.contains("987654"));
        assert!(!brain_text.contains("rgb"));
    }

    #[test]
    fn formats_clutch_save_and_map_failed_events_for_brain() {
        let clutch = GameSummaryEvent::ClutchSave {
            beatmap_title: "xi - FREEDOM DiVE [FOUR DIMENSIONS]".into(),
            lowest_hp_pct: 9.4,
            combo: 245,
            timestamp_ms: 42_000,
        };
        let clutch_text = clutch.format_for_brain();
        assert!(clutch_text.contains("Clutch save"));
        assert!(clutch_text.contains("9.4% HP"));
        assert!(clutch_text.contains("245x"));

        let failed = GameSummaryEvent::MapFailed {
            beatmap_title: "xi - FREEDOM DiVE [FOUR DIMENSIONS]".into(),
            progress_pct: 63.5,
            max_combo: 312,
            misses: 9,
            accuracy: 91.2,
            timestamp_ms: 58_000,
        };
        let fail_text = failed.format_for_brain();
        assert!(fail_text.contains("Map failed"));
        assert!(fail_text.contains("63.5%"));
        assert!(fail_text.contains("312x"));
        assert!(fail_text.contains("misses 9"));

        let roundtrip: GameSummaryEvent =
            serde_json::from_str(&serde_json::to_string(&failed).expect("ser"))
                .expect("de");
        assert_eq!(roundtrip, failed);
    }
}
