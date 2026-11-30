use std::sync::mpsc;
use std::time::Duration;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, SampleFormat, SizedSample, Stream, StreamConfig};
use thiserror::Error;

use crate::pcm::{MAX_CAPTURE_SECONDS, PcmError, WHISPER_SAMPLE_RATE, WhisperPcm};

#[derive(Debug, Error)]
pub enum CaptureError {
    #[error("no default Windows input device")]
    NoDevice,
    #[error("default Windows input sample format is unsupported")]
    Unsupported,
    #[error("invalid microphone capture duration")]
    InvalidDuration,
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
    let pcm = WhisperPcm::new(config.sample_rate, config.channels, output_frames)?;
    let (signal, ready) = mpsc::sync_channel(1);
    let stream = match supported.sample_format() {
        SampleFormat::F32 => input_stream::<f32>(&device, config, pcm, signal),
        SampleFormat::I16 => input_stream::<i16>(&device, config, pcm, signal),
        SampleFormat::I24 => input_stream::<cpal::I24>(&device, config, pcm, signal),
        SampleFormat::I32 => input_stream::<i32>(&device, config, pcm, signal),
        SampleFormat::U16 => input_stream::<u16>(&device, config, pcm, signal),
        _ => return Err(CaptureError::Unsupported),
    }?;
    stream.play()?;
    let result = ready.recv_timeout(duration.saturating_add(Duration::from_secs(2)));
    drop(stream);
    result.map_err(|_| CaptureError::Incomplete)?
}

fn input_stream<T>(
    device: &cpal::Device,
    config: StreamConfig,
    pcm: WhisperPcm,
    signal: mpsc::SyncSender<Result<Vec<i16>, CaptureError>>,
) -> Result<Stream, cpal::Error>
where
    T: SizedSample,
    f32: FromSample<T>,
{
    let mut capture = Some(pcm);
    let data_signal = signal.clone();
    device.build_input_stream(
        config,
        move |data: &[T], _| {
            let Some(pcm) = capture.as_mut() else {
                return;
            };
            let result = pcm.push(data, |sample| sample.to_sample::<f32>());
            if result.is_err() || pcm.is_full() {
                let pcm = capture.take().expect("capture still owns its PCM buffer");
                let _ =
                    data_signal.try_send(result.map(|()| pcm.into_samples()).map_err(Into::into));
            }
        },
        move |error| {
            let _ = signal.try_send(Err(error.into()));
        },
        Some(Duration::from_secs(2)),
    )
}
