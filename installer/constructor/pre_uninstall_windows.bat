@echo off
rem Before the uninstaller of the GUI removes the folder: the shortcut may be of another version
rem (shortcuts_windows.py says how). A failure here does not hold the uninstallation back.
"%PREFIX%\python.exe" -E -s "%PREFIX%\share\omphys\shortcuts_windows.py" uninstalling
exit /b 0
