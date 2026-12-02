@echo off
REM ============================================================
REM  Voice-Match Finder - START
REM  Double-click this file to launch the app in your browser.
REM  The server runs hidden in the background; use stop.bat to
REM  shut it down.
REM ============================================================
cd /d "%~dp0"

echo Starting Voice-Match Finder...

REM If it's already running, just open the browser.
netstat -aon | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 goto open

REM Launch the server hidden (correct working directory guaranteed by the .vbs).
wscript "%~dp0run_server_hidden.vbs"

REM Wait until the server is actually listening (up to ~15s) before opening
REM the browser, so the first page load never fails.
set /a tries=0
:waitloop
timeout /t 1 /nobreak >nul
netstat -aon | findstr ":8000" | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 goto open
set /a tries+=1
if %tries% lss 15 goto waitloop

echo.
echo Could not start the server. Make sure the .venv folder exists
echo next to this file. See README.md for setup.
pause
exit /b 1

:open
start "" "http://127.0.0.1:8000"
echo.
echo ============================================================
echo  Voice-Match Finder is running at http://127.0.0.1:8000
echo  To stop it, double-click  stop.bat
echo ============================================================
timeout /t 3 /nobreak >nul
