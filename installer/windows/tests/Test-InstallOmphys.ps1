<#
.SYNOPSIS
    Tests of Install-Omphys.ps1's decision logic, with wsl.exe, downloads and prompts replaced.

.DESCRIPTION
    Plain PowerShell (no Pester, so the same file runs on Windows PowerShell 5.1 with its
    Pester 3.4 and on PowerShell 7 with Pester 5). Nothing here runs wsl.exe, downloads or
    installs anything. Exit code 0 when every test passes.

        powershell -NoProfile -ExecutionPolicy Bypass -File installer\windows\tests\Test-InstallOmphys.ps1
#>
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$installer = Join-Path (Split-Path -Parent $PSScriptRoot) 'Install-Omphys.ps1'
. $installer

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

function Reset-Fakes {
    $script:WslCalls = New-Object System.Collections.Generic.List[string]
    $script:ElevatedCalls = New-Object System.Collections.Generic.List[string]
    $script:Downloads = New-Object System.Collections.Generic.List[string]
    $script:Questions = New-Object System.Collections.Generic.List[string]
    $script:FakeWslVersionText = @('WSL version: 2.6.1.0', 'Kernel version: 6.6.87.2-1')
    $script:FakeWslPresent = $true
    $script:FakeDistributions = @('Ubuntu-24.04')
    $script:FakeAnswer = $false
    $script:FakeBuild = 22631
    $script:FakeArchitecture = 'AMD64'
    $script:FakeFileHash = 'a' * 64
    $script:FakeRelease = $null
    $script:FakeFailing = @{}
    $script:WhatIfPreference = $false
}

function Invoke-Wsl {
    param([string[]]$Arguments, [switch]$Show)
    $line = $Arguments -join ' '
    $script:WslCalls.Add($line)
    foreach ($key in $script:FakeFailing.Keys) {
        if ($line -like $key) { return [pscustomobject]@{ ExitCode = [int]$script:FakeFailing[$key]; Output = @('failed') } }
    }
    if ($line -eq '--version') {
        if ($null -eq $script:FakeWslVersionText) { return [pscustomobject]@{ ExitCode = -1; Output = @('usage') } }
        return [pscustomobject]@{ ExitCode = 0; Output = $script:FakeWslVersionText }
    }
    if ($line -eq '--list --quiet') {
        if ($script:FakeDistributions.Count -eq 0) { return [pscustomobject]@{ ExitCode = -1; Output = @('no distributions') } }
        # As wsl.exe writes it without WSL_UTF8: UTF-16, read as bytes, with NULs.
        $utf16 = @($script:FakeDistributions | ForEach-Object { ($_.ToCharArray() | ForEach-Object { "$_`0" }) -join '' })
        return [pscustomobject]@{ ExitCode = 0; Output = $utf16 + @('') }
    }
    if ($line -like '*engine-file write*') {
        # What `omphys engine-file write` does, seen from Windows: the file appears.
        Set-Content -LiteralPath $script:EngineTarget -Value '{"schema_version": 1, "mode": "wsl"}'
        return [pscustomobject]@{ ExitCode = 0; Output = @("ok  $($Arguments[-1])") }
    }
    return [pscustomobject]@{ ExitCode = 0; Output = @('omphys 0.1.0') }
}

function Test-WslCommand { return $script:FakeWslPresent }

function Invoke-ElevatedWsl {
    param([string[]]$Arguments)
    $script:ElevatedCalls.Add($Arguments -join ' ')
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

$script:Temp = Join-Path ([IO.Path]::GetTempPath()) ("omphys-installer-tests-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $script:Temp
$script:EngineTarget = Join-Path $script:Temp 'Roaming\Omphys\engine.json'
function Get-EngineFilePath { return $script:EngineTarget }

function New-FakeRelease([string]$Tag = 'v0.2.0', [bool]$WithSums = $true) {
    $assets = @([pscustomobject]@{ name = 'Omphys-0.2.0.wsl'; browser_download_url = 'https://example.invalid/Omphys-0.2.0.wsl'; size = 900MB })
    if ($WithSums) { $assets += [pscustomobject]@{ name = 'Omphys-0.2.0-SHA256SUMS.txt'; browser_download_url = 'https://example.invalid/Omphys-0.2.0-SHA256SUMS.txt'; size = 200 } }
    return [pscustomobject]@{ tag_name = $Tag; assets = $assets }
}

function Install-Default {
    param([string]$LocalFile = '', [bool]$Yes = $false, [string]$Hash = '', [bool]$NoHash = $false, [string]$RequestedVersion = '')
    $env:LOCALAPPDATA = $script:Temp
    return Invoke-Install -RequestedVersion $RequestedVersion -LocalFile $LocalFile -ExpectedHash $Hash `
        -NoHashCheck $NoHash -Yes $Yes -Location '' -Keep $false
}

$savedLocalAppData = $env:LOCALAPPDATA
try {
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
        Assert-True ($install[0] -like '*Omphys-0.2.0.wsl --name Omphys --no-launch') $install[0]
        Assert-True ($script:WslCalls -contains '-d Omphys --exec omphys --version') 'smoke test'
        $engine = @($script:WslCalls | Where-Object { $_ -like '*engine-file write*' })
        Assert-Equal 1 $engine.Count 'engine file call'
        Assert-True ($engine[0] -like '*--mode wsl --wsl-distribution Omphys*') $engine[0]
        Assert-True ($engine[0] -like "*--output $(ConvertTo-WslPath $script:EngineTarget)") $engine[0]
        Assert-True (-not ($script:WslCalls -contains '--unregister Omphys')) 'nothing unregistered'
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
    Test-Case 'existing Omphys, user says no: code 7, not unregistered' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeDistributions = @('Ubuntu-24.04', 'Omphys')
        Assert-Equal 7 (Install-Default) 'exit code'
        Assert-Equal 1 $script:Questions.Count 'asked once'
        Assert-Equal 0 @($script:WslCalls | Where-Object { $_ -like '--install*' -or $_ -like '--unregister*' }).Count 'untouched'
    }
    Test-Case 'existing Omphys, user says yes: unregister then import' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeDistributions = @('omphys')
        $script:FakeAnswer = $true
        Assert-Equal 0 (Install-Default) 'exit code'
        $calls = $script:WslCalls.ToArray()
        $unregister = [array]::IndexOf($calls, '--unregister Omphys')
        $install = [array]::IndexOf($calls, @($calls | Where-Object { $_ -like '--install --from-file*' })[0])
        Assert-True ($unregister -ge 0 -and $unregister -lt $install) 'unregister before import'
    }
    Test-Case 'existing Omphys with -Force: no question' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeDistributions = @('Omphys')
        Assert-Equal 0 (Install-Default -Yes $true) 'exit code'
        Assert-Equal 0 $script:Questions.Count 'not asked'
    }
    Test-Case 'import fails: code 8; smoke test fails: code 9; engine file fails: code 10' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeFailing['--install --from-file*'] = 1
        Assert-Equal 8 (Install-Default) 'import'
        Reset-Fakes; $script:FakeRelease = New-FakeRelease
        $script:FakeFailing['-d Omphys --exec omphys --version'] = 127
        Assert-Equal 9 (Install-Default) 'smoke'
        Reset-Fakes; $script:FakeRelease = New-FakeRelease
        $script:FakeFailing['*engine-file write*'] = 1
        Assert-Equal 10 (Install-Default) 'engine file'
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
        Assert-Equal 0 (Install-Default -LocalFile $file -Hash ('A' * 64)) '-Sha256 (case-insensitive)'
        Assert-Equal 0 (Install-Default -LocalFile $file -NoHash $true) '-SkipHashCheck'
        Assert-Equal 5 (Install-Default -LocalFile (Join-Path $folder 'missing.wsl')) 'missing file'
    }
    Test-Case '-WhatIf: checks and resolves, changes nothing' {
        $script:FakeRelease = New-FakeRelease
        $script:FakeDistributions = @('Omphys')
        $script:WhatIfPreference = $true
        Assert-Equal 0 (Install-Default) 'exit code'
        $script:WhatIfPreference = $false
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
    Test-Case '-Uninstall: asks, unregisters, removes only an engine file pointing to Omphys' {
        $script:FakeDistributions = @('Omphys')
        $null = New-Item -ItemType Directory -Path (Split-Path -Parent $script:EngineTarget) -Force
        Set-Content -LiteralPath $script:EngineTarget -Value '{"schema_version": 1, "mode": "wsl", "version": "0.2.0", "wsl_distribution": "Omphys"}'
        Assert-Equal 7 (Invoke-Uninstall -Yes $false) 'declined'
        Assert-True (Test-Path -LiteralPath $script:EngineTarget) 'kept when declined'
        $script:FakeAnswer = $true
        Assert-Equal 0 (Invoke-Uninstall -Yes $false) 'accepted'
        Assert-True ($script:WslCalls -contains '--unregister Omphys') 'unregistered'
        Assert-True (-not (Test-Path -LiteralPath $script:EngineTarget)) 'engine file removed'
    }
    Test-Case '-Uninstall keeps an engine file of another mode' {
        $script:FakeDistributions = @('Ubuntu-24.04')
        $null = New-Item -ItemType Directory -Path (Split-Path -Parent $script:EngineTarget) -Force
        Set-Content -LiteralPath $script:EngineTarget -Value '{"schema_version": 1, "mode": "docker", "version": "0.2.0", "docker_image": "x"}'
        Assert-Equal 0 (Invoke-Uninstall -Yes $true) 'exit code'
        Assert-True (Test-Path -LiteralPath $script:EngineTarget) 'docker engine file kept'
        Assert-True (-not ($script:WslCalls -contains '--unregister Omphys')) 'nothing to unregister'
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
