"""
YUNA Desktop AI Companion: Spatial Desktop Physics & Window Collision Engine.
Inspired by Capri (CapriCore) and Kyndred.

Handles:
- Taskbar floor detection (Win32 Shell_TrayWnd).
- Active foreground window & open window detection (GetForegroundWindow, GetWindowRect).
- Free-fall gravity physics with terminal velocity and landing collision resolution.
- Window perching: Yuna can walk along the taskbar floor, climb onto active window title bars,
  and sit with dangling legs while the user codes.
- Autonomous wander behavior along surfaces with boundary turnaround.
- Integration with coordinates_rs for screen coordinate transformations.
"""

from __future__ import annotations

import math
import os
import random
import sys
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple

from core.logger import logger

# Rust native coordinate transform
try:
    import coordinates_rs as _rust_coords
except ImportError:
    _rust_coords = None

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]


@dataclass
class PhysicalRect:
    """Represents rectangular window/screen bounds."""
    left: int
    top: int
    right: int
    bottom: int
    title: str = ""
    hwnd: int = 0

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass
class CollisionSurface:
    """
    A horizontal landing surface (Taskbar top, Window title bar, Screen floor).
    """
    y: int
    x_min: int
    x_max: int
    kind: str  # "taskbar", "window_title", "screen_floor"
    title: str = ""
    hwnd: int = 0

    @property
    def width(self) -> int:
        return max(0, self.x_max - self.x_min)


def get_screen_dimensions() -> Tuple[int, int]:
    """Get primary display dimensions (width, height)."""
    if IS_WINDOWS:
        try:
            w = user32.GetSystemMetrics(0)  # SM_CXSCREEN
            h = user32.GetSystemMetrics(1)  # SM_CYSCREEN
            if w > 0 and h > 0:
                return w, h
        except Exception:
            pass
    return 1920, 1080


def get_taskbar_surface() -> CollisionSurface:
    """
    Detect the Windows Taskbar (Shell_TrayWnd) surface.
    Falls back to screen floor (h - 48) if undetectable.
    """
    screen_w, screen_h = get_screen_dimensions()

    if IS_WINDOWS:
        try:
            hwnd = user32.FindWindowW("Shell_TrayWnd", None)
            if hwnd:
                rect = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    # Taskbar at bottom: surface y is rect.top
                    if rect.top > screen_h // 2:
                        return CollisionSurface(
                            y=int(rect.top),
                            x_min=int(rect.left),
                            x_max=int(rect.right),
                            kind="taskbar",
                            title="Taskbar",
                            hwnd=int(hwnd),
                        )
                    # Taskbar at top: surface y is rect.bottom
                    elif rect.bottom < screen_h // 2:
                        return CollisionSurface(
                            y=screen_h - 48,
                            x_min=0,
                            x_max=screen_w,
                            kind="screen_floor",
                            title="Screen Floor",
                            hwnd=0,
                        )
        except Exception as e:
            logger.debug(f"[DesktopPhysics] Taskbar query failed: {e}")

    # Fallback to standard bottom taskbar
    return CollisionSurface(
        y=screen_h - 48,
        x_min=0,
        x_max=screen_w,
        kind="taskbar",
        title="Taskbar (Fallback)",
        hwnd=0,
    )


def get_foreground_window_surface() -> Optional[CollisionSurface]:
    """
    Detect active foreground window (e.g. VS Code, Terminal) title bar.
    """
    if not IS_WINDOWS:
        return None

    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return None

        # Check if minimized
        if user32.IsIconic(hwnd):
            return None

        # Ignore Shell_TrayWnd as foreground
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        if buf.value in ("Shell_TrayWnd", "Progman", "WorkerW"):
            return None

        # Get window text
        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            title_buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title_buf, length + 1)
            title = title_buf.value

        rect = RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            # Ignore tiny or off-screen windows
            if rect.right - rect.left < 100 or rect.bottom - rect.top < 60:
                return None
            return CollisionSurface(
                y=int(rect.top),
                x_min=int(rect.left),
                x_max=int(rect.right),
                kind="window_title",
                title=title,
                hwnd=int(hwnd),
            )
    except Exception as e:
        logger.debug(f"[DesktopPhysics] Foreground window query failed: {e}")

    return None


class DesktopPhysicsEngine:
    """
    2D spatial physics and collision engine for Yuna Desktop Mascot.
    Supports gravity, drag-and-drop, perching on windows, taskbar walking,
    and coordinate normalization via coordinates_rs.
    """

    def __init__(
        self,
        pet_width: int = 240,
        pet_height: int = 280,
        gravity: float = 980.0,
        terminal_velocity: float = 1400.0,
        wander_speed: float = 60.0,
        initial_x: Optional[float] = None,
        initial_y: Optional[float] = None,
    ):
        self.pet_width = pet_width
        self.pet_height = pet_height
        self.gravity = gravity
        self.terminal_velocity = terminal_velocity
        self.wander_speed = wander_speed

        screen_w, screen_h = get_screen_dimensions()
        self.screen_width = screen_w
        self.screen_height = screen_h

        # Default spawn near bottom right above taskbar
        taskbar = get_taskbar_surface()
        self.x: float = float(initial_x if initial_x is not None else screen_w - pet_width - 80)
        self.y: float = float(initial_y if initial_y is not None else taskbar.y - pet_height)

        self.vx: float = 0.0
        self.vy: float = 0.0

        self.is_falling: bool = False
        self.is_grounded: bool = True
        self.is_perched: bool = False
        self.is_dragging: bool = False
        self.current_surface: Optional[CollisionSurface] = taskbar
        self.facing_direction: int = -1  # -1 looking left, +1 looking right

        self.state_name: str = "idle"  # idle, walk, sit, fall, poked, sleep, dance
        self.wander_target_x: Optional[float] = None
        self.wander_timer: float = 15.0

    @property
    def feet_y(self) -> float:
        """Y coordinate of pet's feet."""
        return self.y + self.pet_height

    def to_normalized(self) -> Tuple[int, int]:
        """Convert current position to normalized [0, 1000] coordinates."""
        if _rust_coords is not None:
            try:
                nx = _rust_coords.to_normalized(int(self.x), self.screen_width)
                ny = _rust_coords.to_normalized(int(self.y), self.screen_height)
                return nx, ny
            except Exception:
                pass
        nx = int(self.x * 1000 / max(1, self.screen_width))
        ny = int(self.y * 1000 / max(1, self.screen_height))
        return max(0, min(1000, nx)), max(0, min(1000, ny))

    def from_normalized(self, nx: int, ny: int) -> Tuple[float, float]:
        """Convert normalized [0, 1000] coordinates to physical pixels."""
        if _rust_coords is not None:
            try:
                px = _rust_coords.to_pixels(nx, self.screen_width)
                py = _rust_coords.to_pixels(ny, self.screen_height)
                return float(px), float(py)
            except Exception:
                pass
        px = (nx / 1000.0) * self.screen_width
        py = (ny / 1000.0) * self.screen_height
        return px, py

    def get_surfaces(self) -> List[CollisionSurface]:
        """
        Gathers available desktop surfaces: Taskbar + Active Window Title Bar.
        """
        surfaces: List[CollisionSurface] = []
        taskbar = get_taskbar_surface()
        if taskbar:
            surfaces.append(taskbar)

        fg_win = get_foreground_window_surface()
        if fg_win:
            surfaces.append(fg_win)

        # Screen floor fallback
        surfaces.append(
            CollisionSurface(
                y=self.screen_height,
                x_min=0,
                x_max=self.screen_width,
                kind="screen_floor",
                title="Screen Floor",
            )
        )
        return surfaces

    def step(self, dt: float, surfaces: Optional[List[CollisionSurface]] = None) -> None:
        """
        Advance the physics simulation by dt seconds.
        """
        if dt <= 0:
            return

        if self.is_dragging:
            self.vx = 0.0
            self.vy = 0.0
            return

        if surfaces is None:
            surfaces = self.get_surfaces()

        # -------------------------------------------------------------
        # 1. Free-fall gravity & collision
        # -------------------------------------------------------------
        if not self.is_grounded:
            self.vy += self.gravity * dt
            if self.vy > self.terminal_velocity:
                self.vy = self.terminal_velocity

            current_feet = self.feet_y
            next_feet = current_feet + self.vy * dt

            # Look for highest valid surface catching the feet
            landing_surface: Optional[CollisionSurface] = None
            landing_y: float = float("inf")

            for surf in surfaces:
                # Check horizontal overlap: pet center must be within surface bounds
                center_x = self.x + self.pet_width / 2
                if surf.x_min <= center_x <= surf.x_max:
                    # Feet crossing surface downwards from above
                    if current_feet <= surf.y + 4 and next_feet >= surf.y:
                        if surf.y < landing_y:
                            landing_y = surf.y
                            landing_surface = surf

            if landing_surface is not None:
                # Landed!
                self.y = landing_surface.y - self.pet_height
                self.vy = 0.0
                self.is_falling = False
                self.is_grounded = True
                self.current_surface = landing_surface
                self.is_perched = (landing_surface.kind == "window_title")
                self.state_name = "sit" if self.is_perched else "idle"
            else:
                self.y += self.vy * dt
                self.is_falling = True
                self.is_grounded = False
                self.state_name = "fall"

        # -------------------------------------------------------------
        # 2. Grounded validation & surface tracking
        # -------------------------------------------------------------
        if self.is_grounded and self.current_surface is not None:
            surf = self.current_surface
            # If perched on a window title bar:
            if surf.kind == "window_title":
                # Check if surface still exists in the active surfaces list
                surface_still_active = False
                for s in surfaces:
                    if s == surf or (s.kind == "window_title" and (s.hwnd == surf.hwnd or (surf.title and s.title == surf.title))):
                        surface_still_active = True
                        # Synchronize geometry if updated
                        surf.y = s.y
                        surf.x_min = s.x_min
                        surf.x_max = s.x_max
                        break

                if not surface_still_active:
                    # Window closed or disappeared: fall!
                    self.is_grounded = False
                    self.is_perched = False
                    self.is_falling = True
                    self.current_surface = None
                    self.state_name = "fall"
                elif surf.hwnd and IS_WINDOWS:
                    rect = RECT()
                    if user32.IsWindow(surf.hwnd) and not user32.IsIconic(surf.hwnd) and user32.GetWindowRect(surf.hwnd, ctypes.byref(rect)):
                        new_top = int(rect.top)
                        new_left = int(rect.left)
                        new_right = int(rect.right)
                        # Window moved: follow title bar
                        if new_top != surf.y:
                            surf.y = new_top
                            self.y = new_top - self.pet_height
                        surf.x_min = new_left
                        surf.x_max = new_right
                    else:
                        # Window closed or minimized: fall!
                        self.is_grounded = False
                        self.is_perched = False
                        self.is_falling = True
                        self.current_surface = None
                        self.state_name = "fall"

                # Check if pet walked off the surface edge (universal horizontal check)
                if self.is_grounded and self.current_surface is not None:
                    center_x = self.x + self.pet_width / 2
                    if center_x < self.current_surface.x_min - 4 or center_x > self.current_surface.x_max + 4:
                        # Walked off window: fall!
                        self.is_grounded = False
                        self.is_perched = False
                        self.is_falling = True
                        self.current_surface = None
                        self.state_name = "fall"

        # -------------------------------------------------------------
        # 3. Autonomous wander behavior
        # -------------------------------------------------------------
        if self.is_grounded and self.current_surface is not None and not self.is_falling:
            surf = self.current_surface
            self.wander_timer -= dt

            if self.wander_timer <= 0:
                # Reset timer
                self.wander_timer = random.uniform(15.0, 35.0)

                # 50% chance to wander a few steps, 50% chance to sit/idle
                if random.random() < 0.6:
                    # Choose a target x within surface bounds
                    min_x = max(0.0, float(surf.x_min + 10))
                    max_x = min(float(self.screen_width - self.pet_width), float(surf.x_max - self.pet_width - 10))
                    if max_x > min_x:
                        self.wander_target_x = random.uniform(min_x, max_x)
                    else:
                        self.wander_target_x = min_x
                else:
                    self.wander_target_x = None
                    self.state_name = "sit" if self.is_perched else "idle"

            # Execute wander step towards target
            if self.wander_target_x is not None:
                dx = self.wander_target_x - self.x
                if abs(dx) > 4.0:
                    self.state_name = "walk"
                    direction = 1.0 if dx > 0 else -1.0
                    self.facing_direction = int(direction)
                    step_size = min(abs(dx), self.wander_speed * dt)
                    self.x += direction * step_size

                    # Clamp inside screen bounds
                    self.x = max(0.0, min(float(self.screen_width - self.pet_width), self.x))
                else:
                    self.wander_target_x = None
                    self.state_name = "sit" if self.is_perched else "idle"

    def pick_up(self, mouse_x: float, mouse_y: float) -> None:
        """User clicked and started dragging Yuna."""
        self.is_dragging = True
        self.is_grounded = False
        self.is_perched = False
        self.is_falling = False
        self.current_surface = None
        self.vx = 0.0
        self.vy = 0.0
        self.state_name = "fall"

    def drag_to(self, target_x: float, target_y: float) -> None:
        """Update position during drag."""
        self.x = max(0.0, min(float(self.screen_width - self.pet_width), target_x))
        self.y = max(0.0, min(float(self.screen_height - self.pet_height), target_y))

    def drop(self) -> None:
        """User released mouse: free fall begins."""
        self.is_dragging = False
        self.is_falling = True
        self.is_grounded = False
        self.vy = 40.0
        self.state_name = "fall"

    def climb_onto(self, surface: CollisionSurface) -> None:
        """Directly perch onto a window title bar or surface."""
        target_x = surface.x_min + (surface.width - self.pet_width) / 2
        self.x = max(0.0, min(float(self.screen_width - self.pet_width), target_x))
        self.y = surface.y - self.pet_height
        self.vy = 0.0
        self.is_falling = False
        self.is_grounded = True
        self.is_perched = (surface.kind == "window_title")
        self.current_surface = surface
        self.state_name = "sit" if self.is_perched else "idle"

    def walk_to(self, target_x: float) -> None:
        """Commands pet to walk to a target horizontal position."""
        self.wander_target_x = max(0.0, min(float(self.screen_width - self.pet_width), target_x))
        if self.wander_target_x != self.x:
            self.facing_direction = 1 if self.wander_target_x > self.x else -1
        self.state_name = "walk"
