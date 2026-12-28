"""The run notes the largest cell Péclet number above 1 (ADR 0026, consequences).

A 1D convection-diffusion bar, ``beta = 1 m/s`` and ``c = 0.01 m^2/s``: on
cells of length ``h`` the cell Péclet number is ``beta h / (2 c) = 50 h/m``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: peclet_{name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [inlet, outlet]
  source: {{primitive: interval, size: [1 m], sides: {{inlet: xmin, outlet: xmax}}}}
mesh: {{max_size: {size} m}}
materials: {{}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients:
        diffusion: {diffusion}
        convection: [1 m/s]
    boundary_conditions:
      - {{type: dirichlet, boundaries: inlet, u: 1}}
      - {{type: dirichlet, boundaries: outlet, u: 0}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _notes(
    shared_dir: Path, write_model: Callable[[str, str], Path], name: str, **values: object
) -> list[str]:
    path = write_model(name, MODEL.format(name=name, **values))
    report = run(path, shared_dir / name)
    assert report.ok, report.problems
    notes: list[str] = list(report.result.info.get("notes", ()))  # type: ignore[union-attr]
    assert report.manifest["engine"].get("notes", []) == notes
    return notes


def test_coarse_cells_are_noted_with_their_peclet_number(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    notes = _notes(shared_dir, write_model, "coarse", size=0.05, diffusion="0.01 m^2/s")
    [note] = [n for n in notes if "Péclet" in n]
    found = re.search(r"cell Péclet number ([0-9.]+) > 1", note)
    assert found is not None, note
    assert float(found.group(1)) == pytest.approx(2.5, rel=1e-2)
    assert note.startswith("physics u:")


@pytest.mark.parametrize(
    ("size", "diffusion"),
    [
        (0.01, "0.01 m^2/s"),  # Pe_h = 0.5
        (0.05, '{expression: "0.01[m^2/s]*(1 + u^2)"}'),  # nonlinear: not measured
    ],
)
def test_fine_cells_and_nonlinear_diffusion_give_no_note(
    size: float, diffusion: str, shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    notes = _notes(shared_dir, write_model, f"fine_{size}", size=size, diffusion=diffusion)
    assert not [n for n in notes if "Péclet" in n]


COUPLED = """\
schema_version: 1
name: peclet_coupled
geometry:
  space: 1d
  regions: [bar]
  boundaries: [inlet, outlet]
  source: {primitive: interval, size: [1 m], sides: {inlet: xmin, outlet: xmax}}
mesh: {max_size: 0.05 m}
materials: {}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients:
        diffusion: 0.01 m^2/s
        convection: [1 m/s]
        source: {expression: "0.1[1/s]*w"}
    boundary_conditions:
      - {type: dirichlet, boundaries: inlet, u: 1}
      - {type: dirichlet, boundaries: outlet, u: 0}
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/s
      coefficients:
        diffusion: 1 m^2/s
        absorption: 1 1/s
        source: {expression: "0.1[1/s]*u"}
    boundary_conditions:
      - {type: dirichlet, boundaries: [inlet, outlet], w: 0}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_physics_solved_together_note_their_peclet_number_too(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    """``u`` and ``w`` read each other, so they are solved as one coupled group."""
    report = run(write_model("peclet_coupled", COUPLED), shared_dir / "coupled")
    assert report.ok, report.problems
    assert report.result is not None
    assert report.result.info["coupling"][0]["groups"] == [["u", "w"]]
    notes = [n for n in report.result.info.get("notes", ()) if "Péclet" in n]
    assert len(notes) == 1, notes
    assert notes[0].startswith("physics u: largest cell Péclet number 2.5")
    assert report.manifest["engine"]["notes"] == report.result.info["notes"]


def test_the_manifest_records_the_equation_as_solved(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    """ADR 0026, section 7: each coefficient as written, its unit and the form it went to."""
    report = run(write_model("peclet_coupled_manifest", COUPLED), shared_dir / "manifest")
    assert report.ok, report.problems
    u = report.manifest["physics"]["u"]["equation"]
    assert u["coefficients"]["convection"] == {
        "symbol": "beta",
        "value": ["1 m/s"],
        "unit": "m/s",
        "term": "a",
    }
    assert u["coefficients"]["source"]["term"] == "L"  # reads w, not u
    assert u["linear"] is True


RATES = """\
schema_version: 1
name: rates
geometry:
  space: 1d
  regions: [bar]
  boundaries: [ends]
  source: {primitive: interval, size: [1 m], sides: {ends: [xmin, xmax]}}
mesh: {max_size: 0.05 m}
materials: {}
physics:
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/s
      coefficients: {diffusion: 1 m^2/s}
    boundary_conditions: [{type: dirichlet, boundaries: ends, w: 1}]
  u:
    type: pde
    discretization: {degree: 1}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients: {damping: 1, diffusion: 1 m^2/s, convection: [SPEED]}
    boundary_conditions: [{type: dirichlet, boundaries: ends, u: 0}]
studies:
  main:
    steps:
      - {type: stationary, physics: [w]}
      - {type: eigenvalue, modes: 3, physics: [u]}
"""


@pytest.mark.parametrize(
    ("speed", "peclet"),
    [
        ("80 m/s", 2),
        ('{expression: "80[m/s]*w"}', 2),  # of an earlier step, so it is known
        ("30 m/s", None),
    ],
)
def test_decay_rates_on_coarse_cells_are_noted(
    speed: str, peclet: int | None, shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    """Exact ``v^2 / 4 + pi^2``; above 1 the first rate is ``3 / h^2``, whatever the velocity.

    The flag of the first mode stays empty: it knows nothing of the mesh (ADR 0051).
    """
    report = run(write_model("rates", RATES.replace("SPEED", speed)), shared_dir / "rates")
    assert report.ok, report.problems
    first = report.manifest["modes"][0]
    notes = [n for n in report.manifest["engine"].get("notes", []) if "Péclet" in n]
    if peclet is None:
        assert not notes
        assert first["decay_rate"] == pytest.approx(15**2 + math.pi**2, rel=0.06)
        return
    [note] = notes  # once, for three modes
    assert note.startswith(f"physics u: largest cell Péclet number {peclet} > 1: ")
    assert "the decay rates may be far off" in note and "solution may oscillate" not in note
    assert first["decay_rate"] == pytest.approx(1200, rel=1e-4)
    assert first["decay_rate"] < 0.8 * (40**2 + math.pi**2)
    assert first["flag"] == ""
