"""Verify the optional capture adapter and installed wheel without opening input."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from voice.factory import create_microphone, create_tts_provider
from voice.stt.microphone import CpalMicrophone, SystemMicrophone
from voice.tts.audio import CpalAudioPlayer, NullAudioPlayer, SystemAudioPlayer, create_audio_player
from events.bus import EventBus
from events.types import (
    InputActivityStartedEvent, ListeningEvent, ResponseEvent, StreamChunkEvent,
    StreamFinishedEvent, StreamStartedEvent, TranscriptEvent,
)
from launcher.services import _build_stt
from voice.stt.engine import SpeechToTextEngine
from voice.tts.engine import TTSEngine


def test_cpal_adapter_preserves_whisper_pcm_contract(monkeypatch):
    capture = Mock(return_value=b"\x24\x13\x00\x80")
    native = SimpleNamespace(input_available=lambda: True, capture_pcm16=capture)
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    microphone = create_microphone({"backend": "cpal"})

    assert isinstance(microphone, CpalMicrophone)
    capture.assert_not_called()
    audio = microphone.record(0.25)
    capture.assert_called_once_with(0.25)
    assert audio.data == b"\x24\x13\x00\x80"
    assert (audio.sample_rate, audio.channels, audio.sample_width) == (16000, 1, 2)

    capture.side_effect = RuntimeError("fixture device disconnect")
    assert microphone.record(0.25).is_empty()


@pytest.mark.parametrize(
    "options,native",
    [
        ({}, None),
        ({"backend": "cpal"}, None),
        ({"backend": "cpal"}, SimpleNamespace(input_available=lambda: False)),
        ({"backend": "cpal", "device": "chosen"}, SimpleNamespace(input_available=lambda: True)),
        ({"backend": "cpal", "sample_rate": 48000}, SimpleNamespace(input_available=lambda: True)),
    ],
)
def test_cpal_fallback_preserves_existing_device_selection(monkeypatch, options, native):
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    monkeypatch.setattr(SystemMicrophone, "is_available", lambda self: True)
    microphone = create_microphone(options)
    assert isinstance(microphone, SystemMicrophone)
    assert microphone.device == options.get("device")
    assert microphone.sample_rate == options.get("sample_rate", 16000)


def require_native():
    if os.environ.get("YUNA_NATIVE_MODE") == "native":
        import yuna_voice_rs as native
        return native
    return pytest.importorskip("yuna_voice_rs")


def test_installed_windows_wheel_rejects_invalid_durations_before_capture():
    native = require_native()
    assert isinstance(native.input_available(), bool)
    for seconds in [-1.0, 0.0, 30.1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            native.capture_pcm16(seconds)
    callback = Mock()
    for threshold in [0.0, -0.1, 1.1, float("nan")]:
        with pytest.raises(ValueError):
            native.capture_pcm16_on_activity(0.1, threshold, callback)
    callback.assert_not_called()


def test_explicit_capture_stops_active_stream_before_transcription(monkeypatch):
    bus = EventBus()
    seen = []
    bus.subscribe_all(seen.append)
    played = []
    playing = Event()
    stopped = Event()
    next_reply = Event()

    def speak(text):
        played.append(text)
        if text.startswith("First"):
            playing.set()
            stopped.wait(2)
        else:
            next_reply.set()

    tts = TTSEngine(SimpleNamespace(speak=speak, cancel=stopped.set), bus, streaming=True)
    tts.attach(bus)

    def capture(seconds, threshold, callback):
        assert (seconds, threshold) == (0.25, 0.1)
        assert playing.is_set() and not stopped.is_set()
        callback(960)
        assert stopped.is_set()
        return b"\x24\x13\x00\x80"

    def transcribe(audio):
        assert stopped.is_set()
        assert audio.data == b"\x24\x13\x00\x80"
        return "Wait, Yuna"

    native = SimpleNamespace(
        input_available=lambda: True, capture_pcm16=Mock(),
        capture_pcm16_on_activity=Mock(side_effect=capture),
    )
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    monkeypatch.setattr("voice.factory.create_stt_provider", lambda *_: SimpleNamespace(transcribe=transcribe))
    stt = _build_stt({"voice": {
        "stt": {"enabled": True, "record_seconds": 0.25},
        "microphone": {"backend": "cpal", "interrupt_threshold": 0.1},
    }}, bus)
    native.capture_pcm16_on_activity.assert_not_called()

    try:
        bus.publish(StreamStartedEvent(stream_id="old"))
        bus.publish(StreamChunkEvent(text="First sentence was ready for playback. ", stream_id="old"))
        assert playing.wait(2)
        bus.publish(StreamChunkEvent(text="This queued sentence must be abandoned. ", stream_id="old"))
        assert stt.listen_once() == "Wait, Yuna"
        bus.publish(StreamChunkEvent(text="This late sentence must also be abandoned. ", stream_id="old"))
        bus.publish(StreamFinishedEvent(stream_id="old"))
        bus.publish(ResponseEvent(text="This new reply can play."))
        assert next_reply.wait(2)
        assert played == ["First sentence was ready for playback.", "This new reply can play."]
        capture_events = [event for event in seen if isinstance(event, (ListeningEvent, InputActivityStartedEvent, TranscriptEvent))]
        assert capture_events == [
            ListeningEvent(active=True), InputActivityStartedEvent(sample_offset=960),
            ListeningEvent(active=False), TranscriptEvent(text="Wait, Yuna"),
        ]
    finally:
        tts.detach()
    native.capture_pcm16.assert_not_called()
    assert bus.handler_count(InputActivityStartedEvent) == 0


def test_cpal_optional_activity_capture_uses_legacy_wheel_when_unavailable():
    recording = Mock(return_value=b"\x00\x01")
    native = SimpleNamespace(capture_pcm16=recording)
    onset = Mock()
    assert CpalMicrophone(native).record_with_activity(0.25, 0.1, onset).data == b"\x00\x01"
    recording.assert_called_once_with(0.25)
    onset.assert_not_called()


def test_stop_cancels_capture_and_discards_pending_activity_and_transcript():
    started = Event()
    cancelled = Event()

    def record(seconds, threshold, on_activity):
        assert (seconds, threshold) == (0.25, 0.1)
        started.set()
        assert cancelled.wait(3)
        on_activity(960)
        return b"\x24\x13"

    active = SimpleNamespace(record=record, stop=cancelled.set)
    next_capture = SimpleNamespace(record=Mock(return_value=b"\x24\x13"))
    wheel = SimpleNamespace(PcmCapture=Mock(side_effect=[active, next_capture]))
    transcribe = Mock(return_value="Fresh recording")
    bus = EventBus()
    seen = []
    bus.subscribe_all(seen.append)
    stt = SpeechToTextEngine(
        SimpleNamespace(transcribe=transcribe), CpalMicrophone(wheel), bus,
        record_seconds=0.25, interrupt_threshold=0.1,
    )
    handler = Mock()
    with ThreadPoolExecutor(max_workers=1) as executor:
        listening = executor.submit(stt.listen_continuous, handler)
        assert started.wait(3)
        stt.stop()
        assert listening.result(timeout=3) == 0

    transcribe.assert_not_called()
    handler.assert_not_called()
    assert seen == [ListeningEvent(active=True), ListeningEvent(active=False)]
    assert stt.listen_once() == "Fresh recording"
    assert seen[-1] == TranscriptEvent(text="Fresh recording")


def test_stop_discards_transcription_already_running():
    transcribing = Event()
    release = Event()

    def transcribe(_audio):
        transcribing.set()
        assert release.wait(3)
        return "Stale recording"

    wheel = SimpleNamespace(capture_pcm16=lambda _: b"\x24\x13")
    bus = EventBus()
    seen = []
    bus.subscribe_all(seen.append)
    stt = SpeechToTextEngine(
        SimpleNamespace(transcribe=transcribe), CpalMicrophone(wheel), bus,
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        listening = executor.submit(stt.listen_once)
        assert transcribing.wait(3)
        stt.stop()
        release.set()
        assert listening.result(timeout=3) == ""

    assert seen == [ListeningEvent(active=True), ListeningEvent(active=False)]


def test_capture_cancelled_during_admission_does_not_create_a_handle():
    wheel = SimpleNamespace(PcmCapture=Mock())
    microphone = CpalMicrophone(wheel)
    assert microphone.record_cancellable(0.25, cancelled=lambda: True).is_empty()
    wheel.PcmCapture.assert_not_called()


def test_capture_device_loss_skips_transcription():
    capture = SimpleNamespace(record=Mock(side_effect=RuntimeError("device unavailable")))
    wheel = SimpleNamespace(PcmCapture=lambda: capture)
    transcribe = Mock(return_value="This must not be published")
    stt = SpeechToTextEngine(SimpleNamespace(transcribe=transcribe), CpalMicrophone(wheel))
    assert stt.listen_once() == ""
    transcribe.assert_not_called()


def test_installed_windows_wheel_cancels_before_opening_input():
    native = require_native()
    capture = native.PcmCapture()
    capture.stop()
    callback = Mock()
    assert capture.record(0.25, 0.1, callback) is None
    callback.assert_not_called()


def test_edge_uses_native_output_with_existing_timeout_and_stop(monkeypatch):
    handle = Mock()
    native = SimpleNamespace(output_available=lambda: True, Mp3Playback=lambda: handle)
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    provider = create_tts_provider("edge", {"playback_backend": "cpal", "playback_timeout": 12})
    assert isinstance(provider.player, CpalAudioPlayer)

    handle.play.side_effect = lambda *args: provider.player.stop()
    provider.player.play("synthetic.mp3")
    handle.play.assert_called_once_with("synthetic.mp3", 12)
    handle.stop.assert_called_once_with()
    provider.player.stop()
    handle.stop.assert_called_once_with()

    handle.play.side_effect = RuntimeError("synthetic device error")
    with pytest.raises(RuntimeError):
        provider.player.play("synthetic.mp3")
    handle.play.side_effect = None
    provider.player.play("synthetic.mp3")


def test_output_opt_in_falls_back_and_respects_disabled_playback(monkeypatch):
    native = SimpleNamespace(output_available=lambda: False)
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    monkeypatch.setattr(SystemAudioPlayer, "is_available", lambda self: True)
    assert isinstance(create_audio_player(backend="cpal"), SystemAudioPlayer)
    assert isinstance(create_audio_player(enabled=False, backend="cpal"), NullAudioPlayer)


def test_edge_native_player_passes_the_explicit_local_warudo_port(monkeypatch):
    handle = Mock()
    native = SimpleNamespace(output_available=lambda: True, Mp3Playback=lambda: handle)
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", native)
    provider = create_tts_provider(
        "edge", {"playback_backend": "cpal", "playback_timeout": 10, "warudo_mouth_port": 49983}
    )
    provider.player.play("synthetic.mp3")
    handle.play.assert_called_once_with("synthetic.mp3", 10, warudo_port=49983)


def test_installed_windows_wheel_cancels_before_opening_output(tmp_path):
    native = require_native()
    assert isinstance(native.output_available(), bool)
    handle = native.Mp3Playback()
    handle.stop()
    assert handle.play(tmp_path / "absent.mp3", 2.0) is False

    malformed = tmp_path / "invalid.mp3"
    malformed.write_bytes(b"synthetic invalid input")
    with pytest.raises(RuntimeError, match="decode MP3"):
        native.Mp3Playback().play(malformed, 2.0)
