@echo off
title Aura 24/7 Home AI Station
cd /d "%~dp0.."
chcp 65001 >nul
echo ============================================================
echo      KHOI DONG AURA 24/7 HOME AI STATION
echo ============================================================
echo.
.venv\Scripts\python.exe scripts\run_aura_247_station.py
pause
