"""The Omphys icon: in the installed package, readable by Qt in every size, on every window."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from importlib import resources
from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage

from omphys_gui import __version__
from omphys_gui.qt import icon

pytestmark = pytest.mark.qt

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/make_icons.py"
SIZES = [16, 24, 32, 48, 64, 128, 256]


def test_the_package_has_the_icon_and_its_drawing() -> None:
    folder = resources.files("omphys_gui") / "icons"
    assert {"omphys.ico", "omphys.svg", "omphys-16.svg"} <= {p.name for p in folder.iterdir()}


def test_qt_reads_every_size(qapp: object) -> None:
    loaded = icon.app_icon()
    assert not loaded.isNull()
    assert sorted(size.width() for size in loaded.availableSizes()) == SIZES
    for size in SIZES:
        assert loaded.pixmap(QSize(size, size), 1.0).toImage().size() == QSize(size, size)


@pytest.mark.parametrize("size", SIZES)
def test_the_ico_is_the_drawing(qapp: object, size: int) -> None:
    """Made again from the SVG; versions of Qt may differ by a shade at the edges."""
    spec = importlib.util.spec_from_file_location("omphys_make_icons", SCRIPT)
    assert spec is not None and spec.loader is not None
    make_icons = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_icons)
    drawn = QImage.fromData(make_icons.png(make_icons.render(size)))
    drawn = drawn.convertToFormat(QImage.Format.Format_ARGB32)
    kept = icon.app_icon().pixmap(QSize(size, size), 1.0).toImage()
    kept = kept.convertToFormat(QImage.Format.Format_ARGB32)
    apart = [
        abs(a - b) for a, b in zip(bytes(drawn.constBits()), bytes(kept.constBits()), strict=True)
    ]
    assert sum(apart) / len(apart) < 2, "run: uv run python scripts/make_icons.py"


def test_the_program_puts_it_on_its_windows_and_in_the_taskbar() -> None:
    """In a process of its own: the identity is set once, before the first window."""
    code = """
import sys
from omphys_gui.qt.main_window import MainWindow, application
app = application()
window = MainWindow()
assert not window.windowIcon().isNull()
assert window.windowIcon().cacheKey() == app.windowIcon().cacheKey()
if sys.platform == "win32":
    import ctypes
    found = ctypes.c_wchar_p()
    shell = ctypes.windll.shell32
    assert shell.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(found)) == 0
    print(found.value)
"""
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
    if sys.platform == "win32":
        assert done.stdout.strip() == f"Omphys.GUI.{__version__}"
