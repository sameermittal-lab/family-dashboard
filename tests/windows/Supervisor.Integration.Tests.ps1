# End-to-end supervisor test. Windows only (runs in .github/workflows/windows.yml after
# install.ps1 has created .venv). Exercises crash restart, hang restart, a backend
# request, the status file and a clean stop. Skipped on Linux.
BeforeDiscovery { $script:OnWindows = ($env:OS -eq 'Windows_NT') -and (Test-Path (Join-Path $PSScriptRoot '..' '..' '.venv' 'Scripts' 'python.exe')) }

BeforeAll {
    $script:Root = (Resolve-Path (Join-Path $PSScriptRoot '..' '..')).Path
    Import-Module (Join-Path $Root 'windows' 'FamilyDashboard.psm1') -Force -DisableNameChecking
    $script:P = Get-FdPaths -HomeDir $Root
    $script:Base = 'http://127.0.0.1:5000'
    function Wait-Until([scriptblock]$Cond, [int]$Seconds) {
        $deadline = (Get-Date).AddSeconds($Seconds)
        while ((Get-Date) -lt $deadline) { if (& $Cond) { return $true }; Start-Sleep -Seconds 1 }
        return $false
    }
    function Get-BootId { (Invoke-FdHttpGet -Url "$Base/health/live" -TimeoutSec 3).Json.boot_id }
    function Get-Backend { @(Get-FdProcessesByCommandLine -Names @('python.exe') -Contains $P.AppPy) }
}

Describe 'supervisor.ps1' -Tag Integration -Skip:(-not $OnWindows) {
    BeforeAll {
        if (-not (Test-Path $P.Config)) { Copy-Item $P.Example $P.Config }
        $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $script:Sup = Start-Process -FilePath $ps -PassThru -WindowStyle Hidden -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Root 'windows\supervisor.ps1'), '-NoBrowser', '-MaxRuntimeSeconds', '900')
        Wait-Until { (Invoke-FdHttpGet -Url "$Base/health/ready" -TimeoutSec 3).Status -eq 200 } 120 | Should -BeTrue
    }
    AfterAll {
        if ($Sup -and -not $Sup.HasExited) { Stop-FdProcessTree -ProcessId $Sup.Id }
    }

    It 'restarts the backend after it is killed' {
        $before = Get-BootId
        foreach ($proc in (Get-Backend)) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
        Wait-Until { $b = Get-BootId; $b -and $b -ne $before } 90 | Should -BeTrue
    }

    It 'restarts the backend when it hangs' {
        Add-Type -Namespace Fd -Name Nt -MemberDefinition '[DllImport("ntdll.dll")] public static extern int NtSuspendProcess(System.IntPtr h);'
        # The crash test immediately before this one observes the new boot ID
        # before the supervisor necessarily publishes its ready state. Suspend
        # only an established ready backend so this exercises the live-health
        # hang path rather than the separate startup-timeout path.
        Wait-Until { $s = Read-FdJson $P.Status; $s -and $s.backend.state -eq 'ready' } 30 | Should -BeTrue
        $before = Get-BootId
        foreach ($proc in (Get-Backend)) { [Fd.Nt]::NtSuspendProcess((Get-Process -Id $proc.ProcessId).Handle) | Out-Null }
        Wait-Until { $b = Get-BootId; $b -and $b -ne $before } 150 | Should -BeTrue
        Get-Content (Join-Path $P.Logs 'watchdog.log') -Raw | Should -Match 'hang'
    }

    It 'acts on a restart_backend request file' {
        $before = Get-BootId
        Write-FdJsonAtomic -Path (Join-Path $P.Requests 'ci-restart.json') -Object @{ id = 'ci-restart'; action = 'restart_backend'; requested_at = (ConvertTo-FdIso); source = 'api' }
        Wait-Until { Test-Path (Join-Path $P.RequestsDone 'ci-restart.json') } 150 | Should -BeTrue
        (Read-FdJson (Join-Path $P.RequestsDone 'ci-restart.json')).ok | Should -BeTrue
        Get-BootId | Should -Not -Be $before
    }

    It 'publishes run\supervisor.json' {
        $s = Read-FdJson $P.Status
        $s.schema | Should -Be 1
        $s.backend.state | Should -Be 'ready'
        $s.backend.restarts_24h | Should -BeGreaterOrEqual 2
        $s.browser.state | Should -Be 'disabled'
    }

    It 'stops cleanly on request' {
        & (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'windows\supervisor.ps1') -Stop | Out-Null
        Wait-Until { $Sup.HasExited } 60 | Should -BeTrue
        Wait-Until { @(Get-Backend).Count -eq 0 } 30 | Should -BeTrue
    }
}
