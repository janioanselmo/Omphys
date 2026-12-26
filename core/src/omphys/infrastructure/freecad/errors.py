"""The error of what is done with a FreeCAD document."""

from __future__ import annotations


class FreeCadError(ValueError):
    """The document cannot be read, or cannot give what the model asks for."""
