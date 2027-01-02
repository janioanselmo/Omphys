"""Probes on a slanted side, written with some digits, and in the cells of a small mesh.

Also run under ``mpirun -n 2``. The field is not linear, so that each cell gives its own value.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.domain.results import PointProbe
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.probes import ProbePoints

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

CELLS = 10
"""Cells along each side of the square."""


def _values(size: float, points: list[tuple[float, float]]) -> list[float]:
    """Values of a piecewise linear (u/size)^2 + (v/size)^2 in a square turned by 45 degrees.

    The sides go along u and v from a corner at the origin; the points are (x, y), in m.
    """
    import numpy as np
    from dolfinx import fem, mesh
    from mpi4py import MPI

    square = mesh.create_unit_square(MPI.COMM_WORLD, CELLS, CELLS)
    x = square.geometry.x
    u, v = x[:, 0].copy(), x[:, 1].copy()
    x[:, 0], x[:, 1] = size * math.sqrt(0.5) * (u - v), size * math.sqrt(0.5) * (u + v)
    field = fem.Function(fem.functionspace(square, ("Lagrange", 1)))
    field.interpolate(lambda p: (p[0] ** 2 + p[1] ** 2) / size**2)
    probes = tuple(
        PointProbe(Identifier(f"p{k}"), tuple(Quantity.of(c, "m") for c in point))
        for k, point in enumerate(points)
    )
    found: Any = ProbePoints(square, probes, Space.PLANE).evaluate(field)
    return [float(value) for value in np.ravel(found)]


def _place(size: float, u: float, v: float) -> tuple[float, float]:
    return size * math.sqrt(0.5) * (u - v), size * math.sqrt(0.5) * (u + v)


def test_a_point_on_a_slanted_side_written_with_seven_digits() -> None:
    """It lies 7e-10 m outside a part of 10 mm, and was refused."""
    [value] = _values(1e-2, [(3.323402e-3, 3.323401e-3)])
    assert value == pytest.approx(0.4**2 + 0.7 * (0.5**2 - 0.4**2), rel=1e-6)  # u = 0.47


@pytest.mark.parametrize("size", [1.0, 1e-2, 1e-6, 1e-9])
def test_each_point_reads_its_own_cell(size: float) -> None:
    places = [(u, v) for u in (0.03, 0.47, 0.52, 0.98) for v in (-1e-7, 0.01, 0.55, 0.99)]
    values = _values(size, [_place(size, u, v) for u, v in places])
    for (u, v), value in zip(places, values, strict=True):
        i, j = min(int(u * CELLS), CELLS - 1), int(max(v, 0) * CELLS)
        a, b = u * CELLS - i, v * CELLS - j
        # the diagonal of each small square goes from its first corner to the opposite one
        along, across = (2 * i + 1) / CELLS**2, (2 * j + 1) / CELLS**2
        exact = (i**2 + j**2) / CELLS**2 + a * along + b * across
        assert value == pytest.approx(exact, rel=1e-9)


@pytest.mark.parametrize(("size", "away"), [(1.0, 2e-6), (1e-2, 2e-4), (1e-6, 1e-2)])
def test_a_point_farther_outside_is_refused(size: float, away: float) -> None:
    with pytest.raises(SimulationError, match="probe points outside the mesh"):
        _values(size, [_place(size, 0.47, -away)])
