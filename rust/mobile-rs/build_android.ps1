# Android NDK Build Script for mobile-rs
param(
    [string]$NdPath = $env:ANDROID_NDK_HOME,
    [string]$TargetAbi = "all"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Resolve-Path "$ScriptDir\..\.."
$JniLibsDir = "$ProjectDir\android\app\src\main\jniLibs"

Write-Host "Building mobile-rs for Android NDK..." -ForegroundColor Cyan

$Targets = @{
    "arm64-v8a" = "aarch64-linux-android"
    "x86_64"    = "x86_64-linux-android"
}

foreach ($abi in $Targets.Keys) {
    if ($TargetAbi -ne "all" -and $TargetAbi -ne $abi) {
        continue
    }

    $triple = $Targets[$abi]
    Write-Host "Target: $abi ($triple)" -ForegroundColor Yellow
    
    $outDir = "$JniLibsDir\$abi"
    if (-not (Test-Path $outDir)) {
        New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    }

    # Execute cargo build when target toolchain is available
    try {
        & cargo build --manifest-path "$ScriptDir\Cargo.toml" --target $triple --release
        if (Test-Path "$ScriptDir\target\$triple\release\libyuna_mobile.so") {
            Copy-Item "$ScriptDir\target\$triple\release\libyuna_mobile.so" "$outDir\libyuna_mobile.so" -Force
            Write-Host "Copied libyuna_mobile.so to $outDir" -ForegroundColor Green
        }
    } catch {
        Write-Warning "Could not compile for $triple. Ensure Android NDK and target are configured: rustup target add $triple"
    }
}

Write-Host "mobile-rs Android build stage complete." -ForegroundColor Green
