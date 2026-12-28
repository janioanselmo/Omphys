"""The start of Gmsh, without what it does to the variables of this process."""

from __future__ import annotations

import os
import sys
from typing import Any


def start_gmsh(gmsh: Any) -> None:
    """Initialize Gmsh; ``gmsh.finalize()`` ends it.

    On Windows Gmsh adds its folder to ``PATH`` and cuts what it had after some 300 characters
    (seen with 4.15): a program started afterwards by its name alone was not found. Python still
    has the whole ``PATH``, and gives it back.
    """
    try:
        gmsh.initialize()
    finally:
        if sys.platform == "win32" and "PATH" in os.environ:
            os.environ["PATH"] = os.environ["PATH"]
