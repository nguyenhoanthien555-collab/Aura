"""Check desktop avatar wiring against an ephemeral VMC receiver."""

import os
import socket
import struct
import sys
import time

import pytest

from avatar.controller import create_renderer
from avatar.renderer import NullRenderer
from events.bus import EventBus
from events.types import Expression, Mood, MoodChangedEvent, ThinkingEvent
from launcher.services import _build_avatar


def osc_string(packet, offset):
    end = packet.index(0, offset)
    return packet[offset:end].decode(), (end + 4) & ~3


def decode_blends(packet):
    assert packet[:8] == b"#bundle\0"
    offset = 16
    values = {}
    while offset < len(packet):
        size = struct.unpack_from(">I", packet, offset)[0]
        offset += 4
        message = packet[offset:offset + size]
        offset += size
        address, cursor = osc_string(message, 0)
        types, cursor = osc_string(message, cursor)
        if address == "/VMC/Ext/Blend/Apply":
            assert types == "," and offset == len(packet)
            return values
        assert address == "/VMC/Ext/Blend/Val" and types == ",sf"
        name, cursor = osc_string(message, cursor)
        values[name] = struct.unpack_from(">f", message, cursor)[0]
    pytest.fail("VMC bundle lacked Blend/Apply")


def expect_frame(receiver, expected):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        receiver.settimeout(max(0.001, deadline - time.monotonic()))
        frame = decode_blends(receiver.recv(4096))
        if frame == expected:
            return
    pytest.fail("Expected VMC blendshape state did not arrive")


def test_missing_wheel_or_disabled_avatar_falls_back(monkeypatch):
    monkeypatch.setitem(sys.modules, "yuna_voice_rs", None)
    options = {"backend": "warudo_vmc", "vmc_expressions": {"happy": "Joy"}}
    assert isinstance(create_renderer(enabled=False, options=options), NullRenderer)
    assert isinstance(create_renderer(enabled=True, options=options), NullRenderer)


def test_native_warudo_renderer_follows_mood_flash_state_and_resets():
    if os.environ.get("YUNA_NATIVE_MODE") != "native":
        pytest.importorskip("yuna_voice_rs")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        bus = EventBus()
        names = {"happy": "JoyPreset", "surprised": "SurprisePreset", "thinking": "ThinkingPreset"}
        avatar = _build_avatar({"avatar": {
            "backend": "warudo_vmc", "vmc_port": receiver.getsockname()[1],
            "vmc_expressions": names,
        }}, bus)
        neutral = dict.fromkeys(names.values(), 0.0)
        assert not hasattr(avatar.renderer, "run")
        avatar.start()
        try:
            expect_frame(receiver, neutral)
            bus.publish(MoodChangedEvent(mood=Mood.HAPPY))
            expect_frame(receiver, dict(neutral, JoyPreset=1.0))
            avatar.expressions.flash(Expression.SURPRISED, hold=0.35, now=time.monotonic())
            expect_frame(receiver, dict(neutral, SurprisePreset=1.0))
            expect_frame(receiver, dict(neutral, JoyPreset=1.0))
            bus.publish(ThinkingEvent())
            expect_frame(receiver, dict(neutral, ThinkingPreset=1.0))
        finally:
            avatar.stop()
        expect_frame(receiver, neutral)
        bus.publish(MoodChangedEvent(mood=Mood.HAPPY))
        receiver.settimeout(0.3)
        with pytest.raises(TimeoutError):
            receiver.recv(4096)
