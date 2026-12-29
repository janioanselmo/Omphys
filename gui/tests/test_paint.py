"""The colours of the names of a drawing: seen on their background and told from each other."""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pytest

from omphys_gui.view3d.paint import DARK, LIGHT, Paint
from omphys_gui.view3d.scene import UNNAMED_COLOR

pyvista = pytest.importorskip("pyvista")

# What a person without one of the three cones sees, in linear RGB (Machado, Oliveira and
# Fernandes 2009, doi:10.1109/TVCG.2009.113, severity 1).
VISIONS = {
    "normal": np.eye(3),
    "protanopia": [
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ],
    "deuteranopia": [
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ],
    "tritanopia": [
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ],
}


def _linear(colour: str) -> np.ndarray:
    parts = np.array(pyvista.Color(colour).float_rgb)
    return np.where(parts <= 0.04045, parts / 12.92, ((parts + 0.055) / 1.055) ** 2.4)


def _oklab(linear: np.ndarray) -> np.ndarray:
    """Return the colour in Oklab, where a distance is close to the difference that is seen."""
    cones = [
        [0.4122214708, 0.5363325363, 0.0514459929],
        [0.2119034982, 0.6806995451, 0.1073969566],
        [0.0883024619, 0.2817188376, 0.6299787005],
    ]
    axes = [
        [0.2104542553, 0.7936177850, -0.0040720468],
        [1.9779984951, -2.4285922050, 0.4505937099],
        [0.0259040371, 0.7827717662, -0.8086757660],
    ]
    return np.array(axes) @ np.cbrt(np.array(cones) @ linear)


def _least(colours: tuple[str, ...], vision: str) -> float:
    seen = [
        _oklab(np.clip(np.array(VISIONS[vision]) @ _linear(colour), 0, 1)) for colour in colours
    ]
    return min(float(np.linalg.norm(a - b)) for a, b in combinations(seen, 2))


@pytest.mark.parametrize("vision", VISIONS)
@pytest.mark.parametrize("paint", [LIGHT, DARK], ids=["light", "dark"])
def test_the_names_are_told_apart_in_every_vision(paint: Paint, vision: str) -> None:
    """The colours used before were 0.007 apart in protanopia and 0.023 in deuteranopia."""
    assert _least(paint.names, vision) > 0.085
    assert _least((*paint.names, UNNAMED_COLOR), vision) > 0.05


@pytest.mark.parametrize("paint", [LIGHT, DARK], ids=["light", "dark"])
def test_the_names_are_seen_on_the_background(paint: Paint) -> None:
    def light(colour: str) -> float:
        return float(np.dot([0.2126, 0.7152, 0.0722], _linear(colour))) + 0.05

    for colour in (*paint.names, UNNAMED_COLOR):
        low, high = sorted((light(colour), light(paint.paper)))
        assert high / low >= 3, colour


@pytest.mark.parametrize("paint", [LIGHT, DARK], ids=["light", "dark"])
def test_the_z_handle_is_seen_over_a_body_as_blue(paint: Paint) -> None:
    from omphys_gui.view3d.handles import CASING_COLOUR, COLOURS

    def contrast(one: str, other: str) -> float:
        low, high = sorted(float(_linear(c) @ [0.2126, 0.7152, 0.0722]) for c in (one, other))
        return (high + 0.05) / (low + 0.05)

    assert contrast(CASING_COLOUR, COLOURS["z"]) > 3
    for behind in (paint.paper, paint.names[0]):
        assert max(contrast(c, behind) for c in (CASING_COLOUR, COLOURS["z"])) > 2
