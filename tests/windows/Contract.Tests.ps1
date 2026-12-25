# Cross-checks the supervisor's view of the backend contract against the real app.
# Needs FD_TEST_PYTHON (a Python with requirements installed). Skipped otherwise.
BeforeDiscovery { $script:HasPython = [bool]$env:FD_TEST_PYTHON }

BeforeAll {
    $root = Resolve-Path (Join-Path $PSScriptRoot '..' '..')
    Import-Module (Join-Path $root 'windows' 'FamilyDashboard.psm1') -Force -DisableNameChecking
}

Describe 'backend health contract' -Skip:(-not $HasPython) {
    BeforeAll {
        $home2 = Join-Path $TestDrive 'home'
        New-Item -ItemType Directory $home2 | Out-Null
        Copy-Item (Join-Path $root 'config.example.json') (Join-Path $home2 'config.json')
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0); $listener.Start()
        $script:Port = $listener.LocalEndpoint.Port; $listener.Stop()
        $env:DASHBOARD_HOME = $home2; $env:DASHBOARD_PORT = "$Port"
        $script:Proc = Start-Process -FilePath $env:FD_TEST_PYTHON -ArgumentList @((Join-Path $root 'app.py')) -PassThru `
            -RedirectStandardOutput (Join-Path $TestDrive 'out.log') -RedirectStandardError (Join-Path $TestDrive 'err.log')
        $deadline = (Get-Date).AddSeconds(40)
        while ((Get-Date) -lt $deadline -and (Invoke-FdHttpGet -Url "http://127.0.0.1:$Port/health/ready" -TimeoutSec 2).Status -ne 200) { Start-Sleep -Milliseconds 300 }
    }
    AfterAll {
        if ($Proc -and -not $Proc.HasExited) { $Proc.Kill() }
        Remove-Item Env:DASHBOARD_HOME, Env:DASHBOARD_PORT -ErrorAction SilentlyContinue
    }

    It 'answers /health/live with a boot id' {
        $r = Invoke-FdHttpGet -Url "http://127.0.0.1:$Port/health/live"
        $r.Status | Should -Be 200
        $r.Json.boot_id | Should -Match '^[0-9a-f]{32}$'
    }

    It 'answers /health/ready with checks and the display heartbeat age' {
        $r = Invoke-FdHttpGet -Url "http://127.0.0.1:$Port/health/ready"
        $r.Status | Should -Be 200
        $r.Json.checks.config | Should -Be 'ok'
        $r.Json.PSObject.Properties.Name | Should -Contain 'display_heartbeat_age_s'
    }

    It 'binds loopback only' {
        $r = Invoke-FdHttpGet -Url "http://127.0.0.1:$Port/health/live"
        $r.Status | Should -Be 200
        Get-Content (Join-Path $TestDrive 'err.log') -Raw | Should -Match "http://127\.0\.0\.1:$Port"
    }
}
