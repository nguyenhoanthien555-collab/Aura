//! Pure-Windows `winmm` PCM16 audio output (`waveOut*`) requiring zero external crates.
//! Supports instant barge-in cancellation via [`PlaybackCancel`] and `waveOutReset`.

use std::sync::Arc;
use std::time::{Duration, Instant};

use crate::playback::PlaybackCancel;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WinmmPlaybackOutcome {
    Finished,
    Interrupted,
}

#[cfg(windows)]
#[allow(unsafe_code)]
pub fn play_pcm16(
    samples: Vec<i16>,
    sample_rate: u32,
    cancel: Arc<PlaybackCancel>,
) -> Result<WinmmPlaybackOutcome, String> {
    if samples.is_empty() || sample_rate == 0 {
        return Ok(WinmmPlaybackOutcome::Finished);
    }
    if cancel.stopped() {
        return Ok(WinmmPlaybackOutcome::Interrupted);
    }

    const WAVE_MAPPER: u32 = u32::MAX;
    const WAVE_FORMAT_PCM: u16 = 1;
    const CALLBACK_NULL: u32 = 0;
    const WHDR_DONE: u32 = 0x0000_0001;

    #[repr(C)]
    struct WaveFormatEx {
        w_format_tag: u16,
        n_channels: u16,
        n_samples_per_sec: u32,
        n_avg_bytes_per_sec: u32,
        n_block_align: u16,
        w_bits_per_sample: u16,
        cb_size: u16,
    }

    #[repr(C)]
    struct WaveHdr {
        lp_data: *mut u8,
        dw_buffer_length: u32,
        dw_bytes_recorded: u32,
        dw_user: usize,
        dw_flags: u32,
        dw_loops: u32,
        lp_next: *mut WaveHdr,
        reserved: usize,
    }

    #[link(name = "winmm")]
    unsafe extern "system" {
        fn waveOutOpen(
            phwo: *mut isize,
            u_device_id: u32,
            pwfx: *const WaveFormatEx,
            dw_callback: usize,
            dw_instance: usize,
            fdw_open: u32,
        ) -> u32;
        fn waveOutPrepareHeader(hwo: isize, pwh: *mut WaveHdr, cbwh: u32) -> u32;
        fn waveOutWrite(hwo: isize, pwh: *mut WaveHdr, cbwh: u32) -> u32;
        fn waveOutReset(hwo: isize) -> u32;
        fn waveOutUnprepareHeader(hwo: isize, pwh: *mut WaveHdr, cbwh: u32) -> u32;
        fn waveOutClose(hwo: isize) -> u32;
    }

    // Convert samples into pinned contiguous little-endian PCM16 bytes.
    let mut bytes = Vec::with_capacity(samples.len() * 2);
    for s in samples {
        bytes.extend_from_slice(&s.to_le_bytes());
    }
    let byte_len = u32::try_from(bytes.len()).map_err(|_| "PCM clip exceeds u32 length".to_owned())?;
    let expected_ms = ((bytes.len() as u64 / 2) * 1000) / u64::from(sample_rate);
    let hard_deadline = Instant::now() + Duration::from_millis(expected_ms.saturating_add(4_000));

    let wfx = WaveFormatEx {
        w_format_tag: WAVE_FORMAT_PCM,
        n_channels: 1,
        n_samples_per_sec: sample_rate,
        n_avg_bytes_per_sec: sample_rate.saturating_mul(2),
        n_block_align: 2,
        w_bits_per_sample: 16,
        cb_size: 0,
    };

    // SAFETY: `bytes` and `hdr` remain pinned on the stack/heap for the entire synchronous
    // waveOut lifecycle, and `waveOutReset` + `waveOutUnprepareHeader` + `waveOutClose` always run.
    unsafe {
        let mut hwo: isize = 0;
        let open_rc = waveOutOpen(&mut hwo, WAVE_MAPPER, &wfx, 0, 0, CALLBACK_NULL);
        if open_rc != 0 || hwo == 0 {
            return Err(format!("waveOutOpen failed with code {open_rc}"));
        }

        let mut hdr = WaveHdr {
            lp_data: bytes.as_mut_ptr(),
            dw_buffer_length: byte_len,
            dw_bytes_recorded: 0,
            dw_user: 0,
            dw_flags: 0,
            dw_loops: 0,
            lp_next: std::ptr::null_mut(),
            reserved: 0,
        };
        let hdr_size = std::mem::size_of::<WaveHdr>() as u32;

        let prep_rc = waveOutPrepareHeader(hwo, &mut hdr, hdr_size);
        if prep_rc != 0 {
            let _ = waveOutClose(hwo);
            return Err(format!("waveOutPrepareHeader failed with code {prep_rc}"));
        }

        let write_rc = waveOutWrite(hwo, &mut hdr, hdr_size);
        if write_rc != 0 {
            let _ = waveOutUnprepareHeader(hwo, &mut hdr, hdr_size);
            let _ = waveOutClose(hwo);
            return Err(format!("waveOutWrite failed with code {write_rc}"));
        }

        let mut interrupted = false;
        loop {
            let flags = std::ptr::read_volatile(&hdr.dw_flags);
            if (flags & WHDR_DONE) != 0 {
                break;
            }
            if cancel.stopped() {
                interrupted = true;
                let _ = waveOutReset(hwo);
                break;
            }
            if Instant::now() >= hard_deadline {
                let _ = waveOutReset(hwo);
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }

        let _ = waveOutUnprepareHeader(hwo, &mut hdr, hdr_size);
        let _ = waveOutClose(hwo);

        if interrupted {
            Ok(WinmmPlaybackOutcome::Interrupted)
        } else {
            Ok(WinmmPlaybackOutcome::Finished)
        }
    }
}

#[cfg(not(windows))]
pub fn play_pcm16(
    _samples: Vec<i16>,
    _sample_rate: u32,
    cancel: Arc<PlaybackCancel>,
) -> Result<WinmmPlaybackOutcome, String> {
    if cancel.stopped() {
        Ok(WinmmPlaybackOutcome::Interrupted)
    } else {
        Ok(WinmmPlaybackOutcome::Finished)
    }
}
