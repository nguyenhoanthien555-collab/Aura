$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut("C:\Users\Hoan Thien\Desktop\Android Phone.lnk")
$lnk.TargetPath = "C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator\emulator.exe"
$lnk.Arguments = "-avd aura-gate-a-api35 -netdelay none -netspeed full"
$lnk.WorkingDirectory = "C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator"
$lnk.IconLocation = "C:\Users\Hoan Thien\AppData\Local\Android\Sdk\emulator\emulator.exe,0"
$lnk.Description = "Android Phone (AURA API 35 Companion)"
$lnk.Save()
Write-Output "Shortcut set directly to emulator.exe"
