"""Names shared by the model file and the mesh file.

Each material becomes one region and each supported boundary constraint one
boundary of the Omphys model. The add-on writes the mesh itself with Gmsh
(ADR 0021, answer 4); every region and boundary is a Gmsh *physical group*
whose name is :func:`group_name` of the FEM object, and the model file refers
to the groups by that same name. Both sides call this function, so they agree.
"""

from __future__ import annotations

import re
from typing import Any

MAX_NAME_LENGTH = 64
"""Longest name Omphys accepts (``omphys.domain.shared.MAX_IDENTIFIER_LENGTH``)."""

_INVALID = re.compile(r"[^A-Za-z0-9_.-]")
_STARTS_WITH_LETTER = re.compile(r"^[A-Za-z]")


def identifier(text: str, prefix: str = "fc") -> str:
    """Turn any text into a valid Omphys name.

    Omphys names start with an ASCII letter and contain only letters, digits,
    ``_``, ``-`` or ``.`` (at most 64 characters). Other characters become
    ``_``; a name that does not start with a letter gets ``prefix`` and ``_``
    in front.

    Parameters
    ----------
    text : str
        The text, e.g. a FreeCAD object name or label.
    prefix : str, optional
        Put in front of names that do not start with a letter.

    Returns
    -------
    str
        A valid Omphys name.

    Examples
    --------
    >>> identifier("Heat flux 1")
    'Heat_flux_1'
    >>> identifier("_Temp")
    'fc__Temp'
    """
    name = _INVALID.sub("_", text)
    if not _STARTS_WITH_LETTER.match(name):
        name = f"{prefix}_{name}"
    return name[:MAX_NAME_LENGTH]


def group_name(fem_object: Any) -> str:
    """Name of the region or boundary, and of its Gmsh physical group, for a FEM object.

    Uses the object's internal ``Name`` (``ConstraintTemperature001``), which
    FreeCAD keeps unique and stable in a document, rather than its ``Label``,
    which the user edits freely.

    Parameters
    ----------
    fem_object : Any
        A material or constraint object (anything with a ``Name``).

    Returns
    -------
    str
        A valid Omphys name.
    """
    return identifier(str(fem_object.Name))
