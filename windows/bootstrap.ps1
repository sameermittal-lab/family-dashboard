<#
.SYNOPSIS
  Idempotent prerequisite check and upgrade for an existing Family Dashboard PC.
.DESCRIPTION
  Checks Python, Git, a supported browser and Tailscale. Missing software is
  installed with winget; existing software is left alone. After prerequisites
  are ready, this script stops the scheduled supervisor, a manual start.bat
  loop, and dashboard-owned backend/browser processes, runs install.ps1, then
  restarts the scheduled supervisor. It never stops unrelated Python, cmd or
  browser processes.
#>
[CmdletBinding()]
param(
    [string]$HomeDir,
    [switch]$ConfigureTailscale,
    [switch]$NoTask,
    [switch]$NoStart,
    [switch]$NonInteractive,
    [switch]$SkipPrerequisiteInstall,
    [switch]$SkipTailscale
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'FamilyDashboard.psm1') -Force -DisableNameChecking

$HomeDir = Get-FdHome -HomeDir $HomeDir
$P = Get-FdPaths -HomeDir $HomeDir
$LogPath = Join-Path $P.Logs 'installer.log'
$TaskName = 'FamilyDashboard Supervisor'
$SupervisorPath = Join-Path $PSScriptRoot 'supervisor.ps1'

function Say([string]$Message, [string]$Level = 'INFO') {
    Write-FdLog -LogPath $LogPath -Message "bootstrap: $Message" -Level $Level -HomeDir $HomeDir
    $color = 'Gray'; if ($Level -eq 'WARNING') { $color = 'Yellow' } elseif ($Level -eq 'ERROR') { $color = 'Red' }
    Write-Host $Message -ForegroundColor $color
}

function Update-ProcessPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = @($machine, $user, $env:Path) -join ';'
}

function Find-Tailscale {
    $cmd = Get-Command tailscale.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
        if ($base) {
            $candidate = Join-Path $base 'Tailscale\tailscale.exe'
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
    return $null
}

function Install-FdPrerequisite([string]$Name, [string]$Id) {
    if ($SkipPrerequisiteInstall) { throw "$Name is missing and prerequisite installation was disabled." }
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "$Name is missing and winget is unavailable. Install Microsoft App Installer, then run setup.bat again."
    }
    Say "Installing missing prerequisite: $Name"
    $result = Invoke-FdNative -Exe $winget.Source -Arguments @(
        'install', '--id', $Id, '--exact', '--silent', '--accept-package-agreements',
        '--accept-source-agreements', '--disable-interactivity')
    foreach ($line in ($result.Output | Select-Object -Last 20)) {
        Write-FdLog -LogPath $LogPath -Message "  $line" -HomeDir $HomeDir
    }
    if ($result.ExitCode -ne 0) { throw "$Name installation failed (winget exit $($result.ExitCode)). See logs\installer.log." }
    Update-ProcessPath
}

function Get-TailscaleRunning([string]$Exe) {
    if (-not $Exe) { return $false }
    try {
        $result = Invoke-FdNative -Exe $Exe -Arguments @('status', '--json')
        if ($result.ExitCode -ne 0) { return $false }
        $state = (($result.Output -join "`n") | ConvertFrom-Json).BackendState
        return ($state -eq 'Running')
    } catch { return $false }
}

function Wait-Until([scriptblock]$Condition, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Stop-ExistingDashboard {
    Say 'Stopping the existing dashboard before installation'
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Disable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    }

    if (Test-Path -LiteralPath $SupervisorPath) {
        $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        Invoke-FdNative -Exe $ps -Arguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $SupervisorPath, '-HomeDir', $HomeDir, '-Stop') | Out-Null
    }

    $escapedHome = [regex]::Escape($HomeDir)
    $escapedStart = [regex]::Escape((Join-Path $HomeDir 'start.bat'))
    foreach ($proc in @(Get-CimInstance -ClassName Win32_Process -Filter "Name='cmd.exe'" -ErrorAction SilentlyContinue)) {
        if ($proc.CommandLine -and $proc.CommandLine -match $escapedHome -and $proc.CommandLine -match $escapedStart) {
            Stop-FdProcessTree -ProcessId $proc.ProcessId
            Say 'Stopped a running start.bat restart loop'
        }
    }

    foreach ($proc in @(Get-FdProcessesByCommandLine -Names @('powershell.exe', 'pwsh.exe') -Contains $SupervisorPath)) {
        if ($proc.ProcessId -ne $PID) { Stop-FdProcessTree -ProcessId $proc.ProcessId }
    }
    foreach ($proc in @(Get-FdProcessesByCommandLine -Names @('python.exe', 'pythonw.exe') -Contains $P.AppPy)) {
        Stop-FdProcessTree -ProcessId $proc.ProcessId
    }
    foreach ($proc in @(Get-FdProcessesByCommandLine -Names @('chrome.exe', 'msedge.exe') -Contains $P.BrowserProfile)) {
        Stop-FdProcessTree -ProcessId $proc.ProcessId
    }

    Wait-Until { @(Get-FdProcessesByCommandLine -Names @('python.exe', 'pythonw.exe') -Contains $P.AppPy).Count -eq 0 } 20 | Out-Null
    return [bool]$task
}

Say "=== Family Dashboard prerequisite check $(ConvertTo-FdIso) ==="
if ($env:OS -ne 'Windows_NT') { Say 'This script runs only on Windows.' 'ERROR'; exit 1 }
$priorTask = [bool](Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)

try {
    $python = Find-FdPython
    if ($python) { Say "Python $($python.Version) found; skipped" }
    else {
        Install-FdPrerequisite 'Python 3.12' 'Python.Python.3.12'
        $python = Find-FdPython
        if (-not $python) { throw 'Python was installed but could not be discovered. Sign out and back in, then run setup.bat again.' }
        Say "Python $($python.Version) installed"
    }

    $git = Find-FdGit
    if ($git) { Say 'Git for Windows found; skipped' }
    else {
        Install-FdPrerequisite 'Git for Windows' 'Git.Git'
        $git = Find-FdGit
        if (-not $git) { throw 'Git was installed but could not be discovered. Sign out and back in, then run setup.bat again.' }
        Say 'Git for Windows installed'
    }

    $browser = Find-FdBrowser
    if ($browser) { Say "$($browser.Kind) browser found; skipped" }
    else {
        Install-FdPrerequisite 'Google Chrome' 'Google.Chrome'
        $browser = Find-FdBrowser
        if (-not $browser) { throw 'Chrome was installed but could not be discovered.' }
        Say 'Google Chrome installed'
    }

    $tailscale = $null
    $tailscaleRunning = $false
    if (-not $SkipTailscale) {
        $tailscale = Find-Tailscale
        if ($tailscale) { Say 'Tailscale found; skipped' }
        else {
            Install-FdPrerequisite 'Tailscale' 'Tailscale.Tailscale'
            $tailscale = Find-Tailscale
            if (-not $tailscale) { throw 'Tailscale was installed but could not be discovered. Sign out and back in, then run setup.bat again.' }
            Say 'Tailscale installed'
        }
        $tailscaleRunning = Get-TailscaleRunning -Exe $tailscale
        if (-not $tailscaleRunning -and -not $NonInteractive) {
            $ipn = Join-Path (Split-Path -Parent $tailscale) 'tailscale-ipn.exe'
            if (Test-Path -LiteralPath $ipn) { Start-Process -FilePath $ipn | Out-Null }
            Say 'Sign in to Tailscale in the window that opened, then return here.' 'WARNING'
            Read-Host 'Press Enter after Tailscale says Connected' | Out-Null
            $tailscaleRunning = Get-TailscaleRunning -Exe $tailscale
        }
        if (-not $tailscaleRunning) {
            Say 'Tailscale is installed but not signed in. The dashboard will work on the PC; run setup.bat again after signing in to enable phone access.' 'WARNING'
        } else { $ConfigureTailscale = $true }
    } else { Say 'Tailscale check skipped by request' 'WARNING' }

    $hadTask = Stop-ExistingDashboard
    $installArgs = @('-HomeDir', $HomeDir)
    if ($ConfigureTailscale) { $installArgs += '-ConfigureTailscale' }
    if ($NoTask) { $installArgs += '-NoTask' }
    if ($NoStart) { $installArgs += '-NoStart' }
    if ($NonInteractive) { $installArgs += '-NonInteractive' }

    $result = Invoke-FdNative -Exe (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') `
        -Arguments (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'install.ps1')) + $installArgs)
    foreach ($line in $result.Output) { Write-Host $line }
    if ($result.ExitCode -ne 0) {
        if ($hadTask) {
            Enable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
            Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        }
        throw "Dashboard installation failed (exit $($result.ExitCode)). The previous scheduled task was restored."
    }
    Say 'Prerequisites and dashboard installation completed successfully'
    exit 0
} catch {
    if ($priorTask) {
        Enable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
        Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Say 'The previous dashboard task was restored after setup failed' 'WARNING'
    }
    Say $_.Exception.Message 'ERROR'
    exit 2
}
