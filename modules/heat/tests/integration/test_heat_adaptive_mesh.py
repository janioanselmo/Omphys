"""Adaptive mesh refinement of heat transfer (ADR 0062), against exact solutions.

``error ~ N^-rate`` in the energy norm, with ``N`` the unknowns. The best rate is
``p/2`` in 2D for elements of degree ``p``; at the corner of an L-shaped plate uniform
meshes give 1/3 whatever the degree. The whole study, with 3D and P3, is in
``benchmarks/verification/adaptive_mesh``. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from adaptive_cases import CORNER, model_text, solve

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]


@pytest.mark.parametrize(("degree", "cells"), [(1, 3000), (2, 1000)])
def test_the_best_rate_is_recovered_at_a_corner(
    write_model: Write, shared_dir: Path, degree: int, cells: int
) -> None:
    """Measured: 0.52 (P1) and 1.03 (P2), with the estimate at 0.80 to 1.01 of the error."""
    settings = f"target_energy_error: 1e-4, max_cells: {cells}"
    rounds, manifest = solve(
        write_model, shared_dir / "out", "corner", degree=degree, settings=settings
    )
    assert rounds.rate > 0.94 * degree / 2
    assert all(0.7 < value < 1.15 for value in rounds.efficiency)
    assert manifest["mesh"]["quality"]["sicn"]["min"] > 0.4


def test_uniform_refinement_is_slower_at_a_corner(write_model: Write, shared_dir: Path) -> None:
    """``marking: 1`` splits every cell."""
    settings = "target_energy_error: 1e-4, max_cells: 3000, marking: 1"
    rounds, _ = solve(write_model, shared_dir / "out", "corner", settings=settings)
    assert 0.30 < rounds.rate < 0.37


def test_a_smooth_solution_loses_nothing(write_model: Write, shared_dir: Path) -> None:
    settings = "target_energy_error: 1e-4, max_cells: 3000, marking: {}"
    refined, _ = solve(write_model, shared_dir / "a", "smooth", settings=settings.format(0.5))
    uniform, _ = solve(write_model, shared_dir / "b", "smooth", settings=settings.format(1))
    assert all(0.7 < value < 1.15 for value in refined.efficiency)
    # against the error uniform meshes would have with as many unknowns (rate 1/2)
    expected = uniform.errors[-1] * math.sqrt(uniform.unknowns[-1] / refined.unknowns[-1])
    assert refined.errors[-1] < 1.15 * expected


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
mesh: {{max_size: 0.5 m, adaptive: {{target_energy_error: 1e-9}}}}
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


@pytest.mark.parametrize(
    ("space", "kind", "sides", "axis", "degree"),
    [
        ("2d", "rectangle", "1 m", "y", 2),
        ("2d_axisymmetric", "rectangle", "1 m", "y", 1),
        ("3d", "box", "1 m, 1 m", "z", 1),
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
    assert found["stopped_by"] == "target_energy_error"
    [only] = found["rounds"]
    assert only["estimated_relative_energy_error"] < 1e-9
    [field] = report.manifest["fields"]
    assert field["min"] == pytest.approx(320.0)  # 80/4 above the air, then 80/8 and 80/2
    assert field["max"] == pytest.approx(370.0)


def test_a_limit_ends_a_valid_run_with_a_warning(write_model: Write, shared_dir: Path) -> None:
    settings = "target_energy_error: 1e-4, max_rounds: 3"
    rounds, manifest = solve(write_model, shared_dir / "out", "corner", settings=settings)
    found = manifest["engine"]["adaptive"]
    assert found["norm"] == "energy"
    assert found["target_reached"] is False
    assert found["stopped_by"] == "max_rounds"
    assert "did not reach its target: it stopped at max_rounds (3)" in found["warning"]
    assert [r["unknowns"] for r in found["rounds"]] == rounds.unknowns
    assert len(found["rounds"]) == 4  # the first mesh and three refinements
    assert manifest["mesh"]["cells"] == found["rounds"][-1]["cells"]
    assert manifest["mesh"]["vertices"] == rounds.unknowns[-1]
    assert manifest["mesh"]["quality"]["elements"] == manifest["mesh"]["cells"]


def test_a_model_without_it_is_as_before(write_model: Write, shared_dir: Path) -> None:
    text = model_text("corner", "heat", 1, 0.5, "target_energy_error: 0.5")
    plain = text.replace(", adaptive: {target_energy_error: 0.5}", "")
    assert plain != text
    one = run(write_model("plain", plain), shared_dir / "plain")
    two = run(write_model("reached", text), shared_dir / "reached")  # the first mesh is enough
    assert one.ok and two.ok
    assert "adaptive" not in one.manifest["engine"]
    found = two.manifest["engine"]["adaptive"]
    assert found["target_reached"] is True
    assert "warning" not in found
    assert len(found["rounds"]) == 1
    assert one.manifest["mesh"] == two.manifest["mesh"]
    assert one.manifest["geometry"] == two.manifest["geometry"]
    assert [(f["min"], f["max"]) for f in one.manifest["fields"]] == [
        (f["min"], f["max"]) for f in two.manifest["fields"]
    ]


def test_a_nonlinear_conductivity(write_model: Write, shared_dir: Path) -> None:
    """``k = 1 + (T - 300)``: Newton's method at each round, with the corner by Kirchhoff."""
    text = model_text("corner", "heat", 1, 0.25, "target_energy_error: 0.05")
    for old, new in (
        (CORNER, f"(sqrt(1 + 2*{CORNER}) - 1)"),
        (
            "thermal_conductivity: 1.0 W/(m*K)",
            'thermal_conductivity: {expression: "1[W/(m*K)]*(1 + (temperature - 300[K])/1[K])"}',
        ),
        ("output: {formats: []}", "probes:\n  p: {point: [-0.25 m, 0.25 m]}"),
    ):
        assert old in text
        text = text.replace(old, new)
    report = run(write_model("nonlinear", text), shared_dir / "nonlinear")
    assert report.ok, report.problems
    found = report.manifest["engine"]["adaptive"]
    assert found["target_reached"]
    assert len(found["rounds"]) > 2
    corner = math.hypot(0.25, 0.25) ** (2 / 3) * math.sin(2 / 3 * 3 * math.pi / 4)
    [probe] = report.manifest["probes"]
    assert probe["value"] - 300 == pytest.approx(math.sqrt(1 + 2 * corner) - 1, rel=5e-3)


def test_a_curved_boundary_gets_a_note(write_model: Write, shared_dir: Path) -> None:
    """The refined mesh keeps the polygon of the first one, which the estimate cannot see."""
    text = """\
schema_version: 1
name: disc
geometry:
  space: 2d
  regions: [disc]
  boundaries: [rim]
  source: {primitive: disk, radius: 1 m, sides: {rim: outer}}
mesh: {max_size: 0.5 m, adaptive: {target_energy_error: 0.3}}
materials: {m: {regions: disc, properties: {thermal_conductivity: 1 W/(m*K)}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: rim, temperature: 300 K}]
    sources: [{type: heat_source, power_density: 4 W/m^3}]
studies: {main: {steps: [{type: stationary}]}}
output: {formats: []}
"""
    report = run(write_model("disc", text), shared_dir / "disc")
    assert report.ok, report.problems
    notes = report.manifest["engine"]["notes"]
    assert any("1 side(s) of the geometry are curved" in note for note in notes)


@pytest.mark.parametrize(
    ("case", "degree", "cells"), [("filled", 1, 1500), ("cut", 1, 1500), ("filled", 2, 800)]
)
def test_a_physics_on_part_of_the_regions(
    write_model: Write, shared_dir: Path, case: str, degree: int, cells: int
) -> None:
    """The corner is where the physics ends: on named interfaces, or on an insulated cut."""
    settings = f"target_energy_error: 1e-5, max_cells: {cells}"
    rounds, manifest = solve(
        write_model, shared_dir / "out", case, degree=degree, settings=settings
    )
    assert rounds.rate > 0.94 * degree / 2
    assert all(0.7 < value < 1.15 for value in rounds.efficiency)
    assert set(manifest["mesh"]["quality"]["regions"]) == {"first", "second", "third", "fourth"}


def test_a_uniform_mesh_is_slower_on_part_of_the_regions(
    write_model: Write, shared_dir: Path
) -> None:
    settings = "target_energy_error: 1e-4, max_cells: 3000, marking: 1"
    rounds, _ = solve(write_model, shared_dir / "out", "filled", settings=settings)
    assert 0.30 < rounds.rate < 0.37


def test_a_physics_on_part_of_the_regions_in_3d(write_model: Write, shared_dir: Path) -> None:
    settings = "target_energy_error: 1e-4, max_cells: 4000"
    rounds, _ = solve(write_model, shared_dir / "out", "filled-edge", settings=settings)
    assert rounds.errors[-1] < 0.75 * rounds.errors[0]
    assert all(0.65 < value < 1.1 for value in rounds.efficiency)


def test_only_cells_with_the_physics_are_marked(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shares are given to the parent cells: none outside the regions, all of the error inside."""
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import adaptive

    refine, seen = adaptive.refine_mesh, []

    def spied(meshed: object, marked: object) -> object:
        data = meshed.handle  # type: ignore[attr-defined]
        tags = data.cell_tags.values[np.searchsorted(data.cell_tags.indices, marked)]
        off = int(np.count_nonzero(tags == meshed.region_tags["fourth"]))  # type: ignore[attr-defined]
        comm = MPI.COMM_WORLD
        seen.append((comm.allreduce(len(tags), MPI.SUM), comm.allreduce(off, MPI.SUM)))
        return refine(meshed, marked)

    monkeypatch.setattr(adaptive, "refine_mesh", spied)
    settings = "target_energy_error: 1e-4, max_rounds: 3"
    solve(write_model, shared_dir / "out", "filled", settings=settings)
    assert seen
    assert all(marked > 0 and off == 0 for marked, off in seen)
