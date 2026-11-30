use std::sync::mpsc;
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, SampleFormat, SizedSample, Stream, StreamConfig};
use thiserror::Error;

use crate::activity::VoiceActivity;
use crate::pcm::{MAX_CAPTURE_SECONDS, PcmError, WHISPER_SAMPLE_RATE, WhisperPcm};

#[derive(Debug, Error)]
pub enum CaptureError {
    #[error("no default Windows input device")]
    NoDevice,
    #[error("default Windows input sample format is unsupported")]
    Unsupported,
    #[error("invalid microphone capture duration")]
    InvalidDuration,
    #[error("invalid microphone activity threshold")]
    InvalidThreshold,
    #[error("audio device stopped before capture completed")]
    Incomplete,
    #[error("audio device error: {0}")]
    Backend(#[from] cpal::Error),
    #[error(transparent)]
    Pcm(#[from] PcmError),
}

#[derive(Debug)]
pub struct DeviceFormat {
    pub sample_rate: u32,
    pub channels: u16,
    pub sample_format: SampleFormat,
}

pub fn default_audio_formats() -> (Option<DeviceFormat>, Option<DeviceFormat>) {
    let host = cpal::default_host();
    let input = host
        .default_input_device()
        .and_then(|device| device.default_input_config().ok())
        .map(device_format);
    let output = host
        .default_output_device()
        .and_then(|device| device.default_output_config().ok())
        .map(device_format);
    (input, output)
}

pub fn input_available() -> bool {
    let Some(config) = cpal::default_host()
        .default_input_device()
        .and_then(|device| device.default_input_config().ok())
    else {
        return false;
    };
    matches!(
        config.sample_format(),
        SampleFormat::F32
            | SampleFormat::I16
            | SampleFormat::I24
            | SampleFormat::I32
            | SampleFormat::U16
    ) && (8_000..=192_000).contains(&config.sample_rate())
        && (1..=32).contains(&config.channels())
}

fn device_format(config: cpal::SupportedStreamConfig) -> DeviceFormat {
    DeviceFormat {
        sample_rate: config.sample_rate(),
        channels: config.channels(),
        sample_format: config.sample_format(),
    }
}

/// Capture one explicitly requested clip on the default input. Processing
/// inside the callback is bounded and the callback owns its PCM buffer.
pub fn capture_default(duration: Duration) -> Result<Vec<i16>, CaptureError> {
    capture(duration, None, |_| {})
}

/// Notify the calling thread on the first activity edge while the clip records.
pub fn capture_on_activity(
    duration: Duration,
    threshold: f32,
    on_activity: impl FnMut(u64),
) -> Result<Vec<i16>, CaptureError> {
    let activity = VoiceActivity::new(threshold).ok_or(CaptureError::InvalidThreshold)?;
    capture(duration, Some(activity), on_activity)
}

enum CaptureSignal {
    Activity(u64),
    Done(Result<Vec<i16>, CaptureError>),
}

fn capture(
    duration: Duration,
    activity: Option<VoiceActivity>,
    mut on_activity: impl FnMut(u64),
) -> Result<Vec<i16>, CaptureError> {
    let output_frames =
        usize::try_from(duration.as_nanos() * u128::from(WHISPER_SAMPLE_RATE) / 1_000_000_000)
            .map_err(|_| CaptureError::InvalidDuration)?;
    if !(1..=(WHISPER_SAMPLE_RATE * MAX_CAPTURE_SECONDS) as usize).contains(&output_frames) {
        return Err(CaptureError::InvalidDuration);
    }
    let device = cpal::default_host()
        .default_input_device()
        .ok_or(CaptureError::NoDevice)?;
    let supported = device.default_input_config()?;
    let config = supported.config();
    let capture = InputCapture {
        pcm: WhisperPcm::new(config.sample_rate, config.channels, output_frames)?,
        activity,
    };
    let (signal, ready) = mpsc::sync_channel(2);
    let stream = match supported.sample_format() {
        SampleFormat::F32 => input_stream::<f32>(&device, config, capture, signal),
        SampleFormat::I16 => input_stream::<i16>(&device, config, capture, signal),
        SampleFormat::I24 => input_stream::<cpal::I24>(&device, config, capture, signal),
        SampleFormat::I32 => input_stream::<i32>(&device, config, capture, signal),
        SampleFormat::U16 => input_stream::<u16>(&device, config, capture, signal),
        _ => return Err(CaptureError::Unsupported),
    }?;
    stream.play()?;
    let deadline = Instant::now() + duration + Duration::from_secs(2);
    loop {
        match ready.recv_timeout(deadline.saturating_duration_since(Instant::now())) {
            Ok(CaptureSignal::Activity(offset)) => on_activity(offset),
            Ok(CaptureSignal::Done(result)) => return result,
            Err(_) => return Err(CaptureError::Incomplete),
        }
    }
}

struct InputCapture {
    pcm: WhisperPcm,
    activity: Option<VoiceActivity>,
}

impl InputCapture {
    fn push<T: Copy>(
        &mut self,
        data: &[T],
        convert: impl Fn(T) -> f32,
        mut notify: impl FnMut(u64),
    ) -> Result<(), PcmError> {
        let previous = self.pcm.samples().len();
        self.pcm.push(data, convert)?;
        if let Some(activity) = &mut self.activity {
            let mut start = None;
            activity.push(&self.pcm.samples()[previous..], |edge| {
                if edge.active && start.is_none() {
                    start = Some(edge.sample_offset);
                }
            });
            if let Some(offset) = start {
                self.activity = None;
                notify(offset);
            }
        }
        Ok(())
    }
}

fn input_stream<T>(
    device: &cpal::Device,
    config: StreamConfig,
    input: InputCapture,
    signal: mpsc::SyncSender<CaptureSignal>,
) -> Result<Stream, cpal::Error>
where
    T: SizedSample,
    f32: FromSample<T>,
{
    let mut capture = Some(input);
    let data_signal = signal.clone();
    device.build_input_stream(
        config,
        move |data: &[T], _| {
            let Some(input) = capture.as_mut() else {
                return;
            };
            let result = input.push(
                data,
                |sample| sample.to_sample::<f32>(),
                |offset| {
                    let _ = data_signal.try_send(CaptureSignal::Activity(offset));
                },
            );
            if result.is_err() || input.pcm.is_full() {
                let input = capture.take().expect("capture still owns its PCM buffer");
                let result = result
                    .map(|()| input.pcm.into_samples())
                    .map_err(Into::into);
                let _ = data_signal.try_send(CaptureSignal::Done(result));
            }
        },
        move |error| {
            let _ = signal.try_send(CaptureSignal::Done(Err(error.into())));
        },
        Some(Duration::from_secs(2)),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fragmented_stereo_capture_delivers_activity_once_before_pcm_completion() {
        let mut input = InputCapture {
            pcm: WhisperPcm::new(48_000, 2, 16_000).unwrap(),
            activity: VoiceActivity::new(0.1),
        };
        let mut starts = Vec::new();
        let quiet = [0.0f32; 1920];
        let signal: Vec<_> = (0..480)
            .flat_map(|sample| [if sample % 24 < 12 { 0.4 } else { -0.4 }; 2])
            .collect();
        input
            .push(&quiet, |sample| sample, |offset| starts.push(offset))
            .unwrap();
        for _ in 0..4 {
            input
                .push(&signal, |sample| sample, |offset| starts.push(offset))
                .unwrap();
        }
        assert_eq!(starts, [960]);
        assert!(!input.pcm.is_full());
        assert!(input.activity.is_none());
        for _ in 0..120 {
            input
                .push(&signal, |sample| sample, |offset| starts.push(offset))
                .unwrap();
        }
        assert_eq!(starts, [960]);
        assert_eq!(input.pcm.into_samples().len(), 16_000);
    }
}
