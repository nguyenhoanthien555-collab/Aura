@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0target\release\yuna_launcher.exe" goto missing_bin
"%~dp0target\release\yuna_launcher.exe" %*
exit /b %errorlevel%

:missing_bin
echo [ERROR] Missing target\release\yuna_launcher.exe
echo Run: cargo build --locked --offline --release -p yuna-transport
pause
exit /b 1
