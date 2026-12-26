@echo off
rem Family Dashboard - MANUAL FALLBACK only.
rem Normal operation is the "FamilyDashboard Supervisor" scheduled task
rem (setup.bat). Use this when that task is broken: it runs the backend in this
rem window, restarts it up to 20 times, and opens the browser once.
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python
set DASHBOARD_HOME=%~dp0
if "%DASHBOARD_HOME:~-1%"=="\" set DASHBOARD_HOME=%DASHBOARD_HOME:~0,-1%
if exist "run\stop" del /q "run\stop" >nul 2>nul
start "" /min powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep 8; Import-Module '%~dp0windows\FamilyDashboard.psm1'; $b = Find-FdBrowser; if ($b) { Start-Process $b.Path -ArgumentList (Get-FdBrowserArguments -Kind $b.Kind -ProfileDir '%~dp0run\browser-profile' -Url 'http://127.0.0.1:5000/') }"
set /a N=0
:loop
if exist "run\stop" goto stopped
echo [%date% %time%] Starting backend (attempt %N%)...
"%PY%" app.py
if exist "run\stop" goto stopped
set /a N+=1
if %N% geq 20 goto giveup
echo [%date% %time%] Backend exited. Restarting in 10 seconds (Ctrl+C to stop)...
timeout /t 10 /nobreak >nul
goto loop
:stopped
echo Dashboard stopped for maintenance. setup.bat will restart it under supervision.
exit /b 0
:giveup
echo Backend failed 20 times. See logs\app.log and logs\backend-console.err.log.
pause
