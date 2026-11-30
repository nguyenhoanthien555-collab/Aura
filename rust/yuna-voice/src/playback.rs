use std::sync::atomic::{AtomicBool, Ordering};

use thiserror::Error;

#[derive(Default)]
pub struct PlaybackCancel(AtomicBool);

impl PlaybackCancel {
    pub fn stop(&self) {
        self.0.store(true, Ordering::Release);
    }

    pub fn stopped(&self) -> bool {
        self.0.load(Ordering::Acquire)
    }
}

#[derive(Clone, Copy, Debug, Error)]
#[error("invalid PCM source, output format or playback duration")]
pub struct PlaybackFormatError;

#[cfg(any(test, all(windows, feature = "wasapi")))]
pub(crate) struct PcmPlayback {
    source: Vec<i16>,
    source_rate: u64,
    output_rate: u64,
    channels: usize,
    next_tick: u64,
}

#[cfg(any(test, all(windows, feature = "wasapi")))]
impl PcmPlayback {
    pub(crate) fn new(
        source: Vec<i16>,
        source_rate: u32,
        output_rate: u32,
        channels: u16,
    ) -> Result<Self, PlaybackFormatError> {
        const MAX_CLIP_SECONDS: u64 = 120;
        if !(8_000..=192_000).contains(&source_rate)
            || !(8_000..=192_000).contains(&output_rate)
            || !(1..=32).contains(&channels)
            || source.is_empty()
            || source.len() as u64 > u64::from(source_rate) * MAX_CLIP_SECONDS
        {
            return Err(PlaybackFormatError);
        }
        Ok(Self {
            source,
            source_rate: u64::from(source_rate),
            output_rate: u64::from(output_rate),
            channels: usize::from(channels),
            next_tick: 0,
        })
    }

    /// Fill the output buffer and return the number of non-padding frames.
    pub(crate) fn fill<T: Copy>(&mut self, output: &mut [T], convert: impl Fn(f32) -> T) -> usize {
        output.fill(convert(0.0));
        let mut emitted = 0;
        for frame in output.chunks_exact_mut(self.channels) {
            let index = (self.next_tick / self.output_rate) as usize;
            let Some(left) = self.source.get(index) else {
                break;
            };
            let right = self.source.get(index + 1).unwrap_or(left);
            let fraction = (self.next_tick % self.output_rate) as f32 / self.output_rate as f32;
            let sample = f32::from(*left) * (1.0 - fraction) + f32::from(*right) * fraction;
            frame.fill(convert(sample / 32768.0));
            self.next_tick += self.source_rate;
            emitted += 1;
        }
        emitted
    }

    pub(crate) fn finished(&self) -> bool {
        self.next_tick / self.output_rate >= self.source.len() as u64
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stereo_render_preserves_order_across_callbacks_and_fills_silence() {
        let mut pcm = PcmPlayback::new(vec![0, 16384, -16384], 16000, 32000, 2).unwrap();
        let mut first = [f32::NAN; 6];
        assert_eq!(pcm.fill(&mut first, |value| value), 3);
        assert_eq!(first, [0.0, 0.0, 0.25, 0.25, 0.5, 0.5]);
        assert!(!pcm.finished());

        let mut second = [f32::NAN; 10];
        assert_eq!(pcm.fill(&mut second, |value| value), 3);
        assert_eq!(
            second,
            [0.0, 0.0, -0.5, -0.5, -0.5, -0.5, 0.0, 0.0, 0.0, 0.0]
        );
        assert!(pcm.finished());
    }
}
