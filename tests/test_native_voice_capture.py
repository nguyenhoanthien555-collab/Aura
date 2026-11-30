"""Verify the optional capture adapter and installed wheel without opening input."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from voice.factory import create_microphone, create_tts_provider
from voice.stt.microphone import CpalMicrophone, SystemMicrophone
from voice.tts.audio import CpalAudioPlayer, NullAudioPlayer, SystemAudioPlayer, create_audio_player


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
