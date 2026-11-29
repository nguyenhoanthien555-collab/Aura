"""
Tests for YUNA Desktop Mascot: Screen Awareness, AI Vision Grounding, Speech Bubble & True-Friend Banter.
"""

import pytest
import struct
from avatar.desktop_pet import YunaDesktopPet
from avatar.screen_watcher import ScreenWatcher, ScreenContextEvent
from avatar.speech_bubble import MangaSpeechBubble, YunaPersonaBanter


def test_screen_watcher_title_inspection():
    watcher = ScreenWatcher()

    # 1. VS Code inspection
    ev1 = watcher.inspect_title("main.py - YUNA - Visual Studio Code")
    assert ev1.app_type == "vscode"
    assert ev1.is_error is False
    assert ev1.is_music is False

    # 2. Terminal error inspection
    ev2 = watcher.inspect_title("Windows PowerShell: Traceback (most recent call last) - Error")
    assert ev2.app_type == "terminal"
    assert ev2.is_error is True
    assert "Traceback" in ev2.error_snippet

    # 3. Spotify inspection
    ev3 = watcher.inspect_title("Spotify Free - Daft Punk - Get Lucky")
    assert ev3.app_type == "music"
    assert ev3.is_music is True


def test_screen_watcher_event_dispatch():
    events_received = []

    def on_vscode(title):
        events_received.append(("vscode", title))

    def on_error(snippet):
        events_received.append(("error", snippet))

    def on_music(title):
        events_received.append(("music", title))

    watcher = ScreenWatcher(
        on_vscode_detected=on_vscode,
        on_terminal_error=on_error,
        on_music_detected=on_music,
    )

    ev_vscode = watcher.inspect_title("main.py - Visual Studio Code")
    watcher.process_event(ev_vscode)
    assert len(events_received) == 1
    assert events_received[0][0] == "vscode"

    ev_error = watcher.inspect_title("cmd.exe - Traceback: Fatal Error")
    watcher.process_event(ev_error)
    assert len(events_received) == 2
    assert events_received[1][0] == "error"

    ev_music = watcher.inspect_title("YouTube - Lofi Hip Hop Radio")
    watcher.process_event(ev_music)
    assert len(events_received) == 3
    assert events_received[2][0] == "music"


def test_circadian_rhythm_and_persona_banter():
    watcher = ScreenWatcher()

    # 2 AM Late Night
    phase_2am = watcher.get_circadian_phase(hour=2)
    assert phase_2am == "late_night"
    banter_2am = YunaPersonaBanter.get_banter("idle", hour=2)
    assert any(word in banter_2am for word in ("sáng", "ngủ", "gấu trúc", "muộn"))

    # 8 AM Morning
    phase_8am = watcher.get_circadian_phase(hour=8)
    assert phase_8am == "morning"
    banter_8am = YunaPersonaBanter.get_banter("idle", hour=8)
    assert any(word in banter_8am for word in ("sáng", "cà phê", "rực rỡ", "năng lượng"))


def test_manga_speech_bubble_lifecycle():
    bubble = MangaSpeechBubble(duration=4.0)
    assert bubble.visible is False

    # Show bubble
    bubble.show("Test message")
    assert bubble.visible is True
    assert bubble.opacity == 1.0
    assert bubble.text == "Test message"

    # Step before fade out
    bubble.update(2.5)
    assert bubble.visible is True
    assert bubble.opacity == 1.0

    # Step into fade out range (< 0.8s left)
    bubble.update(1.0)
    assert bubble.visible is True
    assert bubble.opacity < 1.0
    assert bubble.opacity > 0.0

    # Step past end
    bubble.update(1.0)
    assert bubble.visible is False
    assert bubble.opacity == 0.0


def test_desktop_pet_poke_interaction():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)
    assert pet.squish_factor == 1.0

    # Poke
    banter = pet.poke()
    assert pet.squish_factor < 0.80  # Squashed
    assert pet.physics.state_name == "poked"
    assert pet.speech_bubble.visible is True
    assert pet.speech_bubble.text == banter

    # Advance spring simulation
    for _ in range(30):
        pet.step(0.05)

    # Squish recovers back to ~1.0
    assert abs(pet.squish_factor - 1.0) < 0.05
    assert pet.physics.state_name in ("idle", "sit")


def test_desktop_pet_voice_mic_toggle():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)
    assert pet.voice_mic_active is False

    # Toggle on
    active = pet.toggle_voice_mic()
    assert active is True
    assert pet.voice_mic_active is True
    assert "mic" in pet.speech_bubble.text.lower() or "nghe" in pet.speech_bubble.text.lower()

    # Toggle off
    active = pet.toggle_voice_mic()
    assert active is False
    assert pet.voice_mic_active is False


def test_desktop_pet_audio_lipsync_with_duplex_rs():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)

    # Silence
    silence = b"\x00\x00" * 320
    mouth_silence = pet.feed_audio(silence)
    assert mouth_silence <= 0.1

    # Loud synthesized speech tone (16-bit PCM alternating)
    loud_tone = struct.pack("<320h", *[int(18000 * (1 if i % 2 == 0 else -1)) for i in range(320)])
    mouth_loud = pet.feed_audio(loud_tone)
    assert mouth_loud > 0.5
    assert pet.lipsync_mouth_open == mouth_loud


def test_desktop_pet_viewport_capture():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)
    pet.step(0.016)

    frame = pet.capture_viewport()
    assert frame is not None
    assert frame.size == (240, 280)
    assert frame.mode == "RGBA"

    state = pet.get_state()
    assert "x" in state
    assert "y" in state
    assert "normalized_x" in state
    assert "state" in state
    assert state["state"] in ("idle", "sit", "walk")


def test_mouse_click_vs_drag_interaction():
    from avatar.desktop_physics import CollisionSurface

    pet = YunaDesktopPet(width=240, height=280, is_headless=True)
    win = CollisionSurface(y=400, x_min=200, x_max=800, kind="window_title", title="VS Code")
    pet.physics.climb_onto(win)
    assert pet.physics.is_perched is True
    assert pet.physics.is_grounded is True

    # 1. Click without moving (Poke)
    pet.on_mouse_down(mouse_x=300, mouse_y=200)
    assert pet.physics.is_dragging is False
    assert pet.is_potential_drag is True
    assert pet.physics.is_perched is True

    # Mouse release at almost same spot (< 6px)
    pet.on_mouse_up(mouse_x=302, mouse_y=201)
    assert pet.squish_factor < 0.80  # Squashed from poke!
    assert pet.physics.is_dragging is False
    assert pet.physics.is_perched is True  # REMAINS PERCHED, NOT UNSEATED!
    assert pet.physics.is_grounded is True

    # 2. Click and drag (> 6px)
    pet.on_mouse_down(mouse_x=300, mouse_y=200)
    pet.on_mouse_move(mouse_x=450, mouse_y=150)  # > 6px drag
    assert pet.physics.is_dragging is True
    assert pet.physics.is_grounded is False

    # Mouse release in mid-air -> drops with gravity
    pet.on_mouse_up(mouse_x=450, mouse_y=150)
    assert pet.physics.is_dragging is False
    assert pet.physics.is_falling is True
    assert pet.physics.vy > 0


def test_audio_lipsync_decay_over_time():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)

    # Feed loud frame
    loud_tone = struct.pack("<320h", *[15000] * 320)
    mouth = pet.feed_audio(loud_tone)
    assert mouth > 0.5
    assert pet.lipsync_mouth_open > 0.5

    # Step simulation with no more audio
    for _ in range(25):
        pet.step(0.02)

    # Mouth must smoothly decay to 0.0
    assert pet.lipsync_mouth_open == 0.0

    # Feed odd-byte buffer (should not crash)
    pet.feed_audio(b"\x00\x01\x02")


def test_screen_watcher_foreground_polling_and_music_transition():
    pet = YunaDesktopPet(width=240, height=280, is_headless=True)

    # 1. VS Code focused
    ev_vscode = pet.screen_watcher.poll_foreground_window("main.py - Visual Studio Code")
    assert ev_vscode.app_type == "vscode"

    # 2. Music started
    ev_music = pet.screen_watcher.poll_foreground_window("Spotify Free - Daft Punk")
    assert ev_music.app_type == "music"
    assert pet.is_dancing is True
    assert pet.physics.state_name == "dance"

    # 3. Switched away from music to Chrome
    ev_browser = pet.screen_watcher.poll_foreground_window("Google Chrome")
    assert ev_browser.app_type == "browser"
    assert pet.is_dancing is False
    assert pet.physics.state_name in ("idle", "sit")
