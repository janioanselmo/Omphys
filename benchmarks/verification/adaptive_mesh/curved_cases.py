"""Heat conduction between curved walls, for the adaptive mesh on them (ADR 0062).

The walls are at given temperatures, 1 K apart, and the exact field is one of the radius
only: ``log r`` between circles and cylinders, ``1/r`` between spheres. Straight cells
inside a circle solve another problem, whose solution no refinement brings to the exact
one unless the new nodes go onto the circle. With ``order=2`` the cells follow it too.

- ``ring``: between circles of radii 0.2 and 1.
- ``layers``: the same with two materials, ten times more conductive outside radius 0.5,
  so that the interface between them is curved too.
- ``pipe``: between cylinders of radii 0.3 and 1, with insulated flat ends.
- ``shell``: between spheres of radii 0.3 and 1.

Used by ``run_study.py`` and by the integration tests of the heat module.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from adaptive_cases import Rounds, measure

INNER = {"ring": 0.2, "layers": 0.2, "pipe": 0.3, "shell": 0.3}
JOINT, OUTSIDE = 0.5, 10.0
"""Radius of the interface of ``layers`` and conductivity outside it (1 inside)."""

HEIGHT = 0.5
SOURCES = {
    "ring": (
        "2d",
        "body",
        "{primitive: annulus, outer_radius: 1 m, inner_radius: 0.2 m, "
        "sides: {hot: inner, cold: outer}}",
    ),
    "layers": (
        "2d",
        "low, high",
        "{shapes: {a: {primitive: annulus, outer_radius: 0.5 m, inner_radius: 0.2 m}, "
        "b: {primitive: annulus, outer_radius: 1 m, inner_radius: 0.5 m}}, "
        "regions: {low: a, high: b}, boundaries: {hot: a.inner, cold: b.outer}}",
    ),
    "pipe": (
        "3d",
        "body",
        "{primitive: cylinder, radius: 1 m, inner_radius: 0.3 m, height: 0.5 m, "
        "sides: {hot: inner, cold: outer}}",
    ),
    "shell": (
        "3d",
        "body",
        "{primitive: sphere, radius: 1 m, inner_radius: 0.3 m, sides: {hot: inner, cold: outer}}",
    ),
}


def curved_text(case: str, degree: int, size: float, settings: str, order: int = 1) -> str:
    """Write the model file of a case; ``settings`` go in ``mesh.adaptive``.

    ``order`` is ``mesh.geometric_order``.
    """
    space, regions, source = SOURCES[case]
    materials = "".join(
        f"  m{i}: {{regions: {name}, properties: {{thermal_conductivity: {k} W/(m*K)}}}}\n"
        for i, (name, k) in enumerate(zip(regions.split(", "), (1.0, OUTSIDE), strict=False))
    )
    return f"""\
schema_version: 1
name: {case}_{degree}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [hot, cold]
  source: {source}
mesh: {{max_size: {size} m, geometric_order: {order}, adaptive: {{{settings}}}}}
materials:
{materials}physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 301 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
studies: {{main: {{steps: [{{type: stationary}}]}}}}
output: {{formats: []}}
"""


def heat_flow(case: str) -> float:
    """Exact heat flow from wall to wall, in W (W/m in 2D)."""
    inner = INNER[case]
    if case == "shell":
        return 4 * math.pi / (1 / inner - 1)
    if case == "layers":
        return 2 * math.pi / (math.log(JOINT / inner) + math.log(1 / JOINT) / OUTSIDE)
    return 2 * math.pi * (HEIGHT if case == "pipe" else 1.0) / math.log(1 / inner)


def solve_curved(
    write: Callable[[str, str], Path],
    output: Path,
    case: str,
    degree: int = 1,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
    chords: bool = False,
    order: int = 1,
) -> tuple[Rounds, dict[str, Any], float]:
    """Run a case and measure its true error at each round.

    Parameters
    ----------
    write, output, degree, size, settings
        As in :func:`~adaptive_cases.solve`.
    case : str
        One of :data:`SOURCES`.
    chords : bool, optional
        Leave the new nodes on the chords, as before they followed the sides.
    order : int, optional
        Order of the cells: 1, straight; 2, curved.

    Returns
    -------
    Rounds, dict, float
        The rounds, the run manifest and the relative error of the heat flow on the last mesh.
    """

    def density(context: Any, uh: Any) -> Any:
        import ufl
        from dolfinx import fem

        x = ufl.SpatialCoordinate(context.mesh)
        flow = heat_flow(case)
        if case == "shell":
            r = ufl.sqrt(ufl.dot(x, x))
            slope = -flow / (4 * math.pi) * x / r**3  # k grad T
        else:
            axis = ufl.as_vector([x[0], x[1], *([0.0] if len(x) == 3 else [])])
            per_length = flow / (HEIGHT if case == "pipe" else 1.0)
            slope = -per_length / (2 * math.pi) * axis / ufl.dot(axis, axis)
        conductivity = 1.0
        if case == "layers":  # of the region, not of the radius: they differ by a sliver
            from omphys.domain.shared import Identifier

            conductivity = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
            for region, value in (("low", 1.0), ("high", OUTSIDE)):
                cells = context.cell_tags.find(context.region_tag(Identifier(region)))
                conductivity.x.array[cells] = value
        error = slope / conductivity - ufl.grad(uh)
        return conductivity * ufl.inner(error, error)

    text = curved_text(case, degree, size, settings, order)
    name = f"{case}_{degree}"
    if chords:
        from omphys.infrastructure.gmsh import common

        with mock.patch.object(common, "curved_shape", return_value=None):
            rounds, manifest = measure(write, output, name, text, density)
    else:
        rounds, manifest = measure(write, output, name, text, density)
    [flow] = [
        abs(q["value"])
        for q in manifest["boundary_quantities"]
        if q["boundary"] == "cold" and q["unit"].startswith("W")
    ]
    return rounds, manifest, flow / heat_flow(case) - 1
