# Update/rollback logic against real throwaway git repositories (needs git on PATH).
BeforeAll {
    $root = Resolve-Path (Join-Path $PSScriptRoot '..' '..')
    Import-Module (Join-Path $root 'windows' 'FamilyDashboard.psm1') -Force -DisableNameChecking
    Import-Module (Join-Path $root 'windows' 'FamilyDashboard.Update.psm1') -Force -DisableNameChecking
    $script:Git = (Get-Command git -ErrorAction Stop).Source

    function New-Pair([string]$Name) {
        $base = Join-Path $TestDrive $Name
        $upstream = Join-Path $base 'upstream'; $kiosk = Join-Path $base 'kiosk'; $dev = Join-Path $base 'dev'
        & $Git init -q --bare -b main $upstream
        & $Git clone -q $upstream $dev 2>$null
        & $Git -C $dev config user.email t@example.invalid; & $Git -C $dev config user.name t
        Set-Content (Join-Path $dev 'app.py') 'v1'; Set-Content (Join-Path $dev 'requirements.lock') 'lock1'
        & $Git -C $dev add -A; & $Git -C $dev commit -q -m v1; & $Git -C $dev push -q origin main 2>$null
        & $Git clone -q $upstream $kiosk 2>$null
        & $Git -C $kiosk config user.email t@example.invalid; & $Git -C $kiosk config user.name t
        return @{ Dev = $dev; Kiosk = $kiosk; Paths = (Get-FdPaths -HomeDir $kiosk) }
    }
    function Push-Change($pair, [string]$File, [string]$Text) {
        Set-Content (Join-Path $pair.Dev $File) $Text
        & $Git -C $pair.Dev commit -q -am "change $File"; & $Git -C $pair.Dev push -q origin main 2>$null
    }
    function Get-Head($pair) { (& $Git -C $pair.Kiosk rev-parse HEAD).Trim() }
}

Describe 'Invoke-FdUpdateCheck' {
    It 'reports commits behind and refuses a dirty tree' {
        $pair = New-Pair 'check'
        (Invoke-FdUpdateCheck -Paths $pair.Paths -Git $Git).Message | Should -Be 'already up to date'
        Push-Change $pair 'app.py' 'v2'
        $c = Invoke-FdUpdateCheck -Paths $pair.Paths -Git $Git
        $c.Behind | Should -Be 1
        $c.CanFastForward | Should -BeTrue
        Set-Content (Join-Path $pair.Kiosk 'app.py') 'local edit'
        $d = Invoke-FdUpdateCheck -Paths $pair.Paths -Git $Git
        $d.Ok | Should -BeFalse
        $d.Message | Should -Match 'local changes'
    }
}

Describe 'Invoke-FdUpdateApply' {
    It 'fast-forwards, restarts and records the previous version' {
        $pair = New-Pair 'apply'
        $before = Get-Head $pair
        Push-Change $pair 'app.py' 'v2'
        $script:calls = @()
        $r = Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { $script:calls += 'stop' } `
            -StartBackendAndWait { param($t) $script:calls += 'start'; $true } -InstallDeps { $script:calls += 'deps'; $true }
        $r.Ok | Should -BeTrue
        Get-Content (Join-Path $pair.Kiosk 'app.py') | Should -Be 'v2'
        $script:calls | Should -Be @('stop', 'start')
        (Get-FdUpdateState -Paths $pair.Paths).previous | Should -Be $before
    }

    It 'reinstalls dependencies only when requirements.lock changed' {
        $pair = New-Pair 'deps'
        Push-Change $pair 'requirements.lock' 'lock2'
        $script:calls = @()
        Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { } -StartBackendAndWait { param($t) $true } -InstallDeps { $script:calls += 'deps'; $true } | Out-Null
        $script:calls | Should -Be @('deps')
    }

    It 'rolls back automatically when the new version fails its health check, and will not retry it' {
        $pair = New-Pair 'bad'
        $before = Get-Head $pair
        Push-Change $pair 'app.py' 'broken'
        $script:starts = 0
        $r = Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { } -InstallDeps { $true } `
            -StartBackendAndWait { param($t) $script:starts++; ($script:starts -gt 1) }
        $r.Ok | Should -BeFalse
        $r.RolledBack | Should -BeTrue
        Get-Head $pair | Should -Be $before
        Get-Content (Join-Path $pair.Kiosk 'app.py') | Should -Be 'v1'
        $again = Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { throw 'must not stop' } -InstallDeps { $true } -StartBackendAndWait { param($t) $true }
        $again.Ok | Should -BeFalse
        $again.Message | Should -Match 'failed its health check before'
    }

    It 'refuses to update a diverged branch' {
        $pair = New-Pair 'diverged'
        Push-Change $pair 'app.py' 'upstream'
        Set-Content (Join-Path $pair.Kiosk 'other.txt') 'local'
        & $Git -C $pair.Kiosk add other.txt; & $Git -C $pair.Kiosk commit -q -m local
        $r = Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { throw 'must not stop' } -StartBackendAndWait { param($t) $true } -InstallDeps { $true }
        $r.Ok | Should -BeFalse
        $r.Message | Should -Match 'diverged'
    }
}

Describe 'Invoke-FdRollback' {
    It 'returns to the recorded previous version' {
        $pair = New-Pair 'rollback'
        $before = Get-Head $pair
        Push-Change $pair 'app.py' 'v2'
        Invoke-FdUpdateApply -Paths $pair.Paths -Git $Git -StopBackend { } -StartBackendAndWait { param($t) $true } -InstallDeps { $true } | Out-Null
        $r = Invoke-FdRollback -Paths $pair.Paths -Git $Git -StopBackend { } -StartBackendAndWait { param($t) $true } -InstallDeps { $true }
        $r.Ok | Should -BeTrue
        Get-Head $pair | Should -Be $before
        (Invoke-FdRollback -Paths $pair.Paths -Git $Git -StopBackend { } -StartBackendAndWait { param($t) $true } -InstallDeps { $true }).Message | Should -Match 'nothing to roll back'
    }
}
