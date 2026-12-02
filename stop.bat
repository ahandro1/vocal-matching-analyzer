@echo off
REM ============================================================
REM  Voice-Match Finder - STOP
REM  Double-click this file to shut the app down.
REM ============================================================

echo Stopping Voice-Match Finder...

set "FOUND="
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
    set "FOUND=1"
)

if defined FOUND (
    echo Stopped.
) else (
    echo It doesn't look like it was running.
)
timeout /t 2 /nobreak >nul
