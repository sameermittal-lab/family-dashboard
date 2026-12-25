<#
.SYNOPSIS
  Optional, one-time, elevated kiosk tuning that keeps Windows sign-in protection ON.
.DESCRIPTION
  - Never sleep or hibernate while on AC power (the dashboard's own schedule turns
    the screen off at night; the monitor still blanks on Windows' normal timeout
    when the dashboard releases its screen wake lock).
  - Registers the 'FamilyDashboard' Windows Event Log source so the supervisor can
    report repeated recoveries.
  - -RestoreLockDefaults: removes the lock-screen and "no password after sleep"
    policy values that the v1 configure-kiosk.bat set (exported to run\legacy first).
  It does NOT disable the lock screen, passwords or sign-in, and does not set up
  automatic sign-in. See docs\windows\INSTALL.md for Windows Hello / PIN guidance.
#>
[CmdletBinding()]
param([string]$HomeDir, [switch]$RestoreLockDefaults)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.psm1') -Force -DisableNameChecking
$HomeDir = Get-FdHome -HomeDir $HomeDir
$P = Get-FdPaths -HomeDir $HomeDir
$LogPath = Join-Path $P.Logs 'installer.log'
function Say([string]$m, [string]$lvl = 'INFO') { Write-FdLog -LogPath $LogPath -Message "configure-kiosk: $m" -Level $lvl -HomeDir $HomeDir; Write-Host $m }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Write-Host 'Run configure-kiosk.bat with "Run as administrator".' -ForegroundColor Red; exit 1 }

Invoke-FdNative -Exe 'powercfg.exe' -Arguments @('/change', 'standby-timeout-ac', '0') | Out-Null
Invoke-FdNative -Exe 'powercfg.exe' -Arguments @('/change', 'hibernate-timeout-ac', '0') | Out-Null
Say 'AC power: sleep and hibernate set to never (screen timeout left as is)'

try {
    if (-not [Diagnostics.EventLog]::SourceExists('FamilyDashboard')) { New-EventLog -LogName Application -Source 'FamilyDashboard' }
    Say "Event Log source 'FamilyDashboard' registered"
} catch { Say "Could not register the Event Log source: $($_.Exception.Message)" 'WARNING' }

if ($RestoreLockDefaults) {
    New-Item -ItemType Directory -Path $P.Legacy -Force | Out-Null
    $targets = @(
        @{ Key = 'HKLM\SOFTWARE\Policies\Microsoft\Windows\Personalization'; Name = 'NoLockScreen'; File = 'personalization.reg' },
        @{ Key = 'HKLM\SOFTWARE\Policies\Microsoft\Power\PowerSettings\0e796bdb-100d-47d6-a2d5-f7d2daa51f51'; Name = 'ACSettingIndex'; File = 'sleep-password.reg' },
        @{ Key = 'HKLM\SOFTWARE\Policies\Microsoft\Power\PowerSettings\0e796bdb-100d-47d6-a2d5-f7d2daa51f51'; Name = 'DCSettingIndex'; File = 'sleep-password.reg' }
    )
    foreach ($t in $targets) {
        $psKey = $t.Key.Replace('HKLM\', 'HKLM:\')
        $val = Get-FdRegistryDefault -Path $psKey -Name $t.Name
        if ($null -eq $val) { continue }
        $backup = Join-Path $P.Legacy $t.File
        if (-not (Test-Path -LiteralPath $backup)) { Invoke-FdNative -Exe 'reg.exe' -Arguments @('export', $t.Key, $backup, '/y') | Out-Null }
        Remove-ItemProperty -LiteralPath $psKey -Name $t.Name
        Say "Removed $($t.Key)\$($t.Name) (backup: run\legacy\$($t.File))"
    }
    Say 'Lock screen and sign-in-after-sleep policies are back to Windows defaults.'
}
Say 'Done. Sign-in protection is unchanged.'
