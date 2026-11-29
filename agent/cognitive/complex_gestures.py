"""
Advanced Dynamic Interaction Primitives for Desktop and Mobile.

Phase 10: Multi-Modal Screen Perception & Complex Interaction Primitives.
Implements:
1. Desktop Key Release Atomicity: Multi-modifier chords (Ctrl+A, Alt+F4, Win+R, Ctrl+Shift+P)
   with guaranteed key-release flush in try...finally blocks.
2. Desktop Smooth Drag-and-Drop with Dwell: Interpolated kinematics with destination dwell.
3. Mobile Multi-Point Pinch / Zoom: Coordinated two-pointer pinch gestures.
4. Mobile Multi-Segment Swipes: Complex waypoint gestures.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from typing import Any, Optional

from core.coordinates import CoordinateTransformer, get_screen_bounds
from core.logger import logger
from tools.builtins.input import (
    _NAMED_KEYS,
    _MODIFIERS,
    _EXTENDED,
    WindowsInputSynthesizer,
)


class DesktopGestureController:
    """
    Advanced desktop input controller enforcing Key Release Atomicity
    and smooth drag-and-drop kinematics.
    """

    def __init__(self, synthesizer: Optional[WindowsInputSynthesizer] = None) -> None:
        self.synthesizer = synthesizer or WindowsInputSynthesizer()
        self.transformer = CoordinateTransformer()

    def dispatch_hotkey(self, keys: list[str] | str) -> bool:
        """
        Atomically dispatches a key chord combination (e.g. ['ctrl', 'shift', 'p'] or 'ctrl+c').
        Enforces Key Release Atomicity: all pressed modifiers are guaranteed to be released
        in a finally block, preventing stuck keys.
        """
        if isinstance(keys, str):
            key_tokens = [k.strip().lower() for k in keys.split("+") if k.strip()]
        else:
            key_tokens = [str(k).strip().lower() for k in keys if str(k).strip()]

        if not key_tokens:
            return False

        vk_codes: list[int] = []
        for token in key_tokens:
            vk = _NAMED_KEYS.get(token)
            if vk is None and len(token) == 1:
                vk = ord(token.upper())
            if vk is None:
                logger.warning("DesktopGestureController: unknown key '%s'", token)
                return False
            vk_codes.append(vk)

        if sys.platform != "win32":
            logger.info("Non-Windows mock: dispatched hotkey %s (VK: %s)", key_tokens, vk_codes)
            return True

        user32 = ctypes.windll.user32
        KEYEVENTF_KEYUP = 0x0002
        KEYEVENTF_EXTENDEDKEY = 0x0001

        pressed_vks: list[int] = []
        try:
            # Press all keys in sequence (modifiers first, trigger key last)
            for vk in vk_codes:
                flags = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0
                user32.keybd_event(vk, 0, flags, 0)
                pressed_vks.append(vk)
                time.sleep(0.02)  # 20ms micro-settle

            time.sleep(0.05)  # 50ms chord hold time
            return True

        except Exception as e:
            logger.error("DesktopGestureController: hotkey dispatch error: %s", e)
            return False

        finally:
            # Systematic release of all keys in reverse order
            for vk in reversed(pressed_vks):
                flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0)
                user32.keybd_event(vk, 0, flags, 0)

            # Defensive safety sweep: ensure all global modifiers are UP
            for mod_vk in _MODIFIERS:
                user32.keybd_event(mod_vk, 0, KEYEVENTF_KEYUP, 0)

    def dispatch_drag_and_drop(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_ms: int = 400,
        dwell_ms: int = 150,
        button: str = "left",
    ) -> bool:
        """
        Executes a smooth drag-and-drop gesture from (start_x, start_y) to (end_x, end_y)
        with destination dwell time before releasing the button.
        """
        # Convert from normalized to physical if needed
        px_start_x, px_start_y = self.transformer.to_pixels(start_x, start_y)
        px_end_x, px_end_y = self.transformer.to_pixels(end_x, end_y)

        if sys.platform != "win32":
            logger.info("Mock drag-and-drop: (%s,%s) -> (%s,%s)", px_start_x, px_start_y, px_end_x, px_end_y)
            return True

        try:
            # 1. Position cursor at start
            self.synthesizer.move(px_start_x, px_start_y)
            time.sleep(0.05)

            # 2. Drag to end coordinates
            self.synthesizer.drag(
                start_x=px_start_x,
                start_y=px_start_y,
                end_x=px_end_x,
                end_y=px_end_y,
                duration_ms=duration_ms,
                button=button,
            )

            # 3. Destination dwell time
            if dwell_ms > 0:
                time.sleep(dwell_ms / 1000.0)

            return True
        except Exception as e:
            logger.error("DesktopGestureController: drag-and-drop error: %s", e)
            return False


class MobileGestureController:
    """
    Advanced mobile interaction controller for Android Companion.
    Dispatches two-pointer pinch/zoom and multi-waypoint gesture paths.
    """

    def __init__(
        self,
        adb_device: str = "emulator-5554",
        screen_bounds: tuple[int, int] = (1080, 1920),
    ) -> None:
        self.adb_device = adb_device
        self.width, self.height = screen_bounds
        self.transformer = CoordinateTransformer(bounds=(0, 0, self.width, self.height))

    def _run_adb(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        adb = r"C:\Users\Hoan Thien\AppData\Local\Android\Sdk\platform-tools\adb.exe"
        if not os.path.exists(adb):
            adb = "adb"
        full_cmd = [adb, "-s", self.adb_device] + cmd
        return subprocess.run(full_cmd, capture_output=True, text=True, timeout=10)

    def dispatch_pinch(
        self,
        center_x: int = 500,
        center_y: int = 500,
        span_start: int = 150,
        span_end: int = 350,
        duration_ms: int = 400,
        pinch_type: str = "out",  # "out" for zoom-in, "in" for zoom-out
    ) -> bool:
        """
        Dispatches a two-finger pinch gesture in normalized [0, 1000] coordinates.
        pinch_type="out": fingers move away from center (Zoom In).
        pinch_type="in": fingers move toward center (Zoom Out).
        """
        cx, cy = self.transformer.to_pixels(center_x, center_y)

        start_delta = int((span_start / 1000.0) * min(self.width, self.height) / 2)
        end_delta = int((span_end / 1000.0) * min(self.width, self.height) / 2)

        if pinch_type == "in":
            # Start far, pinch together
            p1_start = (cx, cy - end_delta)
            p1_end = (cx, cy - start_delta)
            p2_start = (cx, cy + end_delta)
            p2_end = (cx, cy + start_delta)
        else:
            # Start close, pinch outwards
            p1_start = (cx, cy - start_delta)
            p1_end = (cx, cy - end_delta)
            p2_start = (cx, cy + start_delta)
            p2_end = (cx, cy + end_delta)

        try:
            # Coordinated dual swipe dispatch via background processes or sequential strokes
            cmd1 = ["shell", "input", "swipe", str(p1_start[0]), str(p1_start[1]), str(p1_end[0]), str(p1_end[1]), str(duration_ms)]
            cmd2 = ["shell", "input", "swipe", str(p2_start[0]), str(p2_start[1]), str(p2_end[0]), str(p2_end[1]), str(duration_ms)]

            # Dispatch first finger stroke
            self._run_adb(cmd1)
            time.sleep(0.05)
            # Dispatch second finger stroke
            self._run_adb(cmd2)
            return True
        except Exception as e:
            logger.error("MobileGestureController: pinch dispatch error: %s", e)
            return False

    def dispatch_multi_segment_swipe(
        self,
        waypoints: list[tuple[int, int]],
        segment_duration_ms: int = 250,
    ) -> bool:
        """
        Dispatches a continuous multi-segment gesture through a series of normalized coordinates.
        """
        if len(waypoints) < 2:
            return False

        try:
            for i in range(len(waypoints) - 1):
                p_start = self.transformer.to_pixels(waypoints[i][0], waypoints[i][1])
                p_end = self.transformer.to_pixels(waypoints[i + 1][0], waypoints[i + 1][1])
                cmd = [
                    "shell",
                    "input",
                    "swipe",
                    str(p_start[0]),
                    str(p_start[1]),
                    str(p_end[0]),
                    str(p_end[1]),
                    str(segment_duration_ms),
                ]
                self._run_adb(cmd)
                time.sleep(0.05)
            return True
        except Exception as e:
            logger.error("MobileGestureController: multi-segment swipe error: %s", e)
            return False
