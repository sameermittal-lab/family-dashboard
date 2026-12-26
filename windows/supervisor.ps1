<#
.SYNOPSIS
  Family Dashboard supervisor: keeps the backend and the kiosk browser running.
.DESCRIPTION
  Started at logon by the "FamilyDashboard Supervisor" scheduled task (install.ps1).
  - Backend: .venv\Scripts\python.exe app.py, restarted on exit or hang
    (3 failed /health/live polls) with bounded exponential backoff (2 s .. 300 s).
  - Browser: Chrome (Edge fallback) in kiosk mode with its own profile in run\,
    restarted when it exits or when the wall page stops sending heartbeats.
  - Handles run\requests\*.json from the backend (restart, update, rollback).
  - Writes run\supervisor.json for the phone's diagnostics view.
  - Logs to logs\watchdog.log; repeated recovery goes to the Windows Event Log.
  Manual use: powershell -ExecutionPolicy Bypass -File windows\supervisor.ps1 [-NoBrowser]
              powershell -ExecutionPolicy Bypass -File windows\supervisor.ps1 -Stop
#>
[CmdletBinding()]
param(
    [string]$HomeDir,
    [int]$Port = 5000,
    [switch]$NoBrowser,
    [int]$MaxRuntimeSeconds = 0,
    [switch]$Stop
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.psm1') -Force -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.Update.psm1') -Force -DisableNameChecking

$HomeDir = Get-FdHome -HomeDir $HomeDir
$P = Get-FdPaths -HomeDir $HomeDir
$LogPath = Join-Path $P.Logs 'watchdog.log'
$BaseUrl = "http://127.0.0.1:$Port"

function Write-WatchLog([string]$Message, [string]$Level = 'INFO') { Write-FdLog -LogPath $LogPath -Message $Message -Level $Level -HomeDir $HomeDir }

if ($Stop) {
    New-Item -ItemType Directory -Path $P.Run -Force | Out-Null
    Set-Content -LiteralPath $P.StopFile -Value (ConvertTo-FdIso) -Encoding ASCII
    Write-Output 'Stop requested; the supervisor exits within a few seconds.'
    exit 0
}

$mutex = New-Object System.Threading.Mutex($false, 'Local\FamilyDashboardSupervisor')
if (-not $mutex.WaitOne(0)) { exit 0 }

foreach ($d in @($P.Logs, $P.Run, $P.Requests, $P.RequestsDone)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
Remove-Item -LiteralPath $P.StopFile -Force -ErrorAction SilentlyContinue

$Version = 'unknown'
$vf = Join-Path (Join-Path $HomeDir 'dashboard') 'version.py'
if (Test-Path -LiteralPath $vf) { $m = Select-String -LiteralPath $vf -Pattern '__version__\s*=\s*"([^"]+)"'; if ($m) { $Version = $m.Matches[0].Groups[1].Value } }

$env:DASHBOARD_HOME = $HomeDir
$env:DASHBOARD_SUPERVISED = '1'
$env:DASHBOARD_PORT = "$Port"
$env:PYTHONUNBUFFERED = '1'

$StartedAt = Get-Date
$B = @{ Proc = $null; State = 'stopped'; StartedAt = $null; ReadySince = $null; Failures = 0; NextStartAt = [datetime]::MinValue
        LiveFailures = 0; LastLive = [datetime]::MinValue; LastReady = [datetime]::MinValue; BootId = $null; HeartbeatAge = $null
        Restarts = (New-Object System.Collections.ArrayList); LastReason = $null; LastRestartAt = $null }
$W = @{ State = 'stopped'; Kind = $null; StartedAt = $null; Failures = 0; NextStartAt = [datetime]::MinValue; LastScan = [datetime]::MinValue
        Pids = @(); Restarts = (New-Object System.Collections.ArrayList); LastReason = $null; LastRestartAt = $null }
$Recoveries = New-Object System.Collections.ArrayList
$LastEventAt = [datetime]::MinValue
$EventLogOk = $false
$LastStatusAt = [datetime]::MinValue

function Register-Recovery([string]$What, [string]$Reason) {
    [void]$Recoveries.Add((Get-Date))
    $n = Get-FdRecentCount -Times $Recoveries -WindowMinutes 30
    if ($n -ge 3 -and ((Get-Date) - $script:LastEventAt).TotalMinutes -ge 30) {
        $msg = "Family Dashboard recovered $n times in 30 minutes. Last: $What ($Reason). See logs\watchdog.log."
        $script:EventLogOk = Write-FdEvent -Message $msg -EntryType Warning -EventId 1001
        $script:LastEventAt = Get-Date
        Write-WatchLog "repeated recovery ($n in 30 min); event log written=$($script:EventLogOk)" 'WARNING'
    }
}

function Start-Backend([string]$Reason) {
    if (-not (Test-Path -LiteralPath $P.VenvPython)) {
        Write-WatchLog 'virtualenv missing (.venv); run setup.bat again' 'ERROR'
        $B.NextStartAt = (Get-Date).AddSeconds(60); return
    }
    foreach ($f in @($P.ConsoleOut, $P.ConsoleErr)) { Invoke-FdLogRotation -Path $f -MaxBytes 0 -Keep 3 | Out-Null }
    $B.Proc = Start-Process -FilePath $P.VenvPython -ArgumentList @("`"$($P.AppPy)`"") -WorkingDirectory $HomeDir -NoNewWindow -PassThru `
        -RedirectStandardOutput $P.ConsoleOut -RedirectStandardError $P.ConsoleErr
    $B.State = 'starting'; $B.StartedAt = Get-Date; $B.ReadySince = $null; $B.LiveFailures = 0
    Write-WatchLog "backend started pid=$($B.Proc.Id) ($Reason)"
}

function Stop-Backend([string]$Reason) {
    $B.State = 'stopping'
    if ($B.Proc -and -not $B.Proc.HasExited) { Stop-FdProcessTree -ProcessId $B.Proc.Id }
    foreach ($p in (Get-FdProcessesByCommandLine -Names @('python.exe', 'pythonw.exe') -Contains $P.AppPy)) { Stop-FdProcessTree -ProcessId $p.ProcessId }
    $B.Proc = $null; $B.State = 'stopped'
    Write-WatchLog "backend stopped ($Reason)"
}

function Register-BackendFailure([string]$Reason) {
    $B.Failures++; $B.LastReason = $Reason; $B.LastRestartAt = Get-Date; [void]$B.Restarts.Add((Get-Date))
    $delay = Get-FdBackoffSeconds -Failures $B.Failures
    $B.NextStartAt = (Get-Date).AddSeconds($delay)
    Write-WatchLog "backend recovery: $Reason; restarting in ${delay}s (consecutive failure $($B.Failures))" 'WARNING'
    Register-Recovery 'backend' $Reason
}

function Wait-BackendReady([int]$TimeoutSec) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if ($B.Proc -and $B.Proc.HasExited) { return $false }
        if ((Invoke-FdHttpGet -Url "$BaseUrl/health/ready" -TimeoutSec 5).Status -eq 200) { $B.State = 'ready'; $B.ReadySince = Get-Date; return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Install-Deps {
    $log = Join-Path $P.Logs 'installer.log'
    Write-FdLog -LogPath $log -Message 'update: installing requirements.lock' -HomeDir $HomeDir
    $r = Invoke-FdNative -Exe $P.VenvPython -Arguments @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-hashes', '-r', $P.Lock)
    Write-FdLog -LogPath $log -Message ("update: pip exit $($r.ExitCode); " + (($r.Output | Select-Object -Last 3) -join ' | ')) -HomeDir $HomeDir
    return ($r.ExitCode -eq 0)
}

function Watch-Backend {
    $now = Get-Date
    if ($null -eq $B.Proc) {
        if ($now -ge $B.NextStartAt) { Start-Backend 'scheduled start' }
        return
    }
    if ($B.Proc.HasExited) {
        $code = $B.Proc.ExitCode
        $B.Proc = $null; $B.State = 'stopped'
        Register-BackendFailure "exited with code $code"
        return
    }
    if ($B.State -eq 'starting') {
        if (($now - $B.LastReady).TotalSeconds -ge 2) {
            $B.LastReady = $now
            $r = Invoke-FdHttpGet -Url "$BaseUrl/health/ready" -TimeoutSec 5
            if ($r.Status -eq 200) {
                $B.State = 'ready'; $B.ReadySince = $now; $B.BootId = Get-FdProp $r.Json 'boot_id'
                Write-WatchLog "backend ready (boot $($B.BootId))"
            } elseif (($now - $B.StartedAt).TotalSeconds -gt 120) {
                Stop-Backend 'not ready after 120s'; Register-BackendFailure 'not ready after 120s'
            }
        }
        return
    }
    if (($now - $B.LastLive).TotalSeconds -ge 10) {
        $B.LastLive = $now
        $r = Invoke-FdHttpGet -Url "$BaseUrl/health/live" -TimeoutSec 5
        if ($r.Status -eq 200) { $B.LiveFailures = 0 } else {
            $B.LiveFailures++
            Write-WatchLog "health/live failed ($($B.LiveFailures)/3)" 'WARNING'
            if ($B.LiveFailures -ge 3) { Stop-Backend 'hang'; Register-BackendFailure 'hang: /health/live failed 3 times'; return }
        }
        if ($B.Failures -gt 0 -and $B.ReadySince -and ($now - $B.ReadySince).TotalMinutes -ge 10) {
            Write-WatchLog "backend healthy for 10 min; backoff reset"; $B.Failures = 0
        }
    }
    if (($now - $B.LastReady).TotalSeconds -ge 30) {
        $B.LastReady = $now
        $r = Invoke-FdHttpGet -Url "$BaseUrl/health/ready" -TimeoutSec 5
        if ($r.Status -eq 200) { $B.HeartbeatAge = Get-FdProp $r.Json 'display_heartbeat_age_s'; $B.BootId = Get-FdProp $r.Json 'boot_id' }
    }
}

function Get-OwnBrowser { return @(Get-FdProcessesByCommandLine -Names @('chrome.exe', 'msedge.exe') -Contains $P.BrowserProfile) }

function Start-Browser([string]$Reason) {
    $br = Find-FdBrowser
    if (-not $br) { Write-WatchLog 'no Chrome or Edge found; retrying in 5 min' 'ERROR'; $W.NextStartAt = (Get-Date).AddMinutes(5); return }
    New-Item -ItemType Directory -Path $P.BrowserProfile -Force | Out-Null
    Reset-FdBrowserCrashFlag -ProfileDir $P.BrowserProfile | Out-Null
    $url = "$BaseUrl/"
    if ($B.State -ne 'ready') { $url = ([Uri]$P.OfflinePage).AbsoluteUri + '?target=' + [Uri]::EscapeDataString("$BaseUrl/") }
    Start-Process -FilePath $br.Path -ArgumentList (Get-FdBrowserArguments -Kind $br.Kind -ProfileDir $P.BrowserProfile -Url $url) | Out-Null
    $W.State = 'running'; $W.Kind = $br.Kind; $W.StartedAt = Get-Date; $W.LastScan = Get-Date
    Write-WatchLog "browser started ($($br.Kind), $Reason)"
}

function Stop-Browser([string]$Reason) {
    foreach ($p in (Get-OwnBrowser)) { Stop-FdProcessTree -ProcessId $p.ProcessId }
    $W.State = 'stopped'; $W.Pids = @()
    Write-WatchLog "browser stopped ($Reason)"
}

function Register-BrowserFailure([string]$Reason) {
    $W.Failures++; $W.LastReason = $Reason; $W.LastRestartAt = Get-Date; [void]$W.Restarts.Add((Get-Date))
    $delay = Get-FdBackoffSeconds -Failures $W.Failures
    $W.NextStartAt = (Get-Date).AddSeconds($delay)
    Write-WatchLog "browser recovery: $Reason; relaunching in ${delay}s" 'WARNING'
    Register-Recovery 'browser' $Reason
}

function Watch-Browser {
    if ($NoBrowser) { return }
    $now = Get-Date
    if (($now - $W.LastScan).TotalSeconds -lt 5) { return }
    $W.LastScan = $now
    $procs = @(Get-OwnBrowser)
    $W.Pids = @($procs | ForEach-Object { $_.ProcessId })
    if ($procs.Count -eq 0) {
        if ($W.State -eq 'running') { $W.State = 'stopped'; Register-BrowserFailure 'browser exited' }
        $backendUp = ($B.State -eq 'ready') -or (($now - $StartedAt).TotalSeconds -gt 120)
        if ($backendUp -and $now -ge $W.NextStartAt) { Start-Browser 'not running' }
        return
    }
    if ($W.State -ne 'running') { $W.State = 'running'; $W.StartedAt = $now; Write-WatchLog 'browser found running; adopted' }
    $up = ($now - $W.StartedAt).TotalSeconds
    if ($B.State -eq 'ready' -and $up -gt 120) {
        $age = $B.HeartbeatAge
        if (($null -eq $age -and $up -gt 180) -or ($null -ne $age -and [double]$age -gt 180)) {
            Stop-Browser 'display heartbeat stale'; Register-BrowserFailure 'display heartbeat stale'; $B.HeartbeatAge = $null
        }
    }
    if ($W.Failures -gt 0 -and $W.StartedAt -and ($now - $W.StartedAt).TotalMinutes -ge 10) { $W.Failures = 0 }
}

function Invoke-Requests {
    foreach ($r in (Get-FdPendingRequests -Paths $P)) {
        Write-WatchLog "request $($r.Action) ($($r.Id))"
        $ok = $true; $msg = ''
        try {
            switch ($r.Action) {
                'restart_backend' { Stop-Backend 'requested'; Start-Backend 'requested'; $ok = Wait-BackendReady 120; $msg = 'backend restarted' }
                'restart_browser' { if ($NoBrowser) { $ok = $false; $msg = 'browser supervision is off' } else { Stop-Browser 'requested'; Start-Browser 'requested'; $msg = 'browser restarted' } }
                'update_check' { $c = Invoke-FdUpdateCheck -Paths $P; $ok = $c.Ok; $msg = $c.Message }
                'update_apply' {
                    $res = Invoke-FdUpdateApply -Paths $P -StopBackend { Stop-Backend 'update' } -StartBackendAndWait { param($t) Start-Backend 'update'; Wait-BackendReady $t } -InstallDeps { Install-Deps }
                    $ok = $res.Ok; $msg = $res.Message
                    if (-not $ok) { Register-Recovery 'update' $msg }
                }
                'rollback' {
                    $res = Invoke-FdRollback -Paths $P -StopBackend { Stop-Backend 'rollback' } -StartBackendAndWait { param($t) Start-Backend 'rollback'; Wait-BackendReady $t } -InstallDeps { Install-Deps }
                    $ok = $res.Ok; $msg = $res.Message
                }
                default { $ok = $false; $msg = 'unknown action' }
            }
        } catch { $ok = $false; $msg = "failed: $($_.Exception.Message)" }
        Write-WatchLog "request $($r.Action) -> ok=$ok $msg"
        Complete-FdRequest -Paths $P -Request $r -Ok $ok -Message (Protect-FdText -Text $msg -HomeDir $HomeDir)
    }
}

function Write-Status {
    $u = Get-FdUpdateState -Paths $P
    $iso = { param($t) if ($t) { ConvertTo-FdIso $t } else { $null } }
    $status = [ordered]@{
        schema = 1; pid = $PID; started_at = (ConvertTo-FdIso $StartedAt); updated_at = (ConvertTo-FdIso); version = $Version
        backend = [ordered]@{ pid = $(if ($B.Proc) { $B.Proc.Id } else { $null }); state = $B.State; boot_id = $B.BootId
            restarts_24h = (Get-FdRecentCount -Times $B.Restarts -WindowMinutes 1440); last_restart_reason = $B.LastReason
            last_restart_at = (& $iso $B.LastRestartAt) }
        browser = [ordered]@{ pid = $(if ($W.Pids.Count -gt 0) { $W.Pids[0] } else { $null }); kind = $W.Kind; state = $(if ($NoBrowser) { 'disabled' } else { $W.State })
            restarts_24h = (Get-FdRecentCount -Times $W.Restarts -WindowMinutes 1440); last_restart_reason = $W.LastReason
            last_restart_at = (& $iso $W.LastRestartAt) }
        update = [ordered]@{ state = $u.state; current = $u.current; previous = $u.previous; last_result = $u.last_result; last_checked_at = $u.last_checked_at }
        event_log = $EventLogOk
    }
    Write-FdJsonAtomic -Path $P.Status -Object $status
}

Write-WatchLog "supervisor $Version starting (pid $PID, port $Port, browser=$(-not $NoBrowser))"
$adopt = Invoke-FdHttpGet -Url "$BaseUrl/health/live" -TimeoutSec 3
if ($adopt.Status -eq 200) {
    $existing = @(Get-FdProcessesByCommandLine -Names @('python.exe', 'pythonw.exe') -Contains $P.AppPy)
    if ($existing.Count -gt 0) {
        Write-WatchLog 'restarting a backend left over from a previous supervisor'
        Stop-Backend 'left over from previous supervisor'
    }
}

try {
    while ($true) {
        try {
            if (Test-Path -LiteralPath $P.StopFile) { Write-WatchLog 'stop file found; shutting down'; break }
            if ($MaxRuntimeSeconds -gt 0 -and ((Get-Date) - $StartedAt).TotalSeconds -gt $MaxRuntimeSeconds) { Write-WatchLog 'max runtime reached'; break }
            Invoke-Requests
            Watch-Backend
            Watch-Browser
            if (((Get-Date) - $LastStatusAt).TotalSeconds -ge 5) { Write-Status; $LastStatusAt = Get-Date }
        } catch {
            Write-WatchLog "supervisor loop error: $($_.Exception.Message)" 'ERROR'
            Start-Sleep -Seconds 5
        }
        Start-Sleep -Seconds 2
    }
} finally {
    Stop-Backend 'supervisor exit'
    if (-not $NoBrowser) { Stop-Browser 'supervisor exit' }
    Remove-Item -LiteralPath $P.StopFile -Force -ErrorAction SilentlyContinue
    $B.State = 'stopped'; $W.State = 'stopped'
    try { Write-Status } catch { }
    $mutex.ReleaseMutex()
    Write-WatchLog 'supervisor stopped'
}
