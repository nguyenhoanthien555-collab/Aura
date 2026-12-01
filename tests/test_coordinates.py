"""
Unit tests for core/coordinates.py
"""

import pytest
from core.coordinates import CoordinateTransformer, ScreenBounds, get_screen_bounds


def test_screen_bounds_properties():
    b = ScreenBounds(x=100, y=200, width=1920, height=1080)
    assert b.right == 2020
    assert b.bottom == 1280


def test_get_screen_bounds_returns_valid_bounds():
    bounds = get_screen_bounds()
    assert isinstance(bounds, ScreenBounds)
    assert bounds.width > 0
    assert bounds.height > 0


def test_to_pixels_normalized_conversion():
    # 1080p: 1920 x 1080
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))

    # Center (500, 500) -> (960, 540)
    px, py = transformer.to_pixels(500, 500)
    assert px == 960
    assert py == 540

    # Top-left (0, 0) -> (0, 0)
    assert transformer.to_pixels(0, 0) == (0, 0)

    # Bottom-right (1000, 1000) -> (1919, 1079) because of clamping to right-1, bottom-1
    assert transformer.to_pixels(1000, 1000) == (1919, 1079)


def test_to_pixels_raw_pixels_auto_detection():
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))

    # (1200, 800) has x > 1000 -> treated as raw pixels
    px, py = transformer.to_pixels(1200, 800)
    assert px == 1200
    assert py == 800


def test_to_pixels_with_offset():
    # Second monitor: x=1920, y=0, w=1920, h=1080
    transformer = CoordinateTransformer(ScreenBounds(1920, 0, 1920, 1080))
    # Center (500, 500) -> (1920 + 960, 540) = (2880, 540)
    px, py = transformer.to_pixels(500, 500)
    assert px == 2880
    assert py == 540


def test_to_normalized_conversion():
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))
    nx, ny = transformer.to_normalized(960, 540)
    assert nx == 500
    assert ny == 500

    nx, ny = transformer.to_normalized(0, 0)
    assert nx == 0
    assert ny == 0


def test_transform_tool_arguments_single_point():
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))
    args = {"x": 500, "y": 500, "button": "left"}
    transformed = transformer.transform_tool_arguments("click_mouse", args)
    assert transformed["x"] == 960
    assert transformed["y"] == 540
    assert transformed["button"] == "left"


def test_transform_tool_arguments_two_points():
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))
    args = {
        "start_x": 100,
        "start_y": 200,
        "end_x": 900,
        "end_y": 800,
        "duration_ms": 300,
    }
    transformed = transformer.transform_tool_arguments("drag_mouse", args)
    assert transformed["start_x"] == 192
    assert transformed["start_y"] == 216
    assert transformed["end_x"] == 1728
    assert transformed["end_y"] == 864
    assert transformed["duration_ms"] == 300

def test_mobile_portrait_coordinates():
    # OPPO Reno6 / standard modern Android phone: 1080 x 2400 portrait
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1080, 2400))
    # Center (500, 500) -> (540, 1200)
    px, py = transformer.to_pixels(500, 500)
    assert px == 540
    assert py == 1200

    # Convert back to normalized
    nx, ny = transformer.to_normalized(540, 1200)
    assert nx == 500
    assert ny == 500


def test_mobile_landscape_rotation():
    # Starts portrait 1080 x 2400
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1080, 2400))
    assert transformer.bounds.width == 1080
    assert transformer.bounds.height == 2400

    # User rotates phone to landscape: 2400 x 1080
    transformer.update_bounds((0, 0, 2400, 1080))
    assert transformer.bounds.width == 2400
    assert transformer.bounds.height == 1080

    px, py = transformer.to_pixels(500, 500)
    assert px == 1200
    assert py == 540


def test_normalize_bounds():
    # 1080 x 2400 screen
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1080, 2400))
    # Node rect: left=108, top=240, right=540, bottom=1200
    norm_rect = transformer.normalize_bounds([108, 240, 540, 1200])
    assert norm_rect == (100, 100, 500, 500)


def test_transform_tool_arguments_mobile_tap_and_swipe():
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1080, 2400))
    tap_args = {"x": 500, "y": 250, "text": "Search"}
    transformed_tap = transformer.transform_tool_arguments("android.tap", tap_args)
    assert transformed_tap["x"] == 540
    assert transformed_tap["y"] == 600
    assert transformed_tap["text"] == "Search"

    swipe_args = {
        "start_x": 500,
        "start_y": 800,
        "end_x": 500,
        "end_y": 200,
        "duration_ms": 400,
    }
    transformed_swipe = transformer.transform_tool_arguments("android.swipe", swipe_args)
    assert transformed_swipe["start_x"] == 540
    assert transformed_swipe["start_y"] == 1920
    assert transformed_swipe["end_x"] == 540
    assert transformed_swipe["end_y"] == 480
    assert transformed_swipe["duration_ms"] == 400

