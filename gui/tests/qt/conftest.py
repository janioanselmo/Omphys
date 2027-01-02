"""Qt tests: windows do not build the geometry preview by themselves (a Gmsh process each).

The tests of the 3D view ask for it (``window.update_preview()``) or turn it back on.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from omphys_gui.model.unit_table import System
from omphys_gui.model.units import use_system
from omphys_gui.qt import legend, recovery, tool_groups, unit_settings, video
from omphys_gui.qt.main_window import MainWindow


@pytest.fixture(autouse=True)
def _no_automatic_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MainWindow, "auto_preview", False)


@pytest.fixture(autouse=True)
def _units_of_their_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start each test with the units of a new computer, and leave those of this one alone."""
    file = str(tmp_path / "unit-settings.ini")
    monkeypatch.setattr(
        unit_settings, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    yield
    use_system(System.EVERYDAY)


@pytest.fixture(autouse=True)
def _copies_in_a_folder_of_the_test(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(recovery, "copies_folder", lambda: tmp_path / "unsaved")


@pytest.fixture(autouse=True)
def _controls_of_their_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test with the controls of the results as on a new computer."""
    file = str(tmp_path / "tool-settings.ini")
    for module in (tool_groups, legend, video):
        monkeypatch.setattr(
            module, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
        )
