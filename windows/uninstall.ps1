<#
.SYNOPSIS
  Removes the Family Dashboard autostart. Keeps all user data.
.DESCRIPTION
  Stops the supervisor (which stops the backend and kiosk browser) and removes the
  scheduled task. config.json, notes.json, credentials, token, logs and photos are
  never touched. -RemoveVenv also deletes .venv; -RemoveTailscaleServe turns off the
  Tailscale Serve HTTPS listener that install.ps1 set up.
#>
[CmdletBinding()]
param([string]$HomeDir, [switch]$RemoveVenv, [switch]$RemoveTailscaleServe)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.psm1') -Force -DisableNameChecking
$HomeDir = Get-FdHome -HomeDir $HomeDir
$P = Get-FdPaths -HomeDir $HomeDir
$LogPath = Join-Path $P.Logs 'installer.log'
function Say([string]$m) { Write-FdLog -LogPath $LogPath -Message $m -HomeDir $HomeDir; Write-Host $m }

Say "=== Family Dashboard uninstall $(ConvertTo-FdIso) ==="
New-Item -ItemType Directory -Path $P.Run -Force | Out-Null
Set-Content -LiteralPath $P.StopFile -Value (ConvertTo-FdIso) -Encoding ASCII
for ($i = 0; $i -lt 15 -and (Test-Path -LiteralPath $P.StopFile); $i++) { Start-Sleep -Seconds 1 }
$task = Get-ScheduledTask -TaskName 'FamilyDashboard Supervisor' -ErrorAction SilentlyContinue
if ($task) { Unregister-ScheduledTask -TaskName 'FamilyDashboard Supervisor' -Confirm:$false; Say 'Removed scheduled task' }
foreach ($p in (Get-FdProcessesByCommandLine -Names @('python.exe', 'pythonw.exe') -Contains $P.AppPy)) { Stop-FdProcessTree -ProcessId $p.ProcessId }
foreach ($p in (Get-FdProcessesByCommandLine -Names @('chrome.exe', 'msedge.exe') -Contains $P.BrowserProfile)) { Stop-FdProcessTree -ProcessId $p.ProcessId }
Remove-Item -LiteralPath $P.StopFile -Force -ErrorAction SilentlyContinue
if ($RemoveTailscaleServe) {
    $ts = Get-Command tailscale.exe -ErrorAction SilentlyContinue
    if ($ts) { Invoke-FdNative -Exe $ts.Source -Arguments @('serve', '--https=443', 'off') | Out-Null; Say 'Turned off Tailscale Serve on port 443' }
}
if ($RemoveVenv -and (Test-Path -LiteralPath $P.Venv)) { Remove-Item -LiteralPath $P.Venv -Recurse -Force; Say 'Removed .venv' }
Say 'Uninstalled. Your config, notes, credentials, logs and photos were left in place.'
