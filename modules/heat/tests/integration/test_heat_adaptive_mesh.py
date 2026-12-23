"""Adaptive mesh refinement (ADR 0062), against exact solutions.

The true error is measured in the energy norm at every round, next to the
estimated one, and its rate against the unknowns ``N``, ``error ~ N^-rate``. The
best possible is ``p/d``, with ``p`` the degree and ``d`` the dimension; on
uniform meshes a re-entrant corner allows 1/3 in 2D whatever the degree.

- ``corner``: ``r^(2/3) sin(2 phi/3)`` in an L-shaped plate.
- ``quadrants``: ``r^(1/2) mu(phi)`` where four quadrants of conductivities
  ``R, 1, R, 1`` meet (Kellogg 1974), so it also tests a jump of the coefficient.
- ``smooth``: ``sin(pi x) exp(y)`` with its source.
- ``edge``: the corner extruded, in 3D; an edge singularity.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import adaptive
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh:
  max_size: {size} m
  adaptive: {{{adaptive}}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: temperature
        boundaries: outer
        temperature: {{expression: "300[K] + 1[K]*({exact})"}}
{extra}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""

ANGLE = "(atan2(y, x) + if(y < 0[m], 2*pi, 0))"
CORNER = f"(sqrt(x^2 + y^2)/1[m])^(2/3)*sin(2/3*{ANGLE})"
SMOOTH = "sin(pi*x/1[m])*exp(y/1[m])"

GAMMA = 0.5
RATIO = 1 / math.tan(math.pi * GAMMA / 4) ** 2
RHO, SIGMA = math.pi / 4, math.pi / 4 - math.pi / (2 * GAMMA)


def _quadrants() -> str:
    half, full = math.pi / 2, math.pi
    parts = [
        (math.cos((half - SIGMA) * GAMMA), half - RHO),
        (math.cos(RHO * GAMMA), full - SIGMA),
        (math.cos(SIGMA * GAMMA), full + RHO),
        (math.cos((half - RHO) * GAMMA), 3 * half + SIGMA),
    ]
    waves = [f"({a!r})*cos(({ANGLE} - ({shift!r}))*{GAMMA})" for a, shift in parts]
    chosen = (
        f"if(y >= 0[m], if(x > 0[m], {waves[0]}, {waves[1]}), if(x < 0[m], {waves[2]}, {waves[3]}))"
    )
    return f"(sqrt(x^2 + y^2)/1[m])^{GAMMA}*{chosen}"


L_SHAPE = """\
  space: {space}
  regions: [plate]
  boundaries: [outer]
  source:
    shapes:
      square: {{primitive: {kind}, size: [2 m, 2 m{height}], origin: [-1 m, -1 m{base}]}}
      notch: {{primitive: {kind}, size: [1 m, 1 m{height}], origin: [0 m, -1 m{base}]}}
    regions: {{plate: {{difference: [square, notch]}}}}
    boundaries:
      outer: [square.xmin, square.xmax, square.ymin, square.ymax, notch.xmin, notch.ymax{ends}]
"""
QUADRANTS = """\
  space: 2d
  regions: [first, second, third, fourth]
  boundaries: [outer]
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, 0 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [-1 m, 0 m]}
      c: {primitive: rectangle, size: [1 m, 1 m], origin: [-1 m, -1 m]}
      d: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, -1 m]}
    regions: {first: a, second: b, third: c, fourth: d}
    boundaries:
      outer: [a.xmax, a.ymax, b.xmin, b.ymax, c.xmin, c.ymin, d.xmax, d.ymin]
"""
UNIT = "  m: {regions: [%s], properties: {thermal_conductivity: %r W/(m*K)}}\n"
PLATE = UNIT % ("plate", 1.0)
SOURCE = """\
    sources:
      - type: heat_source
        regions: plate
        power_density: {expression: "(pi^2 - 1)*1[W/m^3]*(%s)"}
"""


def _case(name: str, degree: int, size: float, settings: str) -> str:
    flat = {"space": "2d", "kind": "rectangle", "height": "", "base": "", "ends": ""}
    solid = {
        "space": "3d",
        "kind": "box",
        "height": ", 1 m",
        "base": ", 0 m",
        "ends": ", square.zmin, square.zmax",
    }
    geometry, exact, materials, extra = {
        "corner": (L_SHAPE.format(**flat), CORNER, PLATE, ""),
        "smooth": (L_SHAPE.format(**flat), SMOOTH, PLATE, SOURCE % SMOOTH),
        "edge": (L_SHAPE.format(**solid), CORNER, PLATE, ""),
        "quadrants": (
            QUADRANTS,
            _quadrants(),
            UNIT % ("first, third", RATIO) + UNIT.replace("  m", "  n") % ("second, fourth", 1.0),
            "",
        ),
    }[name]
    return MODEL.format(
        name=f"{name}_{degree}",
        geometry=geometry.rstrip(),
        size=size,
        adaptive=settings,
        materials=materials.rstrip(),
        degree=degree,
        exact=exact,
        extra=extra.rstrip(),
    )


def _exact(name: str, x: Any) -> Any:
    """The exact temperature in UFL, from the text the model gets."""
    import ufl

    text = {"corner": CORNER, "edge": CORNER, "smooth": SMOOTH, "quadrants": _quadrants()}[name]
    text = text.replace("^", "**").replace("[m]", "").replace("if(", "choose(")
    scope = {
        "x": x[0],
        "y": x[1],
        "pi": math.pi,
        "sqrt": ufl.sqrt,
        "sin": ufl.sin,
        "cos": ufl.cos,
        "exp": ufl.exp,
        "atan2": ufl.atan2,
        "choose": ufl.conditional,
    }
    return 300 + eval(text, {"__builtins__": {}}, scope)


@dataclass
class Rounds:
    """Unknowns, true error and estimated error of each round."""

    unknowns: list[int] = field(default_factory=list)
    errors: list[float] = field(default_factory=list)
    estimates: list[float] = field(default_factory=list)

    @property
    def rate(self) -> float:
        """Least-squares rate over the second half of the rounds."""
        half = len(self.unknowns) // 2
        points = [
            (math.log(n), math.log(e))
            for n, e in zip(self.unknowns[half:], self.errors[half:], strict=True)
        ]
        mean_n = sum(p[0] for p in points) / len(points)
        mean_e = sum(p[1] for p in points) / len(points)
        return -sum((n - mean_n) * (e - mean_e) for n, e in points) / sum(
            (n - mean_n) ** 2 for n, _ in points
        )

    @property
    def efficiency(self) -> list[float]:
        """Estimated over true error."""
        return [a / b for a, b in zip(self.estimates, self.errors, strict=True)]


@pytest.fixture
def study(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., tuple[Rounds, dict[str, Any]]]:
    """Run a case; return its rounds with the true errors, and the manifest."""
    estimate = adaptive.estimate_error

    def solve(name: str, degree: int, size: float, settings: str) -> tuple[Rounds, dict[str, Any]]:
        rounds = Rounds()

        def spy(context: Any, forms: Any, residual: Any, setup: Any, uh: Any) -> Any:
            import ufl
            from dolfinx import fem
            from mpi4py import MPI

            found = estimate(context, forms, residual, setup, uh)
            x = ufl.SpatialCoordinate(context.mesh)
            conductivity = 1.0
            if name == "quadrants":
                conductivity = ufl.conditional(ufl.gt(x[0] * x[1], 0), RATIO, 1.0)
            slope = ufl.grad(_exact(name, x) - uh)
            dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
            local = fem.assemble_scalar(fem.form(conductivity * ufl.inner(slope, slope) * dx))
            rounds.errors.append(math.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
            rounds.estimates.append(found.energy)
            rounds.unknowns.append(found.unknowns)
            return found

        monkeypatch.setattr(adaptive, "estimate_error", spy)
        path = write_model(f"{name}_{degree}", _case(name, degree, size, settings))
        report = run(path, shared_dir / f"out_{name}_{degree}")
        assert report.ok, report.problems
        manifest = json.loads(json.dumps(report.manifest))
        print(
            f"\n{name} P{degree} [{settings}]: rounds {len(rounds.errors)}, "
            f"N {rounds.unknowns[0]} -> {rounds.unknowns[-1]}, error {rounds.errors[-1]:.3e}, "
            f"rate {rounds.rate:.3f}, efficiency "
            + " ".join(f"{value:.2f}" for value in rounds.efficiency)
        )
        return rounds, manifest

    return solve


SETTINGS = "target_error: 0.0001, max_cells: {cells}, max_rounds: 30, marking: {marking}"


@pytest.mark.parametrize(
    ("name", "degree", "size", "cells", "best", "uniform"),
    [
        ("corner", 1, 0.5, 6000, 1 / 2, 0.36),
        ("corner", 2, 0.5, 2000, 1.0, 0.36),
        ("quadrants", 1, 0.5, 4000, 1 / 2, 0.30),
    ],
)
def test_the_best_rate_is_recovered_at_a_singularity(
    study: Callable[..., tuple[Rounds, dict[str, Any]]],
    name: str,
    degree: int,
    size: float,
    cells: int,
    best: float,
    uniform: float,
) -> None:
    refined, _ = study(name, degree, size, SETTINGS.format(cells=cells, marking=0.5))
    assert refined.rate > 0.94 * best
    assert all(0.55 < value < 1.15 for value in refined.efficiency)
    everywhere, _ = study(name, degree, size, SETTINGS.format(cells=cells, marking=1.0))
    assert everywhere.rate < uniform
    assert refined.errors[-1] < 0.6 * everywhere.errors[-1]


@pytest.mark.parametrize(("degree", "cells"), [(1, 4000), (2, 2000)])
def test_a_smooth_solution_loses_nothing(
    study: Callable[..., tuple[Rounds, dict[str, Any]]], degree: int, cells: int
) -> None:
    refined, _ = study("smooth", degree, 0.5, SETTINGS.format(cells=cells, marking=0.5))
    everywhere, _ = study("smooth", degree, 0.5, SETTINGS.format(cells=cells, marking=1.0))
    assert refined.rate > 0.94 * degree / 2
    assert all(0.55 < value < 1.15 for value in refined.efficiency)
    # the error the uniform meshes would have with as many unknowns
    ratio = everywhere.unknowns[-1] / refined.unknowns[-1]
    assert refined.errors[-1] < 1.15 * everywhere.errors[-1] * ratio ** (degree / 2)


def test_an_edge_in_3d(study: Callable[..., tuple[Rounds, dict[str, Any]]]) -> None:
    refined, manifest = study("edge", 1, 0.5, SETTINGS.format(cells=12000, marking=0.5))
    everywhere, _ = study("edge", 1, 0.5, SETTINGS.format(cells=12000, marking=1.0))
    ratio = everywhere.unknowns[-1] / refined.unknowns[-1]
    assert refined.errors[-1] < everywhere.errors[-1] * ratio ** (1 / 3)
    assert all(0.5 < value < 1.3 for value in refined.efficiency)
    assert manifest["mesh"]["quality"]["sicn"]["min"] > 0.1


LAYERS = """\
schema_version: 1
name: layers
geometry:
  space: {space}
  regions: [low, high]
  boundaries: [heated, cooled]
  source:
    shapes:
      one: {{primitive: {kind}, size: [{sides}, 1 m], origin: [{zeros}, 0 m]}}
      two: {{primitive: {kind}, size: [{sides}, 1 m], origin: [{zeros}, 1 m]}}
    regions: {{low: one, high: two}}
    boundaries: {{heated: one.{axis}min, cooled: two.{axis}max}}
mesh: {{max_size: 0.5 m, adaptive: {{target_error: 1e-9}}}}
materials:
  a: {{regions: low, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
  b: {{regions: high, properties: {{thermal_conductivity: 8 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: heat_flux, boundaries: heated, heat_flux: 80 W/m^2}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 4 W/(m^2*K)
        external_temperature: 300 K
studies: {{main: {{steps: [{{type: stationary}}]}}}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize(
    ("space", "kind", "sides", "axis"),
    [
        ("2d", "rectangle", "1 m", "y"),
        ("2d_axisymmetric", "rectangle", "1 m", "z"),
        ("3d", "box", "1 m, 1 m", "z"),
    ],
)
def test_no_error_is_estimated_where_there_is_none(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    space: str,
    kind: str,
    sides: str,
    axis: str,
    degree: int,
) -> None:
    """Flux, two layers and convection: linear in each layer, so exact on the first mesh.

    A flux, a jump of the gradient or a film coefficient that the estimator
    missed would show here as an error.
    """
    text = LAYERS.format(
        space=space,
        kind=kind,
        sides=sides,
        zeros=sides.replace("1", "0"),
        axis=axis,
        degree=degree,
    )
    report = run(write_model(f"layers_{space}_{degree}", text), shared_dir / "out")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["stopped_by"] == "target_error"
    [only] = found["rounds"]
    assert only["estimated_relative_error"] < 1e-9
    [field] = report.manifest["fields"]
    assert field["min"] == pytest.approx(320.0)  # 80/4 above the air, then 80/8 and 80/2
    assert field["max"] == pytest.approx(370.0)


def test_the_manifest_records_the_rounds_and_the_last_mesh(
    study: Callable[..., tuple[Rounds, dict[str, Any]]],
) -> None:
    rounds, manifest = study("corner", 1, 0.5, "target_error: 0.0001, max_rounds: 3")
    found = manifest["engine"]["adaptive"]
    assert found["stopped_by"] == "max_rounds"
    assert [r["unknowns"] for r in found["rounds"]] == rounds.unknowns
    assert len(found["rounds"]) == 4  # the first mesh and three refinements
    assert manifest["mesh"]["cells"] == found["rounds"][-1]["cells"]
    assert manifest["mesh"]["vertices"] == rounds.unknowns[-1]
    assert manifest["mesh"]["quality"]["elements"] == manifest["mesh"]["cells"]
    assert any("mesh.adaptive stopped at max_rounds (3)" in n for n in manifest["engine"]["notes"])


def test_a_model_without_it_is_as_before(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _case("corner", 1, 0.5, "target_error: 0.5")
    plain = "\n".join(line for line in text.splitlines() if "adaptive" not in line)
    one = run(write_model("plain", plain), shared_dir / "plain")
    two = run(write_model("reached", text), shared_dir / "reached")  # 1st mesh is enough
    assert one.ok and two.ok
    assert "adaptive" not in one.manifest["engine"]
    assert len(two.manifest["engine"]["adaptive"]["rounds"]) == 1
    assert one.manifest["mesh"] == two.manifest["mesh"]
    assert [(f["min"], f["max"]) for f in one.manifest["fields"]] == [
        (f["min"], f["max"]) for f in two.manifest["fields"]
    ]


def test_a_nonlinear_conductivity(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``k = 1 + (T - 300)``: Newton's method at each round; Kirchhoff's transform is the corner's.

    The heat through the outer sides sums to zero and the target is reached.
    """
    exact = f"(sqrt(1 + 2*{CORNER}) - 1)"
    text = _case("corner", 1, 0.25, "target_error: 0.03").replace(CORNER, exact)
    text = text.replace(
        "thermal_conductivity: 1.0 W/(m*K)",
        'thermal_conductivity: {expression: "1[W/(m*K)]*(1 + (temperature - 300[K])/1[K])"}',
    )
    text = text.replace("output: {formats: []}", "probes:\n  p: {point: [-0.25 m, 0.25 m]}")
    report = run(write_model("nonlinear", text), shared_dir / "nonlinear")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["stopped_by"] == "target_error"
    assert len(found["rounds"]) > 3
    corner = math.hypot(0.25, 0.25) ** (2 / 3) * math.sin(2 / 3 * 3 * math.pi / 4)
    [probe] = report.manifest["probes"]
    assert probe["value"] - 300 == pytest.approx(math.sqrt(1 + 2 * corner) - 1, rel=5e-3)
