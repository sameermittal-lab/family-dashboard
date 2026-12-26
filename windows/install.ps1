<#
.SYNOPSIS
  One-time (and re-runnable) Family Dashboard install for the signed-in Windows user.
.DESCRIPTION
  1. Finds Python 3.11-3.14 (python.org install, py launcher or registry).
  2. Creates/refreshes .venv and installs requirements.lock with hash checking.
  3. Creates config.json from config.example.json only if it does not exist.
  4. Moves the old v1 Startup-folder launcher aside (kept in run\legacy).
  5. Registers the per-user "FamilyDashboard Supervisor" scheduled task (at logon,
     plus a 5-minute repeat that restarts the supervisor if it ever died).
  6. Optionally points Tailscale Serve at the loopback app (-ConfigureTailscale).
  Needs no administrator rights. Logs to logs\installer.log.
.EXAMPLE
  setup.bat
  setup.bat -ConfigureTailscale
#>
[CmdletBinding()]
param(
    [string]$HomeDir,
    [switch]$ConfigureTailscale,
    [switch]$NoTask,
    [switch]$NoStart,
    [switch]$NonInteractive
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.psm1') -Force -DisableNameChecking

$HomeDir = Get-FdHome -HomeDir $HomeDir
$P = Get-FdPaths -HomeDir $HomeDir
$LogPath = Join-Path $P.Logs 'installer.log'
$TaskName = 'FamilyDashboard Supervisor'

function Say([string]$Message, [string]$Level = 'INFO') {
    Write-FdLog -LogPath $LogPath -Message $Message -Level $Level -HomeDir $HomeDir
    $color = 'Gray'; if ($Level -eq 'WARNING') { $color = 'Yellow' } elseif ($Level -eq 'ERROR') { $color = 'Red' }
    Write-Host $Message -ForegroundColor $color
}

function Invoke-Checked([string]$What, [string]$Exe, [string[]]$Arguments) {
    $r = Invoke-FdNative -Exe $Exe -Arguments $Arguments
    foreach ($line in ($r.Output | Select-Object -Last 15)) { Write-FdLog -LogPath $LogPath -Message "  $line" -HomeDir $HomeDir }
    if ($r.ExitCode -ne 0) { throw "$What failed (exit $($r.ExitCode)). See logs\installer.log." }
}

Say "=== Family Dashboard install $(ConvertTo-FdIso) ==="
if ($env:OS -ne 'Windows_NT') { Say 'This installer is for Windows.' 'ERROR'; exit 1 }
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { Say 'Running elevated. The task is still registered for the signed-in user; elevation is not needed.' 'WARNING' }

# 1. Python
$py = Find-FdPython
if (-not $py) {
    Say 'Python 3.11-3.14 was not found. Install Python 3.12 from https://www.python.org/downloads/windows/ (tick "Add python.exe to PATH"), then run setup.bat again.' 'ERROR'
    exit 2
}
Say "Python $($py.Version) found"

# 2. Virtualenv (rebuilt into .venv.new and swapped in, so a failed rebuild keeps the old one)
$venvOk = $false
if (Test-Path -LiteralPath $P.VenvPython) {
    $v = Test-FdPythonCandidate -Exe $P.VenvPython
    $venvOk = ($v -and (Compare-FdPythonVersion -Version $v) -ge 0)
}
if (-not $venvOk) {
    $newVenv = "$($P.Venv).new"
    if (Test-Path -LiteralPath $newVenv) { Remove-Item -LiteralPath $newVenv -Recurse -Force }
    Say 'Creating virtualenv'
    Invoke-Checked 'venv creation' $py.Exe ($py.PrefixArgs + @('-m', 'venv', $newVenv))
    if (Test-Path -LiteralPath $P.Venv) {
        $old = "$($P.Venv).old"
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
        Move-Item -LiteralPath $P.Venv -Destination $old
    }
    Move-Item -LiteralPath $newVenv -Destination $P.Venv
}
Say 'Installing locked dependencies (hash-checked; this can take a few minutes)'
Invoke-Checked 'dependency install' $P.VenvPython @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-hashes', '-r', $P.Lock)

# 3. Config: never overwrite an existing one (the app migrates it in place, with a backup)
if (-not (Test-Path -LiteralPath $P.Config)) {
    Copy-Item -LiteralPath $P.Example -Destination $P.Config
    Say 'Created config.json from config.example.json'
} else { Say 'Existing config.json kept' }

# 4. Old v1 autostart launched python directly and bypassed every restart loop
$startup = [Environment]::GetFolderPath('Startup')
$legacyVbs = Join-Path $startup 'FamilyDashboard.vbs'
if (Test-Path -LiteralPath $legacyVbs) {
    New-Item -ItemType Directory -Path $P.Legacy -Force | Out-Null
    Move-Item -LiteralPath $legacyVbs -Destination (Join-Path $P.Legacy 'FamilyDashboard.vbs.bak') -Force
    Say 'Moved the old Startup-folder launcher to run\legacy\FamilyDashboard.vbs.bak'
}

# 4b. A v1 dashboard that is still running (started by the old launcher or start.bat as
# "python app.py") holds port 5000, and its kiosk window would sit on top of the new one.
# Only those exact v1 shapes are stopped; the v2 backend runs with the full app.py path.
foreach ($l in @(Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue)) {
    $proc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($l.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc -and $proc.Name -like 'python*' -and $proc.CommandLine -match 'app\.py' -and
        $proc.CommandLine.IndexOf($P.AppPy, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
        Stop-FdProcessTree -ProcessId $proc.ProcessId
        Say 'Stopped the running v1 dashboard server so the new one can start'
    }
}
foreach ($c in @(Get-CimInstance -ClassName Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue)) {
    if ($c.CommandLine -and $c.CommandLine -match '--app=http://localhost:5000' -and $c.CommandLine -notmatch 'browser-profile') {
        Stop-FdProcessTree -ProcessId $c.ProcessId
        Say 'Closed the v1 kiosk window'
    }
}

# 5. Scheduled task
if (-not $NoTask) {
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $script = Join-Path $PSScriptRoot 'supervisor.ps1'
    $action = New-ScheduledTaskAction -Execute $ps -WorkingDirectory $HomeDir `
        -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
    $atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
    $repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($atLogon, $repeat) -Principal $principal -Settings $settings `
        -Description 'Keeps the Family Dashboard backend and kiosk browser running.' -Force | Out-Null
    Enable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
    Say "Registered scheduled task '$TaskName' for $user"
}

# 6. Tailscale Serve (optional; only when Tailscale is already installed and signed in)
$ts = Get-Command tailscale.exe -ErrorAction SilentlyContinue
$tsExe = $null
if ($ts) { $tsExe = $ts.Source } elseif (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe')) { $tsExe = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
if ($tsExe) {
    $tsRunning = $false
    try { $st = ((Invoke-FdNative -Exe $tsExe -Arguments @('status', '--json')).Output -join "`n") | ConvertFrom-Json; $tsRunning = ((Get-FdProp $st 'BackendState') -eq 'Running') } catch { }
    if (-not $ConfigureTailscale -and $tsRunning -and -not $NonInteractive) {
        $answer = Read-Host 'Tailscale is signed in. Share the dashboard privately on your tailnet with Tailscale Serve? [Y/n]'
        $ConfigureTailscale = ($answer -eq '' -or $answer -match '^[Yy]')
    }
    if ($ConfigureTailscale) {
        if (-not $tsRunning) { Say 'Tailscale is installed but not signed in; skipped Tailscale Serve. Sign in, then run setup.bat -ConfigureTailscale.' 'WARNING' }
        else {
            $serve = Invoke-FdNative -Exe $tsExe -Arguments @('serve', '--bg', 'http://127.0.0.1:5000')
            foreach ($line in $serve.Output) { Write-FdLog -LogPath $LogPath -Message "  $line" -HomeDir $HomeDir }
            if ($serve.ExitCode -eq 0) { Say 'Tailscale Serve now proxies https://<this-pc>.<tailnet>.ts.net to the dashboard.' }
            else { Say 'tailscale serve failed (is HTTPS enabled for your tailnet?). See docs\windows\INSTALL.md.' 'WARNING' }
        }
    }
} elseif ($ConfigureTailscale) { Say 'Tailscale is not installed; skipped. See docs\windows\INSTALL.md.' 'WARNING' }

if (-not $NoTask -and -not $NoStart) {
    Start-ScheduledTask -TaskName $TaskName
    Say 'Dashboard starting. It will also start automatically every time you sign in.'
}
Say "Done. Logs: logs\installer.log, logs\watchdog.log, logs\app.log"
exit 0
