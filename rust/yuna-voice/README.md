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
Stopping STT cancels the active capture with the current wheel. The STT
engine discards pending activity and late transcription from that
listening turn. Older wheels still support the original capture functions.
Enabling the backend does not enable STT or start background listening.

## Playback and acoustic activity

The WASAPI PCM output API plays a bounded mono clip and accepts a
per-clip cancellation signal. The default probe plays silence, measures
completion and interruption, and leaves microphone input closed.

```powershell
cargo run --locked -p yuna-voice --features wasapi --example playback_probe
```

The library's acoustic gate emits activity edges for 16 kHz PCM.
Two loud 20 ms frames start activity and eight quiet frames end it.
This energy signal can also react to music or noise.

For Edge TTS, opt into native MP3 decoding and WASAPI playback using
`voice.tts.playback_backend: cpal`. Install a Windows wheel for this
crate first. The player limits input to 8 MiB and 120 seconds of
decoded audio, applies the existing playback timeout, and cancels
the active clip on stop. Other TTS providers keep their own players.
A device error during the final buffered frames is reported to the caller.

To drive the dedicated iFacialMocap mouth receiver for this player,
set `voice.tts.warudo_mouth_port` to the scene's IPv4 loopback port.
The player tracks the audio amplitude relative to WASAPI's estimated
playback time. A separate worker sends coalesced mouth frames and
resets the mouth when audio completes or is canceled. This requires a
mouth-only tracking scene so the packet's neutral channels cannot
compete with other face tracking. UDP send success confirms the local
transport only.

To start speaking before the text stream completes, enable
`voice.tts.streaming: true` with your existing TTS provider. The runtime
queues complete sentences to a single playback worker. Stream completion
flushes the last sentence and avoids reading the full reply a second time.
This option starts speech from streamed text, before final reply assembly.
## Input activity during an explicitly opened recording

On Windows, the CPAL microphone can interrupt current speech when a
recording opened by the existing listen action first detects acoustic
activity. Configure an RMS threshold between zero and one.

```yaml
voice:
  stt:
    enabled: true
  microphone:
    backend: cpal
    interrupt_threshold: 0.1
```

The bounded input callback detects the first activity edge in the
converted PCM. It wakes the capture caller, which publishes an input
activity event and lets TTS cancel its active clip and discard queued
sentences. Recording continues to the existing STT provider. The
threshold config applies only while capture is already open.
The synthetic stereo fixture detects onset after two 20 ms active frames.
The energy gate reacts to loud sounds. Headphones help prevent
playback from triggering it. Always-on capture and echo cancellation
are separate acceptance work.
