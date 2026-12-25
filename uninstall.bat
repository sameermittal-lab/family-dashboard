@echo off
rem Family Dashboard - remove autostart. Keeps config, notes, credentials, logs and photos.
rem Options: -RemoveVenv  -RemoveTailscaleServe
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\uninstall.ps1" %*
pause
