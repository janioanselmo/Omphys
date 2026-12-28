"""Adaptive mesh refinement of linear elasticity (ADR 0062), against exact solutions.

``error ~ N^-rate`` in the energy norm, with ``N`` the unknowns: the best rate is ``p/2`` in
2D. At the corner of the L-shaped body uniform meshes give 0.27. The cases are in
``benchmarks/verification/adaptive_mesh/elastic_cases.py``. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from adaptive_cases import measure
from elastic_cases import elastic_model, solve_elastic
from transient_cases import solve_solid

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
SMALL = "target_energy_error: 1e-5, max_cells: {}"


@pytest.mark.parametrize(
    ("degree", "cells", "plane_stress"), [(1, 1500, False), (2, 700, False), (1, 1500, True)]
)
def test_the_best_rate_is_recovered_at_a_corner(
    write_model: Write, shared_dir: Path, degree: int, cells: int, plane_stress: bool
) -> None:
    rounds, _ = solve_elastic(
        write_model,
        shared_dir / "out",
        "corner",
        degree,
        settings=SMALL.format(cells),
        plane_stress=plane_stress,
    )
    assert rounds.rate > 0.9 * degree / 2
    assert all(0.8 < value < 1.1 for value in rounds.efficiency)


def test_uniform_refinement_is_slower_at_a_corner(write_model: Write, shared_dir: Path) -> None:
    settings = SMALL.format(1500) + ", marking: 1"
    rounds, _ = solve_elastic(write_model, shared_dir / "out", "corner", settings=settings)
    assert 0.24 < rounds.rate < 0.32


def test_a_body_that_is_part_of_the_regions(write_model: Write, shared_dir: Path) -> None:
    rounds, manifest = solve_elastic(
        write_model, shared_dir / "out", "filled", settings=SMALL.format(1500)
    )
    assert rounds.rate > 0.45
    assert all(0.8 < value < 1.1 for value in rounds.efficiency)
    assert set(manifest["mesh"]["quality"]["regions"]) == {"first", "second", "third", "fourth"}


@pytest.mark.parametrize(
    ("case", "degree", "cells"),
    [("smooth", 1, 1000), ("smooth", 2, 400), ("column", 1, 1000), ("tube", 1, 1000)],
)
def test_rollers_loads_and_materials(
    write_model: Write, shared_dir: Path, case: str, degree: int, cells: int
) -> None:
    """The components a roller leaves free are estimated on it, and its reaction is not."""
    rounds, _ = solve_elastic(
        write_model, shared_dir / "out", case, degree, settings=SMALL.format(cells)
    )
    assert rounds.rate > 0.94 * degree / 2
    assert all(0.95 < value < 1.2 for value in rounds.efficiency)


def test_3d(write_model: Write, shared_dir: Path) -> None:
    rounds, _ = solve_elastic(
        write_model, shared_dir / "out", "smooth-3d", settings=SMALL.format(4000)
    )
    assert len(rounds.errors) > 2
    assert rounds.errors[-1] < 0.8 * rounds.errors[0]
    assert all(0.7 < value < 1.15 for value in rounds.efficiency)


def test_the_largest_poissons_ratio_that_is_taken(write_model: Write, shared_dir: Path) -> None:
    """At 0.49 the estimate would be half of the error (P2), so it is refused.

    Plane stress has no such limit: the thickness is free to change.
    """
    settings = SMALL.format(500)
    rounds, _ = solve_elastic(
        write_model, shared_dir / "out", "corner", 2, settings=settings, poisson=0.45
    )
    assert all(0.7 < value < 1.1 for value in rounds.efficiency)
    with pytest.raises(RuntimeError, match=r"at most 0\.45, and it is 0\.46 here"):
        solve_elastic(
            write_model, shared_dir / "over", "corner", 2, settings=settings, poisson=0.46
        )
    rounds, _ = solve_elastic(
        write_model,
        shared_dir / "thin",
        "corner",
        2,
        settings=settings,
        poisson=0.49,
        plane_stress=True,
    )
    assert all(0.8 < value < 1.1 for value in rounds.efficiency)


def test_a_condition_that_is_not_declared_is_refused(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``LinearForms.held`` its reaction would pass for an error."""
    from omphys.infrastructure.fenicsx import adaptive

    estimate = adaptive.estimate_error

    def undeclared(context: Any, forms: Any, *rest: Any) -> Any:
        forms.held.pop()
        return estimate(context, forms, *rest)

    monkeypatch.setattr(adaptive, "estimate_error", undeclared)
    with pytest.raises(RuntimeError, match="a value prescribed away from the boundaries"):
        solve_elastic(write_model, shared_dir / "out", "smooth")


LAYERS = """\
schema_version: 1
name: layers
geometry:
  space: {space}
  regions: [low, high]
  boundaries: [walls, base, top]
  source:
    shapes:
      one: {{primitive: {kind}, size: [{sides}, 1 m], origin: [{zeros}, 0 m]}}
      two: {{primitive: {kind}, size: [{sides}, 1 m], origin: [{zeros}, 1 m]}}
    regions: {{low: one, high: two}}
    boundaries:
      walls: [one.xmin, one.xmax, two.xmin, two.xmax]
      base: one.{axis}min
      top: two.{axis}max
mesh: {{max_size: 0.5 m, adaptive: {{target_energy_error: 1e-9}}}}
materials:
  a: {{regions: low, properties: {{youngs_modulus: 2 Pa, poissons_ratio: 0.3}}}}
  b: {{regions: high, properties: {{youngs_modulus: 9 Pa, poissons_ratio: 0.1}}}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: walls, displacement_{wall}: 0 m}}
      - {{type: prescribed_displacement, boundaries: base, displacement_{up}: 1 m}}
      - {{type: pressure, boundaries: top, pressure: 1 Pa}}
studies: {{main: {{steps: [{{type: stationary}}]}}}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric", "3d"])
def test_no_error_is_estimated_where_there_is_none(
    write_model: Write, shared_dir: Path, space: str
) -> None:
    """Two layers pressed between rollers: linear in each, so exact on the first mesh.

    The walls hold one component by a reaction, which the estimate must not take for an
    error. In 3D the two other walls are free, and Poisson's ratio is zero.
    """
    solid = space == "3d"
    text = LAYERS.format(
        space=space,
        kind="box" if solid else "rectangle",
        sides="1 m, 1 m" if solid else "1 m",
        zeros="0 m, 0 m" if solid else "0 m",
        axis="z" if solid else "y",
        wall="r" if space == "2d_axisymmetric" else "x",
        up="y" if space == "2d" else "z",
    )
    if solid:
        text = text.replace("poissons_ratio: 0.3", "poissons_ratio: 0").replace(
            "poissons_ratio: 0.1", "poissons_ratio: 0"
        )
        text = text.replace("displacement_z: 1 m", "displacement_z: 1 m, displacement_y: 0 m")
    report = run(write_model(f"layers_{space}", text), shared_dir / "out")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["stopped_by"] == "target_energy_error"
    [only] = found["rounds"]
    assert only["estimated_relative_energy_error"] < 1e-9


@pytest.mark.parametrize(("case", "plane_stress"), [("corner", True), ("tube", False)])
def test_a_load_that_grows_with_the_time(
    write_model: Write, shared_dir: Path, case: str, plane_stress: bool
) -> None:
    """Quasi-static, in a transient step (ADR 0071): the start of the step does not count."""
    rounds, manifest = solve_solid(
        write_model,
        shared_dir / "out",
        case,
        "span: {end: 0.1 s, step: 0.05 s}",
        size=0.25,
        settings="target_energy_error: 1e-6, max_rounds: 1, marking: 1",
        plane_stress=plane_stress,
    )
    assert rounds.steps == [2, 2]
    assert all(0.85 < value < 1.2 for value in rounds.efficiency)
    assert manifest["engine"]["adaptive"]["norm"] == "energy, integrated over time"


def test_curved_cells_under_pressure(write_model: Write, shared_dir: Path) -> None:
    """A tube in P2 on cells that follow its walls."""
    settings = SMALL.format(1200) + ", marking: 0.5"
    name, text, density = elastic_model("ring", 2, 0.5, settings)
    text = text.replace("mesh: {", "mesh: {geometric_order: 2, ")
    rounds, _ = measure(write_model, shared_dir / "out", name, text, density)
    assert rounds.rate > 0.9
    assert all(0.9 < value < 1.1 for value in rounds.efficiency)
