use serde::{Deserialize, Serialize};

use crate::mood::{ACCURACY, Mood, mood_hint};

/// Continuous 3-axis Pleasure-Arousal-Dominance emotional state in `[-1.0, 1.0]`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct PadState {
    pub pleasure: f64,
    pub arousal: f64,
    pub dominance: f64,
}

/// Incremental change applied to a `PadState` (for example from a Tier-1 thought or stimulus).
#[derive(Clone, Copy, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct PadDelta {
    #[serde(default)]
    pub pleasure: f64,
    #[serde(default)]
    pub arousal: f64,
    #[serde(default)]
    pub dominance: f64,
}

impl PadDelta {
    pub const fn new(pleasure: f64, arousal: f64, dominance: f64) -> Self {
        Self {
            pleasure,
            arousal,
            dominance,
        }
    }
}

impl PadState {
    pub fn new(pleasure: f64, arousal: f64, dominance: f64) -> Self {
        Self {
            pleasure: clamp_bipolar(pleasure),
            arousal: clamp_bipolar(arousal),
            dominance: clamp_bipolar(dominance),
        }
    }

    pub fn neutral() -> Self {
        Self::default()
    }

    pub fn clamp_in_place(&mut self) {
        self.pleasure = clamp_bipolar(self.pleasure);
        self.arousal = clamp_bipolar(self.arousal);
        self.dominance = clamp_bipolar(self.dominance);
    }

    pub fn apply_delta(&mut self, delta: PadDelta) {
        self.pleasure = clamp_bipolar(self.pleasure + finite_or_zero(delta.pleasure));
        self.arousal = clamp_bipolar(self.arousal + finite_or_zero(delta.arousal));
        self.dominance = clamp_bipolar(self.dominance + finite_or_zero(delta.dominance));
    }

    /// Exponential decay toward neutral `(0.0, 0.0, 0.0)` over `dt_secs`.
    pub fn decay(&mut self, dt_secs: f64, half_life_secs: f64) {
        let factor = decay_factor(dt_secs, half_life_secs);
        self.pleasure = clamp_bipolar(self.pleasure * factor);
        self.arousal = clamp_bipolar(self.arousal * factor);
        self.dominance = clamp_bipolar(self.dominance * factor);
    }

    pub fn to_mood(self) -> Mood {
        pad_to_mood(&self)
    }
}

/// Companion motivational drives in `[0.0, 1.0]`.
#[derive(Clone, Copy, Debug, PartialEq, Deserialize, Serialize)]
pub struct DriveState {
    pub boredom: f64,
    pub curiosity: f64,
    pub social_energy: f64,
    pub playfulness: f64,
}

impl Default for DriveState {
    fn default() -> Self {
        Self {
            boredom: 0.1,
            curiosity: 0.35,
            social_energy: 0.75,
            playfulness: 0.3,
        }
    }
}

/// Incremental change applied to a `DriveState`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct DriveDelta {
    #[serde(default)]
    pub boredom: f64,
    #[serde(default)]
    pub curiosity: f64,
    #[serde(default)]
    pub social_energy: f64,
    #[serde(default)]
    pub playfulness: f64,
}

impl DriveDelta {
    pub const fn new(boredom: f64, curiosity: f64, social_energy: f64, playfulness: f64) -> Self {
        Self {
            boredom,
            curiosity,
            social_energy,
            playfulness,
        }
    }
}

impl DriveState {
    pub fn new(boredom: f64, curiosity: f64, social_energy: f64, playfulness: f64) -> Self {
        Self {
            boredom: clamp_unit(boredom),
            curiosity: clamp_unit(curiosity),
            social_energy: clamp_unit(social_energy),
            playfulness: clamp_unit(playfulness),
        }
    }

    pub fn clamp_in_place(&mut self) {
        self.boredom = clamp_unit(self.boredom);
        self.curiosity = clamp_unit(self.curiosity);
        self.social_energy = clamp_unit(self.social_energy);
        self.playfulness = clamp_unit(self.playfulness);
    }

    pub fn apply_delta(&mut self, delta: DriveDelta) {
        self.boredom = clamp_unit(self.boredom + finite_or_zero(delta.boredom));
        self.curiosity = clamp_unit(self.curiosity + finite_or_zero(delta.curiosity));
        self.social_energy = clamp_unit(self.social_energy + finite_or_zero(delta.social_energy));
        self.playfulness = clamp_unit(self.playfulness + finite_or_zero(delta.playfulness));
    }

    /// Continuous exponential decay toward resting baseline `DriveState::default()`.
    pub fn decay(&mut self, dt_secs: f64, half_life_secs: f64) {
        let factor = decay_factor(dt_secs, half_life_secs);
        let base = Self::default();
        self.boredom = clamp_unit(base.boredom + (self.boredom - base.boredom) * factor);
        self.curiosity = clamp_unit(base.curiosity + (self.curiosity - base.curiosity) * factor);
        self.social_energy =
            clamp_unit(base.social_energy + (self.social_energy - base.social_energy) * factor);
        self.playfulness =
            clamp_unit(base.playfulness + (self.playfulness - base.playfulness) * factor);
    }

    /// Advance drives over idle time: boredom rises gradually while curiosity/playfulness
    /// settle toward baseline and social energy recovers toward full rest.
    pub fn advance_idle(&mut self, dt_secs: f64, config: &AffectDecayConfig) {
        if !dt_secs.is_finite() || dt_secs <= 0.0 {
            return;
        }
        let drive_factor = decay_factor(dt_secs, config.drive_half_life_secs);
        let base = Self::default();
        self.curiosity = clamp_unit(base.curiosity + (self.curiosity - base.curiosity) * drive_factor);
        self.playfulness =
            clamp_unit(base.playfulness + (self.playfulness - base.playfulness) * drive_factor);

        let boredom_gain = finite_or_zero(config.idle_boredom_per_sec) * dt_secs;
        if boredom_gain > 0.0 {
            self.boredom = clamp_unit(self.boredom + boredom_gain);
        } else {
            self.boredom = clamp_unit(base.boredom + (self.boredom - base.boredom) * drive_factor);
        }

        let recovery = finite_or_zero(config.social_recovery_per_sec) * dt_secs;
        if recovery > 0.0 {
            self.social_energy = clamp_unit(self.social_energy + recovery);
        }
    }
}

/// Time-constants for continuous PAD & drive evolution.
#[derive(Clone, Copy, Debug, PartialEq, Deserialize, Serialize)]
pub struct AffectDecayConfig {
    pub pad_half_life_secs: f64,
    pub drive_half_life_secs: f64,
    pub idle_boredom_per_sec: f64,
    pub social_recovery_per_sec: f64,
}

impl Default for AffectDecayConfig {
    fn default() -> Self {
        Self {
            pad_half_life_secs: 600.0,
            drive_half_life_secs: 900.0,
            idle_boredom_per_sec: 0.0004,
            social_recovery_per_sec: 0.0002,
        }
    }
}

/// Unified continuous affect state combining 3-axis PAD and 4 internal drives.
#[derive(Clone, Copy, Debug, Default, PartialEq, Deserialize, Serialize)]
pub struct AffectState {
    pub pad: PadState,
    pub drives: DriveState,
}

impl AffectState {
    pub fn new(pad: PadState, drives: DriveState) -> Self {
        Self {
            pad: PadState::new(pad.pleasure, pad.arousal, pad.dominance),
            drives: DriveState::new(
                drives.boredom,
                drives.curiosity,
                drives.social_energy,
                drives.playfulness,
            ),
        }
    }

    pub fn apply_pad_delta(&mut self, delta: PadDelta) {
        self.pad.apply_delta(delta);
    }

    pub fn apply_drive_delta(&mut self, delta: DriveDelta) {
        self.drives.apply_delta(delta);
    }

    /// Decay both PAD and drives continuously toward their resting baselines.
    pub fn decay(&mut self, dt_secs: f64, config: &AffectDecayConfig) {
        self.pad.decay(dt_secs, config.pad_half_life_secs);
        self.drives.decay(dt_secs, config.drive_half_life_secs);
    }

    /// Advance continuous idle time: PAD decays toward neutral while drives evolve.
    pub fn tick_idle(&mut self, dt_secs: f64, config: &AffectDecayConfig) {
        self.pad.decay(dt_secs, config.pad_half_life_secs);
        self.drives.advance_idle(dt_secs, config);
    }

    pub fn mood(&self) -> Mood {
        affect_to_mood(self)
    }

    pub fn prompt_coloration(&self) -> String {
        prompt_mood_coloration(self)
    }
}

/// Map continuous 3-axis PAD coordinates to the stable discrete `Mood` contract.
pub fn pad_to_mood(pad: &PadState) -> Mood {
    let p = clamp_bipolar(pad.pleasure);
    let a = clamp_bipolar(pad.arousal);
    let d = clamp_bipolar(pad.dominance);

    if p.abs() < 0.18 && a.abs() < 0.18 && d.abs() < 0.18 {
        return Mood::Neutral;
    }

    if a <= -0.35 && p < 0.45 {
        return Mood::Sleepy;
    }

    if p >= 0.25 && a >= 0.25 && d >= 0.25 {
        return Mood::Teasing;
    }

    if p >= 0.30 && a > -0.35 {
        return Mood::Happy;
    }

    if a >= 0.20 && p >= -0.10 && d < 0.35 {
        return Mood::Curious;
    }

    if d >= 0.25 && a >= -0.20 && p > -0.35 {
        return Mood::Focused;
    }

    if a <= -0.20 {
        Mood::Sleepy
    } else if p >= 0.18 {
        Mood::Happy
    } else if a >= 0.18 {
        Mood::Curious
    } else if d >= 0.18 {
        Mood::Focused
    } else {
        Mood::Neutral
    }
}

/// Map full `AffectState` (PAD + Drives) to the discrete `Mood` enum.
pub fn affect_to_mood(state: &AffectState) -> Mood {
    if state.drives.social_energy <= 0.15 && state.pad.arousal <= 0.10 {
        return Mood::Sleepy;
    }
    let from_pad = pad_to_mood(&state.pad);
    if from_pad != Mood::Neutral {
        return from_pad;
    }
    if state.drives.playfulness >= 0.72 && state.pad.pleasure >= 0.0 {
        Mood::Teasing
    } else if state.drives.curiosity >= 0.72 {
        Mood::Curious
    } else {
        Mood::Neutral
    }
}

/// Render subtle prompt coloration from `AffectState` while strictly preserving `ACCURACY`.
/// Returns an empty string when resting near baseline neutral so default prompts stay unchanged.
pub fn prompt_mood_coloration(state: &AffectState) -> String {
    let mood = affect_to_mood(state);
    let base_hint = mood_hint(mood);
    let mut extras: Vec<&'static str> = Vec::new();

    if state.drives.curiosity >= 0.70 && mood != Mood::Curious {
        extras.push("She feels unusually curious right now and notices small interesting details.");
    }
    if state.drives.playfulness >= 0.70 && mood != Mood::Teasing {
        extras.push("Her tone carries a subtle, affectionate spark of playfulness.");
    }
    if state.drives.boredom >= 0.72 {
        extras.push("She has been idle for a bit and appreciates engaging, lively momentum.");
    }
    if state.drives.social_energy <= 0.25 && mood != Mood::Sleepy {
        extras.push("Her social battery is winding down, favoring concise, gentle replies.");
    }

    if base_hint.is_empty() && extras.is_empty() {
        return String::new();
    }

    if base_hint.is_empty() {
        format!("{} {ACCURACY}", extras.join(" "))
    } else if extras.is_empty() {
        base_hint
    } else {
        let stripped = base_hint.strip_suffix(ACCURACY).unwrap_or(&base_hint).trim();
        format!("{stripped} {} {ACCURACY}", extras.join(" "))
    }
}

fn finite_or_zero(value: f64) -> f64 {
    if value.is_finite() { value } else { 0.0 }
}

fn clamp_bipolar(value: f64) -> f64 {
    if value.is_finite() {
        value.clamp(-1.0, 1.0)
    } else {
        0.0
    }
}

fn clamp_unit(value: f64) -> f64 {
    if value.is_finite() {
        value.clamp(0.0, 1.0)
    } else {
        0.0
    }
}

fn decay_factor(dt_secs: f64, half_life_secs: f64) -> f64 {
    if !dt_secs.is_finite() || dt_secs <= 0.0 {
        return 1.0;
    }
    if !half_life_secs.is_finite() || half_life_secs <= 0.0 {
        return 0.0;
    }
    0.5_f64.powf(dt_secs / half_life_secs)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pad_and_drives_clamp_bounds_and_ignore_non_finite() {
        let mut pad = PadState::new(2.5, -3.0, f64::NAN);
        assert_eq!(pad.pleasure, 1.0);
        assert_eq!(pad.arousal, -1.0);
        assert_eq!(pad.dominance, 0.0);

        pad.apply_delta(PadDelta::new(0.5, f64::INFINITY, -2.0));
        assert_eq!(pad.pleasure, 1.0);
        assert_eq!(pad.arousal, -1.0);
        assert_eq!(pad.dominance, -1.0);

        let mut drives = DriveState::new(-0.5, 1.8, f64::NEG_INFINITY, 0.42);
        assert_eq!(drives.boredom, 0.0);
        assert_eq!(drives.curiosity, 1.0);
        assert_eq!(drives.social_energy, 0.0);
        assert!((drives.playfulness - 0.42).abs() < 1e-9);

        drives.apply_delta(DriveDelta::new(2.0, -2.0, 0.5, f64::NAN));
        assert_eq!(drives.boredom, 1.0);
        assert_eq!(drives.curiosity, 0.0);
        assert_eq!(drives.social_energy, 0.5);
        assert!((drives.playfulness - 0.42).abs() < 1e-9);
    }

    #[test]
    fn continuous_decay_follows_half_life_and_idle_evolves_drives() {
        let mut pad = PadState::new(0.8, -0.4, 0.6);
        pad.decay(600.0, 600.0);
        assert!((pad.pleasure - 0.4).abs() < 1e-9);
        assert!((pad.arousal - (-0.2)).abs() < 1e-9);
        assert!((pad.dominance - 0.3).abs() < 1e-9);

        // Zero or negative elapsed time is a no-op.
        pad.decay(0.0, 600.0);
        pad.decay(-10.0, 600.0);
        assert!((pad.pleasure - 0.4).abs() < 1e-9);

        let mut state = AffectState::new(
            PadState::new(0.8, 0.4, 0.2),
            DriveState::new(0.1, 0.9, 0.4, 0.8),
        );
        let cfg = AffectDecayConfig::default();
        state.tick_idle(600.0, &cfg);
        assert!((state.pad.pleasure - 0.4).abs() < 1e-9);
        assert!(state.drives.boredom > 0.1);
        assert!(state.drives.social_energy > 0.4);
        assert!(state.drives.curiosity < 0.9);
    }

    #[test]
    fn pad_to_mood_covers_all_six_discrete_moods() {
        assert_eq!(pad_to_mood(&PadState::neutral()), Mood::Neutral);
        assert_eq!(pad_to_mood(&PadState::new(0.6, 0.15, 0.1)), Mood::Happy);
        assert_eq!(pad_to_mood(&PadState::new(0.1, 0.5, 0.1)), Mood::Curious);
        assert_eq!(pad_to_mood(&PadState::new(0.1, 0.1, 0.6)), Mood::Focused);
        assert_eq!(pad_to_mood(&PadState::new(0.5, 0.5, 0.5)), Mood::Teasing);
        assert_eq!(pad_to_mood(&PadState::new(0.0, -0.6, 0.0)), Mood::Sleepy);
    }

    #[test]
    fn prompt_coloration_preserves_accuracy_invariant_and_stays_empty_at_baseline() {
        let baseline = AffectState::default();
        assert!(prompt_mood_coloration(&baseline).is_empty());

        let excited_curious = AffectState::new(
            PadState::new(0.5, 0.2, 0.1),
            DriveState::new(0.8, 0.85, 0.7, 0.4),
        );
        let hint = prompt_mood_coloration(&excited_curious);
        assert!(hint.contains("good mood"));
        assert!(hint.contains("unusually curious"));
        assert!(hint.contains("idle for a bit"));
        assert!(hint.ends_with(ACCURACY));
    }
}
