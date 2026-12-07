use std::f64::consts::TAU;

use serde::{Deserialize, Serialize};
use thiserror::Error;

pub const OSU_PLAYFIELD_WIDTH: f64 = 512.0;
pub const OSU_PLAYFIELD_HEIGHT: f64 = 384.0;
pub const OSU_SPINNER_CENTER: (f64, f64) = (256.0, 192.0);
pub const OSU_SPINNER_RADIUS: f64 = 68.0;

#[derive(Debug, Error)]
pub enum BeatmapParseError {
    #[error("beatmap input is empty")]
    EmptyInput,
    #[error("missing or unsupported [HitObjects] section (zero playable objects found)")]
    NoHitObjects,
    #[error("unsupported osu! game mode {0}; only osu!standard (mode 0) is supported")]
    UnsupportedMode(u8),
    #[error("invalid hit object at line {line}: {reason}")]
    InvalidHitObject { line: usize, reason: String },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct OsuBeatmapMetadata {
    pub title: String,
    pub artist: String,
    pub creator: String,
    pub version: String,
    pub beatmap_id: Option<i64>,
    pub audio_filename: String,
    pub mode: u8,
}

impl Default for OsuBeatmapMetadata {
    fn default() -> Self {
        Self {
            title: "Untitled".to_owned(),
            artist: "Unknown".to_owned(),
            creator: "Unknown".to_owned(),
            version: "Normal".to_owned(),
            beatmap_id: None,
            audio_filename: String::new(),
            mode: 0,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuDifficulty {
    pub hp_drain_rate: f64,
    pub circle_size: f64,
    pub overall_difficulty: f64,
    pub approach_rate: f64,
    pub slider_multiplier: f64,
    pub slider_tick_rate: f64,
}

impl Default for OsuDifficulty {
    fn default() -> Self {
        Self {
            hp_drain_rate: 5.0,
            circle_size: 4.0,
            overall_difficulty: 7.0,
            approach_rate: 8.5,
            slider_multiplier: 1.4,
            slider_tick_rate: 1.0,
        }
    }
}

impl OsuDifficulty {
    /// Standard osu! circle radius in osu! playfield pixels (`512x384`).
    pub fn circle_radius_osu_px(&self) -> f64 {
        (54.4 - 4.48 * self.circle_size).clamp(12.0, 64.0)
    }

    pub fn hit_window_300_ms(&self) -> f64 {
        (80.0 - 6.0 * self.overall_difficulty).max(16.0)
    }

    pub fn hit_window_100_ms(&self) -> f64 {
        (140.0 - 8.0 * self.overall_difficulty).max(32.0)
    }

    pub fn hit_window_50_ms(&self) -> f64 {
        (200.0 - 10.0 * self.overall_difficulty).max(48.0)
    }

    pub fn approach_preempt_ms(&self) -> f64 {
        if self.approach_rate < 5.0 {
            1200.0 + 600.0 * (5.0 - self.approach_rate) / 5.0
        } else if self.approach_rate > 5.0 {
            1200.0 - 750.0 * (self.approach_rate - 5.0) / 5.0
        } else {
            1200.0
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct TimingPoint {
    pub time_ms: f64,
    pub beat_length_ms: f64,
    pub uninherited: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SliderCurveKind {
    Linear,
    Bezier,
    Perfect,
    Catmull,
}

impl SliderCurveKind {
    fn from_token(token: &str) -> Self {
        match token.trim() {
            "L" => Self::Linear,
            "P" => Self::Perfect,
            "C" => Self::Catmull,
            _ => Self::Bezier,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum HitObjectKind {
    Circle,
    Slider {
        curve_kind: SliderCurveKind,
        control_points: Vec<(f64, f64)>,
        slides: u32,
        pixel_length: f64,
        end_time_ms: u64,
    },
    Spinner {
        end_time_ms: u64,
    },
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct HitObject {
    pub x: f64,
    pub y: f64,
    pub time_ms: u64,
    pub kind: HitObjectKind,
    pub new_combo: bool,
}

impl HitObject {
    pub fn end_time_ms(&self) -> u64 {
        match &self.kind {
            HitObjectKind::Circle => self.time_ms,
            HitObjectKind::Slider { end_time_ms, .. } | HitObjectKind::Spinner { end_time_ms } => {
                (*end_time_ms).max(self.time_ms)
            }
        }
    }

    pub fn is_hold(&self) -> bool {
        !matches!(self.kind, HitObjectKind::Circle) && self.end_time_ms() > self.time_ms
    }

    /// Computes deterministic cursor position in osu! coordinates `(0..512, 0..384)`
    /// at virtual clock `clock_ms`.
    pub fn position_at_ms(&self, clock_ms: u64, spinner_rpm: f64) -> (f64, f64) {
        match &self.kind {
            HitObjectKind::Circle => (self.x, self.y),
            HitObjectKind::Spinner { end_time_ms } => {
                let elapsed_s = clock_ms.saturating_sub(self.time_ms) as f64 / 1000.0;
                let max_s = end_time_ms.saturating_sub(self.time_ms) as f64 / 1000.0;
                let bounded_s = elapsed_s.min(max_s);
                let angle = TAU * (spinner_rpm.max(60.0) / 60.0) * bounded_s;
                (
                    (OSU_SPINNER_CENTER.0 + OSU_SPINNER_RADIUS * angle.cos())
                        .clamp(0.0, OSU_PLAYFIELD_WIDTH),
                    (OSU_SPINNER_CENTER.1 + OSU_SPINNER_RADIUS * angle.sin())
                        .clamp(0.0, OSU_PLAYFIELD_HEIGHT),
                )
            }
            HitObjectKind::Slider {
                curve_kind,
                control_points,
                slides,
                pixel_length,
                end_time_ms,
            } => {
                let dur = end_time_ms.saturating_sub(self.time_ms);
                if dur == 0 || clock_ms <= self.time_ms {
                    return (self.x, self.y);
                }
                let slides = (*slides).max(1);
                let global_t = (clock_ms.saturating_sub(self.time_ms) as f64 / dur as f64)
                    .clamp(0.0, 1.0);
                let path_progress = if global_t >= 1.0 {
                    if slides.is_multiple_of(2) { 0.0 } else { 1.0 }
                } else {
                    let raw = global_t * slides as f64;
                    let idx = raw.floor() as u32;
                    let frac = raw - idx as f64;
                    if idx.is_multiple_of(2) {
                        frac
                    } else {
                        1.0 - frac
                    }
                };
                let polyline = build_slider_polyline(
                    (self.x, self.y),
                    *curve_kind,
                    control_points,
                    *pixel_length,
                );
                let (px, py) = sample_polyline_at_fraction(&polyline, path_progress);
                (
                    px.clamp(0.0, OSU_PLAYFIELD_WIDTH),
                    py.clamp(0.0, OSU_PLAYFIELD_HEIGHT),
                )
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuBeatmapSummary {
    pub title: String,
    pub artist: String,
    pub creator: String,
    pub version: String,
    pub mode: u8,
    pub total_objects: usize,
    pub circles: usize,
    pub sliders: usize,
    pub spinners: usize,
    pub duration_ms: u64,
    pub cs: f64,
    pub ar: f64,
    pub od: f64,
    pub hp: f64,
    #[serde(default)]
    pub star_rating: f32,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OsuBeatmap {
    pub format_version: u32,
    pub metadata: OsuBeatmapMetadata,
    pub difficulty: OsuDifficulty,
    pub timing_points: Vec<TimingPoint>,
    pub hit_objects: Vec<HitObject>,
}

impl OsuBeatmap {
    pub fn parse(input: &str) -> Result<Self, BeatmapParseError> {
        let trimmed = input.trim();
        if trimmed.is_empty() {
            return Err(BeatmapParseError::EmptyInput);
        }

        let mut format_version = 14u32;
        let mut metadata = OsuBeatmapMetadata::default();
        let mut difficulty = OsuDifficulty::default();
        let mut timing_points = Vec::new();
        let mut raw_objects: Vec<(usize, &str)> = Vec::new();
        let mut section = String::new();

        for (idx, raw_line) in trimmed.lines().enumerate() {
            let line_no = idx + 1;
            let line = raw_line.trim().trim_start_matches('\u{feff}');
            if line.is_empty() || line.starts_with("//") {
                continue;
            }
            if let Some(ver_str) = line.strip_prefix("osu file format v") {
                if let Ok(v) = ver_str.trim().parse::<u32>() {
                    format_version = v;
                }
                continue;
            }
            if line.starts_with('[') && line.ends_with(']') {
                section = line[1..line.len() - 1].trim().to_ascii_lowercase();
                continue;
            }

            match section.as_str() {
                "general" => {
                    if let Some((k, v)) = split_kv(line) {
                        match k.to_ascii_lowercase().as_str() {
                            "audiofilename" => metadata.audio_filename = v.to_owned(),
                            "mode" => {
                                metadata.mode = v.parse::<u8>().unwrap_or(0);
                            }
                            _ => {}
                        }
                    }
                }
                "metadata" => {
                    if let Some((k, v)) = split_kv(line) {
                        match k.to_ascii_lowercase().as_str() {
                            "title" => metadata.title = v.to_owned(),
                            "artist" => metadata.artist = v.to_owned(),
                            "creator" => metadata.creator = v.to_owned(),
                            "version" => metadata.version = v.to_owned(),
                            "beatmapid" => metadata.beatmap_id = v.parse::<i64>().ok(),
                            _ => {}
                        }
                    }
                }
                "difficulty" => {
                    if let Some((k, v)) = split_kv(line)
                        && let Ok(num) = v.parse::<f64>()
                    {
                        match k.to_ascii_lowercase().as_str() {
                            "hpdrainrate" => difficulty.hp_drain_rate = num,
                            "circlesize" => difficulty.circle_size = num,
                            "overalldifficulty" => difficulty.overall_difficulty = num,
                            "approachrate" => difficulty.approach_rate = num,
                            "slidermultiplier" => difficulty.slider_multiplier = num.max(0.1),
                            "slidertickrate" => difficulty.slider_tick_rate = num.max(0.1),
                            _ => {}
                        }
                    }
                }
                "timingpoints" => {
                    if let Some(tp) = parse_timing_point(line) {
                        timing_points.push(tp);
                    }
                }
                "hitobjects" => {
                    raw_objects.push((line_no, line));
                }
                _ => {}
            }
        }

        if metadata.mode != 0 {
            return Err(BeatmapParseError::UnsupportedMode(metadata.mode));
        }

        timing_points.sort_by(|a, b| a.time_ms.total_cmp(&b.time_ms));
        let mut hit_objects = Vec::with_capacity(raw_objects.len());
        for (line_no, line) in raw_objects {
            let obj = parse_hit_object(line_no, line, &difficulty, &timing_points)?;
            hit_objects.push(obj);
        }

        if hit_objects.is_empty() {
            return Err(BeatmapParseError::NoHitObjects);
        }

        hit_objects.sort_by_key(|o| o.time_ms);

        Ok(Self {
            format_version,
            metadata,
            difficulty,
            timing_points,
            hit_objects,
        })
    }

    pub fn display_title(&self) -> String {
        format!(
            "{} - {} [{}]",
            self.metadata.artist, self.metadata.title, self.metadata.version
        )
    }

    /// Deterministic osu!standard star rating estimator driven by jump spacing/velocity,
    /// stream density, slider velocity, and AR/CS/OD difficulty settings.
    /// Clamped to `0.5..=12.0` and rounded to 2 decimal places.
    pub fn estimate_star_rating(&self) -> f32 {
        if self.hit_objects.is_empty() {
            return 0.5;
        }

        let radius = self.difficulty.circle_radius_osu_px();
        let cs_scale = (36.48 / radius).clamp(0.7, 1.85);

        let mut aim_strain = 0.0f64;
        let mut speed_strain = 0.0f64;

        let section_len_ms = 400u64;
        let first_time = self.hit_objects[0].time_ms;
        let mut current_section = 0u64;
        let mut current_aim_peak = 0.0f64;
        let mut current_speed_peak = 0.0f64;
        let mut aim_peaks: Vec<f64> = Vec::new();
        let mut speed_peaks: Vec<f64> = Vec::new();

        for pair in self.hit_objects.windows(2) {
            let prev = &pair[0];
            let curr = &pair[1];

            if matches!(prev.kind, HitObjectKind::Spinner { .. })
                || matches!(curr.kind, HitObjectKind::Spinner { .. })
            {
                continue;
            }

            let prev_end_pos = match &prev.kind {
                HitObjectKind::Circle => (prev.x, prev.y),
                HitObjectKind::Slider { .. } => prev.position_at_ms(prev.end_time_ms(), 260.0),
                HitObjectKind::Spinner { .. } => OSU_SPINNER_CENTER,
            };

            let dt_ms = (curr.time_ms.saturating_sub(prev.time_ms) as f64).max(35.0);
            let dt_s = dt_ms / 1000.0;

            let start_dist = ((curr.x - prev.x).powi(2) + (curr.y - prev.y).powi(2)).sqrt();
            let end_dist =
                ((curr.x - prev_end_pos.0).powi(2) + (curr.y - prev_end_pos.1).powi(2)).sqrt();
            let mut eff_dist = 0.65 * start_dist + 0.35 * end_dist;

            if let HitObjectKind::Slider {
                pixel_length,
                slides,
                ..
            } = &prev.kind
            {
                let slider_travel = pixel_length * f64::from((*slides).max(1));
                eff_dist += (slider_travel * 0.22).min(160.0);
            }

            let norm_dist = (eff_dist * cs_scale) / 50.0;

            // Aim strain: spacing velocity normalized by circle size.
            let aim_inst = norm_dist.powf(0.95) / dt_s.max(0.045);
            let aim_decay = (-dt_s / 0.30).exp();
            aim_strain = aim_strain * aim_decay + aim_inst * (1.0 - aim_decay);

            // Speed/stream strain: note density weighted by spacing.
            let notes_per_sec = (1.0 / dt_s.max(0.042)).min(26.0);
            let speed_inst =
                (notes_per_sec * 0.52).powf(1.65) * (1.0 + 0.20 * norm_dist.min(2.5));
            let speed_decay = (-dt_s / 0.35).exp();
            speed_strain = speed_strain * speed_decay + speed_inst * (1.0 - speed_decay);

            let sec_idx = curr.time_ms.saturating_sub(first_time) / section_len_ms;
            if sec_idx != current_section {
                aim_peaks.push(current_aim_peak);
                speed_peaks.push(current_speed_peak);
                current_section = sec_idx;
                current_aim_peak = aim_strain;
                current_speed_peak = speed_strain;
            } else {
                current_aim_peak = current_aim_peak.max(aim_strain);
                current_speed_peak = current_speed_peak.max(speed_strain);
            }
        }
        aim_peaks.push(current_aim_peak);
        speed_peaks.push(current_speed_peak);

        let weighted_peak = |mut peaks: Vec<f64>| -> f64 {
            peaks.sort_by(|a, b| b.total_cmp(a));
            let mut weight = 1.0f64;
            let mut num = 0.0f64;
            let mut den = 0.0f64;
            for p in peaks.into_iter().take(48) {
                num += p * weight;
                den += weight;
                weight *= 0.90;
            }
            if den <= f64::EPSILON { 0.0 } else { num / den }
        };

        let aim_sr = 1.00 * weighted_peak(aim_peaks).sqrt();
        let speed_sr = 1.24 * weighted_peak(speed_peaks).sqrt();

        let ar_bonus = ((self.difficulty.approach_rate - 8.5).max(0.0) * 0.16).min(0.45)
            - ((7.5 - self.difficulty.approach_rate).max(0.0) * 0.08).min(0.40);
        let od_bonus = ((self.difficulty.overall_difficulty - 7.5).max(0.0) * 0.08).min(0.25);
        let cs_bonus = ((self.difficulty.circle_size - 4.0).max(0.0) * 0.12).min(0.35);

        let raw_sr = aim_sr.max(speed_sr) + 0.18 * aim_sr.min(speed_sr) + ar_bonus + od_bonus + cs_bonus;
        let clamped = raw_sr.clamp(0.5, 12.0);
        ((clamped * 100.0).round() / 100.0) as f32
    }

    pub fn summary(&self) -> OsuBeatmapSummary {
        let mut circles = 0usize;
        let mut sliders = 0usize;
        let mut spinners = 0usize;
        let mut duration_ms = 0u64;

        for obj in &self.hit_objects {
            duration_ms = duration_ms.max(obj.end_time_ms());
            match obj.kind {
                HitObjectKind::Circle => circles += 1,
                HitObjectKind::Slider { .. } => sliders += 1,
                HitObjectKind::Spinner { .. } => spinners += 1,
            }
        }

        OsuBeatmapSummary {
            title: self.metadata.title.clone(),
            artist: self.metadata.artist.clone(),
            creator: self.metadata.creator.clone(),
            version: self.metadata.version.clone(),
            mode: self.metadata.mode,
            total_objects: self.hit_objects.len(),
            circles,
            sliders,
            spinners,
            duration_ms,
            cs: self.difficulty.circle_size,
            ar: self.difficulty.approach_rate,
            od: self.difficulty.overall_difficulty,
            hp: self.difficulty.hp_drain_rate,
            star_rating: self.estimate_star_rating(),
        }
    }
}

/// Maps standard osu! `512x384` playfield coordinates into a concrete window viewport.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct OsuPlayfieldTransform {
    pub viewport: (i32, i32, i32, i32),
    pub origin_x: f64,
    pub origin_y: f64,
    pub scale: f64,
}

impl OsuPlayfieldTransform {
    pub fn from_viewport(viewport: (i32, i32, i32, i32)) -> Option<Self> {
        let (_left, _top, width, height) = viewport;
        if width <= 0 || height <= 0 {
            return None;
        }
        let w = f64::from(width);
        let h = f64::from(height);
        // Classic/lazer playfield fits a 4:3 (512x384) box occupying 80% of the limiting axis.
        let scale = ((w * 0.8) / OSU_PLAYFIELD_WIDTH)
            .min((h * 0.8) / OSU_PLAYFIELD_HEIGHT)
            .max(0.01);
        let play_w = OSU_PLAYFIELD_WIDTH * scale;
        let play_h = OSU_PLAYFIELD_HEIGHT * scale;
        let origin_x = f64::from(viewport.0) + (w - play_w) * 0.5;
        let origin_y = f64::from(viewport.1) + (h - play_h) * 0.54;
        Some(Self {
            viewport,
            origin_x,
            origin_y,
            scale,
        })
    }

    pub fn osu_to_screen(&self, osu_x: f64, osu_y: f64) -> (i32, i32) {
        let (left, top, width, height) = self.viewport;
        let min_x = left;
        let max_x = left + width.saturating_sub(1);
        let min_y = top;
        let max_y = top + height.saturating_sub(1);

        let raw_x = (self.origin_x + osu_x * self.scale).round() as i32;
        let raw_y = (self.origin_y + osu_y * self.scale).round() as i32;
        (raw_x.clamp(min_x, max_x), raw_y.clamp(min_y, max_y))
    }
}

fn split_kv(line: &str) -> Option<(&str, &str)> {
    let (k, v) = line.split_once(':')?;
    Some((k.trim(), v.trim()))
}

fn parse_timing_point(line: &str) -> Option<TimingPoint> {
    let parts: Vec<&str> = line.split(',').collect();
    if parts.len() < 2 {
        return None;
    }
    let time_ms = parts[0].trim().parse::<f64>().ok()?;
    let beat_length_ms = parts[1].trim().parse::<f64>().ok()?;
    let uninherited = if parts.len() >= 7 {
        parts[6].trim() == "1"
    } else {
        beat_length_ms > 0.0
    };
    Some(TimingPoint {
        time_ms,
        beat_length_ms,
        uninherited,
    })
}

fn effective_beat_and_sv(timing_points: &[TimingPoint], time_ms: f64) -> (f64, f64) {
    let mut base_beat_ms = 500.0f64;
    let mut sv_mult = 1.0f64;
    for tp in timing_points {
        if tp.time_ms > time_ms + 0.5 {
            break;
        }
        if tp.uninherited && tp.beat_length_ms > 0.0 {
            base_beat_ms = tp.beat_length_ms;
            sv_mult = 1.0;
        } else if !tp.uninherited && tp.beat_length_ms < 0.0 {
            sv_mult = (-100.0 / tp.beat_length_ms).clamp(0.1, 10.0);
        }
    }
    (base_beat_ms, sv_mult)
}

fn parse_hit_object(
    line_no: usize,
    line: &str,
    difficulty: &OsuDifficulty,
    timing_points: &[TimingPoint],
) -> Result<HitObject, BeatmapParseError> {
    let parts: Vec<&str> = line.split(',').collect();
    if parts.len() < 5 {
        return Err(BeatmapParseError::InvalidHitObject {
            line: line_no,
            reason: "expected at least 5 comma-separated fields".to_owned(),
        });
    }

    let x = parts[0]
        .trim()
        .parse::<f64>()
        .map_err(|_| BeatmapParseError::InvalidHitObject {
            line: line_no,
            reason: "invalid x coordinate".to_owned(),
        })?;
    let y = parts[1]
        .trim()
        .parse::<f64>()
        .map_err(|_| BeatmapParseError::InvalidHitObject {
            line: line_no,
            reason: "invalid y coordinate".to_owned(),
        })?;
    let time_ms = parts[2]
        .trim()
        .parse::<f64>()
        .map_err(|_| BeatmapParseError::InvalidHitObject {
            line: line_no,
            reason: "invalid timestamp".to_owned(),
        })?
        .max(0.0)
        .round() as u64;
    let obj_type = parts[3]
        .trim()
        .parse::<u32>()
        .map_err(|_| BeatmapParseError::InvalidHitObject {
            line: line_no,
            reason: "invalid object type mask".to_owned(),
        })?;

    let new_combo = (obj_type & 4) != 0;

    if (obj_type & 2) != 0 {
        if parts.len() < 8 {
            return Err(BeatmapParseError::InvalidHitObject {
                line: line_no,
                reason: "slider missing curve/slides/length fields".to_owned(),
            });
        }
        let mut curve_tokens = parts[5].trim().split('|');
        let curve_kind = SliderCurveKind::from_token(curve_tokens.next().unwrap_or("B"));
        let mut control_points = Vec::new();
        for tok in curve_tokens {
            if let Some((px, py)) = tok.split_once(':')
                && let (Ok(cx), Ok(cy)) = (px.trim().parse::<f64>(), py.trim().parse::<f64>())
            {
                control_points.push((cx, cy));
            }
        }
        let slides = parts[6].trim().parse::<u32>().unwrap_or(1).max(1);
        let pixel_length = parts[7]
            .trim()
            .parse::<f64>()
            .map_err(|_| BeatmapParseError::InvalidHitObject {
                line: line_no,
                reason: "invalid slider pixel length".to_owned(),
            })?
            .max(1.0);
        let (beat_ms, sv_mult) = effective_beat_and_sv(timing_points, time_ms as f64);
        let single_slide_ms =
            pixel_length / (difficulty.slider_multiplier * 100.0 * sv_mult) * beat_ms;
        let total_ms = (single_slide_ms * f64::from(slides)).round().max(1.0) as u64;

        Ok(HitObject {
            x,
            y,
            time_ms,
            kind: HitObjectKind::Slider {
                curve_kind,
                control_points,
                slides,
                pixel_length,
                end_time_ms: time_ms.saturating_add(total_ms),
            },
            new_combo,
        })
    } else if (obj_type & 8) != 0 {
        if parts.len() < 6 {
            return Err(BeatmapParseError::InvalidHitObject {
                line: line_no,
                reason: "spinner missing endTime field".to_owned(),
            });
        }
        let end_time_ms = parts[5]
            .trim()
            .parse::<f64>()
            .map_err(|_| BeatmapParseError::InvalidHitObject {
                line: line_no,
                reason: "invalid spinner endTime".to_owned(),
            })?
            .max(time_ms as f64)
            .round() as u64;
        Ok(HitObject {
            x,
            y,
            time_ms,
            kind: HitObjectKind::Spinner { end_time_ms },
            new_combo,
        })
    } else {
        Ok(HitObject {
            x,
            y,
            time_ms,
            kind: HitObjectKind::Circle,
            new_combo,
        })
    }
}

fn build_slider_polyline(
    start: (f64, f64),
    curve_kind: SliderCurveKind,
    control_points: &[(f64, f64)],
    pixel_length: f64,
) -> Vec<(f64, f64)> {
    let mut all = Vec::with_capacity(control_points.len() + 1);
    all.push(start);
    all.extend_from_slice(control_points);

    let raw_points = match curve_kind {
        SliderCurveKind::Linear | SliderCurveKind::Catmull => all,
        SliderCurveKind::Bezier | SliderCurveKind::Perfect => {
            let mut out = Vec::new();
            let mut seg_start = 0usize;
            for i in 1..all.len() {
                if approx_eq_pt(all[i], all[i - 1]) {
                    append_bezier_segment(&all[seg_start..i], &mut out);
                    seg_start = i;
                }
            }
            if seg_start < all.len() {
                append_bezier_segment(&all[seg_start..], &mut out);
            }
            if out.is_empty() { all } else { out }
        }
    };

    truncate_polyline_to_length(&raw_points, pixel_length)
}

fn approx_eq_pt(a: (f64, f64), b: (f64, f64)) -> bool {
    (a.0 - b.0).abs() < 0.01 && (a.1 - b.1).abs() < 0.01
}

fn append_bezier_segment(pts: &[(f64, f64)], out: &mut Vec<(f64, f64)>) {
    if pts.is_empty() {
        return;
    }
    if pts.len() <= 2 {
        for &p in pts {
            if out.last().is_none_or(|&last| !approx_eq_pt(last, p)) {
                out.push(p);
            }
        }
        return;
    }
    let steps = 20usize;
    for step in 0..=steps {
        let t = step as f64 / steps as f64;
        let p = de_casteljau(pts, t);
        if out.last().is_none_or(|&last| !approx_eq_pt(last, p)) {
            out.push(p);
        }
    }
}

fn de_casteljau(pts: &[(f64, f64)], t: f64) -> (f64, f64) {
    let mut buf = pts.to_vec();
    for r in 1..buf.len() {
        for i in 0..(buf.len() - r) {
            buf[i] = (
                buf[i].0 + (buf[i + 1].0 - buf[i].0) * t,
                buf[i].1 + (buf[i + 1].1 - buf[i].1) * t,
            );
        }
    }
    buf[0]
}

fn truncate_polyline_to_length(pts: &[(f64, f64)], max_len: f64) -> Vec<(f64, f64)> {
    if pts.len() <= 1 || max_len <= 0.0 {
        return pts.to_vec();
    }
    let mut out = vec![pts[0]];
    let mut remaining = max_len;
    for pair in pts.windows(2) {
        let a = pair[0];
        let b = pair[1];
        let seg = ((b.0 - a.0).powi(2) + (b.1 - a.1).powi(2)).sqrt();
        if seg <= f64::EPSILON {
            continue;
        }
        if seg >= remaining {
            let ratio = remaining / seg;
            out.push((a.0 + (b.0 - a.0) * ratio, a.1 + (b.1 - a.1) * ratio));
            break;
        }
        out.push(b);
        remaining -= seg;
    }
    out
}

fn sample_polyline_at_fraction(pts: &[(f64, f64)], frac: f64) -> (f64, f64) {
    if pts.is_empty() {
        return OSU_SPINNER_CENTER;
    }
    if pts.len() == 1 {
        return pts[0];
    }
    let frac = frac.clamp(0.0, 1.0);
    let mut total_len = 0.0f64;
    for pair in pts.windows(2) {
        let dx = pair[1].0 - pair[0].0;
        let dy = pair[1].1 - pair[0].1;
        total_len += (dx * dx + dy * dy).sqrt();
    }
    if total_len <= f64::EPSILON {
        return pts[0];
    }
    let target = total_len * frac;
    let mut accum = 0.0f64;
    for pair in pts.windows(2) {
        let a = pair[0];
        let b = pair[1];
        let seg = ((b.0 - a.0).powi(2) + (b.1 - a.1).powi(2)).sqrt();
        if seg <= f64::EPSILON {
            continue;
        }
        if accum + seg >= target {
            let local = ((target - accum) / seg).clamp(0.0, 1.0);
            return (a.0 + (b.0 - a.0) * local, a.1 + (b.1 - a.1) * local);
        }
        accum += seg;
    }
    *pts.last().unwrap_or(&pts[0])
}

/// Built-in osu! v14 calibration beatmap used for zero-dependency headless playtests.
pub const SAMPLE_DEMO_OSU_V14: &str = r#"osu file format v14

[General]
AudioFilename: demo.mp3
Mode: 0

[Metadata]
Title:Rhythm Calibration
Artist:Yuna Demo
Creator:Yuna
Version:Headless Test
BeatmapID:9001

[Difficulty]
HPDrainRate:5
CircleSize:4
OverallDifficulty:7
ApproachRate:9
SliderMultiplier:1.6
SliderTickRate:1

[TimingPoints]
0,333.333333,4,2,0,100,1,0
3000,-100,4,2,0,100,0,0

[HitObjects]
120,120,500,5,0
220,120,833,1,0
320,160,1166,1,0
392,240,1500,1,0
280,290,1833,5,0
220,250,2000,1,0
160,210,2166,1,0
110,170,2333,1,0
140,110,2666,6,0,L|260:110,2,120
320,140,3200,5,0
380,200,3400,2,0,B|380:280|300:310|240:260,1,160
180,260,3950,5,0
210,200,4116,1,0
250,150,4283,1,0
310,150,4450,1,0
360,200,4616,5,0
320,270,4866,1,0
256,192,5200,12,0,6200
"#;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_sample_demo_beatmap_with_circles_sliders_and_spinner() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        assert_eq!(beatmap.format_version, 14);
        assert_eq!(beatmap.metadata.title, "Rhythm Calibration");
        assert_eq!(beatmap.metadata.artist, "Yuna Demo");
        assert_eq!(beatmap.metadata.version, "Headless Test");

        let summary = beatmap.summary();
        assert_eq!(summary.total_objects, 18);
        assert_eq!(summary.circles, 15);
        assert_eq!(summary.sliders, 2);
        assert_eq!(summary.spinners, 1);
        assert!(summary.duration_ms >= 6200);
    }

    #[test]
    fn slider_reverses_on_even_repeat_and_spinner_orbits_inside_playfield() {
        let beatmap = OsuBeatmap::parse(SAMPLE_DEMO_OSU_V14).expect("parse sample demo");
        let slider = beatmap
            .hit_objects
            .iter()
            .find(|o| matches!(o.kind, HitObjectKind::Slider { slides: 2, .. }))
            .expect("2-slide linear slider");
        let mid_ms = (slider.time_ms + slider.end_time_ms()) / 2;
        let mid_pos = slider.position_at_ms(mid_ms, 260.0);
        assert!(
            (mid_pos.0 - 260.0).abs() < 1.5,
            "mid slider should reach turnaround at x=260, got {mid_pos:?}"
        );
        let end_pos = slider.position_at_ms(slider.end_time_ms(), 260.0);
        assert!(
            (end_pos.0 - 140.0).abs() < 1.5,
            "2-slide slider must return to start x=140, got {end_pos:?}"
        );

        let spinner = beatmap
            .hit_objects
            .iter()
            .find(|o| matches!(o.kind, HitObjectKind::Spinner { .. }))
            .expect("spinner");
        for ts in (spinner.time_ms..=spinner.end_time_ms()).step_by(50) {
            let (sx, sy) = spinner.position_at_ms(ts, 260.0);
            assert!((0.0..=512.0).contains(&sx));
            assert!((0.0..=384.0).contains(&sy));
        }
    }

    #[test]
    fn playfield_transform_maps_centers_and_clamps_to_viewport() {
        let tf = OsuPlayfieldTransform::from_viewport((100, 50, 1920, 1080)).expect("transform");
        let (cx, cy) = tf.osu_to_screen(256.0, 192.0);
        assert!((cx - (100 + 960)).abs() <= 2);
        assert!(cy > 50 + 480 && cy < 50 + 620);

        let (clamped_min_x, clamped_min_y) = tf.osu_to_screen(-500.0, -500.0);
        assert_eq!((clamped_min_x, clamped_min_y), (100, 50));

        let (clamped_max_x, clamped_max_y) = tf.osu_to_screen(2000.0, 2000.0);
        assert_eq!((clamped_max_x, clamped_max_y), (100 + 1919, 50 + 1079));
    }

    #[test]
    fn rejects_non_standard_mode_and_empty_input() {
        assert!(matches!(
            OsuBeatmap::parse("   "),
            Err(BeatmapParseError::EmptyInput)
        ));
        let mania = "osu file format v14\n[General]\nMode: 3\n[HitObjects]\n100,100,500,1,0\n";
        assert!(matches!(
            OsuBeatmap::parse(mania),
            Err(BeatmapParseError::UnsupportedMode(3))
        ));
    }

    #[test]
    fn estimate_star_rating_scales_monotonically_from_chill_to_expert_7_8_and_brutal() {
        let mut easy_raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Easy\nArtist:Test\nVersion:Easy\n[Difficulty]\nHPDrainRate:3\nCircleSize:3.5\nOverallDifficulty:5\nApproachRate:7\nSliderMultiplier:1.4\nSliderTickRate:1\n[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..32u64 {
            let x = 180 + (i % 4) * 40;
            let y = 160 + ((i / 4) % 2) * 40;
            easy_raw.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 250));
        }

        let mut expert_jump_raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Expert Jumps\nArtist:Test\nVersion:Extra\n[Difficulty]\nHPDrainRate:6\nCircleSize:4.2\nOverallDifficulty:9\nApproachRate:9.6\nSliderMultiplier:1.8\nSliderTickRate:1\n[TimingPoints]\n0,300,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..64u64 {
            let (x, y) = match i % 4 {
                0 => (96, 80),
                1 => (416, 110),
                2 => (120, 310),
                _ => (400, 290),
            };
            expert_jump_raw.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 150));
        }

        let mut expert_stream_raw = String::from(
            "osu file format v14\n[General]\nMode: 0\n[Metadata]\nTitle:Expert Stream\nArtist:Test\nVersion:Four Dimensions\n[Difficulty]\nHPDrainRate:6\nCircleSize:4.2\nOverallDifficulty:9.2\nApproachRate:9.5\nSliderMultiplier:1.8\nSliderTickRate:1\n[TimingPoints]\n0,270,4,2,0,100,1,0\n[HitObjects]\n",
        );
        for i in 0..80u64 {
            let angle = (i as f64) * 0.42;
            let x = (256.0 + 130.0 * angle.cos()).round() as i32;
            let y = (192.0 + 110.0 * angle.sin()).round() as i32;
            expert_stream_raw.push_str(&format!("{x},{y},{},1,0\n", 500 + i * 68));
        }

        let easy = OsuBeatmap::parse(&easy_raw).expect("parse easy");
        let jumps = OsuBeatmap::parse(&expert_jump_raw).expect("parse expert jumps");
        let stream = OsuBeatmap::parse(&expert_stream_raw).expect("parse expert stream");

        let easy_sr = easy.estimate_star_rating();
        let jump_sr = jumps.estimate_star_rating();
        let stream_sr = stream.estimate_star_rating();

        assert_eq!(easy_sr, easy.summary().star_rating);
        assert_eq!(easy_sr, easy.estimate_star_rating()); // deterministic
        assert!((0.5..=12.0).contains(&easy_sr));
        assert!(easy_sr <= 4.2, "easy map should be chill <= 4.2★, got {easy_sr}");
        assert!(
            (6.5..=9.0).contains(&jump_sr),
            "expert jump map should land in 6.5..=9.0★, got {jump_sr}"
        );
        assert!(
            (6.5..=9.0).contains(&stream_sr),
            "expert stream map should land in 6.5..=9.0★, got {stream_sr}"
        );
        assert!(jump_sr > easy_sr + 3.0);
        assert!(stream_sr > easy_sr + 3.0);
    }
}
