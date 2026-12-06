import ctypes
import os
import sys
from ctypes import wintypes

kernel32 = ctypes.windll.kernel32

class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD),
        ('lpReserved', wintypes.LPWSTR),
        ('lpDesktop', wintypes.LPWSTR),
        ('lpTitle', wintypes.LPWSTR),
        ('dwX', wintypes.DWORD),
        ('dwY', wintypes.DWORD),
        ('dwXSize', wintypes.DWORD),
        ('dwYSize', wintypes.DWORD),
        ('dwXCountChars', wintypes.DWORD),
        ('dwYCountChars', wintypes.DWORD),
        ('dwFillAttribute', wintypes.DWORD),
        ('dwFlags', wintypes.DWORD),
        ('wShowWindow', wintypes.WORD),
        ('cbReserved2', wintypes.WORD),
        ('lpReserved2', ctypes.c_char_p),
        ('hStdInput', wintypes.HANDLE),
        ('hStdOutput', wintypes.HANDLE),
        ('hStdError', wintypes.HANDLE)
    ]

class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ('hProcess', wintypes.HANDLE),
        ('hThread', wintypes.HANDLE),
        ('dwProcessId', wintypes.DWORD),
        ('dwThreadId', wintypes.DWORD)
    ]

def launch_visible_emulator():
    emulator_path = r"C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator\emulator.exe"
    working_dir = r"C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator"
    cmd = f'"{emulator_path}" -avd aura-gate-a-api35 -netdelay none -netspeed full'
    
    si = STARTUPINFO()
    si.cb = ctypes.sizeof(STARTUPINFO)
    si.lpDesktop = 'WinSta0\\default'
    
    pi = PROCESS_INFORMATION()
    
    # CREATE_NEW_PROCESS_GROUP = 0x00000200, DETACHED_PROCESS = 0x00000008
    creation_flags = 0x00000200
    
    success = kernel32.CreateProcessW(
        None,
        cmd,
        None,
        None,
        False,
        creation_flags,
        None,
        working_dir,
        ctypes.byref(si),
        ctypes.byref(pi)
    )
    
    if not success:
        err = kernel32.GetLastError()
        print(f"Failed to launch emulator: error code {err}")
        sys.exit(1)
        
    print(f"Successfully launched emulator on WinSta0\\default! PID: {pi.dwProcessId}")
    kernel32.CloseHandle(pi.hProcess)
    kernel32.CloseHandle(pi.hThread)

if __name__ == "__main__":
    launch_visible_emulator()
