@echo off
title VPS Coding MCP Server
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First-time setup detected. Running setup.ps1...
    powershell -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
    if errorlevel 1 (
        echo Setup failed. Press any key to exit.
        pause >nul
        exit /b 1
    )
)

echo Starting VPS Coding MCP Server...
".venv\Scripts\python.exe" server.py
pause
