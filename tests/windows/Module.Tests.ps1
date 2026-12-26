# Unit tests for windows/FamilyDashboard.psm1. Runs on Linux pwsh and on Windows.
BeforeAll {
    $root = Resolve-Path (Join-Path $PSScriptRoot '..' '..')
    Import-Module (Join-Path $root 'windows' 'FamilyDashboard.psm1') -Force -DisableNameChecking
}

Describe 'Get-FdBackoffSeconds' {
    It 'grows exponentially and is capped at 300 s' {
        (0..10 | ForEach-Object { Get-FdBackoffSeconds -Failures $_ }) | Should -Be @(0, 2, 4, 8, 16, 32, 64, 128, 256, 300, 300)
        Get-FdBackoffSeconds -Failures 1000 | Should -Be 300
    }
}

Describe 'logging' {
    It 'rotates at the size limit and keeps N files' {
        $log = Join-Path $TestDrive 'watchdog.log'
        1..7 | ForEach-Object {
            Set-Content -LiteralPath $log -Value ('x' * 200)
            Invoke-FdLogRotation -Path $log -MaxBytes 100 -Keep 3 | Should -BeTrue
        }
        (Get-ChildItem $TestDrive -Filter 'watchdog.log*').Name | Sort-Object | Should -Be @('watchdog.log.1', 'watchdog.log.2', 'watchdog.log.3')
    }

    It 'does not rotate a small file' {
        $log = Join-Path $TestDrive 'small.log'
        Set-Content -LiteralPath $log -Value 'ok'
        Invoke-FdLogRotation -Path $log -MaxBytes 1MB | Should -BeFalse
    }

    It 'redacts the install path and user profile' {
        $log = Join-Path $TestDrive 'r.log'
        $homeDir = Join-Path $TestDrive 'Family Dash'
        $old = $env:USERPROFILE; $env:USERPROFILE = '/Users/Dad'
        try { Write-FdLog -LogPath $log -Message "start $homeDir/.venv and /Users/Dad/Pictures" -HomeDir $homeDir } finally { $env:USERPROFILE = $old }
        $line = Get-Content -LiteralPath $log -Raw
        $line | Should -Match '<home>/.venv'
        $line | Should -Match '<profile>/Pictures'
        $line | Should -Not -Match 'Family Dash'
    }
}

Describe 'JSON files' {
    It 'writes atomically and replaces an existing file' {
        $p = Join-Path $TestDrive 'status.json'
        Write-FdJsonAtomic -Path $p -Object @{ a = 1 }
        Write-FdJsonAtomic -Path $p -Object @{ a = 2; nested = @{ b = 'x' } }
        $j = Read-FdJson -Path $p
        $j.a | Should -Be 2
        $j.nested.b | Should -Be 'x'
        @(Get-ChildItem $TestDrive -Filter 'status.json*').Count | Should -Be 1
    }

    It 'returns $null for a missing or corrupt file' {
        Read-FdJson -Path (Join-Path $TestDrive 'missing.json') | Should -BeNullOrEmpty
        Set-Content -LiteralPath (Join-Path $TestDrive 'bad.json') -Value '{not json'
        Read-FdJson -Path (Join-Path $TestDrive 'bad.json') | Should -BeNullOrEmpty
    }
}

Describe 'Find-FdPython' {
    It 'prefers 3.12, then 3.13, then 3.11, and ignores unsupported versions' {
        Mock -ModuleName FamilyDashboard Test-FdPythonCandidate { switch ($Exe) { 'a' { '3.10' } 'b' { '3.13' } 'c' { '3.12' } 'd' { '3.11' } default { $null } } }
        (Find-FdPython -Candidates @('a', 'b', 'c', 'd')).Exe | Should -Be 'c'
        (Find-FdPython -Candidates @('a', 'b', 'd')).Exe | Should -Be 'b'
        (Find-FdPython -Candidates @('a', 'd')).Version | Should -Be '3.11'
    }

    It 'returns $null when only unsupported Pythons exist' {
        Mock -ModuleName FamilyDashboard Test-FdPythonCandidate { '3.9' }
        Mock -ModuleName FamilyDashboard Get-Command { $null }
        Find-FdPython -Candidates @('old') | Should -BeNullOrEmpty
    }

    It 'rejects the Microsoft Store alias stub' {
        Test-FdPythonCandidate -Exe 'C:\Users\x\AppData\Local\Microsoft\WindowsApps\python.exe' | Should -BeNullOrEmpty
    }

    It 'includes the setup-python root exposed by CI' {
        $root = Join-Path $TestDrive 'hosted-python'
        $expected = Join-Path $root 'python.exe'
        $old = $env:pythonLocation
        try {
            $env:pythonLocation = $root
            Get-FdPythonCandidates | Should -Contain $expected
        } finally {
            $env:pythonLocation = $old
        }
    }

    It 'probes the real test interpreter through native argument marshalling' -Skip:(-not $env:FD_TEST_PYTHON) {
        Test-FdPythonCandidate -Exe $env:FD_TEST_PYTHON | Should -Match '^3\.(11|12|13|14)$'
    }
}

Describe 'Find-FdBrowser' {
    BeforeAll {
        $chrome = Join-Path $TestDrive 'chrome.exe'; $edge = Join-Path $TestDrive 'msedge.exe'
        Set-Content $chrome 'x'; Set-Content $edge 'x'
    }
    It 'prefers Chrome' {
        (Find-FdBrowser -Prefer '' -Candidates @(@{ Kind = 'edge'; Path = $edge }, @{ Kind = 'chrome'; Path = $chrome })).Kind | Should -Be 'chrome'
    }
    It 'falls back to Edge when Chrome is missing' {
        (Find-FdBrowser -Prefer '' -Candidates @(@{ Kind = 'chrome'; Path = (Join-Path $TestDrive 'nope.exe') }, @{ Kind = 'edge'; Path = $edge })).Kind | Should -Be 'edge'
    }
    It 'honours FD_BROWSER' {
        (Find-FdBrowser -Prefer 'edge' -Candidates @(@{ Kind = 'chrome'; Path = $chrome }, @{ Kind = 'edge'; Path = $edge })).Kind | Should -Be 'edge'
    }
    It 'returns $null when no browser exists' {
        Find-FdBrowser -Prefer '' -Candidates @(@{ Kind = 'chrome'; Path = (Join-Path $TestDrive 'none.exe') }) | Should -BeNullOrEmpty
    }
}

Describe 'browser launch helpers' {
    It 'builds kiosk arguments with an isolated profile' {
        $a = Get-FdBrowserArguments -Kind chrome -ProfileDir 'C:\fd\run\browser-profile' -Url 'http://127.0.0.1:5000/'
        $a | Should -Contain '--kiosk'
        $a | Should -Contain '--user-data-dir="C:\fd\run\browser-profile"'
        $a[-1] | Should -Be '"http://127.0.0.1:5000/"'
        $a | Should -Not -Contain '--edge-kiosk-type=fullscreen'
        Get-FdBrowserArguments -Kind edge -ProfileDir 'p' -Url 'u' | Should -Contain '--edge-kiosk-type=fullscreen'
    }
    It 'clears the crashed flag so no restore prompt blocks the kiosk' {
        $dir = Join-Path $TestDrive 'profile'; New-Item -ItemType Directory (Join-Path $dir 'Default') -Force | Out-Null
        Set-Content -LiteralPath (Join-Path $dir 'Default' 'Preferences') -Value '{"profile":{"exit_type":"Crashed","exited_cleanly":false}}' -NoNewline
        Reset-FdBrowserCrashFlag -ProfileDir $dir | Should -BeTrue
        Get-Content -LiteralPath (Join-Path $dir 'Default' 'Preferences') -Raw | Should -Be '{"profile":{"exit_type":"Normal","exited_cleanly":true}}'
        Reset-FdBrowserCrashFlag -ProfileDir $dir | Should -BeFalse
    }
}

Describe 'Stop-FdProcessTree' {
    It 'is a no-op when the process already exited' {
        Mock -ModuleName FamilyDashboard Get-Process { $null }
        Mock -ModuleName FamilyDashboard Invoke-FdNative { throw 'must not run' }
        Stop-FdProcessTree -ProcessId 20200 | Should -BeFalse
        Should -Invoke -ModuleName FamilyDashboard Invoke-FdNative -Times 0
    }

    It 'tolerates a process exiting between the check and taskkill' {
        $script:processChecks = 0
        $oldRoot = $env:SystemRoot
        $env:SystemRoot = $TestDrive
        try {
            Mock -ModuleName FamilyDashboard Get-Process { $script:processChecks++; if ($script:processChecks -eq 1) { [pscustomobject]@{ Id = 20200 } } else { $null } }
            Mock -ModuleName FamilyDashboard Invoke-FdNative { @{ ExitCode = 1; Output = @('not found') } }
            Stop-FdProcessTree -ProcessId 20200 | Should -BeTrue
        } finally {
            $env:SystemRoot = $oldRoot
        }
    }
}

Describe 'supervisor request files' {
    It 'processes requests oldest first and records the result in done/' {
        $p = Get-FdPaths -HomeDir (Join-Path $TestDrive 'home')
        New-Item -ItemType Directory -Path $p.Requests -Force | Out-Null
        Write-FdJsonAtomic -Path (Join-Path $p.Requests 'a.json') -Object @{ id = 'a'; action = 'restart_browser'; requested_at = '2026-01-01T00:00:00Z'; source = 'mobile' }
        Start-Sleep -Milliseconds 20
        Write-FdJsonAtomic -Path (Join-Path $p.Requests 'b.json') -Object @{ id = 'b'; action = 'update_check' }
        $reqs = @(Get-FdPendingRequests -Paths $p)
        $reqs.Id | Should -Be @('a', 'b')
        Complete-FdRequest -Paths $p -Request $reqs[0] -Ok $true -Message 'browser restarted'
        Test-Path (Join-Path $p.Requests 'a.json') | Should -BeFalse
        $done = Read-FdJson -Path (Join-Path $p.RequestsDone 'a.json')
        $done.ok | Should -BeTrue
        $done.message | Should -Be 'browser restarted'
        $done.source | Should -Be 'mobile'
    }
    It 'keeps only the newest results' {
        $p = Get-FdPaths -HomeDir (Join-Path $TestDrive 'home2')
        New-Item -ItemType Directory -Path $p.Requests -Force | Out-Null
        1..5 | ForEach-Object {
            Write-FdJsonAtomic -Path (Join-Path $p.Requests "r$_.json") -Object @{ id = "r$_"; action = 'x' }
            $r = @(Get-FdPendingRequests -Paths $p)[0]
            Complete-FdRequest -Paths $p -Request $r -Ok $false -Message 'n' -Keep 3
            Start-Sleep -Milliseconds 20
        }
        @(Get-ChildItem $p.RequestsDone -Filter '*.json').Count | Should -Be 3
    }
}

Describe 'Get-FdRecentCount' {
    It 'drops entries outside the window' {
        $t = New-Object System.Collections.ArrayList
        [void]$t.Add((Get-Date).AddMinutes(-45)); [void]$t.Add((Get-Date).AddMinutes(-10)); [void]$t.Add((Get-Date))
        Get-FdRecentCount -Times $t -WindowMinutes 30 | Should -Be 2
        $t.Count | Should -Be 2
    }
}

Describe 'Invoke-FdHttpGet' {
    It 'returns status 0 when nothing listens' {
        (Invoke-FdHttpGet -Url 'http://127.0.0.1:9/health/live' -TimeoutSec 2).Status | Should -Be 0
    }
}
