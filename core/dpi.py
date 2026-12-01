"""
DPI Awareness management for Windows.

Ensures that screen capture, coordinate calculation, and mouse/keyboard
synthesis all operate in true physical pixel space rather than being virtualized
by Windows Display Scaling (125%, 150%, 200%, etc.).
"""

import os

_DPI_AWARENESS_INITIALIZED = False
_DPI_MODE = "Unknown"


def enable_dpi_awareness() -> str:
    """
    Enable Per-Monitor V2 DPI awareness on Windows, falling back to earlier
    APIs if running on older OS versions.

    Safe on non-Windows platforms (no-op).
    Idempotent: only executes once per process.
    """
    global _DPI_AWARENESS_INITIALIZED, _DPI_MODE

    if _DPI_AWARENESS_INITIALIZED:
        return _DPI_MODE

    if os.name != "nt":
        _DPI_AWARENESS_INITIALIZED = True
        _DPI_MODE = "Non-Windows"
        return _DPI_MODE

    try:
        import ctypes
        # Windows 10 (Version 1607+) / Windows 11: Per-Monitor V2
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        res = ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        if res:
            _DPI_MODE = "Per-Monitor V2"
            _DPI_AWARENESS_INITIALIZED = True
            return _DPI_MODE
    except Exception:
        pass

    try:
        import ctypes
        # Windows 8.1+: Per-Monitor DPI Aware
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        res = ctypes.windll.shcore.SetProcessDpiAwareness(2)
        if res == 0:
            _DPI_MODE = "Per-Monitor (shcore)"
            _DPI_AWARENESS_INITIALIZED = True
            return _DPI_MODE
    except Exception:
        pass

    try:
        import ctypes
        # Windows Vista / 7: System DPI Aware
        if ctypes.windll.user32.SetProcessDPIAware():
            _DPI_MODE = "System DPI Aware"
            _DPI_AWARENESS_INITIALIZED = True
            return _DPI_MODE
    except Exception:
        pass

    _DPI_MODE = "Failed / Default"
    _DPI_AWARENESS_INITIALIZED = True
    return _DPI_MODE
