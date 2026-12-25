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
}
