# Family Dashboard - shared PowerShell functions for install.ps1, supervisor.ps1,
# uninstall.ps1 and configure-kiosk.ps1. Windows PowerShell 5.1 compatible: no
# ternary, no null-coalescing, no pipeline chain operators.
Set-StrictMode -Version 2.0

$script:LogMaxBytes = 5MB
$script:LogKeep = 5

function Get-FdHome {
    [CmdletBinding()] param([string]$HomeDir)
    if ($HomeDir) { return [IO.Path]::GetFullPath($HomeDir) }
    return [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
}

function Get-FdPaths {
    [CmdletBinding()] param([Parameter(Mandatory)][string]$HomeDir)
    $h = [IO.Path]::GetFullPath($HomeDir)
    $run = Join-Path $h 'run'
    $logs = Join-Path $h 'logs'
    $venv = Join-Path $h '.venv'
    return @{
        Home = $h; AppPy = (Join-Path $h 'app.py'); Lock = (Join-Path $h 'requirements.lock')
        Venv = $venv; VenvPython = (Join-Path (Join-Path $venv 'Scripts') 'python.exe')
        Logs = $logs; Run = $run; Requests = (Join-Path $run 'requests')
        RequestsDone = (Join-Path (Join-Path $run 'requests') 'done')
        Status = (Join-Path $run 'supervisor.json'); StopFile = (Join-Path $run 'stop')
        UpdateState = (Join-Path $run 'update-state.json'); Legacy = (Join-Path $run 'legacy')
        BrowserProfile = (Join-Path $run 'browser-profile')
        Config = (Join-Path $h 'config.json'); Example = (Join-Path $h 'config.example.json')
        OfflinePage = (Join-Path (Join-Path $h 'windows') 'offline.html')
        ConsoleOut = (Join-Path $logs 'backend-console.log'); ConsoleErr = (Join-Path $logs 'backend-console.err.log')
    }
}

function Protect-FdText {
    # Strip the install path and user profile path from log text.
    param([string]$Text, [string]$HomeDir)
    if (-not $Text) { return $Text }
    $out = $Text
    if ($HomeDir) { $out = $out.Replace($HomeDir, '<home>') }
    if ($env:USERPROFILE) { $out = $out.Replace($env:USERPROFILE, '<profile>') }
    if ($env:USERNAME) { $out = $out -replace ([regex]::Escape("\$env:USERNAME\")), '\<user>\' }
    return $out
}

function Invoke-FdLogRotation {
    param([Parameter(Mandatory)][string]$Path, [long]$MaxBytes = $script:LogMaxBytes, [int]$Keep = $script:LogKeep)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    if ((Get-Item -LiteralPath $Path).Length -lt $MaxBytes) { return $false }
    for ($i = $Keep - 1; $i -ge 1; $i--) {
        $src = "$Path.$i"; $dst = "$Path.$($i + 1)"
        if (Test-Path -LiteralPath $src) { Move-Item -LiteralPath $src -Destination $dst -Force }
    }
    Move-Item -LiteralPath $Path -Destination "$Path.1" -Force
    return $true
}

function Write-FdLog {
    param([Parameter(Mandatory)][string]$LogPath, [Parameter(Mandatory)][string]$Message,
          [ValidateSet('INFO', 'WARNING', 'ERROR')][string]$Level = 'INFO', [string]$HomeDir)
    $dir = Split-Path -Parent $LogPath
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    try { Invoke-FdLogRotation -Path $LogPath | Out-Null } catch { }
    $line = '{0} [{1}] {2}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $Level, (Protect-FdText -Text $Message -HomeDir $HomeDir)
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
}

function Get-FdBackoffSeconds {
    param([int]$Failures, [int]$Base = 2, [int]$Max = 300)
    if ($Failures -le 0) { return 0 }
    $exp = [Math]::Min($Failures, 16)
    return [int][Math]::Min([Math]::Pow($Base, $exp), $Max)
}

function ConvertTo-FdIso { param([datetime]$Time = (Get-Date)) return $Time.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }

function Write-FdJsonAtomic {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)]$Object)
    $dir = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $tmp = "$Path.$PID.tmp"
    $json = $Object | ConvertTo-Json -Depth 6
    [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding($false)))
    for ($i = 0; $i -lt 5; $i++) {
        try {
            if (Test-Path -LiteralPath $Path) { [IO.File]::Replace($tmp, $Path, [NullString]::Value) } else { [IO.File]::Move($tmp, $Path) }
            return
        } catch {
            if ($i -eq 4) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue; throw }
            Start-Sleep -Milliseconds (50 * ($i + 1))
        }
    }
}

function Read-FdJson {
    param([Parameter(Mandatory)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    try { return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json) } catch { return $null }
}

function Get-FdProp {
    param($Object, [string]$Name, $Default = $null)
    if ($null -eq $Object) { return $Default }
    $p = $Object.PSObject.Properties[$Name]
    if ($null -eq $p -or $null -eq $p.Value) { return $Default }
    return $p.Value
}

function Invoke-FdHttpGet {
    # Returns @{ Status = <int, 0 when unreachable or timed out>; Json = <object or $null> }.
    param([Parameter(Mandatory)][string]$Url, [int]$TimeoutSec = 5)
    $result = @{ Status = 0; Json = $null }
    try {
        $req = [Net.HttpWebRequest]::Create($Url)
        $req.Proxy = $null
        $req.Timeout = $TimeoutSec * 1000
        $req.ReadWriteTimeout = $TimeoutSec * 1000
        $resp = $req.GetResponse()
    } catch [Net.WebException] {
        $resp = $_.Exception.Response
        if ($null -eq $resp) { return $result }
    } catch { return $result }
    try {
        $result.Status = [int]$resp.StatusCode
        $reader = New-Object IO.StreamReader($resp.GetResponseStream())
        $body = $reader.ReadToEnd()
        $reader.Close()
        try { $result.Json = $body | ConvertFrom-Json } catch { $result.Json = $null }
    } finally { $resp.Close() }
    return $result
}

function Get-FdRegistryDefault {
    param([Parameter(Mandatory)][string]$Path, [string]$Name = '(default)')
    try {
        $item = Get-ItemProperty -LiteralPath $Path -ErrorAction Stop
        if ($Name -eq '(default)') { return $item.'(default)' }
        return $item.$Name
    } catch { return $null }
}

function Test-FdPythonCandidate {
    # Returns the 'major.minor' version string when $Exe is a usable Python with venv, else $null.
    param([Parameter(Mandatory)][string]$Exe, [string[]]$PrefixArgs = @())
    if (($PrefixArgs.Count -eq 0) -and -not (Test-Path -LiteralPath $Exe)) { return $null }
    if ($Exe -like '*\Microsoft\WindowsApps\*') { return $null }
    try {
        # Keep the -c program free of embedded quote characters. Windows
        # PowerShell 5.1's legacy native-argument marshalling strips those
        # quotes and would turn print("%d.%d" ...) into invalid Python.
        $probe = 'import sys,venv;print(str(sys.version_info[0])+chr(46)+str(sys.version_info[1]))'
        $pyArgs = $PrefixArgs + @('-c', $probe)
        $out = & $Exe @pyArgs 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        $v = ($out | Select-Object -Last 1)
        if ($v -match '^\d+\.\d+$') { return $v }
    } catch { }
    return $null
}

function Compare-FdPythonVersion {
    # Preference rank, lower is better: 3.12, 3.13, 3.11, 3.14; anything else is unsupported (-1).
    param([string]$Version)
    $order = @('3.12', '3.13', '3.11', '3.14')
    return [array]::IndexOf($order, $Version)
}

function Get-FdPythonCandidates {
    $c = New-Object System.Collections.ArrayList
    foreach ($v in @('3.12', '3.13', '3.11', '3.14')) {
        $nodot = $v.Replace('.', '')
        foreach ($root in @('HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore', 'HKLM:\Software\WOW6432Node\Python\PythonCore')) {
            $exe = Get-FdRegistryDefault -Path "$root\$v\InstallPath" -Name 'ExecutablePath'
            if (-not $exe) {
                $dir = Get-FdRegistryDefault -Path "$root\$v\InstallPath"
                if ($dir) { $exe = Join-Path $dir 'python.exe' }
            }
            if ($exe) { [void]$c.Add($exe) }
        }
        if ($env:LOCALAPPDATA) { [void]$c.Add((Join-Path $env:LOCALAPPDATA "Programs\Python\Python$nodot\python.exe")) }
        if ($env:ProgramFiles) { [void]$c.Add((Join-Path $env:ProgramFiles "Python$nodot\python.exe")) }
    }
    # setup-python and other CI installers expose their selected interpreter through
    # one of these roots. Prefer the explicit path because Windows PowerShell 5.1
    # can omit an executable from Get-Command immediately after PATH is updated.
    foreach ($root in @($env:pythonLocation, $env:Python_ROOT_DIR, $env:Python3_ROOT_DIR)) {
        if ($root) { [void]$c.Add((Join-Path $root 'python.exe')) }
    }
    foreach ($name in @('python.exe', 'python')) {
        $onPath = Get-Command $name -ErrorAction SilentlyContinue -All
        foreach ($cmd in @($onPath)) { if ($cmd -and $cmd.Source) { [void]$c.Add($cmd.Source) } }
    }
    return @($c | Select-Object -Unique)
}

function Find-FdPython {
    # Picks the best supported Python (3.11-3.14). Returns @{ Exe; PrefixArgs; Version } or $null.
    param([string[]]$Candidates)
    if (-not $Candidates) { $Candidates = Get-FdPythonCandidates }
    $best = $null; $bestRank = 99
    foreach ($exe in $Candidates) {
        $ver = Test-FdPythonCandidate -Exe $exe
        $rank = Compare-FdPythonVersion -Version $ver
        if ($ver -and $rank -ge 0 -and $rank -lt $bestRank) { $best = @{ Exe = $exe; PrefixArgs = @(); Version = $ver }; $bestRank = $rank }
    }
    if ($best) { return $best }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($v in @('3.12', '3.13', '3.11', '3.14')) {
            $ver = Test-FdPythonCandidate -Exe $py.Source -PrefixArgs @("-$v")
            if ($ver) { return @{ Exe = $py.Source; PrefixArgs = @("-$v"); Version = $ver } }
        }
    }
    return $null
}

function Get-FdBrowserCandidates {
    $c = New-Object System.Collections.ArrayList
    foreach ($pair in @(@('chrome', 'chrome.exe'), @('edge', 'msedge.exe'))) {
        $kind = $pair[0]; $exeName = $pair[1]
        foreach ($root in @('HKCU:', 'HKLM:')) {
            $p = Get-FdRegistryDefault -Path "$root\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\$exeName"
            if ($p) { [void]$c.Add(@{ Kind = $kind; Path = $p.Trim('"') }) }
        }
        $sub = 'Google\Chrome\Application\chrome.exe'
        if ($kind -eq 'edge') { $sub = 'Microsoft\Edge\Application\msedge.exe' }
        foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
            if ($base) { [void]$c.Add(@{ Kind = $kind; Path = (Join-Path $base $sub) }) }
        }
    }
    return $c
}

function Find-FdBrowser {
    # Chrome first, Microsoft Edge (present on every Windows 10/11) as the fallback.
    param($Candidates, [string]$Prefer = $env:FD_BROWSER)
    if (-not $Candidates) { $Candidates = Get-FdBrowserCandidates }
    $found = @($Candidates | Where-Object { $_.Path -and (Test-Path -LiteralPath $_.Path) })
    if ($Prefer) { $pref = @($found | Where-Object { $_.Kind -eq $Prefer }); if ($pref.Count -gt 0) { return $pref[0] } }
    $chrome = @($found | Where-Object { $_.Kind -eq 'chrome' })
    if ($chrome.Count -gt 0) { return $chrome[0] }
    if ($found.Count -gt 0) { return $found[0] }
    return $null
}

function Get-FdBrowserArguments {
    param([Parameter(Mandatory)][string]$Kind, [Parameter(Mandatory)][string]$ProfileDir, [Parameter(Mandatory)][string]$Url)
    $a = @("--user-data-dir=`"$ProfileDir`"", '--kiosk', '--no-first-run', '--no-default-browser-check',
           '--hide-crash-restore-bubble', '--disable-session-crashed-bubble', '--noerrdialogs',
           '--autoplay-policy=no-user-gesture-required', '--disable-features=Translate,TranslateUI',
           '--overscroll-history-navigation=0', '--disable-pinch')
    if ($Kind -eq 'edge') { $a += @('--edge-kiosk-type=fullscreen', '--no-startup-window-restore') }
    $a += "`"$Url`""
    return $a
}

function Reset-FdBrowserCrashFlag {
    # After a kill, Chrome/Edge would show "Restore pages?" on next start. Clear the flag in OUR profile only.
    param([Parameter(Mandatory)][string]$ProfileDir)
    $prefs = Join-Path (Join-Path $ProfileDir 'Default') 'Preferences'
    if (-not (Test-Path -LiteralPath $prefs)) { return $false }
    $text = [IO.File]::ReadAllText($prefs)
    $new = $text.Replace('"exit_type":"Crashed"', '"exit_type":"Normal"').Replace('"exited_cleanly":false', '"exited_cleanly":true')
    if ($new -ne $text) { [IO.File]::WriteAllText($prefs, $new, (New-Object Text.UTF8Encoding($false))); return $true }
    return $false
}

function Get-FdProcessesByCommandLine {
    param([Parameter(Mandatory)][string[]]$Names, [Parameter(Mandatory)][string]$Contains)
    $filter = ($Names | ForEach-Object { "Name='$_'" }) -join ' OR '
    $procs = @(Get-CimInstance -ClassName Win32_Process -Filter $filter -ErrorAction SilentlyContinue)
    return @($procs | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($Contains, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
}

function Stop-FdProcessTree {
    param([Parameter(Mandatory)][int]$ProcessId)
    if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return $false }
    $taskkill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
    $result = Invoke-FdNative -Exe $taskkill -Arguments @('/PID', "$ProcessId", '/T', '/F')
    if ($result.ExitCode -ne 0 -and (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) {
        throw "Could not stop process $ProcessId (taskkill exit $($result.ExitCode))"
    }
    return $true
}

function Get-FdPendingRequests {
    param([Parameter(Mandatory)][hashtable]$Paths)
    if (-not (Test-Path -LiteralPath $Paths.Requests)) { return @() }
    $files = @(Get-ChildItem -LiteralPath $Paths.Requests -Filter '*.json' -File | Sort-Object LastWriteTime)
    $out = @()
    foreach ($f in $files) {
        $req = Read-FdJson -Path $f.FullName
        $out += ,@{ File = $f.FullName; Id = (Get-FdProp $req 'id' $f.BaseName); Action = (Get-FdProp $req 'action' ''); Raw = $req }
    }
    return $out
}

function Complete-FdRequest {
    param([Parameter(Mandatory)][hashtable]$Paths, [Parameter(Mandatory)][hashtable]$Request, [bool]$Ok, [string]$Message, [int]$Keep = 50)
    $done = [ordered]@{ id = $Request.Id; action = $Request.Action; requested_at = (Get-FdProp $Request.Raw 'requested_at');
                        source = (Get-FdProp $Request.Raw 'source'); ok = $Ok; message = $Message; finished_at = (ConvertTo-FdIso) }
    $safeId = ($Request.Id -replace '[^A-Za-z0-9\-]', '')
    Write-FdJsonAtomic -Path (Join-Path $Paths.RequestsDone "$safeId.json") -Object $done
    Remove-Item -LiteralPath $Request.File -Force -ErrorAction SilentlyContinue
    $old = @(Get-ChildItem -LiteralPath $Paths.RequestsDone -Filter '*.json' -File | Sort-Object LastWriteTime -Descending | Select-Object -Skip $Keep)
    foreach ($f in $old) { Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue }
}

function Get-FdRecentCount {
    param([System.Collections.ArrayList]$Times, [int]$WindowMinutes = 30)
    $cut = (Get-Date).AddMinutes(-$WindowMinutes)
    for ($i = $Times.Count - 1; $i -ge 0; $i--) { if ($Times[$i] -lt $cut) { $Times.RemoveAt($i) } }
    return $Times.Count
}

function Write-FdEvent {
    # Application event log, source 'FamilyDashboard' (registered once by configure-kiosk.ps1). Returns $true if written.
    param([Parameter(Mandatory)][string]$Message, [ValidateSet('Information', 'Warning', 'Error')][string]$EntryType = 'Warning', [int]$EventId = 1001)
    try {
        Write-EventLog -LogName Application -Source 'FamilyDashboard' -EventId $EventId -EntryType $EntryType -Message $Message -ErrorAction Stop
        return $true
    } catch { return $false }
}

function Find-FdGit {
    $cmd = Get-Command git.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
        if ($base) { $p = Join-Path $base 'Git\cmd\git.exe'; if (Test-Path -LiteralPath $p) { return $p } }
    }
    return $null
}

function Invoke-FdNative {
    # Runs a native program and returns @{ ExitCode; Output }. Windows PowerShell 5.1 turns
    # native stderr into terminating errors when ErrorActionPreference is Stop, so this
    # always runs with Continue and never throws for output on stderr.
    param([Parameter(Mandatory)][string]$Exe, [string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    $out = & $Exe @Arguments 2>&1
    $code = $LASTEXITCODE
    return @{ ExitCode = $code; Output = @($out | ForEach-Object { "$_" }) }
}

function Invoke-FdGit {
    param([Parameter(Mandatory)][string]$Git, [Parameter(Mandatory)][string]$HomeDir, [Parameter(Mandatory)][string[]]$GitArgs)
    $out = & $Git -C $HomeDir @GitArgs 2>&1
    return @{ ExitCode = $LASTEXITCODE; Output = (($out | ForEach-Object { "$_" }) -join "`n").Trim() }
}

Export-ModuleMember -Function *-Fd*
