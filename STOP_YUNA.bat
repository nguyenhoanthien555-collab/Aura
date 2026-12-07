@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0target\release\yuna_launcher.exe" (
    "%~dp0target\release\yuna_launcher.exe" --stop
    exit /b %errorlevel%
)
echo Stopping YUNA Core, Live Stage, LLM Gateway, and llama-server...
taskkill /F /IM yuna-desktop-stage.exe >nul 2>&1
taskkill /F /IM yuna-transport.exe >nul 2>&1
taskkill /F /IM yuna_llm.exe >nul 2>&1
taskkill /F /IM llama-server.exe >nul 2>&1
echo [OK] YUNA services stopped and GPU VRAM released.
