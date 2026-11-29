"""
Coordinate translation layer for Computer Use.

Translates between normalized coordinate space ([0, 1000] x [0, 1000],
standardized by Anthropic and multimodal vision agents) and physical
pixel coordinates on the user's display, honoring DPI awareness and
multi-monitor bounds.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any

from core.logger import logger

try:
    import coordinates_rs as _rust_coords
except ImportError:
    _rust_coords = None

NORMALIZED_MAX = 1000


@dataclass(frozen=True)
class ScreenBounds:
    """Represents rectangular screen dimensions and origins."""

    x: int = 0
    y: int = 0
    width: int = 1920
    height: int = 1080

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height


def get_screen_bounds(virtual: bool = False) -> ScreenBounds:
    """
    Detect the current screen bounds via Windows user32 API,
    or fallback to standard 1080p if unavailable.
    """
    if sys.platform != "win32":
        return ScreenBounds(0, 0, 1920, 1080)

    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int

        if virtual:
            # SM_XVIRTUALSCREEN = 76, SM_YVIRTUALSCREEN = 77,
            # SM_CXVIRTUALSCREEN = 78, SM_CYVIRTUALSCREEN = 79
            x = user32.GetSystemMetrics(76)
            y = user32.GetSystemMetrics(77)
            w = user32.GetSystemMetrics(78)
            h = user32.GetSystemMetrics(79)
            if w > 0 and h > 0:
                return ScreenBounds(x, y, w, h)

        # Primary monitor: SM_CXSCREEN = 0, SM_CYSCREEN = 1
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        if w > 0 and h > 0:
            return ScreenBounds(0, 0, w, h)

    except Exception as err:
        logger.debug("Could not read screen bounds from user32: %s", err)

    return ScreenBounds(0, 0, 1920, 1080)


class CoordinateTransformer:
    """
    Translates coordinates between normalized space [0, 1000]
    and actual screen pixels.
    """

    def __init__(
        self,
        bounds: ScreenBounds | tuple[int, int, int, int] | None = None,
        normalized_max: int = NORMALIZED_MAX,
    ):
        if bounds is None:
            self._bounds = get_screen_bounds()
        elif isinstance(bounds, tuple):
            self._bounds = ScreenBounds(*bounds)
        else:
            self._bounds = bounds

        self.normalized_max = normalized_max

    @property
    def bounds(self) -> ScreenBounds:
        return self._bounds

    def update_bounds(
        self,
        bounds: ScreenBounds | tuple[int, int, int, int] | dict[str, int],
    ) -> None:
        """Dynamically update active screen/viewport bounds per frame/orientation."""
        if isinstance(bounds, ScreenBounds):
            self._bounds = bounds
        elif isinstance(bounds, tuple):
            self._bounds = ScreenBounds(*bounds)
        elif isinstance(bounds, dict):
            x = int(bounds.get("x", 0))
            y = int(bounds.get("y", 0))
            w = int(bounds.get("width", 1920))
            h = int(bounds.get("height", 1080))
            self._bounds = ScreenBounds(x, y, w, h)
        else:
            raise ValueError(f"Unsupported bounds format: {bounds}")

    def normalize_bounds(
        self,
        bounds: tuple[int, int, int, int] | list[int],
    ) -> tuple[int, int, int, int]:
        """
        Convert a rectangular bounding box [left, top, right, bottom] in physical pixels
        into normalized [0, normalized_max] space.
        """
        if len(bounds) != 4:
            raise ValueError(f"Expected 4 values [left, top, right, bottom], got {bounds}")
        left, top, right, bottom = bounds
        nl, nt = self.to_normalized(left, top)
        nr, nb = self.to_normalized(right, bottom)
        return (nl, nt, nr, nb)

    def to_pixels(
        self,
        x: float | int,
        y: float | int,
        normalized: bool | None = None,
    ) -> tuple[int, int]:
        """
        Convert coordinates to physical pixel values (Rust accelerated).

        If `normalized` is True: explicitly treated as normalized [0, normalized_max].
        If `normalized` is False: treated as raw pixels.
        If `normalized` is None (default):
            - If x > normalized_max or y > normalized_max: auto-detected as pixels.
            - If 0 <= x <= normalized_max and 0 <= y <= normalized_max: treated as normalized.
            - Otherwise: treated as raw pixels.
        """
        if _rust_coords is not None:
            try:
                return _rust_coords.to_pixels(
                    float(x),
                    float(y),
                    self._bounds.x,
                    self._bounds.y,
                    self._bounds.width,
                    self._bounds.height,
                    self.normalized_max,
                    normalized,
                )
            except Exception:
                pass

        is_norm = normalized
        if is_norm is None:
            if x > self.normalized_max or y > self.normalized_max:
                is_norm = False
            elif 0 <= x <= self.normalized_max and 0 <= y <= self.normalized_max:
                is_norm = True
            else:
                is_norm = False

        if is_norm:
            px = self._bounds.x + round((float(x) / self.normalized_max) * self._bounds.width)
            py = self._bounds.y + round((float(y) / self.normalized_max) * self._bounds.height)
        else:
            px = round(float(x))
            py = round(float(y))

        # Clamp to bounds
        clamped_x = max(self._bounds.x, min(px, self._bounds.right - 1))
        clamped_y = max(self._bounds.y, min(py, self._bounds.bottom - 1))
        return clamped_x, clamped_y

    def to_normalized(self, x_pixel: int | float, y_pixel: int | float) -> tuple[int, int]:
        """Convert physical pixel coordinates into normalized [0, normalized_max] space (Rust accelerated)."""
        if _rust_coords is not None:
            try:
                return _rust_coords.to_normalized(
                    float(x_pixel),
                    float(y_pixel),
                    self._bounds.x,
                    self._bounds.y,
                    self._bounds.width,
                    self._bounds.height,
                    self.normalized_max,
                )
            except Exception:
                pass

        if self._bounds.width <= 0 or self._bounds.height <= 0:
            return 0, 0

        rel_x = float(x_pixel) - self._bounds.x
        rel_y = float(y_pixel) - self._bounds.y

        norm_x = round((rel_x / self._bounds.width) * self.normalized_max)
        norm_y = round((rel_y / self._bounds.height) * self.normalized_max)

        clamped_norm_x = max(0, min(norm_x, self.normalized_max))
        clamped_norm_y = max(0, min(norm_y, self.normalized_max))
        return clamped_norm_x, clamped_norm_y

    def transform_tool_arguments(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """
        Inspect tool call arguments and transform coordinate fields if present.
        Supports desktop mouse tools and mobile tap/swipe tools.
        """
        args = dict(arguments)

        # Single-point tools: click_mouse, move_mouse, hover_mouse, scroll_mouse, android.tap
        if "x" in args and "y" in args:
            x_val, y_val = args["x"], args["y"]
            if isinstance(x_val, (int, float)) and isinstance(y_val, (int, float)):
                px, py = self.to_pixels(x_val, y_val)
                args["x"] = px
                args["y"] = py

        # Two-point tools: drag_mouse, android.swipe
        if "start_x" in args and "start_y" in args:
            sx, sy = args["start_x"], args["start_y"]
            if isinstance(sx, (int, float)) and isinstance(sy, (int, float)):
                spx, spy = self.to_pixels(sx, sy)
                args["start_x"] = spx
                args["start_y"] = spy

        if "end_x" in args and "end_y" in args:
            ex, ey = args["end_x"], args["end_y"]
            if isinstance(ex, (int, float)) and isinstance(ey, (int, float)):
                epx, epy = self.to_pixels(ex, ey)
                args["end_x"] = epx
                args["end_y"] = epy

        return args
