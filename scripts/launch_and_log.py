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

def launch_and_log():
    emulator_path = r"C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator\emulator.exe"
    working_dir = r"C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator"
    cmd = f'"{emulator_path}" -avd aura-gate-a-api35 -verbose'
    
    # Create output file
    log_file = r"d:\AURA\emulator_launch_test.log"
    SECURITY_ATTRIBUTES = None
    GENERIC_WRITE = 0x40000000
    CREATE_ALWAYS = 2
    FILE_ATTRIBUTE_NORMAL = 0x80
    
    hLog = kernel32.CreateFileW(
        log_file,
        GENERIC_WRITE,
        1 | 2, # FILE_SHARE_READ | FILE_SHARE_WRITE
        None,
        CREATE_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        None
    )
    
    si = STARTUPINFO()
    si.cb = ctypes.sizeof(STARTUPINFO)
    si.lpDesktop = 'WinSta0\\default'
    si.dwFlags = 0x00000100 # STARTF_USESTDHANDLES
    si.hStdOutput = hLog
    si.hStdError = hLog
    
    pi = PROCESS_INFORMATION()
    
    # Inherit handles = True so child can write to hLog
    success = kernel32.CreateProcessW(
        None,
        cmd,
        None,
        None,
        True,
        0,
        None,
        working_dir,
        ctypes.byref(si),
        ctypes.byref(pi)
    )
    
    if not success:
        err = kernel32.GetLastError()
        print(f"Failed to launch: {err}")
        return
        
    print(f"Launched PID: {pi.dwProcessId}")
    kernel32.WaitForSingleObject(pi.hProcess, 5000)
    kernel32.CloseHandle(hLog)
    kernel32.CloseHandle(pi.hProcess)
    kernel32.CloseHandle(pi.hThread)

if __name__ == "__main__":
    launch_and_log()
