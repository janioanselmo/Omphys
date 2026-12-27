@echo off
rem Post-install step of the Windows installer of the GUI (ADR 0036, PR 14). Constructor runs it
rem after unpacking Python into %PREFIX%; the work is in post_install_windows.py.
"%PREFIX%\python.exe" -E -s "%PREFIX%\share\omphys\post_install.py"
exit /b %ERRORLEVEL%
