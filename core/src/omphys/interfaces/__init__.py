"""Interfaces layer: entry points for people and programs.

- ``cli``: the ``omphys`` command (Typer);
- ``api``: the public Python API for notebooks and scripts.

This layer is the composition root: it is the only place that wires
infrastructure adapters into use cases. A GUI (or the FreeCAD workbench in
``integrations/``) must go through the same API.
"""
