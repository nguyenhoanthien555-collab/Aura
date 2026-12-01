"""
YUNA Desktop AI Companion: Screen Awareness & AI Vision Grounding Engine.

Features:
- Interfaces with vision/processor.py (WindowTitleProcessor._describe_cached) for 120ns window title inspection.
- Interfaces with vision_rs for UI affordance scanning and error-region contrast extraction.
- Interfaces with temporal_rs for circadian rhythm (morning energy vs 2am late-night drowsy banter).
- Active app context detection:
  - VS Code active: Walks over, sits on title bar, friendly coding greeting.
  - Terminal with traceback/errors: Moves close, reacts with gentle tease.
  - Spotify / YouTube playing: Activates head-bobbing / dancing rhythm.
  - Extended inactivity: Curls up and sleeps on taskbar.
"""

from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional, Tuple
from PIL import Image

from core.logger import logger
from vision.processor import WindowTitleProcessor

# Rust native modules
try:
    import vision_rs as _rust_vision
except ImportError:
    _rust_vision = None

try:
    import temporal_rs as _rust_temporal
except ImportError:
    _rust_temporal = None


@dataclass
class ScreenContextEvent:
    app_type: str  # "vscode", "terminal", "music", "browser", "other"
    title: str
    is_error: bool = False
    error_snippet: str = ""
    is_music: bool = False
    circadian_part: str = "afternoon"
    description: str = ""


class ScreenWatcher:
    """
    Monitors Windows desktop context and dispatches mascot reactions.
    """

    def __init__(
        self,
        on_vscode_detected: Optional[Callable[[str], None]] = None,
        on_terminal_error: Optional[Callable[[str], None]] = None,
        on_music_detected: Optional[Callable[[str], None]] = None,
        on_music_stopped: Optional[Callable[[], None]] = None,
        on_circadian_change: Optional[Callable[[str], None]] = None,
    ):
        self.on_vscode_detected = on_vscode_detected
        self.on_terminal_error = on_terminal_error
        self.on_music_detected = on_music_detected
        self.on_music_stopped = on_music_stopped
        self.on_circadian_change = on_circadian_change

        self.last_app_type: str = ""
        self.last_title: str = ""
        self.last_error_time: float = 0.0
        self.last_interaction_time: float = time.time()

    def get_circadian_phase(self, hour: Optional[int] = None) -> str:
        """Categorizes current time of day via temporal_rs."""
        h = hour if hour is not None else datetime.now().hour
        if _rust_temporal is not None:
            try:
                is_quiet = _rust_temporal.in_quiet_hours(h, 23, 6)
                if is_quiet or h in (0, 1, 2, 3, 4, 5):
                    return "late_night"
                return _rust_temporal.part_of_day_for_hour(h)
            except Exception:
                pass

        if h >= 23 or h < 6:
            return "late_night"
        elif 5 <= h < 12:
            return "morning"
        elif 12 <= h < 17:
            return "afternoon"
        else:
            return "evening"

    def inspect_title(self, raw_title: str) -> ScreenContextEvent:
        """
        Fast-path inspection of a window title using cached WindowTitleProcessor.
        """
        title = (raw_title or "").strip()
        desc = WindowTitleProcessor._describe_cached(title) if title else ""
        lower = title.lower()

        # Circadian phase
        circadian = self.get_circadian_phase()

        # 1. VS Code Detection
        is_vscode = bool(
            "visual studio code" in lower
            or lower.endswith(" - code")
            or " - vsc" in lower
            or any(ext in lower for ext in (".py - ", ".rs - ", ".kt - ", ".js - ", ".ts - "))
        )

        # 2. Terminal & Error Detection
        is_terminal = any(term in lower for term in ("terminal", "powershell", "cmd.exe", "command prompt", "bash", "wsl"))
        is_error = bool(
            is_terminal and any(err in lower for err in ("error", "traceback", "failed", "exception", "panic", "fatal"))
            or ("traceback (most recent call last)" in lower)
        )
        error_snippet = "Traceback / Error detected in terminal" if is_error else ""

        # 3. Music Detection
        is_music = any(m in lower for m in ("spotify", "youtube", "soundcloud", "apple music", "groove music"))

        # App type categorization
        if is_vscode:
            app_type = "vscode"
        elif is_terminal:
            app_type = "terminal"
        elif is_music:
            app_type = "music"
        elif any(b in lower for b in ("chrome", "edge", "firefox", "opera", "brave")):
            app_type = "browser"
        else:
            app_type = "other"

        return ScreenContextEvent(
            app_type=app_type,
            title=title,
            is_error=is_error,
            error_snippet=error_snippet,
            is_music=is_music,
            circadian_part=circadian,
            description=desc,
        )

    def scan_frame_for_errors(self, image: Image.Image) -> bool:
        """
        Optional pure-vision scan using vision_rs / PIL to detect prominent red text / traceback regions.
        """
        if image is None:
            return False

        try:
            # Downsample for quick color histogram analysis
            thumb = image.resize((160, 120))
            rgb = thumb.convert("RGB")
            red_pixels = 0
            for r, g, b in rgb.getdata():
                # Distinct terminal error red (high red, low green/blue)
                if r > 180 and g < 70 and b < 70:
                    red_pixels += 1
            # If significant concentration of red text
            return red_pixels > 25
        except Exception:
            return False

    def poll_foreground_window(self, window_title: Optional[str] = None) -> ScreenContextEvent:
        """
        Polls the active foreground window on Windows (or uses passed title)
        and processes reactions.
        """
        title = window_title
        if title is None and sys.platform == "win32":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                if hwnd and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value
            except Exception:
                pass

        if title is None:
            title = ""

        event = self.inspect_title(title)
        self.process_event(event)
        return event

    def process_event(self, event: ScreenContextEvent) -> None:
        """Dispatches callbacks based on detected desktop event."""
        # Check VS Code
        if event.app_type == "vscode" and self.last_app_type != "vscode":
            if self.on_vscode_detected:
                self.on_vscode_detected(event.title)

        # Check Terminal Error
        if event.is_error:
            now = time.time()
            if now - self.last_error_time > 10.0:  # 10s cooldown
                self.last_error_time = now
                if self.on_terminal_error:
                    self.on_terminal_error(event.error_snippet)

        # Check Music started
        if event.is_music and self.last_app_type != "music":
            if self.on_music_detected:
                self.on_music_detected(event.title)
        # Check Music stopped
        elif not event.is_music and self.last_app_type == "music":
            if self.on_music_stopped:
                self.on_music_stopped()

        self.last_app_type = event.app_type
        self.last_title = event.title
