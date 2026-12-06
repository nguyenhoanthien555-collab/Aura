import ctypes
import os
import sys
import psutil

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

user32 = ctypes.windll.user32

try:
    hwinsta = user32.OpenWindowStationW("winsta0", False, 0x000F037F)
    if hwinsta:
        user32.SetProcessWindowStation(hwinsta)
    hdesk = user32.OpenInputDesktop(0, False, 0x000F01FF) or user32.OpenDesktopW("default", 0, False, 0x000F01FF)
    if hdesk:
        user32.SetThreadDesktop(hdesk)
except Exception as e:
    print("Desktop attach error:", e)

class RECT(ctypes.Structure):
    _fields_ = [
        ('l', ctypes.c_long),
        ('t', ctypes.c_long),
        ('r', ctypes.c_long),
        ('b', ctypes.c_long)
    ]

wins = []

def enum_cb(h, _):
    if user32.IsWindowVisible(h):
        l = user32.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(l + 1)
        user32.GetWindowTextW(h, b, l + 1)
        r = RECT()
        user32.GetWindowRect(h, ctypes.byref(r))
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        w = r.r - r.l
        h_dim = r.b - r.t
        if w > 50 and h_dim > 50:
            try:
                pname = psutil.Process(pid.value).name()
            except Exception:
                pname = "unknown"
            wins.append((h, pid.value, pname, b.value, (r.l, r.t, w, h_dim)))
    return True

user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(enum_cb), 0)

print(f"Total visible windows: {len(wins)}")
for h, pid, pname, title, rect in wins:
    if any(k in pname.lower() or k in title.lower() for k in ('qemu', 'emulator', 'android', 'pixel', 'gate')):
        print(f"--> MATCH: HWND={h} PID={pid} Name={pname} Title='{title}' Rect={rect}")
    elif title:
        print(f"    HWND={h} PID={pid} Name={pname} Title='{title}' Rect={rect}")
