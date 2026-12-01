"""
YUNA Desktop AI Companion: Desktop Mascot Window Layer.
Inspired by Capri (CapriCore) and Kyndred.

Features:
- Transparent, borderless, topmost floating window on Windows Desktop (winsta0\\default)
  using Win32 API (WS_POPUP, WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TOPMOST).
- Sits and wanders on the screen without a taskbar icon.
- Mouse event capture:
  - Left-click: Poke / squish reaction + banter.
  - Double-click: Toggle voice mic.
  - Drag-and-drop: Pick up and drop with gravity fall.
- Procedural 2D Layered Renderer rendering stylized chibi mascot with:
  - Idle breathing, eye blinking.
  - Walk cycle with leg swings and body bobbing.
  - Window perching with legs dangling over title bar edge.
  - Poked squish elastic deformation with bounce recovery.
  - Sleep nodding and z Z Z particles.
  - Dancing rhythm and musical notes.
  - Lipsync mouth animation driven by duplex_rs audio RMS energy.
  - Manga speech bubble with true-friend companion persona banter.
"""

from __future__ import annotations

import math
import os
import random
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from core.logger import logger
from avatar.desktop_physics import CollisionSurface, DesktopPhysicsEngine, get_taskbar_surface, get_screen_dimensions
from avatar.speech_bubble import MangaSpeechBubble, YunaPersonaBanter
from avatar.screen_watcher import ScreenWatcher, ScreenContextEvent

# Native Rust crates
try:
    import duplex_rs as _rust_duplex
except ImportError:
    _rust_duplex = None

try:
    import coordinates_rs as _rust_coords
except ImportError:
    _rust_coords = None

try:
    import temporal_rs as _rust_temporal
except ImportError:
    _rust_temporal = None


IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    kernel32 = ctypes.windll.kernel32

    # Win32 Constants
    WS_POPUP = 0x80000000
    WS_VISIBLE = 0x10000000
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000

    ULW_ALPHA = 0x00000002
    AC_SRC_OVER = 0x00
    AC_SRC_ALPHA = 0x01

    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    HWND_TOPMOST = -1

    WM_DESTROY = 0x0002
    WM_LBUTTONDOWN = 0x0201
    WM_LBUTTONUP = 0x0202
    WM_MOUSEMOVE = 0x0200
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_USER = 0x0400
    WM_APP_UPDATE = WM_USER + 10

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_byte),
            ("BlendFlags", ctypes.c_byte),
            ("SourceConstantAlpha", ctypes.c_byte),
            ("AlphaFormat", ctypes.c_byte),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND,
        wintypes.HDC,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.COLORREF,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]

    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]


class YunaDesktopPet:
    """
    Desktop mascot companion floating on the Windows screen.
    """

    def __init__(
        self,
        width: int = 240,
        height: int = 280,
        is_headless: bool = False,
    ):
        self.width = width
        self.height = height
        self.is_headless = is_headless or (not IS_WINDOWS)

        # Core subsystems
        self.physics = DesktopPhysicsEngine(
            pet_width=width,
            pet_height=height,
        )
        self.speech_bubble = MangaSpeechBubble(duration=4.5)
        self.screen_watcher = ScreenWatcher(
            on_vscode_detected=self._on_vscode_focused,
            on_terminal_error=self._on_terminal_error,
            on_music_detected=self._on_music_detected,
            on_music_stopped=self._on_music_stopped,
        )

        # Mascot States
        self.state_time: float = 0.0
        self.squish_factor: float = 1.0
        self.squish_velocity: float = 0.0
        self.blink_timer: float = 3.0
        self.is_blinking: bool = False
        self.is_sleeping: bool = False
        self.is_dancing: bool = False
        self.voice_mic_active: bool = False
        self.lipsync_mouth_open: float = 0.0  # [0.0, 1.0]

        # Drag tracking
        self.mouse_down_pos: Optional[Tuple[int, int]] = None
        self.drag_offset_x: int = 0
        self.drag_offset_y: int = 0
        self.has_dragged: bool = False
        self.is_potential_drag: bool = False

        # Periodic timers
        self._screen_poll_timer: float = 0.5

        # Rendering buffer
        self._current_frame: Optional[Image.Image] = None

        # Win32 Window & GDI Handles
        self.hwnd: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._running: bool = False
        self._mem_dc: Optional[int] = None
        self._hbitmap: Optional[int] = None
        self._old_bmp: Optional[int] = None
        self._bits_ptr: Optional[ctypes.c_void_p] = None

        # Greet on creation
        self.say("Chào bro! Tớ là Yuna đây ~")

    # -------------------------------------------------------------------------
    # Screen Watcher Callbacks
    # -------------------------------------------------------------------------
    def _on_vscode_focused(self, title: str) -> None:
        """When VS Code is focused, climb onto title bar and say greeting."""
        logger.info(f"[YunaPet] VS Code detected: {title}")
        fg_surface = self.physics.get_surfaces()
        for s in fg_surface:
            if s.kind == "window_title" and ("code" in s.title.lower() or "visual studio code" in s.title.lower()):
                self.physics.climb_onto(s)
                break
        banter = YunaPersonaBanter.get_banter("vscode")
        self.say(banter)

    def _on_terminal_error(self, snippet: str) -> None:
        """When terminal error traceback detected, react with gentle tease."""
        logger.info(f"[YunaPet] Terminal error detected: {snippet}")
        banter = YunaPersonaBanter.get_banter("terminal_error")
        self.say(banter)

    def _on_music_detected(self, title: str) -> None:
        """When music is playing, start dancing."""
        logger.info(f"[YunaPet] Music detected: {title}")
        self.is_dancing = True
        self.physics.state_name = "dance"
        banter = YunaPersonaBanter.get_banter("music")
        self.say(banter)

    def _on_music_stopped(self) -> None:
        """When music stops, resume idle or perching posture."""
        if self.is_dancing:
            self.is_dancing = False
            self.physics.state_name = "sit" if self.physics.is_perched else "idle"

    # -------------------------------------------------------------------------
    # Interactions: Poke, Drag, Mic, Audio Lipsync
    # -------------------------------------------------------------------------
    def poke(self) -> str:
        """Left-click poke: squish deform and banter reaction."""
        self.squish_factor = 0.72  # Squash vertically
        self.squish_velocity = 0.0
        self.physics.is_dragging = False
        self.physics.state_name = "poked"
        self.is_dancing = False

        banter = YunaPersonaBanter.get_banter("poke")
        self.say(banter)
        return banter

    def on_mouse_down(self, mouse_x: int, mouse_y: int) -> None:
        """Mouse button pressed down: prepare for click or drag without detaching."""
        self.mouse_down_pos = (mouse_x, mouse_y)
        self.is_potential_drag = True
        self.has_dragged = False
        self.drag_offset_x = mouse_x - int(self.physics.x)
        self.drag_offset_y = mouse_y - int(self.physics.y)

    def on_mouse_move(self, mouse_x: int, mouse_y: int) -> None:
        """Mouse cursor moved."""
        if self.is_potential_drag and self.mouse_down_pos is not None:
            dist = math.hypot(mouse_x - self.mouse_down_pos[0], mouse_y - self.mouse_down_pos[1])
            if dist >= 6.0:
                # Exceeded drag threshold: detach and begin dragging!
                self.is_potential_drag = False
                self.pick_up(mouse_x, mouse_y)

        if self.physics.is_dragging:
            self.drag_to(mouse_x, mouse_y)

    def on_mouse_up(self, mouse_x: int, mouse_y: int) -> None:
        """Mouse button released: distinguish poke click from drag drop."""
        was_dragging = self.physics.is_dragging
        is_potential = self.is_potential_drag
        start_pos = self.mouse_down_pos

        self.is_potential_drag = False
        self.mouse_down_pos = None

        if was_dragging:
            self.drop()
        elif is_potential and start_pos is not None:
            dist = math.hypot(mouse_x - start_pos[0], mouse_y - start_pos[1])
            if dist < 6.0:
                self.poke()
            else:
                self.drop()
        elif not self.physics.is_grounded:
            self.drop()

    def on_double_click(self) -> bool:
        """Double click toggles microphone."""
        return self.toggle_voice_mic()

    def on_right_click(self) -> None:
        """Right click triggers gentle idle banter."""
        self.say(YunaPersonaBanter.get_banter("idle"))

    def toggle_voice_mic(self) -> bool:
        """Double-click: toggle voice microphone."""
        self.voice_mic_active = not self.voice_mic_active
        banter_type = "mic_on" if self.voice_mic_active else "mic_off"
        banter = YunaPersonaBanter.get_banter(banter_type)
        self.say(banter)
        return self.voice_mic_active

    def pick_up(self, mouse_x: int, mouse_y: int) -> None:
        """Start dragging mascot."""
        self.drag_offset_x = mouse_x - int(self.physics.x)
        self.drag_offset_y = mouse_y - int(self.physics.y)
        self.physics.pick_up(float(mouse_x), float(mouse_y))
        self.has_dragged = True
        if random.random() < 0.7:
            self.say(YunaPersonaBanter.get_banter("pick_up"))

    def drag_to(self, mouse_x: int, mouse_y: int) -> None:
        """Update mascot position during mouse drag."""
        target_x = mouse_x - self.drag_offset_x
        target_y = mouse_y - self.drag_offset_y
        self.physics.drag_to(float(target_x), float(target_y))
        self._sync_window_position()

    def drop(self) -> None:
        """Release mouse drag: free fall begins."""
        self.physics.drop()
        self.has_dragged = False

    def perch_on_window(self, title: str) -> bool:
        """Instructs mascot to jump onto a window with matching title."""
        surfaces = self.physics.get_surfaces()
        for s in surfaces:
            if s.kind == "window_title" and title.lower() in s.title.lower():
                self.physics.climb_onto(s)
                self.say(YunaPersonaBanter.get_banter("vscode"))
                return True
        return False

    def walk_to(self, target_x: float) -> None:
        """Orders mascot to walk towards target_x."""
        self.physics.walk_to(target_x)

    def feed_audio(self, pcm_16bit_bytes: bytes) -> float:
        """
        Feeds raw 16-bit PCM audio frame to duplex_rs to compute RMS dBFS
        and drive mouth lipsync.
        """
        if not pcm_16bit_bytes:
            self.lipsync_mouth_open = 0.0
            return 0.0

        # Ensure even buffer length for 16-bit samples
        if len(pcm_16bit_bytes) % 2 != 0:
            pcm_16bit_bytes = pcm_16bit_bytes[:-1]
            if not pcm_16bit_bytes:
                self.lipsync_mouth_open = 0.0
                return 0.0

        if _rust_duplex is not None:
            try:
                energy_db, zcr = _rust_duplex.compute_energy_and_zcr(pcm_16bit_bytes)
                # Map [-50 dB, -10 dB] to [0.0, 1.0] mouth opening
                mouth = (energy_db + 50.0) / 40.0
                self.lipsync_mouth_open = max(0.0, min(1.0, mouth))
                return self.lipsync_mouth_open
            except Exception:
                pass

        # Fallback lipsync
        self.lipsync_mouth_open = 0.5
        return self.lipsync_mouth_open

    def set_lipsync(self, mouth_open: float) -> None:
        """Explicitly set mouth opening value [0.0, 1.0]."""
        self.lipsync_mouth_open = max(0.0, min(1.0, mouth_open))

    def say(self, text: str, duration: float = 4.5) -> None:
        """Show manga speech bubble."""
        self.speech_bubble.show(text, duration=duration)

    # -------------------------------------------------------------------------
    # Physics & Animation Step
    # -------------------------------------------------------------------------
    def step(self, dt: float) -> None:
        """Advances physics, animations, and speech bubble timers."""
        self.state_time += dt

        # 1. Physics update
        self.physics.step(dt)
        self._sync_window_position()

        # Check landing speech
        if self.physics.is_grounded and self.physics.state_name in ("idle", "sit") and not self.speech_bubble.visible:
            if random.random() < 0.05:
                # Occasional idle chatter
                self.say(YunaPersonaBanter.get_banter("idle"))

        # 2. Squish spring simulation
        spring_k = 180.0
        damping = 12.0
        displacement = self.squish_factor - 1.0
        spring_force = -spring_k * displacement - damping * self.squish_velocity
        self.squish_velocity += spring_force * dt
        self.squish_factor += self.squish_velocity * dt

        if abs(self.squish_factor - 1.0) < 0.01 and abs(self.squish_velocity) < 0.05:
            self.squish_factor = 1.0
            self.squish_velocity = 0.0
            if self.physics.state_name == "poked":
                self.physics.state_name = "sit" if self.physics.is_perched else "idle"

        # 3. Eye blinking
        self.blink_timer -= dt
        if self.blink_timer <= 0:
            self.is_blinking = True
            if self.blink_timer < -0.15:
                self.is_blinking = False
                self.blink_timer = 2.5 + random.random() * 3.5

        # 4. Speech bubble update
        self.speech_bubble.update(dt)

        # 5. Lipsync mouth decay (smooth return to smile when audio pauses)
        if self.lipsync_mouth_open > 0.0:
            self.lipsync_mouth_open = max(0.0, self.lipsync_mouth_open - 6.0 * dt)

        # 6. Screen context watcher polling (every 0.5s)
        self._screen_poll_timer -= dt
        if self._screen_poll_timer <= 0:
            self._screen_poll_timer = 0.5
            self.screen_watcher.poll_foreground_window()

        # 7. Render new frame
        self._current_frame = self.render_frame()

        # 8. Push to Win32 layered window if active
        if not self.is_headless and IS_WINDOWS and self.hwnd:
            self._update_layered_window(self._current_frame)

    # -------------------------------------------------------------------------
    # Procedural 2D Layered Renderer (VRoid Anime Chibi -> 4x Super-Sampled Anti-Aliasing)
    # -------------------------------------------------------------------------
    def render_frame(self) -> Image.Image:
        """
        Renders the VRoid-inspired anime companion mascot and speech bubble onto a
        transparent 240x280 RGBA canvas using 4x anti-aliased super-sampling (LANCZOS downsampling).
        Eliminates pixel jaggedness and guarantees seamless anatomy.
        """
        scale = 4
        bw = self.width * scale
        bh = self.height * scale
        big_img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(big_img, "RGBA")

        t = self.state_time
        state = self.physics.state_name

        cx = bw // 2
        base_y = bh - int(45 * scale)

        # Vertical bobbing
        bob_y = 0.0
        if state == "walk":
            bob_y = math.sin(t * 8.0) * 4.0 * scale
        elif state == "dance":
            bob_y = math.sin(t * 7.0) * 8.0 * scale
        elif state == "idle":
            bob_y = math.sin(t * 2.5) * 1.5 * scale

        facing = self.physics.facing_direction

        squish_y = self.squish_factor
        squish_x = 1.0 / math.sqrt(max(0.2, squish_y))

        # Color Palette (VRoid Anime + Anthropic Terracotta Clay)
        c_skin = (255, 228, 218, 255)
        c_skin_shadow = (242, 204, 192, 255)
        c_hair = (40, 34, 32, 255)
        c_hair_hi = (75, 62, 58, 255)
        c_hoodie = (217, 119, 87, 255)       # Terracotta #D97757
        c_hoodie_shadow = (185, 96, 68, 255)
        c_collar = (250, 248, 244, 255)      # Warm cream
        c_ribbon = (244, 114, 182, 255)      # Anime pink
        c_obsidian = (28, 26, 25, 255)       # Dark accent
        c_eye_iris_top = (35, 28, 26, 255)
        c_eye_iris_bot = (205, 110, 60, 255) # Luminous hazel/terracotta
        c_blush = (244, 114, 182, 130)

        # 1. Soft Ambient Floor Shadow
        if self.physics.is_grounded and state != "sit":
            sw = int(68 * squish_x * scale)
            sh = int(14 * scale)
            draw.ellipse(
                [cx - sw, base_y - int(4 * scale), cx + sw, base_y + sh],
                fill=(0, 0, 0, 35),
            )

        # 2. Back Hair Dome (Full rounded volume behind head and shoulders)
        torso_y = base_y - int(92 * scale) + int(bob_y)
        torso_w = int(36 * squish_x * scale)
        torso_h = int(58 * squish_y * scale)
        head_cy = torso_y - int(32 * scale)
        head_rw = int(50 * squish_x * scale)
        head_rh = int(45 * squish_y * scale)

        draw.ellipse(
            [cx - int(head_rw * 1.18), head_cy - int(head_rh * 1.15),
             cx + int(head_rw * 1.18), head_cy + int(head_rh * 1.45)],
            fill=c_hair,
        )

        # 3. Legs & Boots (Rendered with anime proportions)
        leg_w = int(11 * scale)
        boot_w = int(16 * scale)
        boot_h = int(13 * scale)

        if state == "sit":
            swing_l = math.sin(t * 2.5) * 6.0 * scale
            swing_r = math.cos(t * 2.5) * 6.0 * scale
            # Left leg
            l_y1 = torso_y + torso_h - int(8 * scale)
            l_y2 = torso_y + torso_h + int(36 * scale) + int(swing_l)
            draw.rounded_rectangle([cx - int(24 * scale), l_y1, cx - int(24 * scale) + leg_w, l_y2], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx - int(26 * scale), l_y2 - int(4 * scale), cx - int(26 * scale) + boot_w, l_y2 + boot_h], fill=c_hoodie)
            # Right leg
            r_y1 = torso_y + torso_h - int(8 * scale)
            r_y2 = torso_y + torso_h + int(36 * scale) + int(swing_r)
            draw.rounded_rectangle([cx + int(14 * scale), r_y1, cx + int(14 * scale) + leg_w, r_y2], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx + int(12 * scale), r_y2 - int(4 * scale), cx + int(12 * scale) + boot_w, r_y2 + boot_h], fill=c_hoodie)
        elif state == "walk":
            l_swing = math.sin(t * 8.0) * 14.0 * scale
            draw.rounded_rectangle([cx - int(22 * scale), torso_y + torso_h - int(6 * scale), cx - int(22 * scale) + leg_w, base_y + int(l_swing)], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx - int(24 * scale), base_y + int(l_swing) - int(6 * scale), cx - int(24 * scale) + boot_w, base_y + int(l_swing) + boot_h], fill=c_hoodie)
            draw.rounded_rectangle([cx + int(11 * scale), torso_y + torso_h - int(6 * scale), cx + int(11 * scale) + leg_w, base_y - int(l_swing)], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx + int(9 * scale), base_y - int(l_swing) - int(6 * scale), cx + int(9 * scale) + boot_w, base_y - int(l_swing) + boot_h], fill=c_hoodie)
        else:
            # Standing
            draw.rounded_rectangle([cx - int(22 * scale), torso_y + torso_h - int(6 * scale), cx - int(22 * scale) + leg_w, base_y], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx - int(24 * scale), base_y - int(6 * scale), cx - int(24 * scale) + boot_w, base_y + boot_h], fill=c_hoodie)
            draw.rounded_rectangle([cx + int(11 * scale), torso_y + torso_h - int(6 * scale), cx + int(11 * scale) + leg_w, base_y], radius=int(5 * scale), fill=c_obsidian)
            draw.ellipse([cx + int(9 * scale), base_y - int(6 * scale), cx + int(9 * scale) + boot_w, base_y + boot_h], fill=c_hoodie)

        # 4. Seamless Neck (connects head oval to torso collar)
        neck_w = int(18 * scale)
        neck_top = head_cy + int(16 * scale)
        neck_bot = torso_y + int(14 * scale)
        draw.rounded_rectangle(
            [cx - neck_w // 2, neck_top, cx + neck_w // 2, neck_bot],
            radius=int(4 * scale),
            fill=c_skin,
        )

        # 5. Torso & Oversized Terracotta Hoodie
        draw.rounded_rectangle(
            [cx - torso_w, torso_y, cx + torso_w, torso_y + torso_h],
            radius=int(18 * scale),
            fill=c_hoodie,
            outline=c_hoodie_shadow,
            width=int(2 * scale),
        )

        # Kangaroo Pocket on Hoodie
        pock_w = int(24 * squish_x * scale)
        pock_h = int(18 * scale)
        pock_y = torso_y + torso_h - pock_h - int(8 * scale)
        draw.rounded_rectangle(
            [cx - pock_w, pock_y, cx + pock_w, pock_y + pock_h],
            radius=int(7 * scale),
            fill=c_hoodie_shadow,
        )

        # Hoodie Collar & White Inner Shirt
        draw.polygon(
            [(cx - int(15 * scale), torso_y), (cx + int(15 * scale), torso_y), (cx, torso_y + int(18 * scale))],
            fill=c_collar,
        )
        draw.polygon(
            [(cx - int(8 * scale), torso_y + int(4 * scale)), (cx + int(8 * scale), torso_y + int(4 * scale)), (cx, torso_y + int(19 * scale))],
            fill=c_ribbon,
        )

        # 6. Arms & Sleeves
        sleeve_w = int(13 * scale)
        if state == "fall":
            draw.rounded_rectangle([cx - torso_w - int(12 * scale), torso_y - int(18 * scale), cx - torso_w + int(2 * scale), torso_y + int(14 * scale)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx - torso_w - int(14 * scale), torso_y - int(26 * scale), cx - torso_w, torso_y - int(12 * scale)], fill=c_skin)
            draw.rounded_rectangle([cx + torso_w - int(2 * scale), torso_y - int(18 * scale), cx + torso_w + int(12 * scale), torso_y + int(14 * scale)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx + torso_w, torso_y - int(26 * scale), cx + torso_w + int(14 * scale), torso_y - int(12 * scale)], fill=c_skin)
        elif state == "dance":
            sway = math.sin(t * 7.0) * 16.0 * scale
            draw.rounded_rectangle([cx - torso_w - int(8 * scale), torso_y + int(6 * scale) - int(sway), cx - torso_w + sleeve_w, torso_y + int(36 * scale) - int(sway)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx - torso_w - int(6 * scale), torso_y + int(32 * scale) - int(sway), cx - torso_w + int(8 * scale), torso_y + int(46 * scale) - int(sway)], fill=c_skin)
            draw.rounded_rectangle([cx + torso_w - sleeve_w, torso_y + int(6 * scale) + int(sway), cx + torso_w + int(8 * scale), torso_y + int(36 * scale) + int(sway)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx + torso_w - int(8 * scale), torso_y + int(32 * scale) + int(sway), cx + torso_w + int(6 * scale), torso_y + int(46 * scale) + int(sway)], fill=c_skin)
        else:
            # Cozy resting sleeves
            draw.rounded_rectangle([cx - torso_w - int(6 * scale), torso_y + int(8 * scale), cx - torso_w + sleeve_w, torso_y + int(42 * scale)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx - torso_w - int(4 * scale), torso_y + int(38 * scale), cx - torso_w + int(10 * scale), torso_y + int(50 * scale)], fill=c_skin)
            draw.rounded_rectangle([cx + torso_w - sleeve_w, torso_y + int(8 * scale), cx + torso_w + int(6 * scale), torso_y + int(42 * scale)], radius=int(6 * scale), fill=c_hoodie)
            draw.ellipse([cx + torso_w - int(10 * scale), torso_y + int(38 * scale), cx + torso_w + int(4 * scale), torso_y + int(50 * scale)], fill=c_skin)

        # 7. Head Oval & Soft Skin (Sits directly on collar)
        draw.ellipse(
            [cx - head_rw, head_cy - head_rh, cx + head_rw, head_cy + head_rh],
            fill=c_skin,
        )

        # 8. Delicate Anime Eyebrows (high on forehead, soft curve)
        brow_y = head_cy - int(4 * scale)
        draw.arc([cx - int(32 * scale), brow_y - int(4 * scale), cx - int(14 * scale), brow_y + int(4 * scale)], start=200, end=350, fill=c_hair, width=int(2 * scale))
        draw.arc([cx + int(14 * scale), brow_y - int(4 * scale), cx + int(32 * scale), brow_y + int(4 * scale)], start=190, end=340, fill=c_hair, width=int(2 * scale))

        # 9. Large Expressive Anime Eyes
        eye_y = head_cy + int(15 * scale)
        eye_span = int(22 * scale)
        eye_w = int(12 * scale)
        eye_h = int(17 * scale)

        for side, eye_cx in [(-1, cx - eye_span), (1, cx + eye_span)]:
            if self.is_blinking or state == "sleep":
                # Happy closed crescent ^
                draw.arc(
                    [eye_cx - eye_w, eye_y - int(6 * scale), eye_cx + eye_w, eye_y + int(6 * scale)],
                    start=190, end=350,
                    fill=c_obsidian,
                    width=int(3 * scale),
                )
            else:
                # Eyelash line (curved anime upper lid)
                draw.arc(
                    [eye_cx - eye_w - int(2 * scale), eye_y - eye_h - int(3 * scale),
                     eye_cx + eye_w + int(2 * scale), eye_y + int(2 * scale)],
                    start=190, end=350,
                    fill=c_obsidian,
                    width=int(4 * scale),
                )
                # Iris dark top
                draw.ellipse(
                    [eye_cx - eye_w + int(1 * scale), eye_y - eye_h + int(2 * scale),
                     eye_cx + eye_w - int(1 * scale), eye_y + eye_h - int(2 * scale)],
                    fill=c_eye_iris_top,
                )
                # Iris warm terracotta/amber lower glow
                draw.chord(
                    [eye_cx - eye_w + int(2 * scale), eye_y - int(1 * scale),
                     eye_cx + eye_w - int(2 * scale), eye_y + eye_h - int(2 * scale)],
                    start=0, end=180,
                    fill=c_eye_iris_bot,
                )
                # Primary sparkle catchlight
                draw.ellipse(
                    [eye_cx - int(2 * scale), eye_y - eye_h + int(4 * scale),
                     eye_cx + int(6 * scale), eye_y - eye_h + int(11 * scale)],
                    fill=(255, 255, 255, 255),
                )
                # Secondary subtle twinkle
                draw.ellipse(
                    [eye_cx - int(6 * scale), eye_y + int(4 * scale),
                     eye_cx - int(2 * scale), eye_y + int(8 * scale)],
                    fill=(255, 255, 255, 190),
                )

        # 10. Rosy Anime Blush Ovals
        blush_y = eye_y + int(13 * scale)
        blush_w = int(13 * scale)
        blush_h = int(6 * scale)
        draw.ellipse([cx - eye_span - blush_w, blush_y - blush_h, cx - eye_span + blush_w, blush_y + blush_h], fill=c_blush)
        draw.ellipse([cx + eye_span - blush_w, blush_y - blush_h, cx + eye_span + blush_w, blush_y + blush_h], fill=c_blush)

        # 11. Delicate Anime Mouth & Lipsync Modulation
        mouth_y = eye_y + int(20 * scale)
        if self.lipsync_mouth_open > 0.15:
            open_h = int((4 + self.lipsync_mouth_open * 12) * scale)
            open_w = int(8 * scale)
            draw.ellipse(
                [cx - open_w, mouth_y - open_h // 2, cx + open_w, mouth_y + open_h // 2],
                fill=(190, 24, 93, 255),
                outline=(140, 15, 65, 255),
                width=int(2 * scale),
            )
            # Little tongue
            draw.chord(
                [cx - int(open_w * 0.7), mouth_y, cx + int(open_w * 0.7), mouth_y + open_h // 2],
                start=0, end=180,
                fill=(244, 114, 182, 255),
            )
        else:
            # Cute anime gentle smile
            draw.arc(
                [cx - int(6 * scale), mouth_y - int(2 * scale), cx + int(6 * scale), mouth_y + int(5 * scale)],
                start=20, end=160,
                fill=c_obsidian,
                width=int(3 * scale),
            )

        # 12. Soft Anime Hair - Rounded Hair Dome on top of head
        draw.chord(
            [cx - head_rw - int(4 * scale), head_cy - head_rh - int(8 * scale),
             cx + head_rw + int(4 * scale), head_cy + int(10 * scale)],
            start=180, end=360,
            fill=c_hair,
        )

        # Side Locks (framing cheeks smoothly, overlapping seamlessly)
        draw.polygon(
            [(cx - head_rw - int(2 * scale), head_cy - int(10 * scale)),
             (cx - int(head_rw * 1.08), head_cy + int(46 * scale)),
             (cx - int(head_rw * 0.65), head_cy + int(20 * scale)),
             (cx - int(head_rw * 0.7), head_cy - int(4 * scale))],
            fill=c_hair,
        )
        draw.polygon(
            [(cx + head_rw + int(2 * scale), head_cy - int(10 * scale)),
             (cx + int(head_rw * 1.08), head_cy + int(46 * scale)),
             (cx + int(head_rw * 0.65), head_cy + int(20 * scale)),
             (cx + int(head_rw * 0.7), head_cy - int(4 * scale))],
            fill=c_hair,
        )

        # Forehead Fringe (soft curve across forehead, perfectly bounded within the hair dome)
        bangs_points = [
            (cx - head_rw, head_cy - int(6 * scale)),
            (cx - int(34 * scale), head_cy - int(1 * scale)),
            (cx - int(22 * scale), head_cy - int(7 * scale)),
            (cx - int(10 * scale), head_cy),
            (cx, head_cy - int(6 * scale)),
            (cx + int(10 * scale), head_cy),
            (cx + int(22 * scale), head_cy - int(7 * scale)),
            (cx + int(34 * scale), head_cy - int(1 * scale)),
            (cx + head_rw, head_cy - int(6 * scale)),
            (cx + int(head_rw * 0.8), head_cy - int(head_rh * 0.6)),
            (cx, head_cy - int(head_rh * 0.95)),
            (cx - int(head_rw * 0.8), head_cy - int(head_rh * 0.6)),
        ]
        draw.polygon(bangs_points, fill=c_hair)

        # Soft highlights across hair bangs
        draw.arc(
            [cx - int(head_rw * 0.65), head_cy - int(head_rh * 0.78),
             cx + int(head_rw * 0.65), head_cy - int(head_rh * 0.22)],
            start=215, end=325,
            fill=c_hair_hi,
            width=int(4 * scale),
        )

        # 13. Cat Ears / Ribbon Clips (sits atop the fluffy hair)
        ear_h = int(32 * scale)
        # Left ear
        draw.polygon(
            [(cx - int(38 * scale), head_cy - int(24 * scale)),
             (cx - int(27 * scale), head_cy - int(24 * scale) - ear_h),
             (cx - int(12 * scale), head_cy - int(32 * scale))],
            fill=c_hair,
        )
        draw.polygon(
            [(cx - int(33 * scale), head_cy - int(26 * scale)),
             (cx - int(26 * scale), head_cy - int(24 * scale) - int(ear_h * 0.72)),
             (cx - int(18 * scale), head_cy - int(30 * scale))],
            fill=c_ribbon,
        )
        # Right ear
        draw.polygon(
            [(cx + int(12 * scale), head_cy - int(32 * scale)),
             (cx + int(27 * scale), head_cy - int(24 * scale) - ear_h),
             (cx + int(38 * scale), head_cy - int(24 * scale))],
            fill=c_hair,
        )
        draw.polygon(
            [(cx + int(18 * scale), head_cy - int(30 * scale)),
             (cx + int(26 * scale), head_cy - int(24 * scale) - int(ear_h * 0.72)),
             (cx + int(33 * scale), head_cy - int(26 * scale))],
            fill=c_ribbon,
        )

        # 14. Floating Manga Speech Bubble (floating comfortably above cat ears)
        if self.speech_bubble.visible:
            anchor_x = cx
            anchor_y = head_cy - head_rh - ear_h - int(10 * scale)
            self.speech_bubble.render_onto(big_img, anchor_x=anchor_x, anchor_y=anchor_y, max_bubble_w=int(215 * scale))

        # Downsample with Lanczos filter for razor-sharp anti-aliased perfection
        final_img = big_img.resize((self.width, self.height), Image.Resampling.LANCZOS)
        return final_img

    def capture_viewport(self) -> Image.Image:
        """Returns the current rendered RGBA frame."""
        if self._current_frame is None:
            self._current_frame = self.render_frame()
        return self._current_frame.copy()

    def get_state(self) -> Dict[str, Any]:
        """Telemetry summary of desktop mascot."""
        nx, ny = self.physics.to_normalized()
        return {
            "x": int(self.physics.x),
            "y": int(self.physics.y),
            "normalized_x": nx,
            "normalized_y": ny,
            "state": self.physics.state_name,
            "is_grounded": self.physics.is_grounded,
            "is_perched": self.physics.is_perched,
            "is_falling": self.physics.is_falling,
            "is_dancing": self.is_dancing,
            "voice_mic_active": self.voice_mic_active,
            "speech_visible": self.speech_bubble.visible,
            "speech_text": self.speech_bubble.text if self.speech_bubble.visible else "",
        }

    # -------------------------------------------------------------------------
    # Win32 Window Management
    # -------------------------------------------------------------------------
    def _sync_window_position(self) -> None:
        """Updates Win32 window position on desktop."""
        if self.is_headless or not IS_WINDOWS or not self.hwnd:
            return

        try:
            user32.SetWindowPos(
                self.hwnd,
                HWND_TOPMOST,
                int(self.physics.x),
                int(self.physics.y),
                self.width,
                self.height,
                SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        except Exception:
            pass

    def _update_layered_window(self, frame: Image.Image) -> None:
        """Pushes 32-bit premultiplied BGRA frame to Win32 layered window."""
        if self.is_headless or not IS_WINDOWS or not self.hwnd:
            return

        try:
            # Allocate DC and DIB section if needed
            if self._mem_dc is None:
                screen_dc = user32.GetDC(0)
                self._mem_dc = gdi32.CreateCompatibleDC(screen_dc)
                bmi = BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = self.width
                bmi.bmiHeader.biHeight = -self.height  # Top-down DIB
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = 0  # BI_RGB
                self._bits_ptr = ctypes.c_void_p()
                self._hbitmap = gdi32.CreateDIBSection(
                    self._mem_dc, ctypes.byref(bmi), 0, ctypes.byref(self._bits_ptr), 0, 0
                )
                self._old_bmp = gdi32.SelectObject(self._mem_dc, self._hbitmap)
                user32.ReleaseDC(0, screen_dc)

            w, h = self.width, self.height
            try:
                import numpy as np
                arr = np.frombuffer(frame.tobytes(), dtype=np.uint8).reshape((h, w, 4))
                alpha = arr[:, :, 3].astype(np.uint16)
                bgra = np.empty_like(arr)
                bgra[:, :, 0] = (arr[:, :, 2].astype(np.uint16) * alpha // 255).astype(np.uint8)  # B
                bgra[:, :, 1] = (arr[:, :, 1].astype(np.uint16) * alpha // 255).astype(np.uint8)  # G
                bgra[:, :, 2] = (arr[:, :, 0].astype(np.uint16) * alpha // 255).astype(np.uint8)  # R
                bgra[:, :, 3] = arr[:, :, 3]  # A
                raw_bytes = bgra.tobytes()
            except Exception:
                raw = bytearray(frame.tobytes())
                for i in range(0, len(raw), 4):
                    r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
                    raw[i] = (b * a) // 255
                    raw[i + 1] = (g * a) // 255
                    raw[i + 2] = (r * a) // 255
                    raw[i + 3] = a
                raw_bytes = bytes(raw)

            if self._bits_ptr:
                ctypes.memmove(self._bits_ptr, raw_bytes, len(raw_bytes))

            pt_dst = POINT(int(self.physics.x), int(self.physics.y))
            sz = SIZE(self.width, self.height)
            pt_src = POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

            user32.UpdateLayeredWindow(
                self.hwnd,
                0,
                ctypes.byref(pt_dst),
                ctypes.byref(sz),
                self._mem_dc,
                ctypes.byref(pt_src),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
        except Exception as e:
            logger.debug(f"[YunaPet] UpdateLayeredWindow failed: {e}")

    def start(self, run_loop: bool = True) -> None:
        """Starts mascot physics and rendering loops."""
        self._running = True
        self.step(0.016)

        if not self.is_headless and IS_WINDOWS:
            self._start_win32_window()

        if run_loop and not self._thread:
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stops mascot loops and closes window."""
        self._running = False
        if self.hwnd and IS_WINDOWS:
            try:
                user32.PostMessageW(self.hwnd, WM_DESTROY, 0, 0)
            except Exception:
                pass
            self.hwnd = None

        if IS_WINDOWS and self._mem_dc:
            try:
                if self._old_bmp:
                    gdi32.SelectObject(self._mem_dc, self._old_bmp)
                if self._hbitmap:
                    gdi32.DeleteObject(self._hbitmap)
                gdi32.DeleteDC(self._mem_dc)
            except Exception:
                pass
            self._mem_dc = None
            self._hbitmap = None
            self._bits_ptr = None

    def _run_loop(self) -> None:
        """Internal 60 FPS update loop with Win32 message pumping."""
        last_t = time.time()
        msg = wintypes.MSG() if IS_WINDOWS else None

        while self._running:
            # Pump Win32 messages
            if not self.is_headless and IS_WINDOWS and self.hwnd:
                while user32.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 1):
                    if msg.message == 0x0012:  # WM_QUIT
                        self._running = False
                        break
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))

            if not self._running:
                break

            now = time.time()
            dt = min(0.1, max(0.001, now - last_t))
            last_t = now

            self.step(dt)

            # Throttle when sitting/idle to save CPU
            target_fps = 15 if self.physics.state_name in ("sit", "sleep") else 60
            sleep_time = max(0.001, (1.0 / target_fps) - (time.time() - now))
            time.sleep(sleep_time)

    def _start_win32_window(self) -> None:
        """Creates transparent borderless topmost layered window."""
        if not IS_WINDOWS:
            return

        # Register window class and create window
        try:
            LRESULT = ctypes.c_longlong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM)

            def wnd_proc(hwnd, msg, wparam, lparam):
                if msg == WM_LBUTTONDOWN:
                    mx = ctypes.c_short(lparam & 0xFFFF).value
                    my = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                    self.on_mouse_down(int(self.physics.x) + mx, int(self.physics.y) + my)
                    user32.SetCapture(hwnd)
                    return 0
                elif msg == WM_MOUSEMOVE:
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    self.on_mouse_move(pt.x, pt.y)
                    return 0
                elif msg == WM_LBUTTONUP:
                    user32.ReleaseCapture()
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    self.on_mouse_up(pt.x, pt.y)
                    return 0
                elif msg == WM_LBUTTONDBLCLK:
                    self.on_double_click()
                    return 0
                elif msg == WM_RBUTTONUP:
                    self.on_right_click()
                    return 0
                elif msg == WM_DESTROY:
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wnd_proc_ref = WNDPROC(wnd_proc)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", ctypes.c_uint),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HCURSOR),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            h_inst = kernel32.GetModuleHandleW(None)
            cls_name = f"YunaDesktopPet_{os.getpid()}"

            wc = WNDCLASSW()
            wc.style = 0x0008  # CS_DBLCLKS
            wc.lpfnWndProc = self._wnd_proc_ref
            wc.hInstance = h_inst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            self.hwnd = user32.CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED,
                cls_name,
                "YunaDesktopPet",
                WS_POPUP | WS_VISIBLE,
                int(self.physics.x),
                int(self.physics.y),
                self.width,
                self.height,
                0,
                0,
                h_inst,
                None,
            )
            if self.hwnd and self._current_frame:
                self._update_layered_window(self._current_frame)
        except Exception as e:
            logger.debug(f"[YunaPet] Win32 window creation failed, running headless: {e}")
            self.hwnd = None
