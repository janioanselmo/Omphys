"""Qt tests: windows do not build the geometry preview by themselves (a Gmsh process each).

The tests of the 3D view ask for it (``window.update_preview()``) or turn it back on.
"""

from __future__ import annotations

import pytest

from omphys_gui.qt.main_window import MainWindow


@pytest.fixture(autouse=True)
def _no_automatic_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MainWindow, "auto_preview", False)
