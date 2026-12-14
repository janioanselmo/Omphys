"""Omphys GUI: build, validate and run a model on the desktop (ADR 0036; a preview after M1).

- :mod:`omphys_gui.model`: the document, the model tree, forms, validation and runs, without a
  toolkit (no Qt, PyVista or VTK);
- :mod:`omphys_gui.qt`: the Qt widgets and the main window (PySide6).

Omphys itself is used only through :mod:`omphys.interfaces.api`; runs go to the engine as a
separate process through :mod:`omphys_runner`.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("omphys-gui")
except PackageNotFoundError:  # pragma: no cover - running from a source tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
