use std::sync::{Arc, mpsc};
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, SampleFormat, SizedSample, Stream, StreamConfig};
use thiserror::Error;

use crate::playback::{PcmPlayback, PlaybackCancel, PlaybackFormatError};

const POLL: Duration = Duration::from_millis(10);

#[derive(Debug, Error)]
pub enum PlaybackError {
    #[error("no default Windows output device")]
    NoDevice,
    #[error("default Windows output sample format is unsupported")]
    Unsupported,
    #[error("audio device stopped before playback completed")]
    Incomplete,
    #[error("audio device error: {0}")]
    Backend(#[from] cpal::Error),
    #[error(transparent)]
    Format(#[from] PlaybackFormatError),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PlaybackOutcome {
    Finished,
    Interrupted,
}

/// Play one bounded mono PCM clip on the default Windows device.
pub fn play_pcm16(
    source: Vec<i16>,
    source_rate: u32,
    cancel: Arc<PlaybackCancel>,
) -> Result<PlaybackOutcome, PlaybackError> {
    play_pcm16_until(source, source_rate, cancel, None, None)
}

pub(crate) fn play_pcm16_until(
    source: Vec<i16>,
    source_rate: u32,
    cancel: Arc<PlaybackCancel>,
    deadline: Option<Instant>,
    started: Option<mpsc::SyncSender<Instant>>,
) -> Result<PlaybackOutcome, PlaybackError> {
    if cancel.stopped() {
        return Ok(PlaybackOutcome::Interrupted);
    }
    if deadline.is_some_and(|deadline| Instant::now() >= deadline) {
        return Err(PlaybackError::Incomplete);
    }
    let device = cpal::default_host()
        .default_output_device()
        .ok_or(PlaybackError::NoDevice)?;
    let supported = device.default_output_config()?;
    let config = supported.config();
    let samples = source.len();
    let playback = PcmPlayback::new(source, source_rate, config.sample_rate, config.channels)?;
    let (signal, done) = mpsc::sync_channel(2);
    let stream = match supported.sample_format() {
        SampleFormat::F32 => {
            output_stream::<f32>(&device, config, playback, signal, &cancel, started)
        }
        SampleFormat::I16 => {
            output_stream::<i16>(&device, config, playback, signal, &cancel, started)
        }
        SampleFormat::I24 => {
            output_stream::<cpal::I24>(&device, config, playback, signal, &cancel, started)
        }
        SampleFormat::I32 => {
            output_stream::<i32>(&device, config, playback, signal, &cancel, started)
        }
        SampleFormat::U16 => {
            output_stream::<u16>(&device, config, playback, signal, &cancel, started)
        }
        _ => return Err(PlaybackError::Unsupported),
    }?;
    if cancel.stopped() {
        return Ok(PlaybackOutcome::Interrupted);
    }
    stream.play()?;
    let expected = Instant::now()
        + Duration::from_secs_f64(samples as f64 / f64::from(source_rate))
        + Duration::from_secs(4);
    let hard_deadline = deadline.map_or(expected, |limit| limit.min(expected));
    let outcome = wait_for_playback(&done, &cancel, hard_deadline);
    if matches!(outcome, Ok(PlaybackOutcome::Interrupted)) {
        // Dropping the stream stops output even if the device has already
        // disconnected and can no longer honor a pause request.
        let _ = stream.pause();
    }
    outcome
}

fn wait_for_playback(
    done: &mpsc::Receiver<Result<Instant, cpal::Error>>,
    cancel: &PlaybackCancel,
    hard_deadline: Instant,
) -> Result<PlaybackOutcome, PlaybackError> {
    let mut drain_until: Option<Instant> = None;
    loop {
        if cancel.stopped() {
            return Ok(PlaybackOutcome::Interrupted);
        }
        let now = Instant::now();
        let next = drain_until.map_or(hard_deadline, |drain| drain.min(hard_deadline));
        let wait = POLL.min(next.saturating_duration_since(now));
        let message = done.recv_timeout(wait);
        if cancel.stopped() {
            return Ok(PlaybackOutcome::Interrupted);
        }
        match message {
            Ok(Ok(drain)) => {
                if drain > hard_deadline {
                    return Err(PlaybackError::Incomplete);
                }
                drain_until = Some(drain);
            }
            Ok(Err(error)) => return Err(error.into()),
            Err(mpsc::RecvTimeoutError::Timeout) => {
                let now = Instant::now();
                if drain_until.is_some_and(|drain| now >= drain) {
                    return Ok(PlaybackOutcome::Finished);
                }
                if now >= hard_deadline {
                    return Err(PlaybackError::Incomplete);
                }
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => return Err(PlaybackError::Incomplete),
        }
    }
}

pub fn output_available() -> bool {
    let Some(config) = cpal::default_host()
        .default_output_device()
        .and_then(|device| device.default_output_config().ok())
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

fn output_stream<T>(
    device: &cpal::Device,
    config: StreamConfig,
    mut playback: PcmPlayback,
    signal: mpsc::SyncSender<Result<Instant, cpal::Error>>,
    cancel: &Arc<PlaybackCancel>,
    mut started: Option<mpsc::SyncSender<Instant>>,
) -> Result<Stream, cpal::Error>
where
    T: SizedSample + FromSample<f32>,
{
    let cancel = Arc::clone(cancel);
    let frames_per_second = f64::from(config.sample_rate);
    let output_signal = signal.clone();
    let mut reported = false;
    device.build_output_stream(
        config,
        move |data: &mut [T], info| {
            if cancel.stopped() || reported {
                data.fill(T::EQUILIBRIUM);
                return;
            }
            let emitted = playback.fill(data, T::from_sample);
            let finished = playback.finished();
            if finished || (emitted > 0 && started.is_some()) {
                let timestamp = info.timestamp();
                let buffered = timestamp.playback.duration_since(timestamp.callback);
                let play_at = Instant::now() + buffered;
                if let Some(started) = started.take() {
                    let _ = started.try_send(play_at);
                }
                if finished {
                    let last_frame = Duration::from_secs_f64(emitted as f64 / frames_per_second);
                    let _ = output_signal.try_send(Ok(play_at + last_frame));
                    reported = true;
                }
            }
        },
        move |error| {
            let _ = signal.try_send(Err(error));
        },
        Some(Duration::from_secs(2)),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fault_queued_after_last_buffer_still_reaches_the_caller() {
        let cancel = PlaybackCancel::default();
        let (send, done) = mpsc::sync_channel(2);
        let now = Instant::now();
        send.send(Ok(now)).unwrap();
        send.send(Err(cpal::Error::from(cpal::ErrorKind::DeviceNotAvailable)))
            .unwrap();
        assert!(matches!(
            wait_for_playback(&done, &cancel, now + POLL),
            Err(PlaybackError::Backend(_))
        ));
    }

    #[test]
    fn playback_respects_cancellation_and_the_configured_deadline() {
        let cancel = PlaybackCancel::default();
        let (send, done) = mpsc::sync_channel(2);
        let now = Instant::now();
        let deadline = now + POLL;
        send.send(Ok(deadline + POLL)).unwrap();
        assert!(matches!(
            wait_for_playback(&done, &cancel, deadline),
            Err(PlaybackError::Incomplete)
        ));

        send.send(Ok(now)).unwrap();
        assert_eq!(
            wait_for_playback(&done, &cancel, deadline).unwrap(),
            PlaybackOutcome::Finished
        );

        cancel.stop();
        send.send(Err(cpal::Error::from(cpal::ErrorKind::DeviceNotAvailable)))
            .unwrap();
        assert_eq!(
            wait_for_playback(&done, &cancel, deadline).unwrap(),
            PlaybackOutcome::Interrupted
        );
    }
}
