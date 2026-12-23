"""Decay rates of a periodic and of an antiperiodic strip (ADR 0052, rest of PR 4).

``[0, L] x [0, H]``, tied from x = 0 to x = L. With ``alpha = k / (rho c_p)`` the rates are
``alpha (p^2 + q^2)``: ``p = 2 pi m / L`` (periodic, m = 0, 1, ...) or ``(2m - 1) pi / L``
(antiperiodic, m = 1, 2, ...), each p > 0 twice (sine and cosine);
``q = n pi / H``, with n = 1, 2, ... for T fixed on y = 0 and H, n = 0, 1, ... when
insulated (the first periodic rate is then zero). The whole list is compared in
order, so that a missing mode, a missing pair or a spurious rate shows. The error falls
as ``h^4`` (P2). Matching and interpolated target nodes; serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

LENGTH, HEIGHT, ALPHA = 1.0, 0.6, 1e-3  # m, m, m^2/s
COUNT = 12

MODEL = """\
schema_version: 1
name: strip
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom, top]
  source: @SOURCE@
@MESH@
constraints:
  tie:
    type: periodic
    source: left
    target: right
    translation: [1 m, 0 m]
    antiperiodic: @ANTI@
materials:
  m:
    regions: strip
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 2}
@WALLS@
studies:
  modes: {steps: [{type: eigenvalue, modes: @COUNT@}]}
"""
RECTANGLE = (
    "{primitive: rectangle, size: [1 m, 0.6 m], "
    "sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}}"
)
WALLS = """\
    boundary_conditions:
      - {type: temperature, boundaries: [bottom, top], temperature: 300 K}"""


def _exact(antiperiodic: bool, fixed: bool) -> list[float]:
    """Return the first rates, in 1/s, with their multiplicity."""
    rates = []
    for n in range(1 if fixed else 0, 12):
        across = (n * math.pi / HEIGHT) ** 2
        for m in range(1 if antiperiodic else 0, 12):
            along = (2 * m - 1 if antiperiodic else 2 * m) * math.pi / LENGTH
            rates += [ALPHA * (along**2 + across)] * (2 if along else 1)
    return sorted(rates)[:COUNT]


def _uneven(folder: Path) -> str:
    """Write a strip with 12 facets on the left and 17 on the right (rank 0)."""
    from mpi4py import MPI

    path = folder / "uneven.msh"
    if MPI.COMM_WORLD.rank == 0:
        import gmsh

        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            geo = gmsh.model.geo
            corners = [(0, 0), (LENGTH, 0), (LENGTH, HEIGHT), (0, HEIGHT)]
            points = [geo.addPoint(x, y, 0, 0.05) for x, y in corners]
            sides = [geo.addLine(points[i], points[(i + 1) % 4]) for i in range(4)]
            surface = geo.addPlaneSurface([geo.addCurveLoop(sides)])
            geo.synchronize()
            gmsh.model.mesh.setTransfiniteCurve(sides[3], 13)
            gmsh.model.mesh.setTransfiniteCurve(sides[1], 18)
            for name, tag in zip(("bottom", "right", "top", "left"), sides, strict=True):
                gmsh.model.addPhysicalGroup(1, [tag], name=name)
            gmsh.model.addPhysicalGroup(2, [surface], name="strip")
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()
    return path.name


@pytest.fixture
def rates(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., Any]:
    """Solve a strip; return its rates and the report."""

    def solve(name: str, antiperiodic: bool, fixed: bool, h: float = 0.1, mesh: str = "") -> Any:
        text = MODEL.replace("@SOURCE@", f"{{mesh: {mesh}}}" if mesh else RECTANGLE)
        text = text.replace("@MESH@", "" if mesh else f"mesh: {{max_size: {h} m}}")
        text = text.replace("@ANTI@", str(antiperiodic).lower())
        text = text.replace("@WALLS@", WALLS if fixed else "")
        text = text.replace("@COUNT@", str(COUNT))
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        return [m.eigenvalue for m in report.result.modes], report

    return solve


@pytest.mark.parametrize("fixed", [True, False], ids=["fixed", "insulated"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_every_rate_with_its_multiplicity(
    antiperiodic: bool, fixed: bool, rates: Callable[..., Any]
) -> None:
    exact = _exact(antiperiodic, fixed)
    errors = []
    for h in (0.1, 0.05):
        found, report = rates(f"strip_{h}", antiperiodic, fixed, h)
        assert len(found) == COUNT
        gaps = [abs(a - b) for a, b in zip(found, exact, strict=True)]
        errors.append(max(gaps) / exact[-1])
    zero = not antiperiodic and not fixed
    assert (abs(found[0]) < 1e-10 * exact[-1]) == zero
    rate = math.log2(errors[0] / errors[1])
    print(f"antiperiodic {antiperiodic}, fixed {fixed}: errors {errors}, order {rate:.2f}")
    assert errors[1] < 1e-3
    assert rate > 3.5
    [entry] = report.manifest["engine"]["constraints"]
    assert (entry["physics"], entry["study"], entry["step"]) == ("heat", "modes", 1)
    assert entry["constraints"][0]["antiperiodic"] is antiperiodic
    assert not any("constraint" in note for note in report.manifest["engine"].get("notes", []))


@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_rates_on_sides_that_do_not_match(
    antiperiodic: bool, rates: Callable[..., Any], shared_dir: Path
) -> None:
    mesh = _uneven(shared_dir)
    found, report = rates("uneven", antiperiodic, True, mesh=mesh)
    [entry] = report.manifest["engine"]["constraints"]
    assert entry["masters"] == "interpolated"
    gaps = [abs(a / b - 1) for a, b in zip(found, _exact(antiperiodic, True), strict=True)]
    print(f"antiperiodic {antiperiodic}, sides that do not match: {max(gaps):.1e}")
    assert max(gaps) < 1e-3
