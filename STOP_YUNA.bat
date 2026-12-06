@echo off
echo Stopping YUNA Core, LLM Gateway, and llama-server...
taskkill /F /IM yuna-transport.exe >nul 2>&1
taskkill /F /IM yuna_llm.exe >nul 2>&1
taskkill /F /IM llama-server.exe >nul 2>&1
echo [OK] YUNA services stopped and GPU VRAM released.
