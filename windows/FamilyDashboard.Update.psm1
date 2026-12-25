# Family Dashboard - safe update and rollback, driven by supervisor.ps1.
# Update = fast-forward of the current branch to its tracked upstream, only on a
# clean tree, health-gated, with automatic rollback. The phone can trigger it but
# never chooses a ref. Windows PowerShell 5.1 compatible.
Set-StrictMode -Version 2.0

function Get-FdUpdateState {
    param([Parameter(Mandatory)][hashtable]$Paths)
    $s = Read-FdJson -Path $Paths.UpdateState
    $state = @{ previous = $null; current = $null; bad_target = $null; state = 'idle'; last_result = $null; last_checked_at = $null }
    if ($s) { foreach ($k in @($state.Keys)) { $v = Get-FdProp $s $k; if ($null -ne $v) { $state[$k] = $v } } }
    return $state
}

function Save-FdUpdateState { param([Parameter(Mandatory)][hashtable]$Paths, [Parameter(Mandatory)][hashtable]$State) Write-FdJsonAtomic -Path $Paths.UpdateState -Object $State }

function Invoke-FdUpdateCheck {
    param([Parameter(Mandatory)][hashtable]$Paths, [string]$Git = (Find-FdGit), [switch]$NoFetch)
    $r = @{ Ok = $false; Message = ''; Head = $null; Upstream = $null; UpstreamHead = $null; Behind = 0; Ahead = 0; CanFastForward = $false }
    if (-not $Git) { $r.Message = 'git is not installed; updates are unavailable'; return $r }
    $h = $Paths.Home
    $up = Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}')
    if ($up.ExitCode -ne 0) { $r.Message = 'current branch has no upstream; updates are unavailable'; return $r }
    $r.Upstream = $up.Output
    if (-not $NoFetch) {
        $f = Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('fetch', '--quiet')
        if ($f.ExitCode -ne 0) { $r.Message = 'git fetch failed (network?)'; return $r }
    }
    $r.Head = (Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('rev-parse', 'HEAD')).Output
    $r.UpstreamHead = (Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('rev-parse', '@{u}')).Output
    $counts = (Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('rev-list', '--left-right', '--count', 'HEAD...@{u}')).Output -split '\s+'
    if ($counts.Count -ge 2) { $r.Ahead = [int]$counts[0]; $r.Behind = [int]$counts[1] }
    $dirty = (Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('status', '--porcelain', '--untracked-files=no')).Output
    if ($dirty) { $r.Message = 'local changes to tracked files; refusing to update'; return $r }
    $r.CanFastForward = ($r.Ahead -eq 0 -and $r.Behind -gt 0)
    $r.Ok = $true
    if ($r.Behind -eq 0) { $r.Message = 'already up to date' }
    elseif (-not $r.CanFastForward) { $r.Message = 'local branch has diverged from upstream; refusing to update' }
    else { $r.Message = "$($r.Behind) new commit(s) available" }
    return $r
}

function Test-FdLockChanged {
    param([string]$Git, [string]$HomeDir, [string]$From, [string]$To)
    $d = Invoke-FdGit -Git $Git -HomeDir $HomeDir -GitArgs @('diff', '--quiet', $From, $To, '--', 'requirements.lock')
    return ($d.ExitCode -ne 0)
}

function Invoke-FdUpdateApply {
    # $StopBackend: { }  $StartBackendAndWait: { param($TimeoutSec) -> $true when /health/ready is 200 }
    # $InstallDeps: { -> $true on success }
    param([Parameter(Mandatory)][hashtable]$Paths, [Parameter(Mandatory)][scriptblock]$StopBackend,
          [Parameter(Mandatory)][scriptblock]$StartBackendAndWait, [Parameter(Mandatory)][scriptblock]$InstallDeps,
          [string]$Git = (Find-FdGit), [int]$HealthTimeoutSec = 180)
    $check = Invoke-FdUpdateCheck -Paths $Paths -Git $Git
    $state = Get-FdUpdateState -Paths $Paths
    $state.last_checked_at = ConvertTo-FdIso
    if (-not $check.Ok -or -not $check.CanFastForward) { $state.last_result = $check.Message; Save-FdUpdateState $Paths $state; return @{ Ok = $check.Ok -and $check.Behind -eq 0; Message = $check.Message } }
    if ($state.bad_target -and $state.bad_target -eq $check.UpstreamHead) {
        $msg = 'the available version failed its health check before and was rolled back; waiting for a newer one'
        $state.last_result = $msg; Save-FdUpdateState $Paths $state; return @{ Ok = $false; Message = $msg }
    }
    $previous = $check.Head; $target = $check.UpstreamHead; $h = $Paths.Home
    $lockChanged = Test-FdLockChanged -Git $Git -HomeDir $h -From $previous -To $target
    $state.previous = $previous; $state.state = 'applying'; Save-FdUpdateState $Paths $state
    & $StopBackend
    $ff = Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('merge', '--ff-only', $target)
    if ($ff.ExitCode -ne 0) {
        & $StartBackendAndWait $HealthTimeoutSec | Out-Null
        $state.state = 'idle'; $state.last_result = 'fast-forward failed; nothing changed'; Save-FdUpdateState $Paths $state
        return @{ Ok = $false; Message = $state.last_result }
    }
    $healthy = $true
    if ($lockChanged) { $healthy = [bool](& $InstallDeps) }
    if ($healthy) { $healthy = [bool](& $StartBackendAndWait $HealthTimeoutSec) }
    if ($healthy) {
        $state.current = $target; $state.state = 'ok'; $state.last_result = "updated to $($target.Substring(0, 8))"
        Save-FdUpdateState $Paths $state
        return @{ Ok = $true; Message = $state.last_result }
    }
    & $StopBackend
    Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('reset', '--keep', $previous) | Out-Null
    if ($lockChanged) { & $InstallDeps | Out-Null }
    & $StartBackendAndWait $HealthTimeoutSec | Out-Null
    $state.current = $previous; $state.bad_target = $target; $state.state = 'rolled_back'
    $state.last_result = "update to $($target.Substring(0, 8)) failed its health check; rolled back to $($previous.Substring(0, 8))"
    Save-FdUpdateState $Paths $state
    return @{ Ok = $false; Message = $state.last_result; RolledBack = $true }
}

function Invoke-FdRollback {
    param([Parameter(Mandatory)][hashtable]$Paths, [Parameter(Mandatory)][scriptblock]$StopBackend,
          [Parameter(Mandatory)][scriptblock]$StartBackendAndWait, [Parameter(Mandatory)][scriptblock]$InstallDeps,
          [string]$Git = (Find-FdGit), [int]$HealthTimeoutSec = 180)
    $state = Get-FdUpdateState -Paths $Paths
    if (-not $Git) { return @{ Ok = $false; Message = 'git is not installed' } }
    if (-not $state.previous) { return @{ Ok = $false; Message = 'no previous version recorded; nothing to roll back to' } }
    $h = $Paths.Home
    $head = (Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('rev-parse', 'HEAD')).Output
    if ($head -eq $state.previous) { return @{ Ok = $true; Message = 'already on the previous version' } }
    $lockChanged = Test-FdLockChanged -Git $Git -HomeDir $h -From $head -To $state.previous
    & $StopBackend
    $reset = Invoke-FdGit -Git $Git -HomeDir $h -GitArgs @('reset', '--keep', $state.previous)
    if ($reset.ExitCode -ne 0) { & $StartBackendAndWait $HealthTimeoutSec | Out-Null; return @{ Ok = $false; Message = 'git refused the rollback (local changes?)' } }
    if ($lockChanged) { & $InstallDeps | Out-Null }
    $ok = [bool](& $StartBackendAndWait $HealthTimeoutSec)
    $msg = "rolled back to $($state.previous.Substring(0, 8))"
    $state.bad_target = $head; $state.current = $state.previous; $state.previous = $null; $state.state = 'rolled_back'; $state.last_result = $msg
    Save-FdUpdateState $Paths $state
    return @{ Ok = $ok; Message = $msg }
}

Export-ModuleMember -Function *-Fd*
