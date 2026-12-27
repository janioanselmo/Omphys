"""Omphys as a solver of the FreeCAD FEM workbench (ADR 0021, option C).

The add-on is a translator only: it reads the FEM analysis (materials,
constraints, mesh object and the Omphys solver object), writes ``model.yaml``,
runs Omphys as a separate program (natively, in WSL2 or in Docker) and loads
the results. It never imports ``omphys``: FreeCAD has its own Python, older
than the one Omphys needs, and the model file is the only contract (ADR 0004).

Modules that need FreeCAD import it inside functions, so that the translator,
the YAML writer and the command builder can be used and tested without it.
"""

from pathlib import Path

__version__ = "1.3.0"

ICON_FILE = str(Path(__file__).resolve().parent / "icons" / "omphys.svg")
"""The Omphys icon, a copy of the GUI's (``scripts/make_icons.py``)."""
