//! Bounded tile-RMS pixel-delta detector and foreground window context change emitter.
//!
//! Designed for `< 1%` CPU overhead in pure Rust:
//! - Early-exits on quiet frames before computing tile RMS.
//! - Uses bounded 32x32 tiles and optional stride subsampling.
//! - Emits compact [`ScreenStimulus`] payloads with `silent_context` strings ready
//!   for `yuna-autonomy::ImpulseQueue` or `neuro_sdk` `context (silent: true)`.

use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use thiserror::Error;

pub const DEFAULT_TILE_SIZE: u32 = 32;
pub const DEFAULT_MAX_FRAME_PIXELS: usize = 3840 * 2160;

#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum ScreenObserverError {
    #[error("invalid frame dimensions {width}x{height}")]
    InvalidDimensions { width: u32, height: u32 },
    #[error("frame exceeds maximum pixel bound ({pixels} > {max_pixels})")]
    FrameTooLarge { pixels: usize, max_pixels: usize },
    #[error("buffer length mismatch: expected {expected} bytes, got {actual}")]
    BufferLengthMismatch { expected: usize, actual: usize },
    #[error("invalid observer configuration: {0}")]
    InvalidConfig(&'static str),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RgbFrame {
    pub width: u32,
    pub height: u32,
    pub rgb: Vec<u8>,
}

impl RgbFrame {
    pub fn from_rgb(
        width: u32,
        height: u32,
        rgb: Vec<u8>,
    ) -> Result<Self, ScreenObserverError> {
        let pixels = checked_pixel_count(width, height, DEFAULT_MAX_FRAME_PIXELS)?;
        let expected = pixels.saturating_mul(3);
        if rgb.len() != expected {
            return Err(ScreenObserverError::BufferLengthMismatch {
                expected,
                actual: rgb.len(),
            });
        }
        Ok(Self { width, height, rgb })
    }

    pub fn from_bgra(
        width: u32,
        height: u32,
        bgra: &[u8],
    ) -> Result<Self, ScreenObserverError> {
        let pixels = checked_pixel_count(width, height, DEFAULT_MAX_FRAME_PIXELS)?;
        let expected = pixels.saturating_mul(4);
        if bgra.len() != expected {
            return Err(ScreenObserverError::BufferLengthMismatch {
                expected,
                actual: bgra.len(),
            });
        }
        let mut rgb = Vec::with_capacity(pixels * 3);
        for &[b, g, r, _] in bgra.as_chunks::<4>().0 {
            rgb.push(r);
            rgb.push(g);
            rgb.push(b);
        }
        Ok(Self { width, height, rgb })
    }
}

fn checked_pixel_count(
    width: u32,
    height: u32,
    max_pixels: usize,
) -> Result<usize, ScreenObserverError> {
    if width == 0 || height == 0 {
        return Err(ScreenObserverError::InvalidDimensions { width, height });
    }
    let pixels = (width as usize)
        .checked_mul(height as usize)
        .ok_or(ScreenObserverError::InvalidDimensions { width, height })?;
    if pixels > max_pixels {
        return Err(ScreenObserverError::FrameTooLarge { pixels, max_pixels });
    }
    Ok(pixels)
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ForegroundWindow {
    pub title: String,
    pub process_name: String,
    pub pid: u32,
    pub hwnd: u64,
}

impl ForegroundWindow {
    pub fn label(&self) -> String {
        let title = self.title.trim();
        let proc = self.process_name.trim();
        match (title.is_empty(), proc.is_empty()) {
            (false, false) => format!("{title} ({proc})"),
            (false, true) => title.to_string(),
            (true, false) => proc.to_string(),
            (true, true) => format!("hwnd:{}", self.hwnd),
        }
    }
}

pub trait ForegroundWindowSource: Send {
    fn current_window(&mut self) -> Option<ForegroundWindow>;
}

#[derive(Debug, Default)]
pub struct MockWindowSource {
    pub current: Option<ForegroundWindow>,
}

impl ForegroundWindowSource for MockWindowSource {
    fn current_window(&mut self) -> Option<ForegroundWindow> {
        self.current.clone()
    }
}

#[cfg(windows)]
#[derive(Debug, Default)]
pub struct Win32ForegroundWindowSource;

#[cfg(windows)]
#[allow(unsafe_code)]
impl Win32ForegroundWindowSource {
    pub fn query_foreground_window() -> Option<ForegroundWindow> {
        #[link(name = "user32")]
        unsafe extern "system" {
            fn GetForegroundWindow() -> isize;
            fn GetWindowTextLengthW(hwnd: isize) -> i32;
            fn GetWindowTextW(hwnd: isize, lpstring: *mut u16, nmaxcount: i32) -> i32;
            fn GetWindowThreadProcessId(hwnd: isize, lpdwprocessid: *mut u32) -> u32;
        }

        // SAFETY: Standard Win32 user32 queries on the current desktop foreground HWND.
        // All buffers are sized explicitly from GetWindowTextLengthW and bounded.
        unsafe {
            let hwnd = GetForegroundWindow();
            if hwnd == 0 {
                return None;
            }
            let len = GetWindowTextLengthW(hwnd).clamp(0, 512) as usize;
            let mut buf = vec![0u16; len + 1];
            let written = GetWindowTextW(hwnd, buf.as_mut_ptr(), buf.len() as i32);
            let title = if written > 0 {
                String::from_utf16_lossy(&buf[..written as usize])
            } else {
                String::new()
            };
            let mut pid: u32 = 0;
            GetWindowThreadProcessId(hwnd, &mut pid);
            Some(ForegroundWindow {
                title,
                process_name: String::new(),
                pid,
                hwnd: hwnd as u64,
            })
        }
    }
}

#[cfg(windows)]
impl ForegroundWindowSource for Win32ForegroundWindowSource {
    fn current_window(&mut self) -> Option<ForegroundWindow> {
        Self::query_foreground_window()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StimulusTrigger {
    WindowChanged,
    VisualDelta,
    Both,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ScreenStimulus {
    pub trigger: StimulusTrigger,
    pub window: ForegroundWindow,
    pub previous_window: Option<ForegroundWindow>,
    pub visual_delta: f32,
    pub changed_tiles: usize,
    pub total_tiles: usize,
    pub timestamp_ms: u64,
    pub silent_context: String,
}

#[derive(Clone, Copy, Debug)]
pub struct ScreenObserverConfig {
    pub tile_size: u32,
    pub luma_pixel_threshold: u8,
    pub min_global_changed_pixels: usize,
    pub min_tile_changed_pixels: usize,
    pub delta_emit_threshold: f32,
    pub min_emit_interval: Duration,
    pub sample_stride: u32,
    pub max_frame_pixels: usize,
}

impl Default for ScreenObserverConfig {
    fn default() -> Self {
        Self {
            tile_size: DEFAULT_TILE_SIZE,
            luma_pixel_threshold: 24,
            min_global_changed_pixels: 32,
            min_tile_changed_pixels: 8,
            delta_emit_threshold: 0.06,
            min_emit_interval: Duration::from_millis(500),
            sample_stride: 1,
            max_frame_pixels: DEFAULT_MAX_FRAME_PIXELS,
        }
    }
}

impl ScreenObserverConfig {
    pub fn validate(&self) -> Result<(), ScreenObserverError> {
        if self.tile_size == 0 || self.tile_size > 256 {
            return Err(ScreenObserverError::InvalidConfig(
                "tile_size must be in 1..=256",
            ));
        }
        if self.sample_stride == 0 || self.sample_stride > 16 {
            return Err(ScreenObserverError::InvalidConfig(
                "sample_stride must be in 1..=16",
            ));
        }
        if !self.delta_emit_threshold.is_finite()
            || !(0.0..=1.0).contains(&self.delta_emit_threshold)
        {
            return Err(ScreenObserverError::InvalidConfig(
                "delta_emit_threshold must be in 0.0..=1.0",
            ));
        }
        if self.max_frame_pixels == 0 {
            return Err(ScreenObserverError::InvalidConfig(
                "max_frame_pixels must be > 0",
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct TileDeltaReport {
    pub max_tile_rms: f32,
    pub mean_tile_rms: f32,
    pub changed_tiles: usize,
    pub total_tiles: usize,
}

#[inline]
fn luma_diff(dr: i32, dg: i32, db: i32) -> i32 {
    (dr * 19_595 + dg * 38_470 + db * 7_471 + 32_768) >> 16
}

/// Pure-Rust bounded tile-RMS pixel delta matching YUNA's RGB->Luma tile sensitivity.
pub fn compute_tile_rms_delta(
    before: &RgbFrame,
    after: &RgbFrame,
    config: &ScreenObserverConfig,
) -> Result<TileDeltaReport, ScreenObserverError> {
    config.validate()?;
    let w = before.width;
    let h = before.height;
    let pixels = checked_pixel_count(w, h, config.max_frame_pixels)?;
    let expected = pixels * 3;
    if before.rgb.len() != expected {
        return Err(ScreenObserverError::BufferLengthMismatch {
            expected,
            actual: before.rgb.len(),
        });
    }

    let tile_size = config.tile_size as usize;
    let tiles_x = (w as usize).div_ceil(tile_size);
    let tiles_y = (h as usize).div_ceil(tile_size);
    let total_tiles = tiles_x * tiles_y;

    if after.width != w || after.height != h {
        return Ok(TileDeltaReport {
            max_tile_rms: 1.0,
            mean_tile_rms: 1.0,
            changed_tiles: total_tiles,
            total_tiles,
        });
    }
    if after.rgb.len() != expected {
        return Err(ScreenObserverError::BufferLengthMismatch {
            expected,
            actual: after.rgb.len(),
        });
    }

    let luma_thresh = i32::from(config.luma_pixel_threshold);
    let stride = config.sample_stride as usize;
    let row_stride = (w as usize) * 3;

    // Pass 1: fast early-exit scan across strided pixels.
    let mut global_strong = 0usize;
    'early_scan: for y in (0..h as usize).step_by(stride) {
        let row_base = y * row_stride;
        for x in (0..w as usize).step_by(stride) {
            let pos = row_base + x * 3;
            let dr = (i32::from(before.rgb[pos]) - i32::from(after.rgb[pos])).abs();
            let dg = (i32::from(before.rgb[pos + 1]) - i32::from(after.rgb[pos + 1])).abs();
            let db = (i32::from(before.rgb[pos + 2]) - i32::from(after.rgb[pos + 2])).abs();
            if luma_diff(dr, dg, db) >= luma_thresh {
                global_strong += 1;
                if global_strong >= config.min_global_changed_pixels {
                    break 'early_scan;
                }
            }
        }
    }

    if global_strong < config.min_global_changed_pixels {
        return Ok(TileDeltaReport {
            max_tile_rms: 0.0,
            mean_tile_rms: 0.0,
            changed_tiles: 0,
            total_tiles,
        });
    }

    // Pass 2: bounded tile-by-tile RMS evaluation.
    let mut max_tile_rms = 0.0f32;
    let mut sum_tile_rms = 0.0f64;
    let mut changed_tiles = 0usize;

    for top in (0..h as usize).step_by(tile_size) {
        let bottom = (top + tile_size).min(h as usize);
        for left in (0..w as usize).step_by(tile_size) {
            let right = (left + tile_size).min(w as usize);
            let mut tile_strong = 0usize;
            let mut sum_sq = 0u64;
            let mut sampled_pixels = 0usize;

            for y in (top..bottom).step_by(stride) {
                let row_base = y * row_stride;
                for x in (left..right).step_by(stride) {
                    let pos = row_base + x * 3;
                    let dr = (i32::from(before.rgb[pos]) - i32::from(after.rgb[pos])).abs();
                    let dg =
                        (i32::from(before.rgb[pos + 1]) - i32::from(after.rgb[pos + 1])).abs();
                    let db =
                        (i32::from(before.rgb[pos + 2]) - i32::from(after.rgb[pos + 2])).abs();
                    if luma_diff(dr, dg, db) >= luma_thresh {
                        tile_strong += 1;
                    }
                    sum_sq += (dr * dr + dg * dg + db * db) as u64;
                    sampled_pixels += 1;
                }
            }

            if tile_strong >= config.min_tile_changed_pixels && sampled_pixels > 0 {
                let rms = ((sum_sq as f64) / (3.0 * sampled_pixels as f64)).sqrt() / 255.0;
                let rms_f32 = (rms as f32).clamp(0.0, 1.0);
                changed_tiles += 1;
                sum_tile_rms += f64::from(rms_f32);
                if rms_f32 > max_tile_rms {
                    max_tile_rms = rms_f32;
                }
            }
        }
    }

    let mean_tile_rms = if total_tiles > 0 {
        (sum_tile_rms / total_tiles as f64) as f32
    } else {
        0.0
    };

    Ok(TileDeltaReport {
        max_tile_rms,
        mean_tile_rms,
        changed_tiles,
        total_tiles,
    })
}

/// Stateful screen and foreground-window observer producing bounded [`ScreenStimulus`] events.
pub struct ScreenObserver {
    config: ScreenObserverConfig,
    baseline_frame: Option<RgbFrame>,
    last_window: Option<ForegroundWindow>,
    last_emit_at: Option<Instant>,
}

impl ScreenObserver {
    pub fn new(config: ScreenObserverConfig) -> Result<Self, ScreenObserverError> {
        config.validate()?;
        Ok(Self {
            config,
            baseline_frame: None,
            last_window: None,
            last_emit_at: None,
        })
    }

    pub fn last_window(&self) -> Option<&ForegroundWindow> {
        self.last_window.as_ref()
    }

    pub fn observe(
        &mut self,
        frame: Option<&RgbFrame>,
        window: ForegroundWindow,
        now: Instant,
        timestamp_ms: u64,
    ) -> Result<Option<ScreenStimulus>, ScreenObserverError> {
        let previous_window = self.last_window.clone();
        let window_changed = previous_window
            .as_ref()
            .is_some_and(|prev| !same_window_context(prev, &window));
        let first_observation = previous_window.is_none();

        let delta_report = match (&self.baseline_frame, frame) {
            (Some(prev), Some(curr)) => compute_tile_rms_delta(prev, curr, &self.config)?,
            _ => TileDeltaReport::default(),
        };

        let visual_exceeded = delta_report.max_tile_rms >= self.config.delta_emit_threshold;
        let rate_limited = self
            .last_emit_at
            .is_some_and(|last| now.saturating_duration_since(last) < self.config.min_emit_interval);

        if first_observation {
            self.last_window = Some(window.clone());
            if let Some(f) = frame {
                self.baseline_frame = Some(f.clone());
            }
            self.last_emit_at = Some(now);
            return Ok(Some(ScreenStimulus {
                trigger: StimulusTrigger::WindowChanged,
                silent_context: format!("[Screen] Focused window: {}", window.label()),
                window,
                previous_window: None,
                visual_delta: 0.0,
                changed_tiles: 0,
                total_tiles: delta_report.total_tiles,
                timestamp_ms,
            }));
        }

        let emit_visual = visual_exceeded && !rate_limited;
        let trigger = match (window_changed, emit_visual) {
            (true, true) => Some(StimulusTrigger::Both),
            (true, false) => Some(StimulusTrigger::WindowChanged),
            (false, true) => Some(StimulusTrigger::VisualDelta),
            (false, false) => None,
        };

        if let Some(trigger) = trigger {
            self.last_window = Some(window.clone());
            if let Some(f) = frame {
                self.baseline_frame = Some(f.clone());
            }
            self.last_emit_at = Some(now);
            let silent_context = match trigger {
                StimulusTrigger::WindowChanged => {
                    format!("[Screen] Active window changed to `{}`", window.label())
                }
                StimulusTrigger::VisualDelta => format!(
                    "[Screen] Visual change in `{}` (delta {:.2}, {}/{} tiles)",
                    window.label(),
                    delta_report.max_tile_rms,
                    delta_report.changed_tiles,
                    delta_report.total_tiles
                ),
                StimulusTrigger::Both => format!(
                    "[Screen] Switched to `{}` (delta {:.2}, {}/{} tiles)",
                    window.label(),
                    delta_report.max_tile_rms,
                    delta_report.changed_tiles,
                    delta_report.total_tiles
                ),
            };
            return Ok(Some(ScreenStimulus {
                trigger,
                window,
                previous_window,
                visual_delta: delta_report.max_tile_rms,
                changed_tiles: delta_report.changed_tiles,
                total_tiles: delta_report.total_tiles,
                timestamp_ms,
                silent_context,
            }));
        }

        Ok(None)
    }
}

fn same_window_context(a: &ForegroundWindow, b: &ForegroundWindow) -> bool {
    a.hwnd == b.hwnd && a.pid == b.pid && a.title == b.title && a.process_name == b.process_name
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solid_frame(width: u32, height: u32, rgb: [u8; 3]) -> RgbFrame {
        let mut buf = Vec::with_capacity((width * height * 3) as usize);
        for _ in 0..(width * height) {
            buf.extend_from_slice(&rgb);
        }
        RgbFrame::from_rgb(width, height, buf).unwrap()
    }

    fn set_pixel(frame: &mut RgbFrame, x: u32, y: u32, rgb: [u8; 3]) {
        let idx = ((y * frame.width + x) * 3) as usize;
        frame.rgb[idx..idx + 3].copy_from_slice(&rgb);
    }

    #[test]
    fn ignores_tiny_caret_blink_and_detects_tile_rms_delta() {
        let cfg = ScreenObserverConfig::default();
        let before = solid_frame(64, 64, [20, 20, 20]);

        // Only 6 changed pixels -> well below min_global_changed_pixels (32).
        let mut tiny = before.clone();
        for x in 0..6 {
            set_pixel(&mut tiny, x, 10, [255, 255, 255]);
        }
        let report_tiny = compute_tile_rms_delta(&before, &tiny, &cfg).unwrap();
        assert_eq!(report_tiny.max_tile_rms, 0.0);
        assert_eq!(report_tiny.changed_tiles, 0);
        assert_eq!(report_tiny.total_tiles, 4);

        // Change a 6x6 block (= 36 pixels) inside top-left 32x32 tile only.
        let mut region = before.clone();
        for y in 4..10 {
            for x in 4..10 {
                set_pixel(&mut region, x, y, [240, 240, 240]);
            }
        }
        let report_region = compute_tile_rms_delta(&before, &region, &cfg).unwrap();
        assert_eq!(report_region.changed_tiles, 1);
        assert_eq!(report_region.total_tiles, 4);
        assert!(report_region.max_tile_rms > 0.15);
    }

    #[test]
    fn observer_emits_window_and_visual_stimuli_with_rate_limit() {
        let cfg = ScreenObserverConfig {
            min_emit_interval: Duration::from_millis(500),
            delta_emit_threshold: 0.06,
            ..ScreenObserverConfig::default()
        };
        let mut obs = ScreenObserver::new(cfg).unwrap();
        let t0 = Instant::now();

        let win_editor = ForegroundWindow {
            title: "main.rs - YUNA".into(),
            process_name: "code.exe".into(),
            pid: 100,
            hwnd: 1,
        };
        let f1 = solid_frame(64, 64, [10, 10, 10]);
        let s1 = obs.observe(Some(&f1), win_editor.clone(), t0, 1000).unwrap().unwrap();
        assert_eq!(s1.trigger, StimulusTrigger::WindowChanged);
        assert!(s1.silent_context.contains("main.rs - YUNA"));

        // Strong visual change inside cooldown -> suppressed until interval elapses.
        let mut f2 = f1.clone();
        for y in 0..16 {
            for x in 0..16 {
                set_pixel(&mut f2, x, y, [250, 250, 250]);
            }
        }
        assert!(
            obs.observe(Some(&f2), win_editor.clone(), t0 + Duration::from_millis(100), 1100)
                .unwrap()
                .is_none()
        );

        // After cooldown -> emits VisualDelta.
        let s2 = obs
            .observe(Some(&f2), win_editor.clone(), t0 + Duration::from_millis(600), 1600)
            .unwrap()
            .unwrap();
        assert_eq!(s2.trigger, StimulusTrigger::VisualDelta);
        assert_eq!(s2.changed_tiles, 1);

        // Window switch emits immediately even inside cooldown.
        let win_game = ForegroundWindow {
            title: "Minecraft 1.21".into(),
            process_name: "javaw.exe".into(),
            pid: 202,
            hwnd: 99,
        };
        let s3 = obs
            .observe(Some(&f2), win_game, t0 + Duration::from_millis(650), 1650)
            .unwrap()
            .unwrap();
        assert_eq!(s3.trigger, StimulusTrigger::WindowChanged);
        assert_eq!(
            s3.previous_window.as_ref().map(|w| w.pid),
            Some(100)
        );
    }

    #[test]
    fn bgra_conversion_matches_rgb_bytes() {
        let frame = RgbFrame::from_bgra(1, 2, &[10, 20, 30, 255, 40, 50, 60, 255]).unwrap();
        assert_eq!(frame.rgb, vec![30, 20, 10, 60, 50, 40]);
    }
}
