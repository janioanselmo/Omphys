"""The cell Péclet number of a heat advection that reads fields of other physics (ADR 0040).

The forms are built before a field solved in the same step has values (ADR 0018), so the
number is evaluated after the solve. A bar in 1D with the velocity ``0.1 + 0.9 w`` in m/s and
``w`` uniform: ``w = 1`` in a stationary step, ``w = t / 1 s`` in a transient one. With
``rho c_p / k = 200 s/m^2`` and cells of 0.05 m the number is 5 where ``w = 1``, and 0.5 with
the provisional ``w = 0``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.05 m}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: {k}
      density: 2 kg/m^3
      heat_capacity: 3 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 1 K}}
      - {{type: temperature, boundaries: right, temperature: 0 K}}
    initial: {{temperature: 0 K}}
    sources:
      - {{type: advection, velocity_x: {velocity}{supg}}}
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/s
      coefficients:
        diffusion: 1 m^2/s
        damping: 1
        absorption: {absorption}
        source: {{expression: "1[1/s] + 0[1/(s*K)]*temperature"}}
    initial: {{w: 0}}
studies:
  main: {{steps: [{steps}]{strategy}}}
"""
STATIONARY = "{type: stationary}"
TRANSIENT = "{type: transient, span: {end: 1 s, step: 0.25 s}}"
VELOCITY = '{expression: "0.1[m/s] + 0.9[m/s]*w"}'
OFF = ", streamline_stabilization: 0"


def _text(**given: str) -> str:
    values = {
        "k": "0.03 W/(m*K)",
        "velocity": VELOCITY,
        "supg": OFF,
        "absorption": "1 1/s",
        "steps": STATIONARY,
        "strategy": ", coupling_strategy: segregated",
    }
    return MODEL.format(**{**values, **given})


def _note(path: Path, out: Path) -> str:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    result: Any = report.result
    [note] = [n for n in result.info["notes"] if n.startswith("physics heat: advection")]
    print(note)
    return str(note)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("supg", [OFF, ""], ids=["galerkin", "supg"])
def test_a_velocity_solved_in_the_same_step(
    supg: str, strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _text(supg=supg, strategy=f", coupling_strategy: {strategy}")
    note = _note(write_model("together", text), shared_dir / "out")
    assert "largest cell Péclet number 5 (rho c_p |u| h / 2k)" in note
    assert ("may oscillate" in note) == bool(supg)
    assert ("SUPG on (" in note) == (not supg)


def test_a_conductivity_that_reads_a_field_of_the_same_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``k`` is 0.3 W/(m*K) with the provisional ``w`` and 0.03 W/(m*K) with the solved one."""
    text = _text(k='{expression: "0.3[W/(m*K)] - 0.27[W/(m*K)]*w"}', velocity="1 m/s")
    note = _note(write_model("conductivity", text), shared_dir / "out")
    assert "number 5 (rho" in note
    assert "may oscillate" in note


def test_a_transient_step_gives_the_number_at_its_end(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _text(steps=TRANSIENT, absorption="0 1/s")
    note = _note(write_model("transient", text), shared_dir / "out")
    assert "number 5 at t = 1 s (rho" in note
    assert "may oscillate" in note


def test_a_velocity_solved_in_an_earlier_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    steps = "{type: stationary, physics: [w]}, {type: stationary, physics: [heat]}"
    text = _text(steps=steps, strategy="").replace(" + 0[1/(s*K)]*temperature", "")
    note = _note(write_model("apart", text), shared_dir / "out")
    assert "number 5 (rho" in note
    assert "may oscillate" in note


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("method", ["stationary", "nonlinear"])
def test_an_error_of_a_coupled_formulation_keeps_its_place_in_the_file(
    method: str,
    strategy: str,
    monkeypatch: pytest.MonkeyPatch,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """The run names the line of the value a formulation refuses, in a coupled group too."""
    from omphys.application.ports.simulation import SimulationError
    from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

    where = ("physics", "heat", "sources", 0, "velocity_x")

    def refuse(*_: object) -> None:
        raise SimulationError("not this velocity", where)

    monkeypatch.setattr(HeatFenicsxFormulation, method, refuse)
    text = _text(strategy=f", coupling_strategy: {strategy}")
    report = run(write_model("refused", text), shared_dir / "out")
    [problem] = report.problems
    line = next(i for i, row in enumerate(text.splitlines(), 1) if "velocity_x" in row)
    assert problem.location == where
    assert problem.line == line
    assert "physics heat: not this velocity" in problem.message
