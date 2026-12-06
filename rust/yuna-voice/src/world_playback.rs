use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, mpsc};
use std::thread;
use std::time::{Duration, Instant};

use yuna_world::warudo::{FRAME_INTERVAL, WarudoMouth};

use crate::playback::PlaybackCancel;
use crate::wasapi_output::{PlaybackError, PlaybackOutcome, play_pcm16_until};

pub(crate) fn play(
    source: Vec<i16>,
    rate: u32,
    cancel: Arc<PlaybackCancel>,
    deadline: Instant,
    mouth_port: Option<u16>,
) -> Result<PlaybackOutcome, PlaybackError> {
    let adapter = mouth_port.and_then(|port| WarudoMouth::connect(port).ok());
    let Some(adapter) = adapter else {
        return play_pcm16_until(source, rate, cancel, Some(deadline), None);
    };
    let envelope = envelope(&source, rate);
    let (notify, ready) = mpsc::sync_channel(1);
    let finished = AtomicBool::new(false);
    thread::scope(|scope| {
        let envelope = &envelope;
        let playing = &finished;
        let cancellation = &cancel;
        let worker = thread::Builder::new()
            .name("yuna-warudo-mouth".into())
            .spawn_scoped(scope, move || {
                if let Ok(origin) = ready.recv() {
                    animate(adapter, envelope, origin, playing, cancellation);
                }
            });
        let notify = worker.is_ok().then_some(notify);
        let result = play_pcm16_until(source, rate, Arc::clone(&cancel), Some(deadline), notify);
        finished.store(true, Ordering::Release);
        result
    })
}

fn envelope(source: &[i16], rate: u32) -> Vec<f64> {
    let rate = rate as usize;
    let windows = (source.len() * 50).div_ceil(rate);
    (0..windows)
        .map(|index| {
            let start = index * rate / 50;
            let end = ((index + 1) * rate / 50).min(source.len());
            let block = &source[start..end];
            let sum: f64 = block
                .iter()
                .map(|sample| (f64::from(*sample) / 32768.0).powi(2))
                .sum();
            (2.5 * (sum / block.len() as f64).sqrt()).clamp(0.0, 0.9)
        })
        .collect()
}

fn animate(
    mut adapter: WarudoMouth,
    levels: &[f64],
    origin: Instant,
    finished: &AtomicBool,
    cancel: &PlaybackCancel,
) {
    let turn = adapter.begin();
    while !finished.load(Ordering::Acquire) && !cancel.stopped() {
        let now = Instant::now();
        if let Some(elapsed) = now.checked_duration_since(origin) {
            let sequence = (elapsed.as_millis() / FRAME_INTERVAL.as_millis()) as u64;
            let Some(amount) = levels.get(sequence as usize).copied() else {
                break;
            };
            let _ = adapter.submit(turn, sequence, amount);
        }
        let _ = adapter.tick(now);
        thread::sleep(Duration::from_millis(5));
    }
    adapter.end(turn);
    if matches!(adapter.tick(Instant::now()), Ok(false)) {
        thread::sleep(FRAME_INTERVAL);
        let _ = adapter.tick(Instant::now());
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::{Ipv4Addr, UdpSocket};

    #[test]
    fn envelope_keeps_twenty_ms_windows_at_fractional_rates() {
        let levels = envelope(&[8000; 11_025], 11_025);
        assert_eq!(levels.len(), 50);
        assert!(levels.iter().all(|level| *level > 0.60 && *level < 0.62));
    }

    #[test]
    fn scheduled_levels_start_at_audio_origin_and_end_on_cancel() {
        let receiver = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        receiver
            .set_read_timeout(Some(Duration::from_secs(1)))
            .unwrap();
        let adapter = WarudoMouth::connect(receiver.local_addr().unwrap().port()).unwrap();
        let cancel = PlaybackCancel::default();
        let finished = AtomicBool::new(false);
        let origin = Instant::now() + Duration::from_millis(80);
        let levels = envelope(&[12000; 16_000], 16_000);
        let mut data = [0_u8; 2048];

        thread::scope(|scope| {
            scope.spawn(|| animate(adapter, &levels, origin, &finished, &cancel));
            let first_len = receiver.recv(&mut data).unwrap();
            assert!(
                std::str::from_utf8(&data[..first_len])
                    .unwrap()
                    .contains("jawOpen-0|")
            );
            let open_len = receiver.recv(&mut data).unwrap();
            assert!(Instant::now() >= origin);
            assert!(
                std::str::from_utf8(&data[..open_len])
                    .unwrap()
                    .contains("jawOpen-90|")
            );
            cancel.stop();
            let closed_len = receiver.recv(&mut data).unwrap();
            assert!(
                std::str::from_utf8(&data[..closed_len])
                    .unwrap()
                    .contains("jawOpen-0|")
            );
        });
    }
}
