use thiserror::Error;

pub const WHISPER_SAMPLE_RATE: u32 = 16_000;
pub const MAX_CAPTURE_SECONDS: u32 = 30;

#[derive(Debug, Error)]
pub enum PcmError {
    #[error("invalid capture format or output frame limit")]
    InvalidFormat,
    #[error("interleaved PCM callback ended with a partial frame")]
    PartialFrame,
}

/// Bounded converter to mono signed 16-bit samples. It averages input
/// frames over each output sample period and carries the integration
/// state across callbacks, using integer clock ticks to avoid drift.
pub struct WhisperPcm {
    channels: usize,
    source_rate: u32,
    remaining: u32,
    integrated: f64,
    limit: usize,
    samples: Vec<i16>,
}

impl WhisperPcm {
    pub fn new(source_rate: u32, channels: u16, max_frames: usize) -> Result<Self, PcmError> {
        if !(8_000..=192_000).contains(&source_rate)
            || !(1..=32).contains(&channels)
            || !(1..=(WHISPER_SAMPLE_RATE * MAX_CAPTURE_SECONDS) as usize).contains(&max_frames)
        {
            return Err(PcmError::InvalidFormat);
        }
        Ok(Self {
            channels: usize::from(channels),
            source_rate,
            remaining: source_rate,
            integrated: 0.0,
            limit: max_frames,
            samples: Vec::with_capacity(max_frames),
        })
    }

    pub fn push<T: Copy>(
        &mut self,
        interleaved: &[T],
        to_float: impl Fn(T) -> f32,
    ) -> Result<(), PcmError> {
        if !interleaved.len().is_multiple_of(self.channels) {
            return Err(PcmError::PartialFrame);
        }
        for frame in interleaved.chunks_exact(self.channels) {
            if self.is_full() {
                break;
            }
            let mono = frame
                .iter()
                .copied()
                .map(&to_float)
                .map(|sample| {
                    if sample.is_finite() {
                        f64::from(sample.clamp(-1.0, 1.0))
                    } else {
                        0.0
                    }
                })
                .sum::<f64>()
                / self.channels as f64;
            let mut available = WHISPER_SAMPLE_RATE;
            while available > 0 && !self.is_full() {
                let width = available.min(self.remaining);
                self.integrated += mono * f64::from(width);
                self.remaining -= width;
                available -= width;
                if self.remaining == 0 {
                    let average = self.integrated / f64::from(self.source_rate);
                    self.samples.push((average * 32768.0).round() as i16);
                    self.remaining = self.source_rate;
                    self.integrated = 0.0;
                }
            }
        }
        Ok(())
    }

    pub fn is_full(&self) -> bool {
        self.samples.len() == self.limit
    }

    #[cfg(all(windows, feature = "wasapi"))]
    pub(crate) fn samples(&self) -> &[i16] {
        &self.samples
    }

    pub fn into_samples(self) -> Vec<i16> {
        self.samples
    }
}

pub fn pcm16_le(samples: &[i16]) -> Vec<u8> {
    samples
        .iter()
        .flat_map(|sample| sample.to_le_bytes())
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packed_pcm_matches_whisper_little_endian_contract() {
        let mut pcm = WhisperPcm::new(16_000, 1, 6).unwrap();
        let samples = [i16::MIN, -300, 0, 1000, i16::MAX, 4];
        pcm.push(&samples, |sample| f32::from(sample) / 32768.0)
            .unwrap();
        let result = pcm.into_samples();
        assert_eq!(result, samples);
        assert_eq!(pcm16_le(&result)[..4], [0x00, 0x80, 0xd4, 0xfe]);
    }

    #[test]
    fn downmix_and_resample_are_chunk_independent_at_44100() {
        let frames: Vec<f32> = (0..44_100)
            .flat_map(|index| {
                let sample = (index as f32 * 0.1).sin() * 0.5;
                [sample, sample + 0.25]
            })
            .collect();
        let mut all = WhisperPcm::new(44_100, 2, 16_000).unwrap();
        all.push(&frames, |sample| sample).unwrap();
        let mut fragmented = WhisperPcm::new(44_100, 2, 16_000).unwrap();
        for buffer in frames.chunks(882) {
            fragmented.push(buffer, |sample| sample).unwrap();
        }
        assert!(fragmented.is_full());
        assert_eq!(all.into_samples(), fragmented.into_samples());
    }

    #[test]
    fn handles_partial_frames_upsampling_nonfinite_and_bounded_output() {
        let mut pcm = WhisperPcm::new(8_000, 2, 3).unwrap();
        assert!(matches!(
            pcm.push(&[0.2], |sample| sample),
            Err(PcmError::PartialFrame)
        ));
        pcm.push(&[1.0, 1.0, f32::NAN, f32::INFINITY, -1.0, -1.0], |sample| {
            sample
        })
        .unwrap();
        assert!(pcm.is_full());
        assert_eq!(pcm.into_samples(), [i16::MAX, i16::MAX, 0]);
        assert!(WhisperPcm::new(0, 1, 4).is_err());
        assert!(WhisperPcm::new(48_000, 1, usize::MAX).is_err());
    }

    #[test]
    #[ignore = "manual release benchmark for synthetic audio conversion"]
    fn benchmark_stereo_capture_conversion() {
        use std::time::Instant;

        let source: Vec<f32> = (0..48_000)
            .flat_map(|index| {
                let value = (index as f32 * 0.03).sin() * 0.25;
                [value, -value * 0.5]
            })
            .collect();
        let mut samples = Vec::new();
        for iteration in 0..110 {
            let start = Instant::now();
            let mut pcm = WhisperPcm::new(48_000, 2, 16_000).unwrap();
            for block in source.chunks(960) {
                pcm.push(block, |value| value).unwrap();
            }
            let audio = pcm16_le(&pcm.into_samples());
            assert_eq!(audio.len(), 32_000);
            if iteration >= 10 {
                samples.push(start.elapsed().as_secs_f64() * 1000.0);
            }
            std::hint::black_box(audio);
        }
        samples.sort_by(f64::total_cmp);
        println!(
            "{{\"samples\":{},\"p95_ms\":{:.3},\"median_ms\":{:.3}}}",
            samples.len(),
            samples[94],
            (samples[49] + samples[50]) / 2.0,
        );
    }
}
