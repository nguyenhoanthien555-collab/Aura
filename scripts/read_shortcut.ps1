$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut("C:\Users\Hoan Thien\Desktop\Android Phone.lnk")
Write-Output "TargetPath: $($lnk.TargetPath)"
Write-Output "Arguments: $($lnk.Arguments)"
Write-Output "WorkingDirectory: $($lnk.WorkingDirectory)"
