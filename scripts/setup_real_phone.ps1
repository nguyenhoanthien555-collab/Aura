$ErrorActionPreference = "Continue"

Write-Host "=========================================================="
Write-Host "AURA COMPANION: REAL DEVICE DETECTOR & AUTO-SETUP"
Write-Host "=========================================================="

$apkPath = "D:\AURA\android\app\build\outputs\apk\debug\app-debug.apk"
$outProof = "C:\Users\Hoan Thien\.gemini\antigravity\brain\73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4\aura_real_phone_proof.png"

$deviceSerial = "IBCQMB4PTGNZJVTO"
Write-Host "Target Device Serial: $deviceSerial"

# 1. Reverse Port 8000
Write-Host "1. Setting up ADB reverse tcp:8000 tcp:8000..."
adb -s $deviceSerial reverse tcp:8000 tcp:8000

# 2. Install APK
Write-Host "2. Installing Aura Companion APK ($apkPath)..."
adb -s $deviceSerial install -r -d $apkPath

# 3. Grant Permissions
Write-Host "3. Granting permissions..."
adb -s $deviceSerial shell pm grant com.aura.companion android.permission.POST_NOTIFICATIONS
adb -s $deviceSerial shell pm grant com.aura.companion android.permission.RECORD_AUDIO
adb -s $deviceSerial shell pm grant com.aura.companion android.permission.CAMERA

# 4. Launch App
Write-Host "4. Launching com.aura.companion..."
adb -s $deviceSerial shell am start -n com.aura.companion/.MainActivity

# 5. Wait 3 seconds and capture screenshot
Start-Sleep -Seconds 3
Write-Host "5. Capturing real phone screenshot to $outProof..."
& adb -s $deviceSerial exec-out screencap -p > $outProof

if (Test-Path $outProof) {
    $bytes = (Get-Item $outProof).Length
    Write-Host "SUCCESS! Screenshot captured: $bytes bytes"
} else {
    Write-Host "Screenshot failed."
}
