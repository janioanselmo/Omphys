<#
.SYNOPSIS
    Install (or update, or remove) the Omphys engine on Windows: a WSL distribution named
    "Omphys", plus the engine file through which the FreeCAD add-on finds it.

.DESCRIPTION
    ADR 0030, Decision 2. In order, the script:

      1. checks Windows (64-bit x86, build 19041 or later) and WSL (`wsl --version` 2.4.4 or
         later). If WSL is missing it runs `wsl --install --no-distribution` once, as
         administrator (Windows asks); Windows may then need a restart, after which you run
         this script again. An older WSL is updated with `wsl --update`;
      2. finds the release (the latest GitHub release of janioanselmo/Omphys, or -Version),
         downloads Omphys-<version>.wsl and its SHA-256 list and checks the SHA-256
         (or uses a local file given with -WslFile);
      3. if a distribution "Omphys" exists, asks before replacing it (-Force skips the
         question): files kept INSIDE it are lost, keep models and results on the Windows side;
      4. runs `wsl --install --from-file <file> --name Omphys`, then `omphys --version`
         inside it as a smoke test;
      5. writes %APPDATA%\Omphys\engine.json (`omphys engine-file write --mode wsl`);
      6. prints the next step: the FreeCAD add-on from the Addon Manager.

    Running it again updates Omphys. Administrator rights are needed only to install WSL.
    No part of it runs FEM jobs.

    Exit codes: 0 done (or dry run); 1 unexpected error; 2 unsupported Windows; 3 WSL missing
    or too old and not installed/updated; 4 WSL installed, restart Windows and run again;
    5 release or download failed; 6 SHA-256 mismatch or no checksum; 7 cancelled; 8 the WSL
    import failed; 9 the smoke test failed; 10 the engine file could not be written;
    11 -Uninstall failed.

.PARAMETER Version
    The Omphys version to install (0.1.0 or v0.1.0). Default: the latest GitHub release.

.PARAMETER WslFile
    A local Omphys-<version>.wsl instead of a download (e.g. from the engine-assets
    artifact of the "Engine image" workflow). Its SHA-256 is checked against
    Omphys-*-SHA256SUMS.txt or <file>.sha256 in the same folder, or against -Sha256.

.PARAMETER Sha256
    The expected SHA-256 of -WslFile, when no checksum file is next to it.

.PARAMETER SkipHashCheck
    Do not check the SHA-256 of -WslFile (testing only; never for a download).

.PARAMETER Force
    Replace (or, with -Uninstall, remove) an existing "Omphys" distribution without asking.

.PARAMETER Uninstall
    Remove the "Omphys" distribution (after asking) and the engine file that points to it.

.PARAMETER InstallLocation
    Folder for the distribution's virtual disk (`wsl --install --location`). Default: WSL's.

.PARAMETER KeepDownload
    Keep the downloaded .wsl in %LOCALAPPDATA%\Omphys\downloads after installing.

.PARAMETER WhatIf
    Dry run: check and resolve, print what would be done, change nothing.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1

.EXAMPLE
    .\Install-Omphys.ps1 -WslFile .\engine-assets\Omphys-dev-1a2b3c4.wsl -WhatIf

.EXAMPLE
    .\Install-Omphys.ps1 -Uninstall

.NOTES
    Omphys, BSD-3-Clause. Works on Windows PowerShell 5.1 and PowerShell 7.
    Docs: https://janioanselmo.github.io/Omphys/how-to/use-on-windows.html
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Version = '',
    [string]$WslFile = '',
    [string]$Sha256 = '',
    [switch]$SkipHashCheck,
    [switch]$Force,
    [switch]$Uninstall,
    [string]$InstallLocation = '',
    [switch]$KeepDownload
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# ---- Constants -------------------------------------------------------------------------------

$script:Repository = 'janioanselmo/Omphys'
$script:DistributionName = 'Omphys'
$script:MinimumWslVersion = [version]'2.4.4'   # first with `wsl --install --from-file`
$script:MinimumWindowsBuild = 19041              # Windows 10 2004; Windows 11 is 22000+
$script:AddonHelp = 'https://janioanselmo.github.io/Omphys/how-to/use-omphys-in-freecad.html'

$script:Exit = @{
    Ok             = 0
    Error          = 1
    Unsupported    = 2
    WslMissing     = 3
    RestartNeeded  = 4
    Download       = 5
    Checksum       = 6
    Cancelled      = 7
    ImportFailed   = 8
    SmokeFailed    = 9
    EngineFile     = 10
    UninstallError = 11
}

# ---- Messages --------------------------------------------------------------------------------

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Info([string]$Text) { Write-Host "    $Text" }
function Write-Warn([string]$Text) { Write-Host "WARNING: $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "ERROR: $Text" -ForegroundColor Red }

# ---- Pure helpers (tested in tests/Test-InstallOmphys.ps1) -----------------------------------

function ConvertTo-OmphysVersion {
    <# '0.1.0', 'v0.1.0', ' v1.2.3rc1 ' -> '0.1.0', '1.2.3rc1'; anything else throws. #>
    param([string]$Text)
    $value = $Text.Trim()
    if ($value -match '^[vV]?(\d+\.\d+\.\d+(?:[-.+]?[0-9A-Za-z][0-9A-Za-z.+-]*)?)$') {
        return $Matches[1]
    }
    throw "not an Omphys version: '$Text' (expected X.Y.Z, e.g. 0.1.0)"
}

function Get-WslVersionFromText {
    <# The WSL version from `wsl --version` output (localized; the first X.Y.Z[.W] wins). #>
    param([string[]]$Lines)
    foreach ($line in $Lines) {
        if ($null -eq $line) { continue }
        $clean = $line -replace "`0", ''
        if ($clean -match '(\d+\.\d+\.\d+(?:\.\d+)?)') { return [version]$Matches[1] }
    }
    return $null
}

function Test-WslVersionSupported {
    param([version]$Found)
    return ($null -ne $Found) -and ($Found -ge $script:MinimumWslVersion)
}

function ConvertTo-WslPath {
    <#
    A Windows path as WSL sees it under /mnt (the Omphys distribution's automount root):
    'C:\Users\Ana Lima\AppData\Roaming' -> '/mnt/c/Users/Ana Lima/AppData/Roaming'.
    Returns $null for a path without a drive letter (UNC, network profile).
    #>
    param([string]$Path)
    $value = $Path -replace '^\\\\\?\\', ''
    if ($value -match '^([A-Za-z]):(?:[\\/](.*))?$') {
        $drive = $Matches[1].ToLowerInvariant()
        $rest = ''
        if ($Matches.Count -gt 2 -and $null -ne $Matches[2]) { $rest = $Matches[2] }
        $rest = ($rest -replace '\\', '/').TrimEnd('/')
        if ($rest -eq '') { return "/mnt/$drive" }
        return "/mnt/$drive/$rest"
    }
    return $null
}

function Get-ExpectedHash {
    <#
    The SHA-256 for $FileName from a checksum text: `sha256sum` lines ("<hex>  <name>" or
    "<hex> *<name>"), or a lone hash (a <file>.sha256). Returns lower-case hex or $null.
    #>
    param([string]$Text, [string]$FileName)
    $lines = @($Text -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne '' })
    foreach ($line in $lines) {
        if ($line -match '^([0-9A-Fa-f]{64})\s+\*?(.+)$') {
            $name = Split-Path -Leaf ($Matches[2].Trim())
            if ($name -ieq $FileName) { return $Matches[1].ToLowerInvariant() }
        }
    }
    if ($lines.Count -eq 1 -and $lines[0] -match '^([0-9A-Fa-f]{64})$') {
        return $Matches[1].ToLowerInvariant()
    }
    return $null
}

function Get-DistributionNames {
    <# Names from `wsl --list --quiet` (UTF-16 NULs and blank lines removed). #>
    param([string[]]$Lines)
    $names = @()
    foreach ($line in $Lines) {
        if ($null -eq $line) { continue }
        $clean = ($line -replace "`0", '').Trim()
        if ($clean -ne '') { $names += $clean }
    }
    return , $names
}

function Select-ReleaseAssets {
    <#
    From a GitHub release (tag_name, assets[name, browser_download_url]): the .wsl and its
    checksum file (Omphys-<v>-SHA256SUMS.txt, else Omphys-<v>.wsl.sha256). Throws if absent.
    #>
    param($Release)
    $resolved = ConvertTo-OmphysVersion ([string]$Release.tag_name)
    $wslName = "Omphys-$resolved.wsl"
    $assets = @($Release.assets)
    $wsl = $assets | Where-Object { $_.name -eq $wslName } | Select-Object -First 1
    if ($null -eq $wsl) {
        throw ("release $($Release.tag_name) has no $wslName (the WSL distribution is attached a " +
        'few minutes after the release is created; try again later or choose -Version)')
    }
    $sums = $assets | Where-Object {
        $_.name -eq "Omphys-$resolved-SHA256SUMS.txt" -or $_.name -eq "$wslName.sha256"
    } | Select-Object -First 1
    if ($null -eq $sums) { throw "release $($Release.tag_name) has no SHA-256 file for $wslName" }
    return [pscustomobject]@{
        Version     = $resolved
        WslName     = $wslName
        WslUrl      = [string]$wsl.browser_download_url
        WslSize     = $wsl.size
        ChecksumUrl = [string]$sums.browser_download_url
        ChecksumName = [string]$sums.name
    }
}

# ---- Effects (one function each, so that tests can replace them) ------------------------------

function Invoke-Wsl {
    <#
    Run wsl.exe; returns ExitCode and Output (text lines). WSL_UTF8=1 and a UTF-8 console so
    that its output is not UTF-16; -Show also prints the lines as they come.
    #>
    param([string[]]$Arguments, [switch]$Show)
    $savedPreference = $ErrorActionPreference
    $savedUtf8 = $env:WSL_UTF8
    $savedEncoding = $null
    $ErrorActionPreference = 'Continue'   # stderr of a native program is not an exception
    $env:WSL_UTF8 = '1'
    try { $savedEncoding = [Console]::OutputEncoding; [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { $savedEncoding = $null }
    $lines = New-Object System.Collections.Generic.List[string]
    try {
        & wsl.exe @Arguments 2>&1 | ForEach-Object {
            $text = ([string]$_) -replace "`0", ''
            $lines.Add($text)
            if ($Show) { Write-Host "    $text" }
        }
        $code = $LASTEXITCODE
    }
    catch {
        $lines.Add($_.Exception.Message)
        $code = -1
    }
    finally {
        $ErrorActionPreference = $savedPreference
        $env:WSL_UTF8 = $savedUtf8
        if ($null -ne $savedEncoding) { try { [Console]::OutputEncoding = $savedEncoding } catch { } }
    }
    if ($null -eq $code) { $code = -1 }
    return [pscustomobject]@{ ExitCode = [int]$code; Output = $lines.ToArray() }
}

function Test-WslCommand {
    return $null -ne (Get-Command wsl.exe -ErrorAction SilentlyContinue)
}

function Invoke-ElevatedWsl {
    <# Run wsl.exe as administrator (Windows shows its consent prompt); returns the exit code. #>
    param([string[]]$Arguments)
    $process = Start-Process -FilePath 'wsl.exe' -ArgumentList $Arguments -Verb RunAs -Wait -PassThru
    return [int]$process.ExitCode
}

function Get-WindowsInfo {
    $architecture = $env:PROCESSOR_ARCHITEW6432
    if (-not $architecture) { $architecture = $env:PROCESSOR_ARCHITECTURE }
    return [pscustomobject]@{
        Build        = [Environment]::OSVersion.Version.Build
        Architecture = $architecture
    }
}

function Get-GitHubRelease {
    param([string]$Tag)
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $base = "https://api.github.com/repos/$script:Repository/releases"
    if ($Tag) { $uri = "$base/tags/$Tag" } else { $uri = "$base/latest" }
    $headers = @{ 'User-Agent' = 'Omphys-installer'; 'Accept' = 'application/vnd.github+json' }
    return Invoke-RestMethod -Uri $uri -Headers $headers -UseBasicParsing
}

function Save-RemoteFile {
    <# Download to $Path (through $Path.partial); curl.exe shows progress, else Invoke-WebRequest. #>
    param([string]$Uri, [string]$Path)
    $partial = "$Path.partial"
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force }
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($null -ne $curl) {
        & $curl.Source --fail --location --retry 3 --output $partial $Uri
        if ($LASTEXITCODE -ne 0) { throw "download failed (curl exit code $LASTEXITCODE): $Uri" }
    }
    else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $savedProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'   # the progress bar makes 5.1 downloads crawl
        try { Invoke-WebRequest -Uri $Uri -OutFile $partial -UseBasicParsing }
        finally { $ProgressPreference = $savedProgress }
    }
    Move-Item -LiteralPath $partial -Destination $Path -Force
}

function Get-FileSha256 {
    param([string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Read-YesNo {
    <# Ask a yes/no question; anything but y/yes is no. Without a console, no. #>
    param([string]$Question)
    try { $answer = Read-Host "$Question [y/N]" }
    catch { Write-Warn 'cannot ask in a non-interactive session; use -Force to answer yes.'; return $false }
    return ([string]$answer).Trim() -match '^(y|yes)$'
}

function Get-EngineFilePath {
    return Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'Omphys\engine.json'
}

function Test-DryRun { return [bool]$WhatIfPreference }

# ---- Steps -----------------------------------------------------------------------------------

function Test-Windows {
    $info = Get-WindowsInfo
    if ($info.Architecture -ne 'AMD64') {
        Write-Fail "this Windows is $($info.Architecture); the Omphys distribution is built for x86-64 (AMD64) only."
        return $false
    }
    if ($info.Build -lt $script:MinimumWindowsBuild) {
        Write-Fail ("Windows build $($info.Build) is too old for WSL 2; Omphys needs Windows 10 " +
            "build $script:MinimumWindowsBuild or later (Windows 11 recommended). Update Windows first.")
        return $false
    }
    Write-Info "Windows build $($info.Build), $($info.Architecture): ok"
    return $true
}

function Get-InstalledWslVersion {
    if (-not (Test-WslCommand)) { return $null }
    $result = Invoke-Wsl -Arguments @('--version')
    if ($result.ExitCode -ne 0) { return $null }   # missing, or the old inbox WSL without --version
    return Get-WslVersionFromText $result.Output
}

function Assert-Wsl {
    <# Make sure WSL >= 2.4.4 is there; returns an exit code (Ok to go on). #>
    $found = Get-InstalledWslVersion
    if (Test-WslVersionSupported $found) {
        Write-Info "WSL ${found}: ok"
        return $script:Exit.Ok
    }
    if ($null -ne $found) {
        Write-Info "WSL $found is older than $script:MinimumWslVersion; updating it (wsl --update)."
        if (Test-DryRun) { Write-Info 'What if: wsl --update'; return $script:Exit.Ok }
        $null = Invoke-Wsl -Arguments @('--update') -Show
        $found = Get-InstalledWslVersion
        if (Test-WslVersionSupported $found) { Write-Info "WSL ${found}: ok"; return $script:Exit.Ok }
        Write-Fail ("WSL is still older than $script:MinimumWslVersion. Run 'wsl --update' in a " +
            'terminal as administrator (or update "Windows Subsystem for Linux" in the Microsoft Store), then run this script again.')
        return $script:Exit.WslMissing
    }
    Write-Info 'WSL is not installed (or too old to report its version).'
    Write-Info 'Installing it needs administrator rights once: Windows will ask for permission.'
    if (Test-DryRun) { Write-Info 'What if: wsl --install --no-distribution (as administrator)'; return $script:Exit.Ok }
    if (-not (Test-WslCommand)) {
        Write-Fail ('wsl.exe is not on this system. Install "Windows Subsystem for Linux" from the ' +
            'Microsoft Store (or turn on the Windows feature), restart, then run this script again.')
        return $script:Exit.WslMissing
    }
    try { $code = Invoke-ElevatedWsl -Arguments @('--install', '--no-distribution') }
    catch {
        Write-Fail "WSL was not installed: $($_.Exception.Message)"
        return $script:Exit.WslMissing
    }
    $found = Get-InstalledWslVersion
    $status = $null
    if (Test-WslVersionSupported $found) { $status = Invoke-Wsl -Arguments @('--status') }
    if ($code -eq 0 -and $null -ne $status -and $status.ExitCode -eq 0) {
        Write-Info "WSL $found installed: ok"
        return $script:Exit.Ok
    }
    Write-Host ''
    Write-Warn ('WSL has been installed (exit code ' + $code + '), but Windows must be restarted before it can be used.')
    Write-Info 'Restart Windows, then run this script again with the same options: it continues from here.'
    return $script:Exit.RestartNeeded
}

function Resolve-WslSource {
    <#
    Where the .wsl comes from: -WslFile (checked here) or a release (downloaded here).
    Returns @{ Code; Path; Version; Downloaded }.
    #>
    param([string]$RequestedVersion, [string]$LocalFile, [string]$ExpectedHash, [bool]$NoHashCheck,
        [string]$DownloadFolder)
    if ($LocalFile) {
        if (-not (Test-Path -LiteralPath $LocalFile -PathType Leaf)) {
            Write-Fail "no such file: $LocalFile"
            return @{ Code = $script:Exit.Download }
        }
        $full = (Resolve-Path -LiteralPath $LocalFile).ProviderPath
        $name = Split-Path -Leaf $full
        $localVersion = ''
        if ($name -match '^Omphys-(.+)\.wsl$') { $localVersion = $Matches[1] }
        $expected = ''
        if ($ExpectedHash) { $expected = $ExpectedHash.Trim().ToLowerInvariant() }
        else {
            $folder = Split-Path -Parent $full
            $candidates = @(Get-ChildItem -LiteralPath $folder -File | Where-Object {
                    $_.Name -eq "$name.sha256" -or $_.Name -like 'Omphys-*SHA256SUMS.txt'
                })
            foreach ($candidate in $candidates) {
                $found = Get-ExpectedHash (Get-Content -LiteralPath $candidate.FullName -Raw) $name
                if ($found) { $expected = $found; Write-Info "SHA-256 from $($candidate.Name)"; break }
            }
        }
        if (-not $expected) {
            if ($NoHashCheck) {
                Write-Warn "not checking the SHA-256 of $name (-SkipHashCheck)."
                return @{ Code = $script:Exit.Ok; Path = $full; Version = $localVersion; Downloaded = $false }
            }
            Write-Fail ("no SHA-256 for ${name}: put Omphys-<version>-SHA256SUMS.txt next to it, " +
                'give -Sha256 <hex>, or (testing only) -SkipHashCheck.')
            return @{ Code = $script:Exit.Checksum }
        }
        if (-not (Test-Checksum -Path $full -Expected $expected)) { return @{ Code = $script:Exit.Checksum } }
        return @{ Code = $script:Exit.Ok; Path = $full; Version = $localVersion; Downloaded = $false }
    }

    $tag = ''
    if ($RequestedVersion) {
        try { $tag = 'v' + (ConvertTo-OmphysVersion $RequestedVersion) }
        catch { Write-Fail $_.Exception.Message; return @{ Code = $script:Exit.Error } }
    }
    try {
        $release = Get-GitHubRelease -Tag $tag
        $assets = Select-ReleaseAssets $release
    }
    catch {
        $what = 'the latest release'
        if ($tag) { $what = "release $tag" }
        Write-Fail "cannot find $what of $script:Repository on GitHub: $($_.Exception.Message)"
        return @{ Code = $script:Exit.Download }
    }
    $sizeText = ''
    if ($assets.WslSize) { $sizeText = ' ({0:N0} MB)' -f ($assets.WslSize / 1MB) }
    Write-Info "Release $($release.tag_name): $($assets.WslName)$sizeText"
    $target = Join-Path $DownloadFolder $assets.WslName
    if (Test-DryRun) {
        Write-Info "What if: download $($assets.WslUrl) to $target and check its SHA-256"
        return @{ Code = $script:Exit.Ok; Path = $target; Version = $assets.Version; Downloaded = $true }
    }
    try {
        if (-not (Test-Path -LiteralPath $DownloadFolder)) { $null = New-Item -ItemType Directory -Path $DownloadFolder }
        $sumsPath = Join-Path $DownloadFolder $assets.ChecksumName
        Save-RemoteFile -Uri $assets.ChecksumUrl -Path $sumsPath
        $expected = Get-ExpectedHash (Get-Content -LiteralPath $sumsPath -Raw) $assets.WslName
        if (-not $expected) {
            Write-Fail "$($assets.ChecksumName) has no SHA-256 for $($assets.WslName)."
            return @{ Code = $script:Exit.Checksum }
        }
        Write-Step "Downloading $($assets.WslName)"
        Save-RemoteFile -Uri $assets.WslUrl -Path $target
    }
    catch {
        Write-Fail "download failed: $($_.Exception.Message)"
        return @{ Code = $script:Exit.Download }
    }
    if (-not (Test-Checksum -Path $target -Expected $expected)) {
        Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        return @{ Code = $script:Exit.Checksum }
    }
    return @{ Code = $script:Exit.Ok; Path = $target; Version = $assets.Version; Downloaded = $true }
}

function Test-Checksum {
    param([string]$Path, [string]$Expected)
    Write-Info 'Checking SHA-256...'
    $actual = Get-FileSha256 $Path
    if ($actual -ne $Expected.ToLowerInvariant()) {
        Write-Fail ("SHA-256 mismatch for $(Split-Path -Leaf $Path):`n    expected $Expected`n    " +
            "got      $actual`n    The file is damaged or not the published one; nothing was installed.")
        return $false
    }
    Write-Info "SHA-256 ${actual}: ok"
    return $true
}

function Test-DistributionExists {
    $result = Invoke-Wsl -Arguments @('--list', '--quiet')
    if ($result.ExitCode -ne 0) { return $false }   # "no installed distributions" is an error code
    $names = Get-DistributionNames $result.Output
    return @($names | Where-Object { $_ -ieq $script:DistributionName }).Count -gt 0
}

function Confirm-Replace {
    <# Returns $true to go on (absent, -Force or yes), $false if the user said no. #>
    param([bool]$Exists, [bool]$Yes, [string]$Verb)
    if (-not $Exists) { return $true }
    Write-Warn ("a WSL distribution named '$script:DistributionName' exists. $Verb it deletes " +
        'everything stored INSIDE it (its Linux home folder included); files on Windows drives ' +
        '(C:\, D:\, ... seen as /mnt/c, /mnt/d) are not touched.')
    if ($Yes) { Write-Info '-Force: going on without asking.'; return $true }
    if (Test-DryRun) { Write-Info "What if: ask, then $($Verb.ToLowerInvariant()) it"; return $true }
    return Read-YesNo "$Verb the '$script:DistributionName' distribution?"
}

function Write-EngineFile {
    param([string]$EnginePath)
    $linuxPath = ConvertTo-WslPath $EnginePath
    if ($null -eq $linuxPath) {
        $converted = Invoke-Wsl -Arguments @('-d', $script:DistributionName, '--exec', 'wslpath', '-u', $EnginePath)
        if ($converted.ExitCode -eq 0 -and $converted.Output.Count -gt 0) { $linuxPath = $converted.Output[0].Trim() }
    }
    if (-not $linuxPath) {
        Write-Fail "cannot see $EnginePath from WSL (not on a drive letter)."
        return $script:Exit.EngineFile
    }
    $arguments = @('-d', $script:DistributionName, '--exec', 'omphys', 'engine-file', 'write',
        '--mode', 'wsl', '--wsl-distribution', $script:DistributionName,
        '--omphys', 'omphys', '--gmsh', 'gmsh', '--output', $linuxPath)
    if (Test-DryRun) {
        Write-Info "What if: wsl $($arguments -join ' ')"
        return $script:Exit.Ok
    }
    $folder = Split-Path -Parent $EnginePath
    if (-not (Test-Path -LiteralPath $folder)) { $null = New-Item -ItemType Directory -Path $folder }
    $result = Invoke-Wsl -Arguments $arguments -Show
    if ($result.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $EnginePath)) {
        Write-Fail ("the engine file was not written (exit code $($result.ExitCode)). The engine is " +
            'installed; in FreeCAD, set the WSL distribution "Omphys" in the add-on preferences.')
        return $script:Exit.EngineFile
    }
    Write-Info "Engine file: $EnginePath"
    return $script:Exit.Ok
}

function Remove-EngineFile {
    <# Remove the engine file only if it points to the Omphys distribution. #>
    param([string]$EnginePath)
    if (-not (Test-Path -LiteralPath $EnginePath)) { return }
    $points = $false
    try {
        $record = Get-Content -LiteralPath $EnginePath -Raw | ConvertFrom-Json
        $distribution = $null
        if ($record.PSObject.Properties.Name -contains 'wsl_distribution') { $distribution = $record.wsl_distribution }
        $points = ($record.mode -eq 'wsl') -and ($distribution -eq $script:DistributionName)
    }
    catch { $points = $false }
    if (-not $points) {
        Write-Info "Kept $EnginePath (it does not point to the '$script:DistributionName' distribution)."
        return
    }
    if (Test-DryRun) { Write-Info "What if: remove $EnginePath"; return }
    Remove-Item -LiteralPath $EnginePath -Force
    Write-Info "Removed $EnginePath"
}

function Invoke-Uninstall {
    param([bool]$Yes)
    Write-Step "Removing the '$script:DistributionName' WSL distribution"
    $enginePath = Get-EngineFilePath
    if (-not (Test-WslCommand) -or -not (Test-DistributionExists)) {
        Write-Info "No '$script:DistributionName' distribution is installed."
        Remove-EngineFile $enginePath
        return $script:Exit.Ok
    }
    if (-not (Confirm-Replace -Exists $true -Yes $Yes -Verb 'Removing')) {
        Write-Info 'Cancelled; nothing was removed.'
        return $script:Exit.Cancelled
    }
    if (Test-DryRun) {
        Write-Info "What if: wsl --unregister $script:DistributionName"
    }
    else {
        $result = Invoke-Wsl -Arguments @('--unregister', $script:DistributionName) -Show
        if ($result.ExitCode -ne 0) {
            Write-Fail "wsl --unregister $script:DistributionName failed (exit code $($result.ExitCode))."
            return $script:Exit.UninstallError
        }
    }
    Remove-EngineFile $enginePath
    Write-Step 'Omphys removed. The FreeCAD add-on, if installed, is removed from the Addon Manager.'
    return $script:Exit.Ok
}

function Invoke-Install {
    param([string]$RequestedVersion, [string]$LocalFile, [string]$ExpectedHash, [bool]$NoHashCheck,
        [bool]$Yes, [string]$Location, [bool]$Keep)
    if (Test-DryRun) { Write-Step 'Dry run (-WhatIf): nothing will be changed.' }

    Write-Step 'Checking Windows and WSL'
    if (-not (Test-Windows)) { return $script:Exit.Unsupported }
    $code = Assert-Wsl
    if ($code -ne $script:Exit.Ok) { return $code }

    Write-Step 'Getting the Omphys distribution'
    $downloadFolder = Join-Path $env:LOCALAPPDATA 'Omphys\downloads'
    $source = Resolve-WslSource -RequestedVersion $RequestedVersion -LocalFile $LocalFile `
        -ExpectedHash $ExpectedHash -NoHashCheck $NoHashCheck -DownloadFolder $downloadFolder
    if ($source.Code -ne $script:Exit.Ok) { return $source.Code }

    $exists = $false
    if (-not ((Test-DryRun) -and $null -eq (Get-InstalledWslVersion))) { $exists = Test-DistributionExists }
    if (-not (Confirm-Replace -Exists $exists -Yes $Yes -Verb 'Replacing')) {
        Write-Info 'Cancelled; the installed distribution was not changed.'
        return $script:Exit.Cancelled
    }

    Write-Step "Installing the WSL distribution '$script:DistributionName'"
    $install = @('--install', '--from-file', $source.Path, '--name', $script:DistributionName, '--no-launch')
    if ($Location) { $install += @('--location', $Location) }
    if (Test-DryRun) {
        if ($exists) { Write-Info "What if: wsl --unregister $script:DistributionName" }
        Write-Info "What if: wsl $($install -join ' ')"
        Write-Info "What if: wsl -d $script:DistributionName --exec omphys --version"
    }
    else {
        if ($exists) {
            $removed = Invoke-Wsl -Arguments @('--unregister', $script:DistributionName) -Show
            if ($removed.ExitCode -ne 0) {
                Write-Fail "could not remove the old '$script:DistributionName' (exit code $($removed.ExitCode))."
                return $script:Exit.ImportFailed
            }
        }
        $result = Invoke-Wsl -Arguments $install -Show
        if ($result.ExitCode -ne 0) {
            Write-Fail ("wsl --install --from-file failed (exit code $($result.ExitCode)). If WSL was " +
                'installed just now, restart Windows and run this script again; check also that ' +
                'virtualization is enabled in the firmware (BIOS/UEFI).')
            return $script:Exit.ImportFailed
        }
        Write-Step 'Smoke test: omphys --version inside the distribution'
        $smoke = Invoke-Wsl -Arguments @('-d', $script:DistributionName, '--exec', 'omphys', '--version') -Show
        if ($smoke.ExitCode -ne 0) {
            Write-Fail ("'omphys --version' failed inside '$script:DistributionName' (exit code " +
                "$($smoke.ExitCode)). Please report it at https://github.com/$script:Repository/issues.")
            return $script:Exit.SmokeFailed
        }
    }

    Write-Step 'Writing the engine file for the FreeCAD add-on'
    $code = Write-EngineFile (Get-EngineFilePath)
    if ($code -ne $script:Exit.Ok) { return $code }

    if ($source.Downloaded -and -not $Keep -and -not (Test-DryRun)) {
        Remove-Item -LiteralPath $source.Path -Force -ErrorAction SilentlyContinue
    }

    Write-Host ''
    if (Test-DryRun) {
        Write-Step 'Dry run finished: nothing was changed. Run again without -WhatIf to install.'
        return $script:Exit.Ok
    }
    Write-Step 'Omphys is installed.'
    Write-Info 'Next steps:'
    Write-Info '  1. In FreeCAD (26.3 or later): Tools > Addon manager, find "Omphys", install, restart'
    Write-Info '     FreeCAD. The add-on finds this engine by itself (engine file above); in the FEM'
    Write-Info "     workbench, Solve > Check Omphys engine confirms it. Guide: $script:AddonHelp"
    Write-Info "  2. A Linux shell in the engine, if you want one: wsl -d $script:DistributionName"
    Write-Info '     (the first time it asks for a Linux user name; Enter keeps "omphys").'
    Write-Info '  3. Keep models and results on Windows drives (C:\, D:\...): updating Omphys (running'
    Write-Info '     this script again) replaces the distribution and everything inside it.'
    Write-Info '  Remove: Install-Omphys.ps1 -Uninstall'
    return $script:Exit.Ok
}

function Invoke-Main {
    try {
        if ($Uninstall) { return Invoke-Uninstall -Yes ([bool]$Force) }
        return Invoke-Install -RequestedVersion $Version -LocalFile $WslFile -ExpectedHash $Sha256 `
            -NoHashCheck ([bool]$SkipHashCheck) -Yes ([bool]$Force) -Location $InstallLocation `
            -Keep ([bool]$KeepDownload)
    }
    catch {
        Write-Fail $_.Exception.Message
        return $script:Exit.Error
    }
}

# Dot-sourced (tests): define the functions only.
if ($MyInvocation.InvocationName -eq '.') { return }

exit (Invoke-Main)
