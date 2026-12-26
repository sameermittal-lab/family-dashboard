@echo off
rem Family Dashboard - idempotent upgrade/install for the signed-in user.
rem Checks Python, Git, Chrome/Edge and Tailscale; installs only missing
rem prerequisites, stops any running dashboard/start.bat loop, runs the locked
rem installer, then restarts the supervised dashboard. Safe to run again.
rem Options are passed through, e.g.: setup.bat -SkipTailscale
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\bootstrap.ps1" %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Setup failed with code %RC%. See logs\installer.log.
pause
exit /b %RC%
