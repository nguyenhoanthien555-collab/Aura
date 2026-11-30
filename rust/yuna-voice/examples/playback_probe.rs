#[cfg(all(windows, feature = "wasapi"))]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    use std::sync::Arc;
    use std::thread;
    use std::time::{Duration, Instant};

    use yuna_voice::playback::PlaybackCancel;
    use yuna_voice::wasapi_output::{PlaybackOutcome, play_pcm16};

    let started = Instant::now();
    let complete = play_pcm16(vec![0; 1_600], 16_000, Arc::new(PlaybackCancel::default()))?;
    let complete_ms = started.elapsed().as_secs_f64() * 1000.0;
    assert_eq!(complete, PlaybackOutcome::Finished);

    let cancel = Arc::new(PlaybackCancel::default());
    let interrupt = Arc::clone(&cancel);
    let started = Instant::now();
    let playback = thread::spawn(move || play_pcm16(vec![0; 32_000], 16_000, cancel));
    thread::sleep(Duration::from_millis(300));
    let requested = Instant::now();
    interrupt.stop();
    let interrupted = playback.join().expect("playback worker panicked")?;
    let cancel_ms = requested.elapsed().as_secs_f64() * 1000.0;
    assert_eq!(interrupted, PlaybackOutcome::Interrupted);
    println!(
        "{{\"complete_ms\":{complete_ms:.2},\"interrupted_total_ms\":{:.2},\"return_after_cancel_ms\":{cancel_ms:.2}}}",
        started.elapsed().as_secs_f64() * 1000.0,
    );
    Ok(())
}

#[cfg(not(all(windows, feature = "wasapi")))]
fn main() {
    eprintln!("The playback probe requires Windows and --features wasapi");
    std::process::exit(2);
}
