@echo off
REM ============================================================
REM  Voice-Match Finder - UPDATE yt-dlp
REM  Double-click to check for and install the latest yt-dlp.
REM  YouTube changes often break downloads; running this fixes it.
REM ============================================================
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Could not find the .venv folder next to this file.
    echo See README.md for setup.
    pause
    exit /b 1
)

echo Currently installed:
".venv\Scripts\python.exe" -m pip show yt-dlp | findstr /I "Version"
echo.
echo Checking for a newer yt-dlp...
".venv\Scripts\python.exe" -m pip install --upgrade yt-dlp
echo.
echo Now installed:
".venv\Scripts\python.exe" -m pip show yt-dlp | findstr /I "Version"
echo.
echo Done. If YouTube downloads were failing, try them again now.
echo (If the server is running, close it with stop.bat and start.bat
echo  again so it picks up the new version.)
pause
