pub mod activity;
pub mod duplex;
pub mod pcm;
pub mod playback;

#[cfg(all(windows, feature = "python"))]
mod mp3;

#[cfg(all(windows, feature = "wasapi"))]
pub mod wasapi;

#[cfg(all(windows, feature = "wasapi"))]
pub mod wasapi_output;

#[cfg(all(windows, feature = "python"))]
mod python;

#[cfg(all(windows, feature = "python"))]
mod world_playback;
