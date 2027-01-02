<#
.SYNOPSIS
    Tests of Install-Omphys.ps1's decision logic, with wsl.exe, downloads and prompts replaced.

.DESCRIPTION
    Plain PowerShell (no Pester, so the same file runs on Windows PowerShell 5.1 with its
    Pester 3.4 and on PowerShell 7 with Pester 5). Nothing here runs wsl.exe, downloads or
    installs anything: the distributions are a table, kept in a file when a test stops the script
    in the middle. Exit code 0 when every test passes.

        powershell -NoProfile -ExecutionPolicy Bypass -File installer\windows\tests\Test-InstallOmphys.ps1

.PARAMETER Part
    logic, stops or all. The stops start a process for each step, which takes longest.

.PARAMETER Child
    Used by the stops: the folder with the state; runs one installation there.

.PARAMETER StopAt
    With -Child: end the process, as a power cut would, at this effect (0: never).
#>
param([string]$Part = 'all', [string]$Child = '', [int]$StopAt = 0)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$installer = Join-Path (Split-Path -Parent $PSScriptRoot) 'Install-Omphys.ps1'
. $installer
$script:RealInvokeWsl = ${function:Invoke-Wsl}

$script:Failures = New-Object System.Collections.Generic.List[string]
$script:Count = 0

function Test-Case([string]$Name, [scriptblock]$Body) {
    $script:Count++
    Reset-Fakes
    try { & $Body; Microsoft.PowerShell.Utility\Write-Host "ok   $Name" }
    catch { $script:Failures.Add("$Name : $($_.Exception.Message)"); Microsoft.PowerShell.Utility\Write-Host "FAIL $Name : $($_.Exception.Message)" -ForegroundColor Red }
}

function Assert-Equal($Expected, $Actual, [string]$What = 'value') {
    if ($Expected -ne $Actual) { throw "$What : expected <$Expected>, got <$Actual>" }
}

function Assert-True($Condition, [string]$What) { if (-not $Condition) { throw "expected: $What" } }

function Assert-Throws([scriptblock]$Body, [string]$What) {
    $threw = $false
    try { & $Body } catch { $threw = $true }
    if (-not $threw) { throw "expected an error: $What" }
}

# ---- Fakes: they replace the script's effect functions (same names, defined later) ------------

function Reset-Fakes([switch]$KeepFolders) {
    $script:WslCalls = New-Object System.Collections.Generic.List[string]
    $script:ElevatedCalls = New-Object System.Collections.Generic.List[string]
    $script:Downloads = New-Object System.Collections.Generic.List[string]
    $script:Questions = New-Object System.Collections.Generic.List[string]
    $script:FakeWslVersionText = @('WSL version: 2.6.1.0', 'Kernel version: 6.6.87.2-1')
    $script:FakeWslPresent = $true
    $script:FakePlatform = $true
    $script:FakePlatformNeedsRestart = $false
    # Name -> @{ Version; Ours; Busy; Files = @{ path inside = text } }
    $script:FakeDistributions = @{ 'Ubuntu-24.04' = (New-FakeDistribution '' $false) }
    $script:FakeNewSolves = $true
    $script:FakeCopyFails = $false
    $script:FakeDriveMounted = $true
    $script:FakeAnswer = $false
    $script:FakeBuild = 22631
    $script:FakeArchitecture = 'AMD64'
    $script:FakeFileHash = 'a' * 64
    $script:FakeRelease = $null
    $script:FakeFailing = @{}
    $script:FakeRegistered = $null   # as the table says
    $script:WhatIfPreference = $false
    $script:Effects = 0
    if ($KeepFolders) { return }
    foreach ($folder in 'Omphys', 'Roaming', 'Documentos') {
        $path = Join-Path $script:Temp $folder
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
}

function New-FakeDistribution([string]$FakeVersion, [bool]$Ours = $true, [hashtable]$Files = @{}) {
    return @{ Version = $FakeVersion; Ours = $Ours; Busy = ''; Files = $Files }
}

function Set-FakeEngineFile([string]$Name, [string]$FakeVersion = '1.4.0') {
    $null = New-Item -ItemType Directory -Path (Split-Path -Parent $script:EngineTarget) -Force
    [IO.File]::WriteAllText($script:EngineTarget, "{`"schema_version`": 1, `"mode`": `"wsl`", `"version`": `"$FakeVersion`", `"omphys`": `"omphys`", `"gmsh`": `"gmsh`", `"wsl_distribution`": `"$Name`"}")
}

# The PC of someone who has 1.4.0, in the distribution without a number.
function Set-OldPc([hashtable]$Files = @{}) {
    $script:FakeRelease = New-FakeRelease
    $script:FakeDistributions['Omphys'] = New-FakeDistribution '1.4.0' $true $Files
    Set-FakeEngineFile 'Omphys'
}

function Get-FakeNames { return @($script:FakeDistributions.Keys | Sort-Object) -join ',' }

# Every change to the outside goes through here: a test may end the process before or after it.
function Step-Effect([scriptblock]$Change) {
    $script:Effects++
    if ($StopAt -eq 2 * $script:Effects - 1) { [Environment]::Exit(99) }
    & $Change
    if ($Child) { $script:FakeDistributions | Export-Clixml -LiteralPath (Join-Path $Child 'distributions.xml') }
    if ($StopAt -eq 2 * $script:Effects) { [Environment]::Exit(99) }
}

function ConvertFrom-FakeWslPath([string]$Path) { return $Path -replace '^/mnt/(\w)/', '$1:/' -replace '/', '\' }

function Invoke-Wsl {
    param([string[]]$Arguments, [switch]$Show)
    $line = $Arguments -join ' '
    $inside = ''
    $target = ''
    if ($line -match '^-d (\S+) (?:-u root )?--exec /bin/sh -c echo (\S+) \| base64 -d \| /bin/sh -s$') {
        $name = $Matches[1]
        $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Matches[2]))
        if ($text -notmatch "^root=\naction=(\w+)\ntarget=\`$\(echo (\S*) \| base64 -d\)\n") { throw "not the script: $text" }
        $inside = $Matches[1]
        $target = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Matches[2]))
        $line = "-d $name <$inside>"
    }
    $script:WslCalls.Add($line)
    foreach ($key in $script:FakeFailing.Keys) {
        if ($line -like $key) { return [pscustomobject]@{ ExitCode = [int]$script:FakeFailing[$key]; Output = @('failed') } }
    }
    $answer = @()
    if ($line -eq '--version') {
        if ($null -eq $script:FakeWslVersionText) { return [pscustomobject]@{ ExitCode = -1; Output = @('usage') } }
        $answer = $script:FakeWslVersionText
    }
    elseif ($line -eq '--list --quiet') {
        if ($script:FakeDistributions.Count -eq 0) { return [pscustomobject]@{ ExitCode = -1; Output = @('no distributions') } }
        # As wsl.exe writes it without WSL_UTF8: UTF-16, read as bytes, with NULs.
        $answer = @($script:FakeDistributions.Keys | ForEach-Object { ($_.ToCharArray() | ForEach-Object { "$_`0" }) -join '' }) + @('')
    }
    elseif ($Arguments[0] -eq '--install') {
        $name = $Arguments[[array]::IndexOf($Arguments, '--name') + 1]
        if ($script:FakeDistributions.ContainsKey($name)) { return [pscustomobject]@{ ExitCode = 1; Output = @('exists') } }
        $made = New-FakeDistribution ([IO.Path]::GetFileNameWithoutExtension($Arguments[2]) -replace '^Omphys-', '')
        Step-Effect { $script:FakeDistributions[$name] = $made }
    }
    elseif ($Arguments[0] -eq '--unregister') {
        $name = $Arguments[1]
        if (-not $script:FakeDistributions.ContainsKey($name)) { return [pscustomobject]@{ ExitCode = 1; Output = @('none') } }
        Step-Effect { $script:FakeDistributions.Remove($name) }
    }
    elseif ($Arguments[0] -eq '-d') {
        $name = $Arguments[1]
        $there = $script:FakeDistributions[$name]
        if ($null -eq $there) { return [pscustomobject]@{ ExitCode = 1; Output = @('none') } }
        if ($line -like '*engine-file write*') {
            # What `omphys engine-file write` does, seen from Windows: the file appears.
            $file = ConvertFrom-FakeWslPath $Arguments[-1]
            $record = "{`"schema_version`": 1, `"mode`": `"wsl`", `"version`": `"$($there.Version)`", `"omphys`": `"omphys`", `"gmsh`": `"gmsh`", `"wsl_distribution`": `"$name`"}"
            Step-Effect { [IO.File]::WriteAllText($file, $record) }
        }
        elseif ($inside -eq 'about') {
            if ($there.Ours) { $answer += 'ours=1' }
            $answer += "version=$($there.Version)", 'done=1'
        }
        elseif ($inside -eq 'trial') { if ($script:FakeNewSolves) { $answer = 'steady: solved', 'solved=1', 'done=1' } else { $answer = 'an error', 'done=1' } }
        elseif ($inside -eq 'busy') { if ($there.Busy) { $answer += "busy=$($there.Busy)" }; $answer += 'done=1' }
        elseif ($inside) {
            $bytes = 0
            foreach ($path in @($there.Files.Keys | Sort-Object)) {
                $data = [Text.Encoding]::UTF8.GetBytes($there.Files[$path])
                $bytes += $data.Length
                if ($inside -eq 'copy' -and $script:FakeDriveMounted) {
                    $file = Join-Path (ConvertFrom-FakeWslPath $target) ($path -replace '/', '\')
                    Step-Effect {
                        $null = New-Item -ItemType Directory -Path (Split-Path -Parent $file) -Force
                        [IO.File]::WriteAllBytes($file, $data)
                    }
                }
                $answer += "file=/$path"
            }
            $errors = [int]($inside -eq 'copy' -and $script:FakeCopyFails)
            $answer += "files=$($there.Files.Count)", "bytes=$bytes", "errors=$errors", 'done=1'
        }
        else { $answer = @("omphys $($there.Version)") }
    }
    return [pscustomobject]@{ ExitCode = 0; Output = @($answer) }
}

# The real one, as a step of its own.
Copy-Item function:Write-WholeFile function:Write-RealFile
function Write-WholeFile { param([string]$Path, [string]$Text) Step-Effect { Write-RealFile -Path $Path -Text $Text } }

Copy-Item function:Rename-Copies function:Rename-RealCopies
function Rename-Copies { param([string]$Draft, [string]$Folder) Step-Effect { Rename-RealCopies -Draft $Draft -Folder $Folder } }

function Test-RegisteredDistribution {
    if ($null -ne $script:FakeRegistered) { return $script:FakeRegistered }
    return $script:FakeDistributions.Count -gt 0
}

function Test-WslCommand { return $script:FakeWslPresent }

function Test-VirtualMachinePlatform { return $script:FakePlatform }

function Invoke-ElevatedWsl {
    param([string[]]$Arguments)
    $script:ElevatedCalls.Add($Arguments -join ' ')
    if (-not $script:FakePlatformNeedsRestart) { $script:FakePlatform = $true }
    $script:FakeWslVersionText = @('WSL version: 2.6.1.0')
    return 0
}

function Get-WindowsInfo { return [pscustomobject]@{ Build = $script:FakeBuild; Architecture = $script:FakeArchitecture } }

function Get-GitHubRelease {
    param([string]$Tag)
    $script:Downloads.Add("api:$Tag")
    if ($null -eq $script:FakeRelease) { throw 'Not Found' }
    return $script:FakeRelease
}

function Save-RemoteFile {
    param([string]$Uri, [string]$Path)
    $script:Downloads.Add($Uri)
    if ($Uri -like '*SHA256SUMS.txt') {
        Set-Content -LiteralPath $Path -Value ("$('a' * 64)  Omphys-0.2.0.wsl`n$('b' * 64)  Omphys-0.2.0-licences.md") -Encoding ASCII
    }
    else { Set-Content -LiteralPath $Path -Value 'fake' -Encoding ASCII }
}

function Get-FileSha256 { param([string]$Path) return $script:FakeFileHash }

function Read-YesNo {
    param([string]$Question)
    $script:Questions.Add($Question)
    return $script:FakeAnswer
}

function Write-Host { param([Parameter(ValueFromRemainingArguments = $true)]$Rest) }   # quiet

# A folder with a space and accents, as many user names have.
$script:Temp = $Child
if (-not $Child) {
    $script:Temp = Join-Path ([IO.Path]::GetTempPath()) ("omphys-installer-tests-Jos$([char]0xE9) da Silva-" + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $script:Temp
}
$script:EngineTarget = Join-Path $script:Temp 'Roaming\Omphys\engine.json'
$script:Documents = Join-Path $script:Temp 'Documentos'
function Get-EngineFilePath { return $script:EngineTarget }
function Get-DocumentsFolder { return $script:Documents }

function New-FakeRelease([string]$Tag = 'v0.2.0', [bool]$WithSums = $true) {
    $assets = @([pscustomobject]@{ name = 'Omphys-0.2.0.wsl'; browser_download_url = 'https://example.invalid/Omphys-0.2.0.wsl'; size = 900MB })
    if ($WithSums) { $assets += [pscustomobject]@{ name = 'Omphys-0.2.0-SHA256SUMS.txt'; browser_download_url = 'https://example.invalid/Omphys-0.2.0-SHA256SUMS.txt'; size = 200 } }
    return [pscustomobject]@{ tag_name = $Tag; assets = $assets }
}

function Install-Default {
    param([string]$LocalFile = '', [bool]$Yes = $false, [string]$Hash = '', [bool]$NoHash = $false, [string]$RequestedVersion = '', [bool]$KeepOldOnes = $false, [string]$Location = '', [string]$OtherEngineFile = '')
    $env:LOCALAPPDATA = $script:Temp
    return Invoke-Install -RequestedVersion $RequestedVersion -LocalFile $LocalFile -ExpectedHash $Hash `
        -NoHashCheck $NoHash -Yes $Yes -Location $Location -Keep $false -KeepOldOnes $KeepOldOnes -OtherEngineFile $OtherEngineFile
}

$savedLocalAppData = $env:LOCALAPPDATA
$inHome = "home/ana/Meus casos/a$([char]0xE7)$([char]0xE3)o.yaml"
$copied = "Documentos\Omphys\from-1.4.0\home\ana\Meus casos\a$([char]0xE7)$([char]0xE3)o.yaml"

if ($Child) {
    $env:LOCALAPPDATA = $Child
    Reset-Fakes -KeepFolders
    $script:FakeRelease = New-FakeRelease
    $script:FakeDistributions = Import-Clixml -LiteralPath (Join-Path $Child 'distributions.xml')
    exit (Install-Default -Yes $true)
}

function Assert-EngineWorks([string]$When) {
    # What the interface and the add-on need: the engine file, whole, and the engine it names.
    $record = [IO.File]::ReadAllText($script:EngineTarget) | ConvertFrom-Json
    $engine = $script:FakeDistributions[$record.wsl_distribution]
    Assert-True ($null -ne $engine) "$When, the engine file names an installed engine, not '$($record.wsl_distribution)'"
    Assert-Equal $record.version $engine.Version "$When, version of the engine in use"
}

try {
    if ($Part -ne 'stops') {
    # ---- Pure helpers ----------------------------------------------------------------------------
    Test-Case 'version: 0.1.0, v0.1.0, V1.2.3rc1 and spaces' {
        Assert-Equal '0.1.0' (ConvertTo-OmphysVersion '0.1.0')
        Assert-Equal '0.1.0' (ConvertTo-OmphysVersion 'v0.1.0')
        Assert-Equal '1.2.3rc1' (ConvertTo-OmphysVersion ' V1.2.3rc1 ')
        Assert-Equal '0.1.0-dev.4' (ConvertTo-OmphysVersion 'v0.1.0-dev.4')
    }
    Test-Case 'version: garbage is refused' {
        Assert-Throws { ConvertTo-OmphysVersion 'latest' } 'latest'
        Assert-Throws { ConvertTo-OmphysVersion '1.2' } '1.2'
        Assert-Throws { ConvertTo-OmphysVersion '1.2.3; rm' } 'injection'
    }
    Test-Case 'wsl --version: English, Portuguese and UTF-16 output' {
        Assert-Equal ([version]'2.4.4.0') (Get-WslVersionFromText @('WSL version: 2.4.4.0', 'Kernel version: 5.15.167.4-1'))
        Assert-Equal ([version]'3.0.5.0') (Get-WslVersionFromText @("Vers$([char]0xE3)o do WSL: 3.0.5.0"))
        $utf16 = (('WSL version: 2.3.26.0').ToCharArray() | ForEach-Object { "$_`0" }) -join ''
        Assert-Equal ([version]'2.3.26.0') (Get-WslVersionFromText @($utf16))
        Assert-Equal $null (Get-WslVersionFromText @('Usage: wsl.exe [Argument]'))
    }
    Test-Case 'wsl version threshold 2.4.4' {
        Assert-True (Test-WslVersionSupported ([version]'2.4.4')) '2.4.4 ok'
        Assert-True (Test-WslVersionSupported ([version]'2.4.4.0')) '2.4.4.0 ok'
        Assert-True (Test-WslVersionSupported ([version]'2.10.0.0')) '2.10 ok (numeric, not text)'
        Assert-True (-not (Test-WslVersionSupported ([version]'2.4.3.0'))) '2.4.3 too old'
        Assert-True (-not (Test-WslVersionSupported ([version]'1.2.5.0'))) '1.2.5 too old'
        Assert-True (-not (Test-WslVersionSupported $null)) 'missing'
    }
    Test-Case 'path translation to /mnt/<drive>' {
        Assert-Equal '/mnt/c/Users/Ana Lima/AppData/Roaming/Omphys/engine.json' (ConvertTo-WslPath 'C:\Users\Ana Lima\AppData\Roaming\Omphys\engine.json')
        Assert-Equal '/mnt/d/Dados/x' (ConvertTo-WslPath 'D:/Dados/x/')
        Assert-Equal '/mnt/e' (ConvertTo-WslPath 'E:\')
        Assert-Equal '/mnt/f' (ConvertTo-WslPath 'F:')
        Assert-Equal "/mnt/c/Users/Jo$([char]0xE3)o/AppData" (ConvertTo-WslPath "C:\Users\Jo$([char]0xE3)o\AppData")
        Assert-Equal '/mnt/c/long/path' (ConvertTo-WslPath '\\?\C:\long\path')
        Assert-Equal $null (ConvertTo-WslPath '\\server\profiles\ana\AppData\Roaming')
        Assert-Equal $null (ConvertTo-WslPath 'relative\path')
    }
    Test-Case 'checksum file: sha256sum lines, binary marker, lone hash' {
        $a = 'A' * 64; $b = 'b' * 64
        $sums = "$a  Omphys-0.2.0.wsl`r`n$b *Omphys-0.2.0-licences.md`r`n"
        Assert-Equal ('a' * 64) (Get-ExpectedHash $sums 'Omphys-0.2.0.wsl')
        Assert-Equal $b (Get-ExpectedHash $sums 'Omphys-0.2.0-licences.md')
        Assert-Equal $null (Get-ExpectedHash $sums 'Omphys-0.3.0.wsl')
        Assert-Equal $b (Get-ExpectedHash "$b`n" 'anything.wsl')
        Assert-Equal $null (Get-ExpectedHash 'not a hash' 'Omphys-0.2.0.wsl')
    }
    Test-Case 'distribution names from wsl --list --quiet' {
        $names = Get-DistributionNames @("O`0m`0p`0h`0y`0s`0", '', ' Ubuntu-24.04 ')
        Assert-Equal 2 $names.Count 'count'
        Assert-Equal 'Omphys' $names[0]
        Assert-Equal 'Ubuntu-24.04' $names[1]
    }
    Test-Case 'the name of a new engine: with the version, and a number if it is taken' {
        Assert-Equal 'Omphys-1.5.0' (Get-DistributionName '1.5.0' @('Omphys', 'Omphys-1.4.0'))
        Assert-Equal 'Omphys-1.5.0-3' (Get-DistributionName '1.5.0' @('omphys-1.5.0', 'Omphys-1.5.0-2'))
        Assert-Throws { Get-DistributionName '1.5.0 (1)' @() } 'a space'
    }
    Test-Case 'the answer of the script inside: only key=value lines' {
        $answer = ConvertFrom-Answer @('cp: a message', 'file=/home/a=b', 'file=/c', "files=2`r", '')
        Assert-Equal '/home/a=b,/c' ($answer['file'] -join ',')
        Assert-Equal '2' $answer['files'][0]
        Assert-Equal 2 $answer.Count
    }
    Test-Case 'the script inside gets through PowerShell and a shell as it was written' {
        # A wsl.exe of the test, which gives what follows --exec to the sh of Git, if it is here.
        $shell = "$env:ProgramFiles\Git\usr\bin\sh.exe"
        if (-not (Test-Path -LiteralPath $shell)) { Microsoft.PowerShell.Utility\Write-Host '     (no Git here: not tried)'; return }
        $folder = Join-Path $script:Temp 'bin'
        $null = New-Item -ItemType Directory -Path $folder -Force
        $code = 'using System; using System.Diagnostics; class P { static int Main(string[] a) {' +
            ' int i = Array.IndexOf(a, "--exec"); var s = new ProcessStartInfo(Environment.GetEnvironmentVariable("TEST_SH"),' +
            ' a[i + 2] + " \"" + a[i + 3] + "\""); s.UseShellExecute = false;' +
            ' using (var p = Process.Start(s)) { p.WaitForExit(); return p.ExitCode; } } }'
        $source = Join-Path $folder 'wsl.cs'
        [IO.File]::WriteAllText($source, $code)
        $compiler = Join-Path ([Runtime.InteropServices.RuntimeEnvironment]::GetRuntimeDirectory()) 'csc.exe'
        if (-not (Test-Path -LiteralPath $compiler)) { $compiler = "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe" }
        $null = & $compiler /nologo "/out:$folder\wsl.exe" $source
        $savedPath = $env:PATH
        $env:PATH = "$folder;$(Split-Path -Parent $shell);$env:PATH"
        $env:TEST_SH = $shell
        $fake = ${function:Invoke-Wsl}
        ${function:script:Invoke-Wsl} = $script:RealInvokeWsl
        try {
            $answer = Invoke-Inside -Name 'Omphys' -Action 'copy' -Target "/none/it's a$([char]0xE7)$([char]0xE3)o `$HOME"
            Assert-Equal "no folder /none/it's a$([char]0xE7)$([char]0xE3)o `$HOME" "$($answer['error'])"
            $answer = Invoke-Inside -Name 'Omphys' -Action 'about'
            Assert-Equal '1' "$($answer['done'])" 'done'
            Assert-True (-not $answer['ours']) 'not our engine'
        }
        finally {
            ${function:script:Invoke-Wsl} = $fake
            $env:PATH = $savedPath
            $env:TEST_SH = $null
        }
    }
    Test-Case 'release assets: picked by version; missing .wsl or checksum refused' {
        $assets = Select-ReleaseAssets (New-FakeRelease)
        Assert-Equal '0.2.0' $assets.Version
        Assert-Equal 'Omphys-0.2.0.wsl' $assets.WslName
        Assert-Equal 'Omphys-0.2.0-SHA256SUMS.txt' $assets.ChecksumName
        Assert-Throws { Select-ReleaseAssets (New-FakeRelease -WithSums $false) } 'no checksum'
        Assert-Throws { Select-ReleaseAssets ([pscustomobject]@{ tag_name = 'v0.2.0'; assets = @() }) } 'no .wsl'
    }

    # ---- Decisions -------------------------------------------------------------------------------
    Test-Case 'unsupported Windows: old build and ARM64 stop with code 2' {
        $script:FakeBuild = 18363
        Assert-Equal 2 (Install-Default) 'old build'
        $script:FakeBuild = 22631; $script:FakeArchitecture = 'ARM64'
        Assert-Equal 2 (Install-Default) 'ARM64'
        Assert-Equal 0 $script:WslCalls.Count 'no wsl call'
    }
    Test-Case 'WSL missing: elevated wsl --install --no-distribution once, then goes on' {
        $script:FakeWslVersionText = $null
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default) 'exit code'
        Assert-Equal 1 $script:ElevatedCalls.Count 'elevated calls'
        Assert-Equal '--install --no-distribution' $script:ElevatedCalls[0]
    }
    Test-Case 'WSL just installed but not usable yet: restart, code 4, nothing downloaded' {
        $script:FakeWslVersionText = $null
        $script:FakeFailing['--status'] = 1
        Assert-Equal 4 (Install-Default) 'exit code'
        Assert-Equal 0 $script:Downloads.Count 'downloads'
    }
    Test-Case 'WSL without the platform of Windows: installed once as administrator, then a restart' {
        $script:FakePlatform = $false
        $script:FakePlatformNeedsRestart = $true
        Assert-Equal 4 (Install-Default) 'exit code'
        Assert-Equal '--install --no-distribution' ($script:ElevatedCalls -join ';') 'elevated calls'
        Assert-Equal 0 $script:Downloads.Count 'downloads'
        Reset-Fakes
        $script:FakePlatform = $false
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default) 'without a restart'
    }
    Test-Case '-PrepareWsl: only WSL, and no question when it is there' {
        Assert-Equal 0 (Invoke-PrepareWsl) 'there'
        Assert-Equal 0 $script:ElevatedCalls.Count 'no elevation'
        $script:FakeWslVersionText = $null
        Assert-Equal 0 (Invoke-PrepareWsl) 'installed'
        Assert-Equal 1 $script:ElevatedCalls.Count 'elevated once'
        $script:FakeBuild = 18363
        Assert-Equal 2 (Invoke-PrepareWsl) 'old Windows'
        Assert-Equal 0 $script:Downloads.Count 'downloads'
        Assert-Equal 'Ubuntu-24.04' (Get-FakeNames) 'distributions'
    }
    Test-Case 'WSL older than 2.4.4: wsl --update, no administrator' {
        $script:FakeWslVersionText = @('WSL version: 2.3.26.0')
        Assert-Equal 3 (Install-Default) 'still old after update'
        Assert-True ($script:WslCalls -contains '--update') 'ran wsl --update'
        Assert-Equal 0 $script:ElevatedCalls.Count 'no elevation'
    }
    Test-Case 'release: downloads, checks SHA-256, installs, smoke test, engine file' {
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default -RequestedVersion 'v0.2.0') 'exit code'
        Assert-True ($script:Downloads -contains 'api:v0.2.0') 'asked for tag v0.2.0'
        Assert-True ($script:Downloads -contains 'https://example.invalid/Omphys-0.2.0.wsl') 'downloaded the .wsl'
        $install = @($script:WslCalls | Where-Object { $_ -like '--install --from-file *' })
        Assert-Equal 1 $install.Count 'one import'
        Assert-True ($install[0] -like '*Omphys-0.2.0.wsl --name Omphys-0.2.0 --no-launch') $install[0]
        Assert-True ($script:WslCalls -contains '-d Omphys-0.2.0 --exec omphys --version') 'smoke test'
        Assert-True ($script:WslCalls -contains '-d Omphys-0.2.0 <trial>') 'a model solved'
        $engine = @($script:WslCalls | Where-Object { $_ -like '*engine-file write*' })
        Assert-Equal 1 $engine.Count 'engine file call'
        Assert-True ($engine[0] -like '*--mode wsl --wsl-distribution Omphys-0.2.0 *') $engine[0]
        Assert-EngineWorks 'at the end'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 0 $script:Questions.Count 'nothing to ask'
    }
    Test-Case 'latest release when -Version is empty' {
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default) 'exit code'
        Assert-True ($script:Downloads -contains 'api:') 'latest'
    }
    Test-Case 'bad -Version stops before any download' {
        Assert-Equal 1 (Install-Default -RequestedVersion 'newest') 'exit code'
        Assert-Equal 0 $script:Downloads.Count 'downloads'
    }
    Test-Case 'no such release: code 5' {
        Assert-Equal 5 (Install-Default -RequestedVersion '9.9.9') 'exit code'
    }
    Test-Case 'SHA-256 mismatch: code 6, nothing installed' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeFileHash = 'c' * 64
        Assert-Equal 6 (Install-Default) 'exit code'
        Assert-Equal 0 @($script:WslCalls | Where-Object { $_ -like '--install*' -or $_ -like '--unregister*' }).Count 'no install'
    }
    Test-Case 'an old engine, user says no: code 7, nothing downloaded or changed' {
        Set-OldPc
        Assert-Equal 7 (Install-Default) 'exit code'
        Assert-Equal 1 $script:Questions.Count 'asked once'
        Assert-Equal 'api:' ($script:Downloads -join ',') 'downloads'
        Assert-Equal 'Omphys,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'after no'
    }
    Test-Case 'from 1.4.0: the new one is tried and in use before the old one is removed' {
        Set-OldPc @{ $inHome = 'model' }
        $script:FakeAnswer = $true
        Assert-Equal 0 (Install-Default) 'exit code'
        $calls = $script:WslCalls.ToArray()
        $order = '--install --from-file*', '-d Omphys-0.2.0 --exec omphys --version', '-d Omphys-0.2.0 <trial>',
            '*engine-file write*', '-d Omphys <busy>', '-d Omphys <files>', '-d Omphys <copy>', '--unregister Omphys'
        $last = -1
        foreach ($step in $order) {
            $found = @(0..($calls.Count - 1) | Where-Object { $_ -gt $last -and $calls[$_] -like $step })
            Assert-True ($found.Count -gt 0) "$step after the step before it: $($calls -join ' | ')"
            $last = $found[0]
        }
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'at the end'
        Assert-Equal 'model' ([IO.File]::ReadAllText((Join-Path $script:Temp $copied)))
        Assert-Equal 'Omphys-0.2.0.json' (@(Get-ChildItem -LiteralPath (Get-RecordFolder)).Name -join ',') 'records'
    }
    Test-Case '-Force: no question; -KeepOld: the old one stays' {
        Set-OldPc
        Assert-Equal 0 (Install-Default -Yes $true) 'exit code'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Reset-Fakes; Set-OldPc
        Assert-Equal 0 (Install-Default -KeepOldOnes $true) 'exit code'
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 0 $script:Questions.Count 'not asked'
        Assert-EngineWorks 'at the end'
    }
    Test-Case '-EngineFile: the new one is installed and tried, and the one in use stays so' {
        Set-OldPc @{ $inHome = 'model' }
        $before = [IO.File]::ReadAllText($script:EngineTarget)
        $other = Join-Path $script:Temp 'Omphys\updates\engine-new.json'
        Assert-Equal 0 (Install-Default -OtherEngineFile $other) 'exit code'
        Assert-Equal $before ([IO.File]::ReadAllText($script:EngineTarget)) 'engine file in use'
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 'Omphys-0.2.0' (Get-Value (Read-JsonFile $other) 'wsl_distribution') 'the other file'
        Assert-Equal 'ready' (Get-Value (Read-JsonFile (Join-Path (Get-RecordFolder) 'Omphys-0.2.0.json')) 'state') 'record'
        Assert-True ($script:WslCalls -contains '-d Omphys-0.2.0 <trial>') 'a model solved'
        Assert-True (-not ($script:WslCalls -like '-d Omphys <files>')) 'the old one was not looked into'
        Assert-Equal 0 $script:Questions.Count 'not asked'
        # Asked again, as after a power cut: the same engine, tried again.
        Assert-Equal 0 (Install-Default -OtherEngineFile $other) 'again'
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
    }
    Test-Case '-EngineFile when the new one fails: it goes, and no file is written' {
        foreach ($why in 'trial', 'file') {
            Reset-Fakes; Set-OldPc
            if ($why -eq 'trial') { $script:FakeNewSolves = $false; $code = 9 }
            else { $script:FakeFailing['*engine-file write*'] = 1; $code = 10 }
            $before = [IO.File]::ReadAllText($script:EngineTarget)
            $other = Join-Path $script:Temp 'Omphys\updates\engine-new.json'
            Assert-Equal $code (Install-Default -OtherEngineFile $other) "exit code: $why"
            Assert-True (-not (Test-Path -LiteralPath $other)) "no file: $why"
            Assert-Equal $before ([IO.File]::ReadAllText($script:EngineTarget)) "engine file in use: $why"
            Assert-Equal 'Omphys,Ubuntu-24.04' (Get-FakeNames)
        }
    }
    Test-Case 'any step of the new one fails: codes 8, 9, 10, the new one goes, the old one and its file stay' {
        $steps = @(
            @{ Fails = '--install --from-file*'; Code = 8 }, @{ Fails = '-d Omphys-0.2.0 --exec omphys --version'; Code = 9 },
            @{ Fails = '*<trial>'; Code = 9 }, @{ Fails = ''; Code = 9 }, @{ Fails = '*engine-file write*'; Code = 10 })
        foreach ($step in $steps) {
            Reset-Fakes; Set-OldPc @{ $inHome = 'model' }
            if ($step.Fails) { $script:FakeFailing[$step.Fails] = 1 } else { $script:FakeNewSolves = $false }
            $before = [IO.File]::ReadAllText($script:EngineTarget)
            Assert-Equal $step.Code (Install-Default -Yes $true) "exit code when '$($step.Fails)' fails"
            Assert-Equal 'Omphys,Ubuntu-24.04' (Get-FakeNames)
            Assert-Equal $before ([IO.File]::ReadAllText($script:EngineTarget)) 'engine file'
            Assert-Equal 0 @(Get-ChildItem -LiteralPath (Get-RecordFolder)).Count 'records'
            Assert-True (-not ($script:WslCalls -like '-d Omphys <files>')) 'the old one was not even looked into'
        }
    }
    Test-Case 'an engine file that cannot be replaced: code 10, as before' {
        Set-OldPc
        $lock = [IO.File]::Open($script:EngineTarget, 'Open', 'Read', 'Read')
        try { Assert-Equal 10 (Install-Default -Yes $true) 'exit code' } finally { $lock.Dispose() }
        Assert-Equal 'Omphys,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'after it'
        Assert-Equal 'engine.json' (@(Get-ChildItem -LiteralPath (Split-Path -Parent $script:EngineTarget)).Name -join ',')
    }
    Test-Case 'the copy fails: code 12, the old engine stays with its files, the new one is in use' {
        foreach ($why in 'error', 'not mounted', 'no documents', 'cannot look') {
            Reset-Fakes; Set-OldPc @{ $inHome = 'model' }
            if ($why -eq 'error') { $script:FakeCopyFails = $true }
            if ($why -eq 'not mounted') { $script:FakeDriveMounted = $false }
            if ($why -eq 'no documents') { $script:Documents = '\\server\ana' }
            if ($why -eq 'cannot look') { $script:FakeFailing['-d Omphys <files>'] = 1 }
            try { Assert-Equal 12 (Install-Default -Yes $true) "exit code: $why" }
            finally { $script:Documents = Join-Path $script:Temp 'Documentos' }
            Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
            Assert-Equal 'model' $script:FakeDistributions['Omphys'].Files[$inHome]
            Assert-EngineWorks $why
            Assert-Equal 0 @(Get-ChildItem -Path (Join-Path $script:Documents 'Omphys') -Filter 'from-*' -ErrorAction SilentlyContinue).Count 'half copies'
        }
    }
    Test-Case 'the old engine is in use: code 12, it stays; -RemoveOld takes it later' {
        Set-OldPc @{ $inHome = 'model' }
        $script:FakeDistributions['Omphys'].Busy = 'omphys run model.yaml'
        Assert-Equal 12 (Install-Default -Yes $true) 'exit code'
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 12 (Invoke-RemoveOld -Yes $true) 'still in use'
        $script:FakeDistributions['Omphys'].Busy = ''
        Assert-Equal 7 (Invoke-RemoveOld -Yes $false) 'said no'
        $script:FakeAnswer = $true
        Assert-Equal 0 (Invoke-RemoveOld -Yes $false) 'said yes'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-True (Test-Path -LiteralPath (Join-Path $script:Temp $copied)) 'copied'
        Assert-Equal 0 (Invoke-RemoveOld -Yes $false) 'nothing left'
    }
    Test-Case '-RemoveOld without an engine in use removes nothing' {
        Set-OldPc
        Set-FakeEngineFile 'Omphys-9.9.9'
        Assert-Equal 1 (Invoke-RemoveOld -Yes $true) 'exit code'
        Assert-Equal 'Omphys,Ubuntu-24.04' (Get-FakeNames)
    }
    Test-Case 'the same version: asks; yes installs it beside, and the first one goes' {
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default) 'first'
        Assert-Equal 7 (Install-Default) 'said no'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        $script:FakeAnswer = $true
        $script:Questions.Clear()
        Assert-Equal 0 (Install-Default) 'said yes'
        Assert-Equal 1 $script:Questions.Count 'one question'
        Assert-Equal 'Omphys-0.2.0-2,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 0 (Install-Default -Yes $true) '-Force'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'at the end'
    }
    Test-Case 'a distribution that is not ours is never touched, whatever its name' {
        Set-OldPc
        $script:FakeDistributions['Omphys'].Ours = $false             # someone's own
        $script:FakeDistributions['Omphys-0.2.0'] = New-FakeDistribution '0.2.0'   # imported by hand
        $script:FakeDistributions['Omphys-teses'] = New-FakeDistribution '1.0'
        Assert-Equal 0 (Install-Default -Yes $true) 'exit code'
        Assert-Equal 'Omphys,Omphys-0.2.0,Omphys-0.2.0-2,Omphys-teses,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'at the end'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true) 'uninstall'
        Assert-Equal 'Omphys,Omphys-0.2.0,Omphys-teses,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal 0 @($script:WslCalls | Where-Object { $_ -match '^(-d|--unregister) (Omphys-teses|Ubuntu-24.04|Omphys-0.2.0)( |$)' }).Count 'not even started'
    }
    Test-Case '-InstallLocation: a folder for each engine in it' {
        $script:FakeRelease = New-FakeRelease
        Assert-Equal 0 (Install-Default -Location 'D:\WSL') 'exit code'
        Assert-Equal 1 @($script:WslCalls | Where-Object { $_ -like '*--location D:\WSL\Omphys-0.2.0' }).Count 'location'
    }
    Test-Case 'a file longer than 260 characters is counted' {
        $long = (('p' * 90) + '/') * 3 + 'm.yaml'
        $folder = Join-Path $script:Temp 'Omphys\long'
        $null = [IO.Directory]::CreateDirectory("\\?\$folder\" + (Split-Path -Parent ($long -replace '/', '\')))
        [IO.File]::WriteAllText("\\?\$folder\" + ($long -replace '/', '\'), 'four')
        $here = Measure-Folder $folder
        Assert-Equal '1 4' "$($here.Files) $($here.Bytes)"
        [IO.Directory]::Delete("\\?\$folder", $true)
    }
    Test-Case '-WslFile: SHA-256 from the SHA256SUMS next to it' {
        $folder = Join-Path $script:Temp 'artifact'
        $null = New-Item -ItemType Directory -Path $folder -Force
        $file = Join-Path $folder 'Omphys-dev-1a2b3c4.wsl'
        Set-Content -LiteralPath $file -Value 'fake' -Encoding ASCII
        Set-Content -LiteralPath (Join-Path $folder 'Omphys-dev-1a2b3c4-SHA256SUMS.txt') -Value "$('a' * 64)  Omphys-dev-1a2b3c4.wsl" -Encoding ASCII
        Assert-Equal 0 (Install-Default -LocalFile $file) 'exit code'
        Assert-Equal 0 $script:Downloads.Count 'no download'
        Assert-True (Test-Path -LiteralPath $file) 'local file kept'
        $script:FakeFileHash = 'd' * 64
        Assert-Equal 6 (Install-Default -LocalFile $file) 'mismatch'
    }
    Test-Case '-WslFile without checksum: refused unless -Sha256 or -SkipHashCheck' {
        $folder = Join-Path $script:Temp 'bare'
        $null = New-Item -ItemType Directory -Path $folder -Force
        $file = Join-Path $folder 'Omphys-0.2.0.wsl'
        Set-Content -LiteralPath $file -Value 'fake' -Encoding ASCII
        Assert-Equal 6 (Install-Default -LocalFile $file) 'no checksum'
        Assert-Equal 0 (Install-Default -Yes $true -LocalFile $file -Hash ('A' * 64)) '-Sha256 (case-insensitive)'
        Assert-Equal 0 (Install-Default -Yes $true -LocalFile $file -NoHash $true) '-SkipHashCheck'
        Assert-Equal 5 (Install-Default -LocalFile (Join-Path $folder 'missing.wsl')) 'missing file'
        $odd = Join-Path $folder 'Omphys-0.2.0 (1).wsl'
        Copy-Item -LiteralPath $file $odd
        Assert-Equal 1 (Install-Default -LocalFile $odd -NoHash $true) 'no version in the name'
        Assert-Equal 0 (Install-Default -Yes $true -LocalFile $odd -NoHash $true -RequestedVersion 'v0.3.0') '-Version tells it'
        Assert-True ($script:FakeDistributions.ContainsKey('Omphys-0.3.0')) 'its name'
    }
    Test-Case '-WhatIf: checks and resolves, changes nothing' {
        Set-OldPc @{ $inHome = 'model' }
        $script:WhatIfPreference = $true
        Assert-Equal 0 (Install-Default) 'exit code'
        Assert-Equal 0 (Invoke-RemoveOld -Yes $true) '-RemoveOld'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true) '-Uninstall'
        $script:WhatIfPreference = $false
        Assert-Equal 0 $script:Effects 'changes'
        Assert-EngineWorks 'at the end'
        Assert-Equal 0 $script:Questions.Count 'not asked'
        Assert-Equal 1 $script:Downloads.Count 'only the API call'
        Assert-Equal 0 @($script:WslCalls | Where-Object { $_ -notin @('--version', '--list --quiet') }).Count 'read-only wsl calls'
    }
    Test-Case '-WhatIf with WSL missing: no elevation' {
        $script:FakeWslVersionText = $null
        $script:FakeRelease = New-FakeRelease
        $script:WhatIfPreference = $true
        Assert-Equal 0 (Install-Default) 'exit code'
        $script:WhatIfPreference = $false
        Assert-Equal 0 $script:ElevatedCalls.Count 'no elevation'
    }
    Test-Case '-Uninstall: asks, copies the files, removes every engine of ours and the engine file' {
        Set-OldPc @{ $inHome = 'model' }
        $env:LOCALAPPDATA = $script:Temp
        Assert-Equal 7 (Invoke-Uninstall -Yes $false) 'declined'
        Assert-EngineWorks 'when declined'
        Assert-Equal 0 (Install-Default -KeepOldOnes $true) 'a second engine'
        $script:FakeAnswer = $true
        Assert-Equal 0 (Invoke-Uninstall -Yes $false) 'accepted'
        Assert-Equal 'Ubuntu-24.04' (Get-FakeNames)
        Assert-True (-not (Test-Path -LiteralPath $script:EngineTarget)) 'engine file removed'
        Assert-True (Test-Path -LiteralPath (Join-Path $script:Temp $copied)) 'copied'
        Assert-Equal 0 (Invoke-Uninstall -Yes $false) 'nothing left'
    }
    Test-Case '-Uninstall -Version removes that one; code 11 when one is in use' {
        Set-OldPc
        Assert-Equal 0 (Install-Default -KeepOldOnes $true) 'a second engine'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only 'v1.4.0') 'the old one'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'after it'
        $script:FakeDistributions['Omphys-0.2.0'].Busy = 'bash'
        Assert-Equal 11 (Invoke-Uninstall -Yes $true) 'in use'
        Assert-EngineWorks 'when kept'
    }
    Test-Case '-Uninstall -Version of the engine in use: the newest final version that stays is used' {
        $env:LOCALAPPDATA = $script:Temp
        foreach ($version in '1.9.0', '1.10.0', '2.0.0rc1', '2.0.0rc2') {
            $script:FakeDistributions["Omphys-$version"] = New-FakeDistribution $version $true
            Write-EngineRecord -Name "Omphys-$version" -EngineVersion $version -State 'ready'
        }
        Set-FakeEngineFile 'Omphys-2.0.0rc2'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only '2.0.0rc2') 'the candidate'
        Assert-EngineWorks 'after the candidate'
        Assert-Equal 'Omphys-1.10.0' (Get-CurrentDistribution) 'in use'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only '1.9.0') 'one that is not in use'
        Assert-Equal 'Omphys-1.10.0' (Get-CurrentDistribution) 'the same in use'
        # One that somebody made by hand, and chose, stays in use.
        $script:FakeDistributions['Omphys-teses'] = New-FakeDistribution '1.0'
        $script:FakeDistributions['Omphys-1.8.0'] = New-FakeDistribution '1.8.0' $true
        Write-EngineRecord -Name 'Omphys-1.8.0' -EngineVersion '1.8.0' -State 'ready'
        Set-FakeEngineFile 'Omphys-teses'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only '1.8.0') 'beside one made by hand'
        Assert-Equal 'Omphys-teses' (Get-CurrentDistribution) 'the one made by hand, in use'
        # One that cannot write its engine file is not used, and the file of nothing goes.
        Set-FakeEngineFile 'Omphys-2.0.0rc1'
        $script:FakeFailing['*engine-file write*'] = 1
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only '2.0.0rc1') 'when it does not write'
        Assert-True (-not (Test-Path -LiteralPath $script:EngineTarget)) 'engine file removed'
    }
    Test-Case '-Uninstall -Version of the engine in use, with only a candidate left: none is chosen' {
        $env:LOCALAPPDATA = $script:Temp
        Set-OldPc
        $script:FakeDistributions['Omphys-2.0.0rc1'] = New-FakeDistribution '2.0.0rc1' $true
        Write-EngineRecord -Name 'Omphys-2.0.0rc1' -EngineVersion '2.0.0rc1' -State 'ready'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true -Only '1.4.0') 'exit code'
        Assert-Equal 'Omphys-2.0.0rc1,Ubuntu-24.04' (Get-FakeNames)
        Assert-True (-not (Test-Path -LiteralPath $script:EngineTarget)) 'engine file removed'
    }
    Test-Case 'WSL cannot list: nothing is taken for gone, neither engine, record nor engine file' {
        Set-OldPc
        Assert-Equal 0 (Install-Default -KeepOldOnes $true) 'a second engine'
        $record = Join-Path $script:Temp 'Omphys\engines\Omphys-0.2.0.json'
        $before = [IO.File]::ReadAllText($script:EngineTarget)
        foreach ($why in 'error', 'no wsl.exe') {
            if ($why -eq 'error') { $script:FakeFailing['--list --quiet'] = -1 }
            else { $script:FakeFailing.Clear(); $script:FakeWslPresent = $false }
            Assert-Equal 11 (Invoke-Uninstall -Yes $true) "-Uninstall: $why"
            Assert-Throws { Invoke-RemoveOld -Yes $true } "-RemoveOld: $why"
            Assert-Equal $false (Remove-Unfinished 'Omphys-0.2.0') "an incomplete engine: $why"
            Assert-True (Test-Path -LiteralPath $record) "the record stays: $why"
            Assert-Equal $before ([IO.File]::ReadAllText($script:EngineTarget)) "engine file: $why"
        }
        $script:FakeWslPresent = $true
        $script:FakeFailing['--list --quiet'] = -1
        Assert-Throws { Install-Default -Yes $true } 'an installation'
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-Equal $before ([IO.File]::ReadAllText($script:EngineTarget)) 'engine file'
        Assert-Equal 1 @($script:WslCalls | Where-Object { $_ -like '--install*' }).Count 'installed only the first time'
    }
    Test-Case 'WSL stops answering in a failed installation: the next run removes what is left' {
        Set-OldPc
        $script:FakeNewSolves = $false
        # From the trial on, wsl --list fails.
        Copy-Item function:Test-NewEngine function:Test-RealNewEngine
        function script:Test-NewEngine { param([string]$Name) $script:FakeFailing['--list --quiet'] = -1; return Test-RealNewEngine $Name }
        try { Assert-Equal 9 (Install-Default -Yes $true) 'exit code' }
        finally { Copy-Item function:Test-RealNewEngine function:Test-NewEngine -Force }
        Assert-Equal 'Omphys,Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
        Assert-EngineWorks 'when it fails'
        $script:FakeFailing.Clear()
        $script:FakeNewSolves = $true
        Assert-Equal 0 (Install-Default -Yes $true) 'the next run'
        Assert-Equal 'Omphys-0.2.0,Ubuntu-24.04' (Get-FakeNames)
    }
    Test-Case 'no distribution at all, which wsl --list gives as an error: goes on' {
        $env:LOCALAPPDATA = $script:Temp
        $script:FakeDistributions = @{}
        Set-FakeEngineFile 'Omphys'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true) 'exit code'
        Assert-True (-not (Test-Path -LiteralPath $script:EngineTarget)) 'an engine file of nothing goes'
    }
    Test-Case '-Uninstall keeps an engine file of another mode' {
        $env:LOCALAPPDATA = $script:Temp
        $null = New-Item -ItemType Directory -Path (Split-Path -Parent $script:EngineTarget) -Force
        Set-Content -LiteralPath $script:EngineTarget -Value '{"schema_version": 1, "mode": "docker", "version": "0.2.0", "docker_image": "x"}'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true) 'exit code'
        Assert-True (Test-Path -LiteralPath $script:EngineTarget) 'docker engine file kept'
        Assert-Equal 'Ubuntu-24.04' (Get-FakeNames)
    }
    }

    # ---- Stops ---------------------------------------------------------------------------------
    if ($Part -ne 'logic') {
    Test-Case 'the power goes before or after each change: an engine works, and the next run ends it' {
        $state = Join-Path $script:Temp 'distributions.xml'
        $self = $PSCommandPath
        $shellPath = (Get-Process -Id $PID).Path
        function Invoke-Child([int]$At) {
            # Its messages are of no use here, and errors show in the exit code.
            $run = Start-Process $shellPath -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$self`" -Child `"$($script:Temp)`" -StopAt $At" -Wait -PassThru -WindowStyle Hidden
            $script:FakeDistributions = Import-Clixml -LiteralPath $state
            return $run.ExitCode
        }
        $stops = 0
        for ($at = 1; ; $at++) {
            Reset-Fakes; Set-OldPc @{ $inHome = 'model'; 'work/b.yaml' = 'other' }
            $script:FakeDistributions | Export-Clixml -LiteralPath $state
            $code = Invoke-Child $at
            if ($code -eq 0) { break }        # past the last change
            Assert-Equal 99 $code "exit code of stop $at"
            $stops++
            Assert-EngineWorks "after stop $at"
            $old = $script:FakeDistributions['Omphys']
            $safe = Join-Path $script:Temp $copied
            Assert-True (($null -ne $old -and $old.Files.Count -eq 2) -or (Test-Path -LiteralPath $safe)) "the files of the user exist after stop $at"
            Assert-Equal 0 (Invoke-Child 0) "the run after stop $at"
            Assert-EngineWorks "after the run that follows stop $at"
            Assert-Equal 2 $script:FakeDistributions.Count "distributions after stop $at ($(Get-FakeNames))"
            Assert-True ($script:FakeDistributions.ContainsKey('Ubuntu-24.04')) 'the other one is there'
            $places = @(Get-ChildItem -LiteralPath (Join-Path $script:Documents 'Omphys') | Where-Object { $_.Name -notlike '*-incomplete' })
            Assert-True ($places.Count -ge 1) "copied after stop $at"
            foreach ($place in $places) {
                Assert-Equal 2 @(Get-ChildItem -LiteralPath $place.FullName -Recurse -File).Count "files in $($place.Name) after stop $at"
            }
            $records = @(Get-ChildItem -LiteralPath (Join-Path $script:Temp 'Omphys\engines') | ForEach-Object { [IO.File]::ReadAllText($_.FullName) })
            Assert-Equal 1 $records.Count "records after stop $at"
            Assert-True ($records[0] -match '"ready"') 'tried'
        }
        Microsoft.PowerShell.Utility\Write-Host "     $stops stops"
        Assert-True ($stops -ge 18) 'before and after each of the 9 changes'
    }
    }
}
finally {
    $env:LOCALAPPDATA = $savedLocalAppData
    $script:WhatIfPreference = $false
    Remove-Item -LiteralPath $script:Temp -Recurse -Force -ErrorAction SilentlyContinue
}

Microsoft.PowerShell.Utility\Write-Host ''
if ($script:Failures.Count -gt 0) {
    Microsoft.PowerShell.Utility\Write-Host "$($script:Failures.Count) of $script:Count tests failed:" -ForegroundColor Red
    $script:Failures | ForEach-Object { Microsoft.PowerShell.Utility\Write-Host "  $_" }
    exit 1
}
Microsoft.PowerShell.Utility\Write-Host "All $script:Count installer tests passed."
exit 0
