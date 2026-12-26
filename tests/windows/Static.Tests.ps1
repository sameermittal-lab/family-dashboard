# Static checks for every Windows script. Runs on Linux pwsh and on Windows.
#   pwsh -NoProfile -Command "Invoke-Pester -Path tests/windows -Output Detailed"
BeforeDiscovery {
    $root = Resolve-Path (Join-Path $PSScriptRoot '..' '..')
    $script:Files = @(Get-ChildItem -Path (Join-Path $root 'windows') -Include '*.ps1', '*.psm1' -Recurse | ForEach-Object { @{ Path = $_.FullName; Name = $_.Name } })
}

Describe 'PowerShell script <Name>' -ForEach $Files {
    It 'parses without errors' {
        $tokens = $null; $errors = $null
        [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors) | Out-Null
        $errors | Should -BeNullOrEmpty
    }

    It 'uses only Windows PowerShell 5.1 compatible syntax' {
        $r = Invoke-ScriptAnalyzer -Path $Path -IncludeRule PSUseCompatibleSyntax -Settings @{
            Rules = @{ PSUseCompatibleSyntax = @{ Enable = $true; TargetVersions = @('5.1') } } }
        ($r | ForEach-Object { "$($_.Line): $($_.Message)" }) | Should -BeNullOrEmpty
    }

    It 'passes PSScriptAnalyzer errors and warnings' {
        $exclude = @('PSAvoidUsingWriteHost', 'PSUseShouldProcessForStateChangingFunctions', 'PSUseSingularNouns',
                     'PSAvoidUsingEmptyCatchBlock', 'PSUseBOMForUnicodeEncodedFile', 'PSReviewUnusedParameter')
        $r = Invoke-ScriptAnalyzer -Path $Path -Severity Error, Warning -ExcludeRule $exclude
        ($r | ForEach-Object { "$($_.RuleName) line $($_.Line): $($_.Message)" }) | Should -BeNullOrEmpty
    }

    It 'routes native programs through Invoke-FdNative (PS 5.1 stderr safety)' {
        if ($Name -like '*.psm1') { return }
        $text = Get-Content -LiteralPath $Path -Raw
        $text | Should -Not -Match '2>&1'
        $text | Should -Not -Match '2>\$null'
    }

    It 'never disables Windows sign-in or lock protections' {
        $text = Get-Content -LiteralPath $Path -Raw
        $forbidden = @('AutoAdminLogon', 'DefaultPassword', 'DisableLockWorkstation', 'netplwiz', 'Set-ExecutionPolicy',
                       'DisableCAD', 'ScreenSaverIsSecure')
        foreach ($f in $forbidden) { $text | Should -Not -Match ([regex]::Escape($f)) }
        if ($Name -ne 'configure-kiosk.ps1') {
            $text | Should -Not -Match 'NoLockScreen'
            $text | Should -Not -Match '0e796bdb-100d-47d6-a2d5-f7d2daa51f51'
        }
    }
}

Describe 'configure-kiosk.ps1' {
    It 'only removes (never sets) the v1 lock-screen policies' {
        $text = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..' '..' 'windows' 'configure-kiosk.ps1') -Raw
        $text | Should -Not -Match 'reg(\.exe)?\s+add'
        $text | Should -Not -Match 'Set-ItemProperty'
        $text | Should -Not -Match 'New-ItemProperty'
    }
}

Describe 'supervisor scalar collections' {
    It 'wraps browser-process results before reading Count' {
        $text = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..' '..' 'windows' 'supervisor.ps1') -Raw
        $text | Should -Match '\$procs\s*=\s*@\(Get-OwnBrowser\)'
    }
}

Describe 'bootstrap installer' {
    BeforeAll {
        $script:BootstrapText = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..' '..' 'windows' 'bootstrap.ps1') -Raw
    }

    It 'checks and can install every required prerequisite' {
        foreach ($id in @('Python.Python.3.12', 'Git.Git', 'Google.Chrome', 'Tailscale.Tailscale')) {
            $BootstrapText | Should -Match ([regex]::Escape($id))
        }
        $BootstrapText | Should -Match 'Find-FdPython'
        $BootstrapText | Should -Match 'Find-FdGit'
        $BootstrapText | Should -Match 'Find-FdBrowser'
    }

    It 'stops only dashboard-owned processes before installing' {
        $BootstrapText | Should -Match 'start\.bat'
        $BootstrapText | Should -Match '\$P\.AppPy'
        $BootstrapText | Should -Match '\$P\.BrowserProfile'
        $BootstrapText | Should -Match 'supervisor\.ps1'
        $BootstrapText | Should -Not -Match 'taskkill\.exe\s+/IM'
    }

    It 'runs the locked installer and restores the prior task on failure' {
        $BootstrapText | Should -Match 'install\.ps1'
        $BootstrapText | Should -Match 'Enable-ScheduledTask'
        $BootstrapText | Should -Match 'Start-ScheduledTask'
    }
}

Describe 'batch wrappers' {
    It '<_> delegates to PowerShell and keeps CRLF line endings' -ForEach @('setup.bat', 'configure-kiosk.bat', 'uninstall.bat') {
        $p = Join-Path $PSScriptRoot '..' '..' $_
        $bytes = [IO.File]::ReadAllBytes($p)
        [Text.Encoding]::ASCII.GetString($bytes) | Should -Match "powershell\.exe -NoProfile -ExecutionPolicy Bypass -File"
        ([Text.Encoding]::ASCII.GetString($bytes) -split "`n" | Where-Object { $_ -and -not $_.EndsWith("`r") }).Count | Should -Be 0
    }

    It 'setup.bat no longer writes a Startup-folder launcher' {
        $text = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..' '..' 'setup.bat') -Raw
        $text | Should -Not -Match 'Startup'
        $text | Should -Not -Match 'python app.py'
    }

    It 'the manual start loop exits when setup requests maintenance' {
        $text = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..' '..' 'start.bat') -Raw
        $text | Should -Match 'run\\stop'
        $text | Should -Match 'goto stopped'
        $text | Should -Match ':stopped'
    }
}
