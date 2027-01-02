<#
.SYNOPSIS
    Install (or update, or remove) the Omphys engine on Windows: a WSL distribution with the
    version in its name ("Omphys-1.5.0"), plus the engine file through which the desktop
    interface and the FreeCAD add-on find it.

.DESCRIPTION
    ADR 0030, Decision 2, in the order of ADR 0074: the engine in use is not touched until the
    new one has solved a model. In order, the script:

      1. checks Windows (64-bit x86, build 19041 or later) and WSL (`wsl --version` 2.4.4 or
         later). If WSL, or the part of Windows that runs it (Virtual Machine Platform), is
         missing it runs `wsl --install --no-distribution` once, as administrator (Windows
         asks); Windows may then need a restart, after which you run this script again. An older WSL is updated with `wsl --update`;
      2. finds the release (the latest GitHub release of janioanselmo/Omphys, or -Version);
      3. asks once, if older Omphys engines are installed, whether to go on: they are removed at
         the end (-Force skips the question, -KeepOld keeps them);
      4. downloads Omphys-<version>.wsl and its SHA-256 list and checks the SHA-256 (or uses a
         local file given with -WslFile);
      5. installs it beside the old one, as Omphys-<version> (Omphys-<version>-2 if that name is
         taken), and tries it: `omphys --version` and a small model. If anything fails up to
         here, the new one is removed, and the old one and the engine file are as they were;
      6. replaces %APPDATA%\Omphys\engine.json, in one operation: the new engine is in use;
      7. removes the older ones. The files you keep inside them (home folders first, without
         caches) are copied before to Documents\Omphys\from-<version> and compared. An engine
         stays if it is in use or if a copy fails, and the script says so (exit code 12).

    Only distributions that are ours are ever removed: "Omphys", the name up to 1.4.0, if it
    holds an Omphys engine, and those that this script recorded as it installed them, in
    %LOCALAPPDATA%\Omphys\engines. What an interrupted run leaves is removed by the next one.

    Running it again updates Omphys. For the version already in use it asks whether to install it
    again. Administrator rights are needed only to install WSL.

    Exit codes: 0 done (or dry run); 1 unexpected error; 2 unsupported Windows; 3 WSL missing
    or too old and not installed/updated; 4 WSL installed, restart Windows and run again;
    5 release or download failed; 6 SHA-256 mismatch or no checksum; 7 cancelled; 8 the WSL
    import failed; 9 the new engine failed its trial; 10 the engine file could not be written;
    11 -Uninstall left an engine that it should have removed; 12 the new engine is in use (or,
    with -RemoveOld, the current one stays so), but an older one could not be removed.
    After 5 to 10 the engine that was in use still is, with its engine file.

.PARAMETER Version
    The Omphys version to install (0.1.0 or v0.1.0). Default: the latest GitHub release. With
    -WslFile, the version it holds, if its name does not say; with -Uninstall, the one to remove.

.PARAMETER WslFile
    A local Omphys-<version>.wsl instead of a download (e.g. from the engine-assets
    artifact of the "Engine image" workflow). Its SHA-256 is checked against
    Omphys-*-SHA256SUMS.txt or <file>.sha256 in the same folder, or against -Sha256.

.PARAMETER Sha256
    The expected SHA-256 of -WslFile, when no checksum file is next to it.

.PARAMETER SkipHashCheck
    Do not check the SHA-256 of -WslFile (testing only; never for a download).

.PARAMETER Force
    Answer yes to every question: install again, and remove the older engines.

.PARAMETER KeepOld
    Install the new engine and use it, and keep the older ones.

.PARAMETER EngineFile
    Install the new engine and try it, but leave the one in use as it is: the engine file of the
    new one is written here, and not to %APPDATA%\Omphys. The older ones stay. For the update from
    the interface, which puts that file in its place once the new interface has opened too.

.PARAMETER RemoveOld
    Install nothing: remove the Omphys engines that are not the one in use (after asking).

.PARAMETER PrepareWsl
    Only step 1: check Windows and WSL, and install or update WSL if needed. For the interface,
    which asks for the permission of Windows before the long download, and not after it.

.PARAMETER Uninstall
    Remove every Omphys engine, or the one of -Version (after asking), copying your files as
    above, and the engine file that points to it. If -Version is the one in use, the newest
    final version that stays is used from then on.

.PARAMETER InstallLocation
    Folder for the virtual disks (`wsl --install --location`); each engine gets a folder with its
    name in it. Default: WSL's.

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
    [switch]$KeepOld,
    [string]$EngineFile = '',
    [switch]$RemoveOld,
    [switch]$PrepareWsl,
    [switch]$Uninstall,
    [string]$InstallLocation = '',
    [switch]$KeepDownload
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# ---- Constants -------------------------------------------------------------------------------

$script:Repository = 'janioanselmo/Omphys'
$script:OldName = 'Omphys'                        # of the distribution, up to 1.4.0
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
    OldKept        = 12
}

# What runs inside a distribution: the same text as gui/src/omphys_gui/update/engine_files.sh,
# where it is explained and changed; a test compares the two.
$script:LookInside = @'
# Omphys: a look inside the WSL distribution of an engine, as root, before it is removed.
# Install-Omphys.ps1 has a copy of this text (it is one file, downloaded alone); a test compares
# the two. POSIX sh, on standard input, after the values of:
#   action  about: is it our engine, and which version;
#           trial: solve a small model;
#           busy: what is running in it, besides this;
#           files: the files that did not come with it;
#           copy: the same files, copied to $target and compared;
#   target  the folder of the copies, which must exist (made from the Windows side);
#   root    empty; the tests give the folder that stands for /.
# It answers with key=value lines, the last one done=1.
#
# The files of the user: all of the home folders and of any folder at the root that is not of the
# system, and what is newer than the engine in /opt and /usr/local. Left out: caches, the files a
# new home folder has, /tmp, /var, /etc, and other disks, which removing the engine does not touch.
set -u
LC_ALL=C
mark=$root/usr/share/omphys/licences.md
export LC_ALL action target root mark

each='
for file do
    name=${file##*/}
    case $name in
        .bashrc | .profile | .bash_logout)
            cmp -s "$file" "$root/etc/skel/$name" && continue
            case $file in "$root"/root/*) [ "$file" -nt "$mark" ] || continue ;; esac ;;
    esac
    size=$(stat -c %s "$file") || { echo "E $file"; continue; }
    if [ "$action" = copy ]; then
        copy=$target/${file#"$root"/}
        mkdir -p "${copy%/*}" || { echo "E $file"; continue; }
        # Two names that differ only in the case are one name on Windows.
        first=$copy
        n=2
        while [ -e "$copy" ]; do copy=$first~$n; n=$((n + 1)); done
        cp --preserve=timestamps "$file" "$copy" && cmp -s "$file" "$copy" ||
            { echo "E $file"; continue; }
    fi
    echo "F $size $file"
done'

look() { # look <place> [<condition>...]: the files of the user in a place
    place=$1
    shift
    find "$place" -xdev \( -name .cache -o -name __pycache__ -o -name .fltk \
        -o -path '*/.config/fltk.org' -o -path '*/.config/matplotlib' \
        -o -path "$root/opt/omphys/var/cache" \) -prune \
        -o -type f "$@" -exec sh -c "$each" sh {} + || echo "E $place"
}

all_files() {
    disk=$(stat -c %d "$root/") || echo "E /"
    for place in "$root"/* "$root"/.[!.]* "$root"/opt/*; do
        [ -e "$place" ] && [ ! -L "$place" ] || continue
        case ${place#"$root"/} in
            bin | boot | dev | etc | init | lib | lib32 | lib64 | libx32 | lost+found) continue ;;
            opt | opt/omphys | proc | run | sbin | sys | tmp | usr | var | .dockerenv) continue ;;
        esac
        [ "$(stat -c %d "$place")" = "$disk" ] || continue
        look "$place"
    done
    look "$root/opt/omphys" -newer "$mark"
    look "$root/usr/local" -newer "$mark"
}

case $action in
    about)
        if grep -q '^defaultName *= *Omphys *$' "$root/etc/wsl-distribution.conf" &&
            [ -x "$root/opt/omphys/bin/omphys" ]; then
            echo ours=1
        fi
        echo "version=$(cat "$root/usr/share/omphys/version")"
        ;;
    trial)
        folder=$(mktemp -d) && cd "$folder" || exit 1
        cat > model.yaml <<'END'
schema_version: 1
name: trial
geometry:
  space: 3d
  regions: [wall]
  boundaries: [hot, cold]
  source: {primitive: box, size: [1 cm, 1 cm, 1 cm], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 5 mm}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {value: 15 W/(m*K), reference: made_up}
    references: {made_up: {citation: A round number for a trial of the program}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
      - {type: temperature, boundaries: cold, temperature: 20 degC}
studies:
  steady: {steps: [{type: stationary}]}
END
        if timeout 900 omphys run model.yaml -o results && [ -s results/manifest.json ]; then
            echo solved=1
        fi
        cd / && rm -rf "$folder"
        ;;
    busy)
        for process in "$root"/proc/[0-9]*; do
            program=$(readlink "$process/exe" 2>/dev/null) || continue
            [ "$program" != /init ] || continue # of WSL itself
            parent=$(sed -n 's/^PPid:[[:space:]]*//p' "$process/status" 2>/dev/null)
            case ${process##*/} in "$$" | "$PPID") continue ;; esac
            case $parent in "$$" | "$PPID") continue ;; esac
            echo "busy=$(tr '\0' ' ' 2>/dev/null < "$process/cmdline" | cut -c 1-100)"
        done
        ;;
    files | copy)
        if [ "$action" = copy ] && [ ! -d "$target" ]; then
            echo "error=no folder $target"
            exit 1
        fi
        all_files | awk '
            /^E / { errors++; if (errors <= 10) print "error=" substr($0, 3) }
            /^F / {
                files++; bytes += $2
                if (files <= 10) { sub(/^F [0-9]+ /, ""); print "file=" $0 }
            }
            END { printf "files=%d\nbytes=%.0f\nerrors=%d\n", files, bytes, errors }'
        ;;
    *) exit 1 ;;
esac
echo done=1
'@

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

function Get-DistributionName {
    <# The name for a new engine: Omphys-<version>, or Omphys-<version>-2... if it is taken. #>
    param([string]$EngineVersion, [string[]]$Taken)
    $name = "Omphys-$EngineVersion"
    if ($name -notmatch '^[A-Za-z0-9._-]+$') { throw "WSL takes no distribution named '$name'" }
    $free = $name
    for ($i = 2; $Taken -contains $free; $i++) { $free = "$name-$i" }
    return $free
}

function ConvertFrom-Answer {
    <# The key=value lines of the script that runs inside a distribution: key -> list of values. #>
    param([string[]]$Lines)
    $answer = @{}
    foreach ($line in $Lines) {
        if ([string]$line -match '^([a-z]+)=(.*?)\s*$') {
            if (-not $answer.ContainsKey($Matches[1])) { $answer[$Matches[1]] = @() }
            $answer[$Matches[1]] += $Matches[2]
        }
    }
    return $answer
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

function Test-VirtualMachinePlatform {
    <#
    Whether Windows can start the virtual machine of WSL 2. WSL can be there without this part of
    Windows, or be waiting for the restart that brings it; `wsl --version` and `--status` end well
    all the same. WSL itself looks for this service.
    #>
    return $null -ne (Get-Service -Name vmcompute -ErrorAction SilentlyContinue)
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

function Get-RecordFolder { return Join-Path $env:LOCALAPPDATA 'Omphys\engines' }

function Get-DocumentsFolder { return [Environment]::GetFolderPath('MyDocuments') }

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
    $platform = Test-VirtualMachinePlatform
    if ((Test-WslVersionSupported $found) -and $platform) {
        Write-Info "WSL ${found}: ok"
        return $script:Exit.Ok
    }
    if ($null -ne $found -and -not (Test-WslVersionSupported $found)) {
        Write-Info "WSL $found is older than $script:MinimumWslVersion; updating it (wsl --update)."
        if (Test-DryRun) { Write-Info 'What if: wsl --update'; return $script:Exit.Ok }
        $null = Invoke-Wsl -Arguments @('--update') -Show
        $found = Get-InstalledWslVersion
        if (-not (Test-WslVersionSupported $found)) {
            Write-Fail ("WSL is still older than $script:MinimumWslVersion. Run 'wsl --update' in a " +
                'terminal as administrator (or update "Windows Subsystem for Linux" in the Microsoft Store), then run this script again.')
            return $script:Exit.WslMissing
        }
        if ($platform) { Write-Info "WSL ${found}: ok"; return $script:Exit.Ok }
    }
    if ($null -ne $found) { Write-Info "WSL $found is installed, but the Virtual Machine Platform of Windows is off." }
    else { Write-Info 'WSL is not installed (or too old to report its version).' }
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
    if ($code -eq 0 -and $null -ne $status -and $status.ExitCode -eq 0 -and (Test-VirtualMachinePlatform)) {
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
    Where the .wsl comes from: -WslFile (checked here) or a release (found here, downloaded by
    Save-WslSource). Returns @{ Code; Path; Version; Assets }; Assets only for a release.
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
        if ($RequestedVersion) { $localVersion = $RequestedVersion.Trim() -replace '^[vV]', '' }
        elseif ($name -match '^Omphys-(.+)\.wsl$') { $localVersion = $Matches[1] }
        if ($localVersion -notmatch '^[0-9A-Za-z][0-9A-Za-z._-]*$') {
            Write-Fail "cannot tell the version of $name from its name; give it with -Version."
            return @{ Code = $script:Exit.Error }
        }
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
                return @{ Code = $script:Exit.Ok; Path = $full; Version = $localVersion; Assets = $null }
            }
            Write-Fail ("no SHA-256 for ${name}: put Omphys-<version>-SHA256SUMS.txt next to it, " +
                'give -Sha256 <hex>, or (testing only) -SkipHashCheck.')
            return @{ Code = $script:Exit.Checksum }
        }
        if (-not (Test-Checksum -Path $full -Expected $expected)) { return @{ Code = $script:Exit.Checksum } }
        return @{ Code = $script:Exit.Ok; Path = $full; Version = $localVersion; Assets = $null }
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
    return @{ Code = $script:Exit.Ok; Path = $target; Version = $assets.Version; Assets = $assets }
}

function Save-WslSource {
    <# Download the .wsl of a release and check it; returns an exit code. #>
    param($Source)
    if ($null -eq $Source.Assets) { return $script:Exit.Ok }
    $assets = $Source.Assets
    $target = $Source.Path
    if (Test-DryRun) {
        Write-Info "What if: download $($assets.WslUrl) to $target and check its SHA-256"
        return $script:Exit.Ok
    }
    try {
        $folder = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $folder)) { $null = New-Item -ItemType Directory -Path $folder }
        $sumsPath = Join-Path $folder $assets.ChecksumName
        Save-RemoteFile -Uri $assets.ChecksumUrl -Path $sumsPath
        $expected = Get-ExpectedHash (Get-Content -LiteralPath $sumsPath -Raw) $assets.WslName
        if (-not $expected) {
            Write-Fail "$($assets.ChecksumName) has no SHA-256 for $($assets.WslName)."
            return $script:Exit.Checksum
        }
        Write-Step "Downloading $($assets.WslName)"
        Save-RemoteFile -Uri $assets.WslUrl -Path $target
    }
    catch {
        Write-Fail "download failed: $($_.Exception.Message)"
        return $script:Exit.Download
    }
    if (-not (Test-Checksum -Path $target -Expected $expected)) {
        Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
        return $script:Exit.Checksum
    }
    return $script:Exit.Ok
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

# ---- Engines that are installed --------------------------------------------------------------

function Get-Distributions {
    <#
    The names of the WSL distributions of this user. An error if WSL cannot tell: to take that for
    "none" would lose the record of an engine that is there. wsl.exe ends with an error code also
    when there are none, and says why in the language of Windows, so then the registry decides.
    #>
    $said = 'wsl.exe was not found'
    if (Test-WslCommand) {
        $result = Invoke-Wsl -Arguments @('--list', '--quiet')
        if ($result.ExitCode -eq 0) { return , (Get-DistributionNames $result.Output) }
        $said = "wsl --list failed (exit code $($result.ExitCode))"
    }
    if (Test-RegisteredDistribution) { throw "$said, but there are WSL distributions: cannot tell which." }
    return , @()
}

function Test-RegisteredDistribution {
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
    if (-not (Test-Path -LiteralPath $key)) { return $false }
    return @(Get-ChildItem -LiteralPath $key | Where-Object { $_.GetValue('DistributionName') }).Count -gt 0
}

function Invoke-Inside {
    <#
    Run the script of $script:LookInside in a distribution; returns its answer (key -> values).
    The answer has 'done' only if the script got to its end. In base64, no program on the way
    (PowerShell 5.1, wsl.exe) meets a quote, an accent or a line end.
    #>
    param([string]$Name, [string]$Action, [string]$Target = '', [switch]$AsUser)
    $utf8 = New-Object Text.UTF8Encoding $false
    $folder = [Convert]::ToBase64String($utf8.GetBytes($Target))
    $text = "root=`naction=$Action`ntarget=`$(echo $folder | base64 -d)`n$script:LookInside`n" -replace "`r", ''
    $code = [Convert]::ToBase64String($utf8.GetBytes($text))
    $arguments = @('-d', $Name)
    if (-not $AsUser) { $arguments += @('-u', 'root') }
    $arguments += @('--exec', '/bin/sh', '-c', "echo $code | base64 -d | /bin/sh -s")
    return ConvertFrom-Answer (Invoke-Wsl -Arguments $arguments).Output
}

function Write-EngineRecord {
    <# Record that this script made a distribution: 'installing', or 'ready' once it was tried. #>
    param([string]$Name, [string]$EngineVersion, [string]$State)
    $folder = Get-RecordFolder
    if (-not (Test-Path -LiteralPath $folder)) { $null = New-Item -ItemType Directory -Path $folder }
    $text = ConvertTo-Json ([ordered]@{ distribution = $Name; version = $EngineVersion; state = $State })
    Write-WholeFile -Path (Join-Path $folder "$Name.json") -Text $text
}

function Write-WholeFile {
    <# Write or replace a file in one operation: a reader sees the old text or the new one. #>
    param([string]$Path, [string]$Text)
    $new = "$Path.new"
    [IO.File]::WriteAllText($new, $Text, (New-Object Text.UTF8Encoding $false))
    for ($try = 1; ; $try++) {
        try {
            if ([IO.File]::Exists($Path)) { [IO.File]::Replace($new, $Path, [NullString]::Value) }
            else { [IO.File]::Move($new, $Path) }
            return
        }
        catch {
            # Another program is reading it, for a moment.
            if ($try -ge 5) { Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue; throw }
            Start-Sleep -Milliseconds 300
        }
    }
}

function Read-JsonFile {
    <# The object in a JSON file, or $null if there is none or it cannot be read. #>
    param([string]$Path)
    try { return [IO.File]::ReadAllText($Path) | ConvertFrom-Json } catch { return $null }
}

function Get-Value {
    param($Record, [string]$Key)
    if ($null -ne $Record -and $Record.PSObject.Properties.Name -contains $Key) { return [string]$Record.$Key }
    return ''
}

function Remove-EngineRecord {
    param([string]$Name)
    Remove-Item -LiteralPath (Join-Path (Get-RecordFolder) "$Name.json") -Force -ErrorAction SilentlyContinue
}

function Get-CurrentDistribution {
    <# The distribution the engine file points to, or ''. #>
    $record = Read-JsonFile (Get-EngineFilePath)
    if ((Get-Value $record 'mode') -ne 'wsl') { return '' }
    return Get-Value $record 'wsl_distribution'
}

function Get-Engines {
    <#
    The distributions named Omphys or Omphys-*: Name, Version and State, which is 'ready',
    'installing' (an interrupted run left it) or 'foreign': this script did not make it, and does
    not touch it. A distribution with a version in its name is ours if it has our record. The
    "Omphys" of the versions up to 1.4.0 has none: it is ours if it holds our engine.
    #>
    param([string[]]$Distributions)
    $current = Get-CurrentDistribution
    $engines = @()
    foreach ($name in @($Distributions | Where-Object { $_ -match '^Omphys($|-)' })) {
        $record = Read-JsonFile (Join-Path (Get-RecordFolder) "$name.json")
        $state = Get-Value $record 'state'
        $found = Get-Value $record 'version'
        if ($state -notin @('ready', 'installing') -or -not $found) {
            $state = 'foreign'
            $found = ''
            if ($name -ieq $script:OldName) {
                if (Test-DryRun) { $state = 'ready'; $found = 'unknown' }   # looking would start it
                else {
                    $answer = Invoke-Inside -Name $name -Action 'about'
                    if ($answer['ours'] -and $answer['version'] -and "$($answer['version'][0])") {
                        $state = 'ready'
                        $found = [string]$answer['version'][0] -replace '[^0-9A-Za-z._-]', '_'
                    }
                }
            }
        }
        if ($state -eq 'foreign') {
            Write-Info "Leaving the distribution '$name' alone: this script did not install it, or cannot tell."
        }
        if ($state -eq 'installing' -and $name -eq $current) { $state = 'ready' }   # someone uses it
        $engines += [pscustomobject]@{ Name = $name; Version = $found; State = $state }
    }
    return , $engines
}

function Get-EngineText {
    param($Engine)
    if ($Engine.Name -ieq $script:OldName) { return "$($Engine.Name) (version $($Engine.Version))" }
    return $Engine.Name
}

# ---- Removing an engine ----------------------------------------------------------------------

function Save-UserFiles {
    <#
    Copy the files the user keeps inside a distribution to Documents\Omphys\from-<version> and
    compare them. Returns $true if there is nothing left to lose.
    #>
    param($Engine)
    $found = Invoke-Inside -Name $Engine.Name -Action 'files'
    if (-not $found['done'] -or $found['errors'][0] -ne '0') {
        Write-Warn "could not look for your files inside '$($Engine.Name)'."
        foreach ($line in @($found['error'] | Select-Object -First 5)) { Write-Info "  $line" }
        return $false
    }
    $count = [long]$found['files'][0]
    if ($count -eq 0) { return $true }
    Write-Info ("'$($Engine.Name)' has $count file(s) of yours ({0:N1} MB); copying them." -f ([double]$found['bytes'][0] / 1MB))
    $documents = Get-DocumentsFolder
    $parent = ''
    if ($documents) { $parent = Join-Path $documents 'Omphys' }
    if (-not $parent -or $null -eq (ConvertTo-WslPath $parent)) {
        Write-Warn "your Documents folder ('$documents') is not on a drive that WSL can write to."
        return $false
    }
    # Called "-incomplete" until all is compared: a stop in the middle leaves no half copy that
    # looks whole.
    $folder = Join-Path $parent "from-$($Engine.Version)"
    for ($i = 2; (Test-Path -LiteralPath $folder) -or (Test-Path -LiteralPath "$folder-incomplete"); $i++) {
        $folder = Join-Path $parent "from-$($Engine.Version)-$i"
    }
    $draft = "$folder-incomplete"
    $made = $false
    $good = $false
    try {
        $null = New-Item -ItemType Directory -Path $draft -Force
        $made = $true
        $copied = Invoke-Inside -Name $Engine.Name -Action 'copy' -Target (ConvertTo-WslPath $draft)
        # Counted from Windows too: if the drive is not mounted, the copies are inside WSL.
        $here = Measure-Folder $draft
        $good = $copied['done'] -and $copied['errors'][0] -eq '0' -and [long]$copied['files'][0] -ge $count -and
            [long]$copied['files'][0] -eq $here.Files -and [long]$copied['bytes'][0] -eq $here.Bytes
        if ($good) {
            $good = $false
            Rename-Copies -Draft $draft -Folder $folder
            $good = $true
        }
        else {
            Write-Warn "the copy in $draft is not complete."
            foreach ($line in @($copied['error'] | Select-Object -First 5)) { Write-Info "  $line" }
        }
    }
    catch { Write-Warn "could not copy your files to ${folder}: $($_.Exception.Message)" }
    if (-not $good) {
        # Only what was copied just now, and is still in the distribution.
        if ($made) { Remove-Item -LiteralPath $draft -Recurse -Force -ErrorAction SilentlyContinue }
        return $false
    }
    Write-Info "Your files are in $folder, copied and compared."
    return $true
}

function Rename-Copies {
    <# Give the copies their name. An antivirus or WSL may still hold a file for a moment. #>
    param([string]$Draft, [string]$Folder)
    for ($try = 1; ; $try++) {
        try { [IO.Directory]::Move($Draft, $Folder); return }
        catch { if ($try -ge 20) { throw } }
        Start-Sleep -Milliseconds 500
    }
}

function Measure-Folder {
    <# Files and bytes in a folder; \\?\ is for paths longer than 260 characters. #>
    param([string]$Path)
    $files = 0
    $bytes = [long]0
    foreach ($file in [IO.Directory]::EnumerateFiles("\\?\$Path", '*', [IO.SearchOption]::AllDirectories)) {
        $files++
        $bytes += (New-Object IO.FileInfo $file).Length
    }
    return [pscustomobject]@{ Files = $files; Bytes = $bytes }
}

function Test-EngineIdle {
    param($Engine)
    $answer = Invoke-Inside -Name $Engine.Name -Action 'busy'
    if (-not $answer['done']) {
        Write-Warn "could not tell whether '$($Engine.Name)' is in use."
        return $false
    }
    if ($answer['busy']) {
        Write-Warn "'$($Engine.Name)' is in use:"
        foreach ($line in @($answer['busy'] | Select-Object -First 5)) { Write-Info "  $line" }
        return $false
    }
    return $true
}

function Remove-Engine {
    <#
    Remove one of our engines, after copying the user's files; $true if it is gone. It stays if
    something runs in it, if a copy fails or if its files cannot be read.
    #>
    param($Engine)
    $name = $Engine.Name
    if (Test-DryRun) {
        Write-Info "What if: copy your files, if any, from '$name' to Documents\Omphys; wsl --unregister $name"
        return $true
    }
    Write-Info "Removing $(Get-EngineText $Engine)"
    try {
        if ((Test-EngineIdle $Engine) -and (Save-UserFiles $Engine) -and (Test-EngineIdle $Engine)) {
            $result = Invoke-Wsl -Arguments @('--unregister', $name)
            if ($result.ExitCode -eq 0) { Remove-EngineRecord $name; return $true }
            Write-Warn "wsl --unregister $name failed (exit code $($result.ExitCode))."
        }
    }
    catch { Write-Warn $_.Exception.Message }
    Write-Warn "'$name' was kept, with everything in it."
    return $false
}

function Remove-Unfinished {
    <# Remove an engine that was never in use, left by a failed or interrupted run; $true if gone. #>
    param([string]$Name)
    if (Test-DryRun) { Write-Info "What if: wsl --unregister $Name (left by an interrupted run)"; return $true }
    try { $there = (Get-Distributions) -contains $Name }
    catch {
        # Its record stays, or the next run would not know that it is ours.
        Write-Warn "could not remove the incomplete '$Name': $($_.Exception.Message) The next run of this script tries again."
        return $false
    }
    if ($there) {
        $result = Invoke-Wsl -Arguments @('--unregister', $Name)
        if ($result.ExitCode -ne 0) {
            Write-Warn "could not remove the incomplete '$Name'; the next run of this script tries again."
            return $false
        }
    }
    Remove-EngineRecord $Name
    Write-Info "Removed the incomplete '$Name'."
    return $true
}

function Remove-OldEngines {
    <# Remove engines one by one; $true if all are gone. #>
    param($Engines)
    $all = $true
    foreach ($engine in $Engines) { if (-not (Remove-Engine $engine)) { $all = $false } }
    if (-not $all) {
        Write-Info 'Close what is running in it, or move your files out of it; then: Install-Omphys.ps1 -RemoveOld'
    }
    return $all
}

function Confirm-Removal {
    <# Returns $true to go on (nothing to remove, -Force or yes), $false if the user said no. #>
    param($Engines, [bool]$Yes, [string]$When)
    if (@($Engines).Count -eq 0) { return $true }
    Write-Warn "these Omphys engines will be removed${When}:"
    foreach ($engine in $Engines) { Write-Info "  $(Get-EngineText $engine)" }
    Write-Info 'Files you keep inside them are copied to Documents\Omphys first. Files on Windows'
    Write-Info 'drives (C:\, D:\, ... seen as /mnt/c, /mnt/d) are not touched.'
    if ($Yes) { Write-Info '-Force: going on without asking.'; return $true }
    if (Test-DryRun) { Write-Info 'What if: ask'; return $true }
    return Read-YesNo 'Go on?'
}

# ---- The engine file -------------------------------------------------------------------------

function Set-EngineFile {
    <#
    Write the engine file of a distribution, the one in use if no other is given; returns an exit
    code. The engine writes it in a folder of ours; it is read back, and only then takes the place
    of the present one.
    #>
    param([string]$Name, [string]$Path = '')
    $enginePath = $Path
    if (-not $enginePath) { $enginePath = Get-EngineFilePath }
    $draft = Join-Path (Split-Path -Parent (Get-RecordFolder)) 'engine-new.json'
    $arguments = @('-d', $Name, '--exec', 'omphys', 'engine-file', 'write', '--mode', 'wsl',
        '--wsl-distribution', $Name, '--omphys', 'omphys', '--gmsh', 'gmsh', '--output', (ConvertTo-WslPath $draft))
    if (Test-DryRun) {
        Write-Info "What if: wsl $($arguments -join ' ')"
        Write-Info "What if: replace $enginePath"
        return $script:Exit.Ok
    }
    try {
        $folder = Split-Path -Parent $draft
        if (-not (Test-Path -LiteralPath $folder)) { $null = New-Item -ItemType Directory -Path $folder }
        Remove-Item -LiteralPath $draft -Force -ErrorAction SilentlyContinue
        $result = Invoke-Wsl -Arguments $arguments
        $record = Read-JsonFile $draft
        if ($result.ExitCode -ne 0 -or (Get-Value $record 'wsl_distribution') -ne $Name -or (Get-Value $record 'mode') -ne 'wsl') {
            throw "the engine did not write it (exit code $($result.ExitCode)): $($result.Output -join ' ')"
        }
        $folder = Split-Path -Parent $enginePath
        if (-not (Test-Path -LiteralPath $folder)) { $null = New-Item -ItemType Directory -Path $folder }
        Write-WholeFile -Path $enginePath -Text ([IO.File]::ReadAllText($draft))
    }
    catch {
        Write-Fail "the engine file $enginePath was not written: $($_.Exception.Message)"
        return $script:Exit.EngineFile
    }
    finally { Remove-Item -LiteralPath $draft -Force -ErrorAction SilentlyContinue }
    Write-Info "Engine file: $enginePath"
    return $script:Exit.Ok
}

function Remove-EngineFile {
    <# Remove the engine file if it points to an Omphys distribution that is not there. #>
    param([string[]]$Distributions)
    $enginePath = Get-EngineFilePath
    if (-not (Test-Path -LiteralPath $enginePath)) { return }
    $current = Get-CurrentDistribution
    if ($current -notmatch '^Omphys($|-)' -or $Distributions -contains $current) {
        Write-Info "Kept $enginePath (it does not point to an engine that was removed)."
        return
    }
    if (Test-DryRun) { Write-Info "What if: remove $enginePath"; return }
    Remove-Item -LiteralPath $enginePath -Force
    Write-Info "Removed $enginePath"
}

function Restore-EngineFile {
    <#
    After the engine in use was removed: use the newest final version among those that stay, if
    there is one. Who removes a candidate goes on with the version that was beside it.
    $Distributions are all that stay: the one in use may be one that this script did not install.
    #>
    param($Engines, [string[]]$Distributions)
    $current = Get-CurrentDistribution
    if ($current -notmatch '^Omphys($|-)' -or $Distributions -contains $current) { return }
    $next = $Engines | Where-Object { $Distributions -contains $_.Name } | Where-Object { $_.State -eq 'ready' -and $_.Version -match '^\d+\.\d+\.\d+$' } |
        Sort-Object { [version]$_.Version } -Descending | Select-Object -First 1
    if ($null -eq $next) { return }
    Write-Step "Using '$($next.Name)' from now on"
    $null = Set-EngineFile -Name $next.Name
}

# ---- The things the script does --------------------------------------------------------------

function Invoke-PrepareWsl {
    if (Test-DryRun) { Write-Step 'Dry run (-WhatIf): nothing will be changed.' }
    Write-Step 'Checking Windows and WSL'
    if (-not (Test-Windows)) { return $script:Exit.Unsupported }
    return Assert-Wsl
}

function Invoke-Uninstall {
    param([bool]$Yes, [string]$Only = '')
    Write-Step 'Removing Omphys engines (WSL distributions)'
    try { $names = Get-Distributions }
    catch {
        Write-Fail "$($_.Exception.Message) Nothing was removed."
        return $script:Exit.UninstallError
    }
    $engines = @((Get-Engines $names) | Where-Object { $_.State -ne 'foreign' })
    $all = $engines
    if ($Only) { $engines = @($engines | Where-Object { $_.Version -eq ($Only.Trim() -replace '^[vV]', '') }) }
    if ($engines.Count -eq 0) {
        Write-Info 'No such engine is installed.'
        if ($Only) { Restore-EngineFile $all $names }
        Remove-EngineFile $names
        return $script:Exit.Ok
    }
    if (-not (Confirm-Removal -Engines $engines -Yes $Yes -When '')) {
        Write-Info 'Cancelled; nothing was removed.'
        return $script:Exit.Cancelled
    }
    $kept = @()
    foreach ($engine in $engines) {
        if ($engine.State -eq 'installing') { $removed = Remove-Unfinished $engine.Name }
        else { $removed = Remove-Engine $engine }
        if (-not $removed) { $kept += $engine.Name }
    }
    $gone = @($engines | ForEach-Object { $_.Name } | Where-Object { $kept -notcontains $_ })
    $stay = @($names | Where-Object { $gone -notcontains $_ })
    if ($Only) { Restore-EngineFile $all $stay }
    Remove-EngineFile $stay
    if ($kept.Count -gt 0) {
        Write-Fail "not removed: $($kept -join ', ')"
        return $script:Exit.UninstallError
    }
    if (Test-DryRun) { Write-Step 'Dry run finished: nothing was changed.'; return $script:Exit.Ok }
    Write-Step 'Removed. The FreeCAD add-on, if installed, is removed from the Addon Manager.'
    return $script:Exit.Ok
}

function Invoke-RemoveOld {
    param([bool]$Yes)
    Write-Step 'Looking for older Omphys engines'
    $names = Get-Distributions
    $current = Get-CurrentDistribution
    if ($names -notcontains $current) {
        Write-Fail 'the engine file points to no installed WSL distribution, so no engine is known to be the one in use; nothing was removed.'
        return $script:Exit.Error
    }
    $old = @((Get-Engines $names) | Where-Object { $_.State -eq 'ready' -and $_.Name -ne $current })
    if ($old.Count -eq 0) { Write-Info "None; '$current' is in use."; return $script:Exit.Ok }
    if (-not (Confirm-Removal -Engines $old -Yes $Yes -When " ('$current' stays)")) {
        Write-Info 'Cancelled; nothing was removed.'
        return $script:Exit.Cancelled
    }
    if (Remove-OldEngines $old) { return $script:Exit.Ok }
    return $script:Exit.OldKept
}

function Test-NewEngine {
    <# `omphys --version` and a small model, in the new engine. #>
    param([string]$Name)
    if (Test-DryRun) {
        Write-Info "What if: wsl -d $Name --exec omphys --version; and solve a small model in it"
        return $true
    }
    Write-Step "Trying '$Name': omphys --version and a small model (a minute or two)"
    $smoke = Invoke-Wsl -Arguments @('-d', $Name, '--exec', 'omphys', '--version') -Show
    if ($smoke.ExitCode -ne 0) {
        Write-Fail "'omphys --version' failed inside '$Name' (exit code $($smoke.ExitCode))."
        return $false
    }
    $answer = Invoke-Inside -Name $Name -Action 'trial' -AsUser
    if (-not $answer['solved']) {
        Write-Fail "'$Name' did not solve the small model."
        return $false
    }
    Write-Info 'It solved the model: ok'
    return $true
}

function Install-Engine {
    <# Import the .wsl under a new name; returns an exit code. #>
    param([string]$Name, [string]$EngineVersion, [string]$Path, [string]$Location)
    Write-Step "Installing the WSL distribution '$Name'"
    $install = @('--install', '--from-file', $Path, '--name', $Name, '--no-launch')
    if ($Location) { $install += @('--location', [IO.Path]::Combine($Location, $Name)) }
    if (Test-DryRun) { Write-Info "What if: wsl $($install -join ' ')"; return $script:Exit.Ok }
    Write-EngineRecord -Name $Name -EngineVersion $EngineVersion -State 'installing'
    $result = Invoke-Wsl -Arguments $install -Show
    if ($result.ExitCode -ne 0) {
        Write-Fail ("wsl --install --from-file failed (exit code $($result.ExitCode)). If WSL was " +
            'installed just now, restart Windows and run this script again; check also that ' +
            'virtualization is enabled in the firmware (BIOS/UEFI) and that the disk has room.')
        return $script:Exit.ImportFailed
    }
    return $script:Exit.Ok
}

function Invoke-Install {
    param([string]$RequestedVersion, [string]$LocalFile, [string]$ExpectedHash, [bool]$NoHashCheck,
        [bool]$Yes, [string]$Location, [bool]$Keep, [bool]$KeepOldOnes = $false,
        [string]$OtherEngineFile = '')
    if ($OtherEngineFile) { $KeepOldOnes = $true }
    $code = Invoke-PrepareWsl
    if ($code -ne $script:Exit.Ok) { return $code }

    Write-Step 'Finding the Omphys distribution'
    $downloadFolder = Join-Path $env:LOCALAPPDATA 'Omphys\downloads'
    $source = Resolve-WslSource -RequestedVersion $RequestedVersion -LocalFile $LocalFile `
        -ExpectedHash $ExpectedHash -NoHashCheck $NoHashCheck -DownloadFolder $downloadFolder
    if ($source.Code -ne $script:Exit.Ok) { return $source.Code }

    $names = @()
    if (-not ((Test-DryRun) -and $null -eq (Get-InstalledWslVersion))) { $names = Get-Distributions }
    $current = Get-CurrentDistribution
    $engines = Get-Engines $names
    foreach ($engine in @($engines | Where-Object { $_.State -eq 'installing' })) {
        $null = Remove-Unfinished $engine.Name
    }
    if (-not (Test-DryRun)) { $names = Get-Distributions }
    $ready = @($engines | Where-Object { $_.State -eq 'ready' })

    # The same version: in use, or installed and tried by a run that stopped before using it.
    $same = @($ready | Where-Object { $_.Version -eq $source.Version -and $_.Name -eq $current })
    if ($same.Count -gt 0 -and -not $Yes) {
        Write-Warn "Omphys $($source.Version) is installed and in use ('$current')."
        if (Test-DryRun) { Write-Info 'What if: ask whether to install it again' }
        elseif (-not (Read-YesNo 'Install it again, and then remove the present one?')) {
            Write-Info 'Cancelled; nothing was changed. To remove older engines only: -RemoveOld'
            return $script:Exit.Cancelled
        }
    }
    $waiting = $null
    if ($same.Count -eq 0) {
        $waiting = $ready | Where-Object { $_.Version -eq $source.Version } | Select-Object -First 1
    }
    $waitingName = ''
    if ($null -ne $waiting) { $waitingName = $waiting.Name }

    $toAsk = @($ready | Where-Object { $_.Name -ne $waitingName -and $same -notcontains $_ })
    if (-not $KeepOldOnes -and -not (Confirm-Removal -Engines $toAsk -Yes $Yes -When ', once the new one works')) {
        Write-Info 'Cancelled; nothing was changed. To install the new one and keep these: -KeepOld'
        return $script:Exit.Cancelled
    }

    $new = ''
    $imported = $false
    $inUse = $false
    try {
        if ($null -ne $waiting) {
            Write-Info "'$waitingName' is installed already, and not in use."
            if (Test-NewEngine $waitingName) { $new = $waitingName }
        }
        if (-not $new) {
            $code = Save-WslSource $source
            if ($code -ne $script:Exit.Ok) { return $code }
            $new = Get-DistributionName -EngineVersion $source.Version -Taken $names
            $imported = -not (Test-DryRun)
            $code = Install-Engine -Name $new -EngineVersion $source.Version -Path $source.Path -Location $Location
            if ($code -ne $script:Exit.Ok) { return $code }
            if (-not (Test-NewEngine $new)) {
                Write-Info "Please report it at https://github.com/$script:Repository/issues."
                return $script:Exit.SmokeFailed
            }
            if ($imported) { Write-EngineRecord -Name $new -EngineVersion $source.Version -State 'ready' }
        }
        if ($OtherEngineFile) { Write-Step "'$new' works; the engine in use stays the same" }
        else { Write-Step "Using '$new' from now on" }
        $code = Set-EngineFile -Name $new -Path $OtherEngineFile
        if ($code -ne $script:Exit.Ok) { return $code }
        $inUse = $true
    }
    finally {
        # Also after Ctrl+C. The engine that was in use, and its engine file, are as they were.
        if ($imported -and -not $inUse -and (Get-CurrentDistribution) -ne $new) { $null = Remove-Unfinished $new }
    }

    if ($null -ne $source.Assets -and -not $Keep -and -not (Test-DryRun)) {
        Remove-Item -LiteralPath $source.Path -Force -ErrorAction SilentlyContinue
    }

    $allGone = $true
    $old = @($ready | Where-Object { $_.Name -ne $new })
    if (-not $KeepOldOnes -and $old.Count -gt 0) {
        Write-Step 'Removing the older engines'
        $allGone = Remove-OldEngines $old
    }

    Write-Host ''
    if (Test-DryRun) {
        Write-Step 'Dry run finished: nothing was changed. Run again without -WhatIf to install.'
        return $script:Exit.Ok
    }
    Write-Step "Omphys $($source.Version) is installed, in the WSL distribution '$new'."
    if ($OtherEngineFile) { return $script:Exit.Ok }
    Write-Info 'Next steps:'
    Write-Info '  1. The desktop interface finds this engine by itself (engine file above).'
    Write-Info '  2. In FreeCAD (26.3 or later): Tools > Addon manager, find "Omphys", install, restart'
    Write-Info '     FreeCAD. The add-on finds this engine by itself too; in the FEM workbench,'
    Write-Info "     Solve > Check Omphys engine confirms it. Guide: $script:AddonHelp"
    Write-Info "  3. A Linux shell in the engine, if you want one: wsl -d $new"
    Write-Info '     (the first time it asks for a Linux user name; Enter keeps "omphys").'
    Write-Info '  4. Keep models and results on Windows drives (C:\, D:\...): an update (running this'
    Write-Info '     script again) replaces the distribution; what you leave in it goes to Documents\Omphys.'
    Write-Info '  Remove: Install-Omphys.ps1 -Uninstall'
    if (-not $allGone) { return $script:Exit.OldKept }
    return $script:Exit.Ok
}

function Invoke-Main {
    # One at a time: a second run would take the engine of the first for an interrupted one.
    $mutex = New-Object Threading.Mutex $false, 'Local\Omphys.Install'
    $mine = $false
    try {
        try { $mine = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $mine = $true }
        if (-not $mine) { throw 'Install-Omphys.ps1 is already running in another window.' }
        if ($Uninstall) { return Invoke-Uninstall -Yes ([bool]$Force) -Only $Version }
        if ($PrepareWsl) { return Invoke-PrepareWsl }
        if ($RemoveOld) { return Invoke-RemoveOld -Yes ([bool]$Force) }
        $otherFile = ''
        if ($EngineFile) {
            # As PowerShell sees it: .NET has a current folder of its own.
            $otherFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EngineFile)
        }
        return Invoke-Install -RequestedVersion $Version -LocalFile $WslFile -ExpectedHash $Sha256 `
            -NoHashCheck ([bool]$SkipHashCheck) -Yes ([bool]$Force) -Location $InstallLocation `
            -Keep ([bool]$KeepDownload) -KeepOldOnes ([bool]$KeepOld) -OtherEngineFile $otherFile
    }
    catch {
        Write-Fail $_.Exception.Message
        return $script:Exit.Error
    }
    finally {
        if ($mine) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}

# Dot-sourced (tests): define the functions only.
if ($MyInvocation.InvocationName -eq '.') { return }

exit (Invoke-Main)
