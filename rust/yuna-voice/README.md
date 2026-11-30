# Rust voice capture preview

The capture core converts callback audio to the current Whisper input
contract: mono 16 kHz little-endian signed PCM16. It preallocates up
to 30 seconds of output, mixes channels, averages input samples over
each output sample period and retains resampler state between
callbacks. It reports incomplete and disconnected captures as errors.

The optional Windows CPAL backend queries the default WASAPI input
and output formats. Device discovery does not open an audio stream.
`capture_default` starts the input only for an explicit caller request.
The current Whisper and TTS providers remain independent of this crate.

```powershell
cargo run --locked -p yuna-voice --features wasapi --example audio_probe
cargo test --locked -p yuna-voice
cargo test --locked --release -p yuna-voice benchmark_stereo_capture_conversion -- --ignored --nocapture
```

The benchmark converts one second of synthetic 48 kHz stereo audio and
serializes the result to PCM16. It measures CPU conversion and excludes
microphone capture, transcription, TTS and playback.

## Use with the existing STT engine

Install the Windows Maturin wheel for `yuna-voice`. Select the backend
under the existing voice settings.

```yaml
voice:
  microphone:
    backend: cpal
```

The backend applies to the default input with a 16 kHz mono PCM target.
If the wheel or default device is unavailable at startup, Yuna uses its
existing microphone selection. A failed native recording returns an
empty audio chunk so the same turn does not reopen another microphone.
Enabling the backend does not enable STT or start background listening.
