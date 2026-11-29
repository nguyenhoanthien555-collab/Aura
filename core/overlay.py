"""
Win32 Glowing Screen Edge HUD Overlay for AURA Computer Use (Phase 5A).

Provides a transparent, topmost, click-through neon/cyber purple border indicator
along all 4 edges of the primary display while AURA is actively controlling the computer.

Features:
- Pure Win32 API via ctypes (zero external C-extensions, ~2MB RAM, 0% CPU idle).
- WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE.
- UpdateLayeredWindow with pre-multiplied BGRA 32-bit DIB section.
- Exponential glow falloff from inner core (28px border thickness).
- Zero-CPU breathing/pulse animation modulating BLENDFUNCTION.SourceConstantAlpha.
- Strict Win32 thread affinity: window creation, message pump, and GDI lifecycle
  all owned by dedicated background thread.
- Dual-mode stealth: SetWindowDisplayAffinity(hwnd, 0x11) hides overlay from VLM captures
  during production runs, or exposes it (0x00) for Quy Tac Thep screenshot proof.
- Clean atexit and context manager lifecycle guarantees.
"""

from __future__ import annotations

import atexit
import ctypes
import math
import os
import sys
import threading
import time
from typing import Any

from core.logger import logger

# Win32 Types and Constants
IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    # Window Styles
    WS_POPUP = 0x80000000
    WS_VISIBLE = 0x10000000

    # Extended Window Styles
    WS_EX_TOPMOST = 0x00000008
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000

    # UpdateLayeredWindow Flags
    ULW_ALPHA = 0x00000002
    AC_SRC_OVER = 0x00
    AC_SRC_ALPHA = 0x01

    # SetWindowPos Flags
    HWND_TOPMOST = -1
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SWP_HIDEWINDOW = 0x0080

    # Window Messages
    WM_DESTROY = 0x0002
    WM_TIMER = 0x0113
    WM_USER = 0x0400
    WM_APP = 0x8000

    WM_APP_SHOW = WM_APP + 1
    WM_APP_HIDE = WM_APP + 2
    WM_APP_SET_STEALTH = WM_APP + 3
    WM_APP_CLOSE = WM_APP + 4
    WM_APP_SET_COLOR = WM_APP + 5
    WM_APP_SET_DIMMED = WM_APP + 6
    WM_APP_SET_WIDGETS = WM_APP + 7

    # Window Display Affinity
    WDA_NONE = 0x00000000
    WDA_EXCLUDEFROMCAPTURE = 0x00000011

    # DIB Definitions
    BI_RGB = 0
    DIB_RGB_COLORS = 0

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_byte),
            ("BlendFlags", ctypes.c_byte),
            ("SourceConstantAlpha", ctypes.c_byte),
            ("AlphaFormat", ctypes.c_byte),
        ]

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

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", ctypes.c_uint32 * 3),
        ]

    LRESULT = ctypes.c_longlong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long

    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT,
        wintypes.HWND,
        ctypes.c_uint,
        wintypes.WPARAM,
        wintypes.LPARAM,
    )

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_uint),
            ("style", ctypes.c_uint),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", ctypes.c_void_p),
            ("hIcon", ctypes.c_void_p),
            ("hCursor", ctypes.c_void_p),
            ("hbrBackground", ctypes.c_void_p),
            ("lpszMenuName", ctypes.c_wchar_p),
            ("lpszClassName", ctypes.c_wchar_p),
            ("hIconSm", ctypes.c_void_p),
        ]

    # Explicit ctypes signatures to prevent 64-bit overflow and access violations
    ctypes.windll.kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    ctypes.windll.kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

    user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT

    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint]
    user32.GetMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    user32.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL

    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None

    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL

    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM

    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int

    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC

    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int

    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_void_p

    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.KillTimer.restype = wintypes.BOOL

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
    user32.UpdateLayeredWindow.restype = wintypes.BOOL

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC

    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL

    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(BITMAPINFO),
        ctypes.c_uint,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP

    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ

    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL

    if hasattr(user32, "SetWindowDisplayAffinity"):
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL

    user32.OpenWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
    user32.OpenWindowStationW.restype = wintypes.HANDLE

    user32.SetProcessWindowStation.argtypes = [wintypes.HANDLE]
    user32.SetProcessWindowStation.restype = wintypes.BOOL

    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE

    user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenDesktopW.restype = wintypes.HANDLE

    user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    user32.SetThreadDesktop.restype = wintypes.BOOL


# Palette Definitions
PALETTES = {
    "purple": {
        "core": (192, 132, 252),  # #C084FC (Bright Neon Core)
        "glow": (139, 92, 246),   # #8B5CF6 (Outer Cyber Glow)
    },
    "amber": {
        "core": (251, 191, 36),   # #FBBF24 (Bright Warning Core)
        "glow": (245, 158, 11),   # #F59E0B (Outer Amber Glow)
    },
    "emerald": {
        "core": (52, 211, 153),   # #34D399 (Success Core)
        "glow": (16, 185, 129),   # #10B981 (Outer Emerald Glow)
    },
}


def build_premultiplied_border_buffer(
    width: int,
    height: int,
    thickness: int = 28,
    color_mode: str = "purple",
) -> bytearray:
    """
    Generate a 32-bit BGRA bytearray containing the 4-edge glowing gradient.
    Inner core (d <= 4) is high intensity; outer glow (4 < d <= thickness)
    decays exponentially. Center area (d > thickness) is fully transparent.
    All RGB values are premultiplied by alpha: C_out = (C_raw * alpha) // 255.
    """
    palette = PALETTES.get(color_mode, PALETTES["purple"])
    core_r, core_g, core_b = palette["core"]
    glow_r, glow_g, glow_b = palette["glow"]

    # Precompute lookup table for distance d from 0 to thickness
    lut: list[bytes] = []
    for d in range(thickness + 1):
        if d <= 4:
            # Linear ramp from max alpha down to base glow alpha
            factor = (4 - d) / 4.0 if d > 0 else 1.0
            alpha = int(220 + (255 - 220) * factor)
            r, g, b = core_r, core_g, core_b
        else:
            # Exponential falloff
            falloff = math.exp(-0.15 * (d - 4))
            alpha = int(220 * falloff)
            r, g, b = glow_r, glow_g, glow_b

        alpha = max(0, min(255, alpha))
        # Premultiply RGB by Alpha
        pr = (r * alpha) // 255
        pg = (g * alpha) // 255
        pb = (b * alpha) // 255
        lut.append(bytes([pb, pg, pr, alpha]))

    buffer_size = width * height * 4
    buf = bytearray(buffer_size)

    # 1. Fill Top and Bottom border strips
    for y in range(thickness):
        row_top = y * width * 4
        row_bot = (height - 1 - y) * width * 4
        for x in range(width):
            d = min(y, x, width - 1 - x)
            entry = lut[min(d, thickness)]
            idx_t = row_top + x * 4
            buf[idx_t : idx_t + 4] = entry
            idx_b = row_bot + x * 4
            buf[idx_b : idx_b + 4] = entry

    # 2. Fill Left and Right border strips
    for y in range(thickness, height - thickness):
        row = y * width * 4
        for x in range(thickness):
            entry = lut[x]
            idx_l = row + x * 4
            buf[idx_l : idx_l + 4] = entry
            idx_r = row + (width - 1 - x) * 4
            buf[idx_r : idx_r + 4] = entry

    return buf


def render_widget_text(raw_bytes, width, height, text):
    """Draw premultiplied text into a small, click-through top-edge strip."""
    try:
        from PIL import Image, ImageDraw
        image = Image.frombytes("RGBA", (width, height), bytes(raw_bytes), "raw", "BGRA")
        draw = ImageDraw.Draw(image)
        safe = str(text).encode("ascii", errors="replace").decode()[:180]
        box = draw.textbbox((0, 0), safe)
        label_width = min(width - 16, box[2] + 16)
        left = max(8, width - label_width - 8)
        draw.rectangle((left, 4, width - 8, 24), fill=(10, 12, 24, 210))
        draw.text((left + 6, 6), safe, fill=(195, 205, 224, 224))
        return bytearray(image.tobytes("raw", "BGRA"))
    except ImportError:
        return raw_bytes


class ScreenEdgeOverlay:
    """
    Autonomous click-through topmost screen edge HUD indicator.
    Controlled via a dedicated Win32 message pump thread.
    """

    _active_instances: list[ScreenEdgeOverlay] = []

    def __init__(
        self,
        thickness: int = 28,
        color_mode: str = "purple",
        stealth_mode: bool = True,
        pulse: bool = True,
    ):
        self.thickness = thickness
        self.color_mode = color_mode
        self.stealth_mode = stealth_mode
        self.pulse = pulse
        self.dimmed = False
        self._audio_intensity = 0.0

        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._ready_event = threading.Event()
        self._close_event = threading.Event()
        self._is_visible = False
        self._width = 1920
        self._height = 1080

        # Register instance for emergency cleanup
        ScreenEdgeOverlay._active_instances.append(self)

    @property
    def hwnd(self) -> int | None:
        return self._hwnd

    def is_visible(self) -> bool:
        return self._is_visible

    def start(self, timeout: float = 3.0) -> None:
        """Start the background overlay thread and display the glowing border."""
        if not IS_WINDOWS:
            self._is_visible = True
            return

        if self._thread is not None and self._thread.is_alive():
            self.show()
            return

        self._ready_event.clear()
        self._close_event.clear()
        self._thread = threading.Thread(
            target=self._overlay_thread_main,
            name="AuraScreenEdgeOverlayThread",
            daemon=True,
        )
        self._thread.start()

        if not self._ready_event.wait(timeout=timeout):
            logger.warning("ScreenEdgeOverlay failed to initialize within %ss", timeout)

    def show(self) -> None:
        """Show the overlay window."""
        self._is_visible = True
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_SHOW, 0, 0)

    def hide(self) -> None:
        """Hide the overlay window."""
        self._is_visible = False
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_HIDE, 0, 0)

    def set_stealth_mode(self, enabled: bool) -> None:
        """
        Configure display affinity:
        - True: WDA_EXCLUDEFROMCAPTURE (visible to human eye, hidden from VLM captures)
        - False: WDA_NONE (visible in screenshots for Quy Tac Thep proof)
        """
        self.stealth_mode = enabled
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_SET_STEALTH, 1 if enabled else 0, 0)

    def set_color_mode(self, mode: str) -> None:
        """Update color mode ('purple', 'amber', 'emerald'/'green')."""
        self.color_mode = mode
        if IS_WINDOWS and self._hwnd:
            color_int = 1 if mode in ("amber", "yellow") else (2 if mode in ("emerald", "green") else 0)
            user32.PostMessageW(self._hwnd, WM_APP_SET_COLOR, color_int, 0)

    def set_dimmed(self, dimmed: bool) -> None:
        """
        Configure dimmed breathing mode:
        - True: gentle low-intensity breathing (alpha 60..115), used when AURA is controlling Mobile
        - False: full-intensity prominent breathing (alpha 180..255), used when AURA is controlling Desktop
        Note: When color mode is 'amber' or 'emerald', full brightness is automatically enforced.
        """
        self.dimmed = dimmed
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_SET_DIMMED, 1 if dimmed else 0, 0)

    def set_dimmed_mode(self, dimmed: bool) -> None:
        """Configure dimmed mode (alias for set_dimmed)."""
        self.set_dimmed(dimmed)

    def set_audio_intensity(self, intensity: float) -> None:
        """
        Dynamically modulates Screen Edge HUD glow and breathing with live speech audio level [0.0, 1.0].
        """
        self._audio_intensity = max(0.0, min(1.0, float(intensity)))

    def set_widgets(self, text: str) -> None:
        self._widget_text = str(text)[:180]
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_SET_WIDGETS, 0, 0)

    def close(self) -> None:
        """Destroy window and terminate the background message pump."""
        self._is_visible = False
        if IS_WINDOWS and self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP_CLOSE, 0, 0)
            self._close_event.wait(timeout=1.5)

        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self._thread = None
        self._hwnd = None

        if self in ScreenEdgeOverlay._active_instances:
            ScreenEdgeOverlay._active_instances.remove(self)

    def stop(self) -> None:
        """Terminate overlay (alias for close)."""
        self.close()

    def __enter__(self) -> ScreenEdgeOverlay:
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # --- Internal Win32 Background Thread & Message Pump ---

    def _overlay_thread_main(self) -> None:
        try:
            self._init_and_run_win32()
        except Exception as err:
            logger.error("ScreenEdgeOverlay thread exception: %s", err)
        finally:
            self._close_event.set()

    def _init_and_run_win32(self) -> None:
        # 0. Attach thread to interactive user desktop (winsta0\default)
        try:
            hwinsta = user32.OpenWindowStationW("winsta0", False, 0x000F037F)
            if hwinsta:
                user32.SetProcessWindowStation(hwinsta)
            hdesk = user32.OpenInputDesktop(0, False, 0x000F01FF) or user32.OpenDesktopW("default", 0, False, 0x000F01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)
        except Exception as werr:
            logger.debug("Desktop attachment failed: %s", werr)

        # 1. Initialize DPI Awareness
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass

        # 2. Query Primary Screen Dimensions
        self._width = user32.GetSystemMetrics(0)   # SM_CXSCREEN
        self._height = user32.GetSystemMetrics(1)  # SM_CYSCREEN

        hinstance = ctypes.windll.kernel32.GetModuleHandleW(None)
        class_name = f"AuraScreenEdgeOverlay_{os.getpid()}_{id(self)}"

        # 3. Window Procedure
        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_APP_SHOW:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.SetWindowPos(
                    hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
                )
                return 0
            elif msg == WM_APP_HIDE:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
                return 0
            elif msg == WM_APP_SET_STEALTH:
                affinity = WDA_EXCLUDEFROMCAPTURE if wparam else WDA_NONE
                try:
                    user32.SetWindowDisplayAffinity(hwnd, affinity)
                except Exception as err:
                    logger.debug("SetWindowDisplayAffinity failed: %s", err)
                return 0
            elif msg == WM_APP_SET_COLOR:
                # Color change: rebuild DIB and re-apply
                mode = "amber" if wparam == 1 else ("emerald" if wparam == 2 else "purple")
                self.color_mode = mode
                # Amber and Emerald automatically override dimmed state to full brightness
                if mode in ("amber", "emerald"):
                    self.dimmed = False
                self._update_dib_buffer(hwnd)
                return 0
            elif msg == WM_APP_SET_DIMMED:
                self.dimmed = bool(wparam)
                return 0
            elif msg == WM_APP_SET_WIDGETS:
                self._update_dib_buffer(hwnd)
                return 0
            elif msg == WM_APP_CLOSE:
                user32.KillTimer(hwnd, 1)
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            elif msg == WM_TIMER:
                self._on_pulse_tick(hwnd)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_cb = WNDPROC(wnd_proc)

        # 4. Register Window Class
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wnd_proc_cb
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinstance
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = class_name
        wc.hIconSm = None

        user32.RegisterClassExW(ctypes.byref(wc))

        # 5. Create Window
        ex_style = (
            WS_EX_TOPMOST
            | WS_EX_TRANSPARENT
            | WS_EX_TOOLWINDOW
            | WS_EX_LAYERED
            | WS_EX_NOACTIVATE
        )

        hwnd = user32.CreateWindowExW(
            ex_style,
            class_name,
            "AuraScreenEdgeOverlay",
            WS_POPUP | WS_VISIBLE,
            0,
            0,
            self._width,
            self._height,
            None,
            None,
            hinstance,
            None,
        )

        if not hwnd:
            logger.error("Failed to create ScreenEdgeOverlay window: %s", ctypes.GetLastError())
            self._ready_event.set()
            return

        self._hwnd = hwnd

        # 6. Apply Display Affinity (Stealth)
        if self.stealth_mode:
            try:
                user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
            except Exception as err:
                logger.debug("SetWindowDisplayAffinity init: %s", err)

        # 7. Create Memory DC and DIB Section
        self._init_gdi_surfaces(hwnd)

        # 8. Start Pulse Timer (30 FPS -> 33ms)
        self._pulse_tick_count = 0
        if self.pulse:
            user32.SetTimer(hwnd, 1, 33, None)

        self._is_visible = True
        self._ready_event.set()

        # 9. Win32 Message Pump
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        # Cleanup GDI surfaces
        self._cleanup_gdi_surfaces()
        user32.UnregisterClassW(class_name, hinstance)

    def _init_gdi_surfaces(self, hwnd: int) -> None:
        """Create DIB section and memory DC, and perform initial UpdateLayeredWindow."""
        hdc_screen = user32.GetDC(None)
        self._hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self._width
        bmi.bmiHeader.biHeight = -self._height  # Top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        p_bits = ctypes.c_void_p()
        self._hbitmap = gdi32.CreateDIBSection(
            self._hdc_mem,
            ctypes.byref(bmi),
            DIB_RGB_COLORS,
            ctypes.byref(p_bits),
            None,
            0,
        )
        self._p_bits = p_bits
        self._old_bitmap = gdi32.SelectObject(self._hdc_mem, self._hbitmap)
        user32.ReleaseDC(None, hdc_screen)

        self._update_dib_buffer(hwnd)

    def _update_dib_buffer(self, hwnd: int) -> None:
        """Render gradient pixel data into DIB memory and call UpdateLayeredWindow."""
        raw_bytes = build_premultiplied_border_buffer(
            self._width,
            self._height,
            thickness=self.thickness,
            color_mode=self.color_mode,
        )
        if getattr(self, "_widget_text", ""):
            raw_bytes = render_widget_text(raw_bytes, self._width, self._height, self._widget_text)
        ctypes.memmove(self._p_bits, (ctypes.c_char * len(raw_bytes)).from_buffer(raw_bytes), len(raw_bytes))

        # Render initial frame via UpdateLayeredWindow
        pt_zero = wintypes.POINT(0, 0)
        size = wintypes.SIZE(self._width, self._height)
        blend = BLENDFUNCTION(
            BlendOp=AC_SRC_OVER,
            BlendFlags=0,
            SourceConstantAlpha=255,
            AlphaFormat=AC_SRC_ALPHA,
        )

        user32.UpdateLayeredWindow(
            hwnd,
            None,
            ctypes.byref(pt_zero),
            ctypes.byref(size),
            self._hdc_mem,
            ctypes.byref(pt_zero),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )

    def _on_pulse_tick(self, hwnd: int) -> None:
        """Modulate SourceConstantAlpha sinusoidally (0.5Hz, 178 to 255) with zero CPU."""
        self._pulse_tick_count += 1
        # Period: ~60 ticks at 33ms (~2 seconds for 0.5Hz)
        t = (self._pulse_tick_count % 60) / 60.0
        # Sinusoidal interpolation
        sin_val = (math.sin(t * 2 * math.pi) + 1.0) / 2.0  # 0.0 to 1.0
        # Dimmed breathing mode (alpha 60..115) when mobile target is active
        # Full brightness breathing (alpha 180..255) for desktop or warning/completion states
        if self.dimmed and self.color_mode == "purple":
            min_alpha, max_alpha = 60, 115
        else:
            min_alpha, max_alpha = 180, 255
        alpha = int(min_alpha + (max_alpha - min_alpha) * sin_val)

        # Modulate breathing alpha with real-time speech audio intensity
        if getattr(self, "_audio_intensity", 0.0) > 0.0:
            boost = int(self._audio_intensity * 75)
            alpha = min(255, max(min_alpha + boost, alpha + boost))

        pt_zero = wintypes.POINT(0, 0)
        size = wintypes.SIZE(self._width, self._height)
        blend = BLENDFUNCTION(
            BlendOp=AC_SRC_OVER,
            BlendFlags=0,
            SourceConstantAlpha=alpha,
            AlphaFormat=AC_SRC_ALPHA,
        )

        user32.UpdateLayeredWindow(
            hwnd,
            None,
            None,
            None,
            self._hdc_mem,
            None,
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )

        # Assert topmost Z-order every ~2 seconds (60 ticks)
        if self._pulse_tick_count % 60 == 0:
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )

    def _cleanup_gdi_surfaces(self) -> None:
        """Release GDI bitmaps and memory device contexts."""
        if hasattr(self, "_old_bitmap") and self._old_bitmap:
            gdi32.SelectObject(self._hdc_mem, self._old_bitmap)
        if hasattr(self, "_hbitmap") and self._hbitmap:
            gdi32.DeleteObject(self._hbitmap)
        if hasattr(self, "_hdc_mem") and self._hdc_mem:
            gdi32.DeleteDC(self._hdc_mem)


def glowing_screen_edge(
    color_mode: str = "purple",
    stealth_mode: bool = True,
    thickness: int = 28,
) -> ScreenEdgeOverlay:
    """Convenience factory returning an active ScreenEdgeOverlay instance."""
    return ScreenEdgeOverlay(
        thickness=thickness,
        color_mode=color_mode,
        stealth_mode=stealth_mode,
        pulse=True,
    )


# Clean atexit handler guaranteeing no orphaned overlay windows on process termination
def _cleanup_all_overlays():
    for overlay in list(ScreenEdgeOverlay._active_instances):
        try:
            overlay.close()
        except Exception:
            pass


atexit.register(_cleanup_all_overlays)
