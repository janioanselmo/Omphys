"""``linear_solver: iterative`` in electrostatics: the results of the direct solver.

A dielectric in a polymer between two plates 30 um apart, with a space charge in the polymer, and
a wire in a hole, without charge or floating with one. What is its own is the size of the numbers:
the matrix has entries of eps_0, 1e-11 F/m, next to ones of a permittivity up to 1e5 times larger,
and with a nanovolt the charges are of 1e-20 C/m and the energy of 1e-29 J/m. A solver that stopped
at a fixed residual would give back its start as the answer (ADR 0029). The matrix is symmetric, so
conjugate gradients solve it. The unit solves that give a floating conductor its potential have a
direct solver of their own; the field is then solved with the one asked for. Each check also holds
under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]
Write = Callable[[str, str], Path]
V = "electric_potential [V]"

MODEL = """\
schema_version: 1
name: filler
geometry:
  space: 2d
  regions: [matrix, filler]
  boundaries: [top, bottom, wire]
  source:
    shapes:
      all: {primitive: rectangle, size: [40 um, 30 um]}
      f: {primitive: rectangle, size: [15 um, 10 um], origin: [5 um, 10 um]}
      w: {primitive: rectangle, size: [5 um, 5 um], origin: [30 um, 12.5 um]}
    regions: {matrix: {difference: [all, f, w]}, filler: f}
    boundaries: {top: all.ymax, bottom: all.ymin, wire: [w.xmin, w.xmax, w.ymin, w.ymax]}
mesh: {max_size: 1 um}
materials:
  matrix: {regions: matrix, properties: {relative_permittivity: 2}}
  filler: {regions: filler, properties: {relative_permittivity: CONTRAST}}
physics:
  es:
    type: electrostatics
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: electric_potential, boundaries: top, electric_potential: VOLTAGE}
      - {type: ground, boundaries: bottom}
WIRE
    sources:
      - {type: space_charge_density, regions: matrix, space_charge_density: CHARGE}
studies:
  main: {steps: [{type: stationary, solver: {linear_solver: SOLVER}}]}
probes:
  up: {line: {from: [12 um, 1 um], to: [13 um, 29 um], points: 9}}
  across: {line: {from: [1 um, 15 um], to: [29 um, 16 um], points: 9}}
"""
WIRE = "      - {type: floating_potential, boundaries: wire, charge: 1e-20 C}"
VOLT = {"VOLTAGE": "1 V", "CHARGE": "1e-2 C/m^3"}
NANOVOLT = {"VOLTAGE": "1 nV", "CHARGE": "1e-11 C/m^3"}
CASES = {
    "water_in_polymer": {**VOLT, "CONTRAST": "80"},
    "strong_contrast": {**VOLT, "CONTRAST": "1e5"},
    "nanovolt": {**NANOVOLT, "CONTRAST": "1e4"},
    "nanovolt_degree_2": {**NANOVOLT, "CONTRAST": "1e4", "DEGREE": "2"},
    "nanovolt_floating_wire": {**NANOVOLT, "CONTRAST": "1e4", "WIRE": WIRE},
}


@pytest.fixture
def conjugate_gradients(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The iterations of every system that conjugate gradients solved, as PETSc counts them."""
    from omphys.infrastructure.fenicsx.krylov import KrylovChoice

    done: list[int] = []
    after = KrylovChoice.after

    def watched(self: Any, solver: Any, b: Any, x: Any) -> None:
        after(self, solver, b, x)
        if solver.getType() == "cg":
            done.append(solver.getIterationNumber())

    monkeypatch.setattr(KrylovChoice, "after", watched)
    return done


@pytest.mark.parametrize("case", CASES)
def test_the_field_is_that_of_the_direct_solver(
    case: str,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
    conjugate_gradients: list[int],
) -> None:
    found: dict[str, dict[str, list[float]]] = {}
    for solver in ("direct", "iterative"):
        text = MODEL
        for name, part in {"DEGREE": "1", "WIRE": "", **CASES[case], "SOLVER": solver}.items():
            text = text.replace(name, part)
        name = f"{case}_{solver}"
        report: Any = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        rows = probe_rows(shared_dir / name / "main_es_probes.csv")
        found[solver] = {
            "potential": [float(row[V]) for row in rows],
            "charge": [q.value for q in report.result.boundary_quantities],
            "energy": [q.value for q in report.result.region_quantities],
        }
        if solver == "direct":
            assert conjugate_gradients == []

    [iterations] = conjugate_gradients
    assert iterations > 5
    for what, direct in found["direct"].items():
        # The solver stops at 1e-8 of its residual. Measured: 3e-7 of the potential, 2e-6 of the
        # largest charge, and 6e-8 of the energy, whose error is of second order.
        size = max(map(abs, direct))
        assert size > 0.0
        assert found["iterative"][what] == pytest.approx(direct, abs=1e-5 * size), what
