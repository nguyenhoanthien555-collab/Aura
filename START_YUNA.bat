@echo off
setlocal
cd /d "%~dp0"

if not exist "%~dp0target\release\yuna_llm.exe" goto missing_bin
if not exist "%~dp0target\release\yuna-transport.exe" goto missing_bin
if not exist "%~dp0data" mkdir "%~dp0data"
set "NO_PROXY=127.0.0.1,localhost"

echo ========================================================
echo   YUNA v2.2 Rust-First Launcher (Stream-Safe VRAM)
echo ========================================================

set "LLM_ARGS=%*"
if "%LLM_ARGS%"=="" set "LLM_ARGS=--stream-profile"

curl.exe --noproxy "*" -sf "http://127.0.0.1:8088/health" >nul 2>&1
if not errorlevel 1 goto llm_already

echo [1/2] Starting Local LLM Gateway on :8088 (%LLM_ARGS%) ...
start "YUNA LLM (GLM-4 :8088)" "%~dp0target\release\yuna_llm.exe" %LLM_ARGS%
set /a WAIT_LLM=0

:wait_llm
curl.exe --noproxy "*" -sf "http://127.0.0.1:8088/health" >nul 2>&1
if not errorlevel 1 goto llm_ready
set /a WAIT_LLM+=1
if %WAIT_LLM% GEQ 60 goto llm_timeout
<nul set /p "=."
timeout /t 1 /nobreak >nul
goto wait_llm

:llm_timeout
echo.
echo [WARN] Timed out waiting for :8088 /health. Check the YUNA LLM window.
goto start_core

:llm_ready
echo.
echo [OK] Local LLM :8088 is ready.
goto start_core

:llm_already
echo [1/2] Local LLM :8088 is already running.

:start_core
set "YUNA_TRANSPORT_PORT=8012"
set "YUNA_LOCAL_PROVIDER_PORT=8088"
set "YUNA_LOCAL_PROVIDER_MODEL=glm-4-9b-0414-abliterated"
set "YUNA_BRAIN_ENABLED=1"
set "YUNA_BRAIN_IDENTITY=Yuna"
set "YUNA_MIND_DB=%~dp0data\yuna_mind.db"
set "YUNA_STUDIO_DIR=%~dp0web-studio\dist"
set "YUNA_VRM_PATH=D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm"

curl.exe --noproxy "*" -sf "http://127.0.0.1:8012/api/health" >nul 2>&1
if not errorlevel 1 goto core_already

echo [2/2] Starting YUNA Core and Web Studio on :8012 ...
start "YUNA Core & Studio (:8012)" "%~dp0target\release\yuna-transport.exe"
set /a WAIT_CORE=0

:wait_core
curl.exe --noproxy "*" -sf "http://127.0.0.1:8012/api/health" >nul 2>&1
if not errorlevel 1 goto core_ready
set /a WAIT_CORE+=1
if %WAIT_CORE% GEQ 20 goto core_ready
timeout /t 1 /nobreak >nul
goto wait_core

:core_ready
echo [OK] YUNA Core :8012 is ready.
goto open_ui

:core_already
echo [2/2] YUNA Core :8012 is already running.

:open_ui
echo.
echo Opening Web Studio: http://127.0.0.1:8012/studio
echo TikTok Live Link (No-BG VRM): http://127.0.0.1:8012/studio?output=transparent^&camera=portrait^&fps=30
echo Run STOP_YUNA.bat anytime to stop all YUNA services cleanly.
start "" "http://127.0.0.1:8012/studio"
endlocal
exit /b 0

:missing_bin
echo [ERROR] Missing release binaries under target\release\
echo Run: cargo build --locked --offline --release -p yuna-transport
pause
exit /b 1
