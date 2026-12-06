Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator"
WshShell.Run """C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator\emulator.exe"" -avd aura-gate-a-api35 -netdelay none -netspeed full", 0, False
