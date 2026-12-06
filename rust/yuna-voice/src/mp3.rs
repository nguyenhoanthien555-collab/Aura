use std::fs::File;
use std::io::ErrorKind;
use std::path::Path;
use std::time::Instant;

use symphonia::core::audio::SampleBuffer;
use symphonia::core::codecs::DecoderOptions;
use symphonia::core::errors::Error as DecodeError;
use symphonia::core::formats::FormatOptions;
use symphonia::core::io::{MediaSourceStream, MediaSourceStreamOptions};
use symphonia::core::meta::MetadataOptions;
use symphonia::core::probe::Hint;
use thiserror::Error;

use crate::playback::PlaybackCancel;

const MAX_FILE_BYTES: u64 = 8 * 1024 * 1024;
const MAX_CLIP_SECONDS: usize = 120;

#[derive(Debug, Error)]
pub enum Mp3Error {
    #[error("unable to open MP3 clip")]
    File(#[from] std::io::Error),
    #[error("unsupported or empty MP3 clip")]
    Format,
    #[error("MP3 clip exceeds playback limits")]
    Limit,
    #[error("unable to decode MP3 clip")]
    Decode(#[from] DecodeError),
}

pub(crate) fn decode(
    path: &Path,
    deadline: Instant,
    cancel: &PlaybackCancel,
) -> Result<Option<(u32, Vec<i16>)>, Mp3Error> {
    if cancel.stopped() {
        return Ok(None);
    }
    let file = File::open(path)?;
    let metadata = file.metadata()?;
    if !metadata.is_file() || metadata.len() > MAX_FILE_BYTES {
        return Err(Mp3Error::Limit);
    }
    let source = MediaSourceStream::new(Box::new(file), MediaSourceStreamOptions::default());
    let mut hint = Hint::new();
    hint.with_extension("mp3");
    let mut format = symphonia::default::get_probe()
        .format(
            &hint,
            source,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        )?
        .format;
    let track = format.default_track().ok_or(Mp3Error::Format)?;
    let track_id = track.id;
    let mut decoder =
        symphonia::default::get_codecs().make(&track.codec_params, &DecoderOptions::default())?;
    let mut pcm = Vec::new();
    let mut sample_rate = 0;
    let mut buffer = None::<SampleBuffer<i16>>;
    let mut buffer_format = None;
    while !cancel.stopped() {
        if Instant::now() >= deadline {
            return Err(Mp3Error::Limit);
        }
        let packet = match format.next_packet() {
            Ok(packet) => packet,
            Err(DecodeError::IoError(error)) if error.kind() == ErrorKind::UnexpectedEof => break,
            Err(error) => return Err(error.into()),
        };
        if packet.track_id() != track_id {
            continue;
        }
        let data = decoder.decode(&packet)?;
        let spec = *data.spec();
        let channels = spec.channels.count();
        if !(8_000..=192_000).contains(&spec.rate)
            || !(1..=2).contains(&channels)
            || (sample_rate != 0 && sample_rate != spec.rate)
        {
            return Err(Mp3Error::Format);
        }
        sample_rate = spec.rate;
        if pcm.len() + data.frames() > sample_rate as usize * MAX_CLIP_SECONDS {
            return Err(Mp3Error::Limit);
        }
        let format = (data.capacity(), spec);
        if buffer_format != Some(format) {
            buffer_format = Some(format);
            buffer = Some(SampleBuffer::new(data.capacity() as u64, spec));
        }
        let samples = buffer
            .as_mut()
            .expect("the decoded packet has a sample buffer");
        samples.copy_interleaved_ref(data);
        pcm.extend(samples.samples().chunks_exact(channels).map(|frame| {
            let sum: i32 = frame.iter().copied().map(i32::from).sum();
            (sum / channels as i32) as i16
        }));
    }
    if cancel.stopped() {
        return Ok(None);
    }
    if pcm.is_empty() {
        return Err(Mp3Error::Format);
    }
    Ok(Some((sample_rate, pcm)))
}
