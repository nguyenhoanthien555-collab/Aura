"""
Unit tests for Win32 Glowing Screen Edge HUD Overlay (Phase 5A).
"""

from __future__ import annotations

import os
import sys
import time
import pytest

from core.overlay import (
    IS_WINDOWS,
    PALETTES,
    ScreenEdgeOverlay,
    build_premultiplied_border_buffer,
    glowing_screen_edge,
)


def test_buffer_gradient_math_and_premultiplied_alpha_invariants():
    """Verify buffer dimensions, center transparency, edge glow, and premultiplied invariant."""
    w, h, t = 400, 300, 20
    buf = build_premultiplied_border_buffer(w, h, thickness=t, color_mode="purple")

    assert len(buf) == w * h * 4

    # 1. Center pixel must be 100% transparent (alpha=0, B=G=R=0)
    center_x, center_y = w // 2, h // 2
    c_idx = (center_y * w + center_x) * 4
    b, g, r, a = buf[c_idx], buf[c_idx + 1], buf[c_idx + 2], buf[c_idx + 3]
    assert a == 0
    assert b == 0 and g == 0 and r == 0

    # 2. Inner edge (d = 0, top-left corner or top edge) must have high alpha >= 220
    edge_idx = 0
    eb, eg, er, ea = buf[edge_idx], buf[edge_idx + 1], buf[edge_idx + 2], buf[edge_idx + 3]
    assert ea >= 220

    # 3. Premultiplied invariant check on all pixels: B <= a, G <= a, R <= a
    # Sample along a vertical strip through the top border
    for y in range(t):
        idx = (y * w + 50) * 4
        pb, pg, pr, pa = buf[idx], buf[idx + 1], buf[idx + 2], buf[idx + 3]
        assert pb <= pa, f"B ({pb}) > Alpha ({pa}) at y={y}"
        assert pg <= pa, f"G ({pg}) > Alpha ({pa}) at y={y}"
        assert pr <= pa, f"R ({pr}) > Alpha ({pa}) at y={y}"

    # Alpha must decay as y goes from 4 to t-1
    alpha_at_4 = buf[(4 * w + 50) * 4 + 3]
    alpha_at_15 = buf[(15 * w + 50) * 4 + 3]
    assert alpha_at_4 > alpha_at_15, f"Expected decay: {alpha_at_4} should be > {alpha_at_15}"


def test_color_palettes_support():
    """Verify different color modes produce valid buffers with correct premultiplied values."""
    for mode in ["purple", "amber", "emerald"]:
        buf = build_premultiplied_border_buffer(200, 150, thickness=10, color_mode=mode)
        assert len(buf) == 200 * 150 * 4
        # Top-left pixel should be non-zero
        assert buf[3] >= 200


@pytest.mark.skipif(not IS_WINDOWS, reason="Win32 layered window overlay requires Windows host")
def test_overlay_lifecycle_and_thread_safety():
    """Verify overlay thread creation, visibility toggling, color modes, and clean shutdown."""
    overlay = ScreenEdgeOverlay(thickness=20, color_mode="purple", stealth_mode=True, pulse=True)
    try:
        overlay.start(timeout=3.0)
        assert overlay.is_visible()
        assert overlay.hwnd is not None

        # Verify thread is alive and running
        assert overlay._thread is not None and overlay._thread.is_alive()

        # Toggle modes
        overlay.set_stealth_mode(False)
        assert overlay.stealth_mode is False

        overlay.set_color_mode("amber")
        assert overlay.color_mode == "amber"

        # Hide and show
        overlay.hide()
        assert not overlay.is_visible()

        overlay.show()
        assert overlay.is_visible()
    finally:
        overlay.close()
        assert not overlay.is_visible()
        assert overlay.hwnd is None


@pytest.mark.skipif(not IS_WINDOWS, reason="Win32 layered window overlay requires Windows host")
def test_overlay_context_manager():
    """Verify context manager cleanly opens and guarantees closure even on exceptions."""
    overlay_ref = None
    with ScreenEdgeOverlay(thickness=15, pulse=False) as overlay:
        overlay_ref = overlay
        assert overlay.is_visible()
        assert overlay.hwnd is not None

    # After exit, overlay must be closed
    assert not overlay_ref.is_visible()
    assert overlay_ref.hwnd is None

    # Test with exception inside context
    try:
        with ScreenEdgeOverlay(thickness=15, pulse=False) as overlay2:
            overlay_ref2 = overlay2
            assert overlay2.is_visible()
            raise RuntimeError("Test exception inside overlay block")
    except RuntimeError:
        pass

    assert not overlay_ref2.is_visible()
    assert overlay_ref2.hwnd is None


@pytest.mark.skipif(not IS_WINDOWS, reason="Win32 layered window overlay requires Windows host")
def test_win32_window_styles_and_attributes():
    """Verify WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_TOPMOST, and WS_EX_NOACTIVATE bits."""
    import ctypes

    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000

    with ScreenEdgeOverlay(thickness=15, pulse=False) as overlay:
        hwnd = overlay.hwnd
        assert hwnd is not None

        ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        assert ex_style & WS_EX_TOPMOST != 0, "Missing WS_EX_TOPMOST"
        assert ex_style & WS_EX_TRANSPARENT != 0, "Missing WS_EX_TRANSPARENT (click-through)"
        assert ex_style & WS_EX_LAYERED != 0, "Missing WS_EX_LAYERED"
        assert ex_style & WS_EX_NOACTIVATE != 0, "Missing WS_EX_NOACTIVATE"
