@echo off
rem Family Dashboard - optional one-time kiosk tuning. Run as administrator.
rem Keeps Windows sign-in protection ON. Options are passed through, e.g.:
rem   configure-kiosk.bat -RestoreLockDefaults   (undo the v1 lock-screen policy changes)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\configure-kiosk.ps1" %*
pause
