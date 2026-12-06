use crate::pcm::WHISPER_SAMPLE_RATE;

const FRAME_SAMPLES: u32 = WHISPER_SAMPLE_RATE / 50;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ActivityEdge {
    pub active: bool,
    /// Offset in mono 16 kHz samples from the beginning of this capture.
    pub sample_offset: u64,
}

/// A streaming energy gate for mono 16 kHz PCM. Two loud frames begin
/// activity and eight quiet frames end it. This is an acoustic activity
/// signal. It cannot distinguish speech from music or other loud sounds.
pub struct VoiceActivity {
    threshold: f64,
    remaining: u32,
    sum: f64,
    sum_squares: f64,
    cursor: u64,
    sequence: u8,
    active: bool,
}

impl VoiceActivity {
    /// Threshold is RMS amplitude in the range (0, 1].
    pub fn new(threshold: f32) -> Option<Self> {
        if !threshold.is_finite() || threshold <= 0.0 || threshold > 1.0 {
            return None;
        }
        Some(Self {
            threshold: f64::from(threshold).powi(2),
            remaining: FRAME_SAMPLES,
            sum: 0.0,
            sum_squares: 0.0,
            cursor: 0,
            sequence: 0,
            active: false,
        })
    }

    /// Consume callback slices without allocating and emit transition edges
    /// in sample order. A partial frame is carried into the next callback.
    pub fn push(&mut self, pcm: &[i16], mut emit: impl FnMut(ActivityEdge)) {
        for sample in pcm {
            let level = f64::from(*sample) / 32768.0;
            self.sum += level;
            self.sum_squares += level * level;
            self.remaining -= 1;
            self.cursor = self.cursor.saturating_add(1);
            if self.remaining == 0 {
                let count = f64::from(FRAME_SAMPLES);
                let variance = self.sum_squares / count - (self.sum / count).powi(2);
                // A lower end threshold keeps speech active through quieter syllables.
                let threshold = if self.active {
                    self.threshold * 0.25
                } else {
                    self.threshold
                };
                let loud = variance >= threshold;
                if loud == self.active {
                    self.sequence = 0;
                } else {
                    self.sequence += 1;
                    let hold = if self.active { 8 } else { 2 };
                    if self.sequence >= hold {
                        self.active = loud;
                        self.sequence = 0;
                        emit(ActivityEdge {
                            active: self.active,
                            sample_offset: self.cursor,
                        });
                    }
                }
                self.remaining = FRAME_SAMPLES;
                self.sum = 0.0;
                self.sum_squares = 0.0;
            }
        }
    }

    pub fn is_active(&self) -> bool {
        self.active
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const FRAME: usize = FRAME_SAMPLES as usize;

    fn signal(frames: usize, amplitude: i16) -> Vec<i16> {
        (0..frames * FRAME)
            .map(|index| {
                if index % 20 < 10 {
                    amplitude
                } else {
                    -amplitude
                }
            })
            .collect()
    }

    #[test]
    fn activity_ignores_dc_impulse_and_short_pause_across_callbacks() {
        let mut pcm = vec![5000; FRAME];
        pcm.extend(signal(1, 16000));
        pcm.extend(signal(1, 0));
        pcm.extend(signal(2, 8000));
        pcm.extend(signal(7, 0));
        pcm.extend(signal(1, 2600));
        pcm.extend(signal(8, 0));

        let mut vad = VoiceActivity::new(0.1).unwrap();
        let mut edges = Vec::new();
        for block in pcm.chunks(101) {
            vad.push(block, |edge| edges.push(edge));
        }

        assert!(!vad.is_active());
        assert_eq!(
            edges,
            [
                ActivityEdge {
                    active: true,
                    sample_offset: (5 * FRAME) as u64
                },
                ActivityEdge {
                    active: false,
                    sample_offset: (21 * FRAME) as u64
                },
            ]
        );
    }

    #[test]
    fn invalid_thresholds_have_no_detector() {
        for threshold in [f32::NAN, f32::INFINITY, -0.01, 0.0, 1.1] {
            assert!(VoiceActivity::new(threshold).is_none());
        }
    }
}
