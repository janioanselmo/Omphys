"""Buckling of plates under uniaxial compression (ADR 0051, the rest of verification item 4).

The classical (Kirchhoff) plate formula, with ``D = E h^3 / (12 (1 - nu^2))``:

- a wide strip supported on its loaded edges bends into a cylinder:
  ``N = pi^2 D / L^2`` per metre of width (plane strain; the plate's
  ``1 / (1 - nu^2)`` is what tells it from a column);
- a square plate supported on its four edges: ``N = k pi^2 D / b^2``, ``k = 4``
  (3D, a quarter by symmetry).

The supports hold the deflection over the whole edge face and nothing else, and
the solid shears, so at a finite thickness the load is below the formula. The
difference is close to proportional to ``h / L`` and the value extrapolated to a
thin plate is the formula's.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
NU = 0.3
SIGMA = 1e6  # Pa, the reference compression
L = 1.0  # m, length of the strip and side of the plate


def _critical_stress(h: float, k: float) -> float:
    """``k pi^2 E (h / L)^2 / (12 (1 - nu^2))`` in Pa."""
    return k * math.pi**2 * E * (h / L) ** 2 / (12 * (1 - NU**2))


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [plate]
  boundaries: [{names}]
  source:
    primitive: {primitive}
    size: [{size}]
    sides: {{{sides}}}
mesh: {{max_size: {mesh} m}}
materials:
  steel:
    regions: plate
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}, density: 7850 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: traction, boundaries: left, traction_x: 1 MPa}}
{conditions}
studies:
  plate:
    steps:
      - {{type: stationary}}
      - {{type: buckling, modes: 1}}
"""


def _first_factor(
    name: str,
    size: tuple[float, ...],
    mesh: float,
    conditions: tuple[tuple[str, str], ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> float:
    sides = {"left": "xmin", "middle": "xmax"}
    if len(size) == 3:
        sides |= {"side": "ymin", "axis": "ymax"}
    text = MODEL.format(
        name=name,
        space=f"{len(size)}d",
        names=", ".join(sides),
        primitive="rectangle" if len(size) == 2 else "box",
        size=", ".join(f"{s} m" for s in size),
        sides=", ".join(f"{k}: {v}" for k, v in sides.items()),
        mesh=mesh,
        e=E,
        nu=NU,
        conditions="\n".join(
            f"      - {{type: prescribed_displacement, boundaries: {where}, "
            f"displacement_{component}: 0 m}}"
            for where, component in conditions
        ),
    )
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    first = report.result.modes[0]
    assert first.flag == "" and first.residual < 1e-6
    return first.eigenvalue


def test_wide_strip_against_the_cylindrical_bending_load(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    supports = (("left", "y"), ("middle", "x"))
    errors = []
    for h in (0.04, 0.02, 0.01):
        factor = _first_factor(
            f"strip_{round(L / h)}", (L / 2, h), h / 2, supports, write_model, shared_dir
        )
        errors.append(factor * SIGMA / _critical_stress(h, 1) - 1)
    print(f"wide strip, L/h = 25, 50, 100: relative to the plate formula {errors}", flush=True)
    assert errors[0] < errors[1] < errors[2] < 0
    assert abs(errors[-1]) < 3e-3
    assert abs(2 * errors[2] - errors[1]) < 2e-3  # extrapolated to h -> 0


def test_square_plate_supported_on_its_edges(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    supports = (("left", "z"), ("side", "z"), ("middle", "x"), ("axis", "y"))
    errors = []
    for h in (0.04, 0.02):
        size = (L / 2, L / 2, h)
        factor = _first_factor(
            f"square_{round(L / h)}", size, 0.05, supports, write_model, shared_dir
        )
        errors.append(factor * SIGMA / _critical_stress(h, 4) - 1)
    k = 4 * (1 + 2 * errors[1] - errors[0])
    print(f"square plate, b/h = 25, 50: relative to k = 4 {errors}; extrapolated k = {k}")
    assert errors[0] < errors[1] < 0
    assert abs(errors[1]) < 3.5e-2
    assert k == pytest.approx(4, rel=3e-3)
