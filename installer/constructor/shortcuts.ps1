# Functions of the tests of the Windows installer (.github/workflows/installer-windows.yml): the
# shortcuts of one version of the GUI, its window and its uninstaller. Dot-source it.
$ErrorActionPreference = 'Stop'
$StartMenu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
$Desktop = [Environment]::GetFolderPath('Desktop')

$StartLink = "$StartMenu\Omphys GUI\Omphys.lnk"
$DesktopLink = "$Desktop\Omphys.lnk"
$Pins = "$env:APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"

# Up to 1.4.0 each version had shortcuts with its number, in one folder, Omphys; then there is one
# without a number, which belongs to the version installed last.
function Get-OldLink([string]$Version) { "$StartMenu\Omphys\Omphys $Version.lnk" }

function Show-Shortcuts([string]$When) {
    "Shortcuts ${When}:"
    Get-ChildItem -Recurse $StartMenu, $Desktop -Filter '*Omphys*' | ForEach-Object { "  $($_.FullName)" }
}

function Install-Gui([string]$Installer, [string]$Prefix) {
    # /D= comes last and takes no quotes, spaces included (NSIS).
    $run = Start-Process $Installer -ArgumentList "/S /InstallationType=JustMe /D=$Prefix" -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw "$Installer ended with code $($run.ExitCode)" }
}

function Uninstall-Gui([string]$Prefix) {
    Start-Process "$Prefix\Uninstall-Omphys-GUI.exe" -ArgumentList '/S' -Wait
    # The uninstaller goes on from a copy of itself.
    for ($i = 0; $i -lt 120 -and (Test-Path $Prefix); $i++) { Start-Sleep 1 }
    if (Test-Path $Prefix) {
        Get-ChildItem -Recurse -Force $Prefix | Select-Object -First 40 | ForEach-Object FullName
        throw "$Prefix is still there"
    }
}

# The shortcuts exist, and the icon that a step pinned too, and start the program of this folder.
function Assert-Shortcuts([string]$Prefix) {
    foreach ($link in $StartLink, $DesktopLink, "$Pins\Omphys 1.4.0.lnk") {
        if ($link -like "$Pins\*" -and $env:RELEASE -eq 'true') { continue }   # nothing pinned then
        if (-not (Test-Path $link)) { throw "no $link" }
        $target = (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
        if ($target -ne "$Prefix\pythonw.exe") { throw "$link points to $target" }
    }
}

# Open the shortcut of the Start menu and return the process, once it has its window.
function Open-FromStartMenu([string]$Prefix) {
    Invoke-Item $StartLink
    $clock = [Diagnostics.Stopwatch]::StartNew()
    do {
        Start-Sleep -Milliseconds 500
        $window = Get-Process pythonw -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -eq "$Prefix\pythonw.exe" -and $_.MainWindowTitle -like '*Omphys*' }
    } until ($window -or $clock.Elapsed.TotalSeconds -gt 120)
    if (-not $window) { throw 'no window after 120 s' }
    $window
}

function Close-Window($Window) {
    $Window.CloseMainWindow() | Out-Null
    if (-not $Window.WaitForExit(60000)) { throw 'the window did not close' }
}
