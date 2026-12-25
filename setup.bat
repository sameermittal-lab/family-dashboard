@echo off
rem Family Dashboard - one-time install for the signed-in user (no admin needed).
rem Creates .venv, installs pinned dependencies and registers the
rem "FamilyDashboard Supervisor" scheduled task. Safe to run again.
rem Options are passed through, e.g.:  setup.bat -ConfigureTailscale
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\install.ps1" %*
set RC=%ERRORLEVEL%
echo.
if not "%RC%"=="0" echo Setup failed with code %RC%. See logs\installer.log.
pause
exit /b %RC%
