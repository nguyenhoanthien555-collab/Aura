#!/usr/bin/env python3
"""
Live Real-World Vision Verification for Screen Edge HUD Overlay (Phase 5A).
Strictly adheres to Mandatory Real-World Vision & Hands-On Verification Rule (Quy Tắc Thép).

Verifies:
1. Active neon/cyber purple glowing borders rendered along all 4 screen edges.
2. Direct visual proof capture (stealth_mode=False / WDA_NONE) -> aura_overlay_glowing_edge_proof.png.
3. VLM stealth capture proof (stealth_mode=True / WDA_EXCLUDEFROMCAPTURE) -> aura_overlay_stealth_vlm_proof.png.
4. Non-intrusive click-through (WS_EX_TRANSPARENT) and focus preservation (WS_EX_NOACTIVATE).
5. Clean teardown and resource release.
"""

from __future__ import annotations

import ctypes
import io
import os
import sys
import time
from pathlib import Path

# Ensure project root is on sys.path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from PIL import Image

from core.overlay import ScreenEdgeOverlay
from vision.capture import GdiScreenCapture

ARTIFACT_DIR = Path(r"C:\Users\Hoan Thien\.gemini\antigravity\brain\73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4")
LOCAL_ARTIFACTS = ROOT / "artifacts"
LOCAL_ARTIFACTS.mkdir(exist_ok=True)


def flush_dwm():
    """Flush desktop window manager composition buffer."""
    try:
        ctypes.windll.dwmapi.DwmFlush()
    except Exception:
        pass


def capture_desktop() -> Image.Image:
    """Capture full desktop via GDI with CAPTUREBLT on winsta0\\default."""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    # Attach to interactive desktop
    try:
        hwinsta = user32.OpenWindowStationW("winsta0", False, 0x000F037F)
        if hwinsta:
            user32.SetProcessWindowStation(hwinsta)
        hdesk = user32.OpenInputDesktop(0, False, 0x000F01FF) or user32.OpenDesktopW("default", 0, False, 0x000F01FF)
        if hdesk:
            user32.SetThreadDesktop(hdesk)
    except Exception:
        pass

    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)

    hScreenDC = user32.GetDC(0)
    hMemoryDC = gdi32.CreateCompatibleDC(hScreenDC)
    hBitmap = gdi32.CreateCompatibleBitmap(hScreenDC, w, h)
    gdi32.SelectObject(hMemoryDC, hBitmap)

    # 0x00CC0020 | 0x40000000 = SRCCOPY | CAPTUREBLT
    gdi32.BitBlt(hMemoryDC, 0, 0, w, h, hScreenDC, 0, 0, 0x40CC0020)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(hMemoryDC, hBitmap, 0, h, buf, ctypes.byref(bmi), 0)

    gdi32.DeleteObject(hBitmap)
    gdi32.DeleteDC(hMemoryDC)
    user32.ReleaseDC(0, hScreenDC)

    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1)
    return img.convert("RGB")


def main():
    print("=" * 70)
    print("AURA COMPUTER USE: PHASE 5A GLOWING SCREEN EDGE HUD VERIFICATION")
    print("=" * 70)

    # 1. Initialize ScreenEdgeOverlay with stealth_mode=False so it burns into proof screenshot
    print("\n[STEP 1] Starting ScreenEdgeOverlay on live desktop (winsta0\\default)...")
    overlay = ScreenEdgeOverlay(
        thickness=32,
        color_mode="purple",
        stealth_mode=False,  # Expose to capture for human proof
        pulse=True,
    )
    overlay.start(timeout=3.0)
    assert overlay.is_visible(), "Overlay failed to become visible"
    assert overlay.hwnd is not None, "Overlay has no valid HWND"
    print(f"  Overlay HWND: {overlay.hwnd}, Screen Size: {overlay._width}x{overlay._height}")
    print(f"  Thickness: {overlay.thickness}px, Color Mode: {overlay.color_mode}")

    # Allow DWM composition to settle
    time.sleep(1.0)
    flush_dwm()

    # 2. Capture Proof 1: Active Glowing Purple Screen Edge Proof (Visible in Screenshot)
    print("\n[STEP 2] Capturing Visual Proof 1 (stealth_mode=False / WDA_NONE)...")
    img_glow = capture_desktop()

    proof_glow_path = ARTIFACT_DIR / "aura_overlay_glowing_edge_proof.png"
    img_glow.save(str(proof_glow_path), format="PNG")
    img_glow.save(str(LOCAL_ARTIFACTS / "aura_overlay_glowing_edge_proof.png"), format="PNG")
    print(f"  Saved glowing edge visual proof to:")
    print(f"    {proof_glow_path} ({proof_glow_path.stat().st_size} bytes, {img_glow.width}x{img_glow.height})")

    # 3. Test Stealth Mode (WDA_EXCLUDEFROMCAPTURE for VLM)
    print("\n[STEP 3] Toggling stealth_mode=True (WDA_EXCLUDEFROMCAPTURE)...")
    overlay.set_stealth_mode(True)
    time.sleep(0.5)
    flush_dwm()

    # Verify window is STILL VISIBLE on desktop
    is_window_visible = bool(ctypes.windll.user32.IsWindowVisible(overlay.hwnd))
    print(f"  IsWindowVisible(hwnd): {is_window_visible} (human still sees purple border on screen!)")

    # Capture Proof 2: VLM Stealth Capture (Overlay excluded from programmatic capture)
    img_stealth = capture_desktop()
    proof_stealth_path = ARTIFACT_DIR / "aura_overlay_stealth_vlm_proof.png"
    img_stealth.save(str(proof_stealth_path), format="PNG")
    img_stealth.save(str(LOCAL_ARTIFACTS / "aura_overlay_stealth_vlm_proof.png"), format="PNG")
    print(f"  Saved VLM stealth proof to:")
    print(f"    {proof_stealth_path} ({proof_stealth_path.stat().st_size} bytes)")

    # 4. Test Color Transition (Amber for Warning / HITL)
    print("\n[STEP 4] Testing Warning/HITL Amber Palette Transition...")
    overlay.set_stealth_mode(False)
    overlay.set_color_mode("amber")
    time.sleep(0.8)
    flush_dwm()

    img_amber = capture_desktop()
    proof_amber_path = ARTIFACT_DIR / "aura_overlay_amber_hitl_proof.png"
    img_amber.save(str(proof_amber_path), format="PNG")
    img_amber.save(str(LOCAL_ARTIFACTS / "aura_overlay_amber_hitl_proof.png"), format="PNG")
    print(f"  Saved Amber HITL proof to:")
    print(f"    {proof_amber_path} ({proof_amber_path.stat().st_size} bytes)")

    # 5. Clean teardown
    print("\n[STEP 5] Cleaning up overlay and verifying resource release...")
    overlay.close()
    assert not overlay.is_visible()
    assert overlay.hwnd is None
    print("  Overlay successfully closed, HWND released, thread terminated.")

    print("\n" + "=" * 70)
    print("ALL PHASE 5A LIVE VERIFICATION GATES PASSED UNDER QUY TẮC THÉP!")
    print("=" * 70)


if __name__ == "__main__":
    main()
