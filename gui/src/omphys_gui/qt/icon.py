"""The Omphys icon on the windows and, on Windows, in the taskbar."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

from omphys_gui import __version__

ICON_FILE = Path(__file__).resolve().parent.parent / "icons" / "omphys.ico"
"""The icon in every size; ``scripts/make_icons.py`` makes it from ``omphys.svg``."""

APP_USER_MODEL_ID = f"Omphys.GUI.{__version__}"
"""What the taskbar of Windows groups windows by; the installer's shortcut carries the same.

With the version: Windows shows one entry per identity, and versions are installed side by side.
"""


def app_icon() -> QIcon:
    """Return the icon of the application."""
    return QIcon(str(ICON_FILE))


def identify_to_windows() -> None:
    """Tell Windows that this process is Omphys; before the first window.

    Without it the taskbar takes the program to be ``pythonw.exe``, and shows Python's icon.
    """
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
