"""The colours of a 3D drawing on a light and on a dark background, without Qt.

The colours of the names (regions, boundaries, interfaces) were searched for: ten that have a
contrast of 3 or more with their background and that stay apart from each other, and from the grey
of what has no name, in normal vision and in each kind of dichromacy (protanopia, deuteranopia and
tritanopia). ``gui/tests/test_paint.py`` measures both. More than ten names repeat them; the list
beside the drawing always gives the names.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Paint:
    """The colours of a drawing.

    Parameters
    ----------
    paper : str
        The background.
    ink : str
        The texts, the lines and the arrows over it.
    names : tuple of str
        The names of the geometry, in order.
    """

    paper: str
    ink: str
    names: tuple[str, ...]


LIGHT = Paint(
    "white",
    "black",
    (
        *("#2277bb", "#990011", "#cc7700", "#6600bb", "#6600ff"),
        *("#773355", "#1199cc", "#886622", "#ff0077", "#bb1188"),
    ),
)
DARK = Paint(
    "#2d2d2d",
    "white",
    (
        *("#55aadd", "#ddee88", "#aa6633", "#11ffff", "#5577cc"),
        *("#bb9922", "#bbcc22", "#ff2288", "#ffaaaa", "#88ccff"),
    ),
)
