"""Qt tests: windows do not build the geometry preview by themselves (a Gmsh process each).

The tests of the 3D view ask for it (``window.update_preview()``) or turn it back on.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys_gui.qt import recovery
from omphys_gui.qt.main_window import MainWindow


@pytest.fixture(autouse=True)
def _no_automatic_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MainWindow, "auto_preview", False)


@pytest.fixture(autouse=True)
def _copies_in_a_folder_of_the_test(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(recovery, "copies_folder", lambda: tmp_path / "unsaved")
