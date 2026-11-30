"""Verify the optional capture adapter and installed wheel without opening input."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from voice.factory import create_microphone
from voice.stt.microphone import CpalMicrophone, SystemMicrophone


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


def test_installed_windows_wheel_rejects_invalid_durations_before_capture():
    if os.environ.get("YUNA_NATIVE_MODE") == "native":
        import yuna_voice_rs as native
    else:
        native = pytest.importorskip("yuna_voice_rs")
    assert isinstance(native.input_available(), bool)
    for seconds in [-1.0, 0.0, 30.1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            native.capture_pcm16(seconds)
