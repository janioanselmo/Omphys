"""``linear_solver: iterative`` for equations whose matrix is not symmetric (ADR 0084).

Through ``omphys run``, against the direct solver: convection in both forms, a diffusion tensor
that is not symmetric, a Jacobian that is not (a diffusion that follows the unknown), periodic
sides, waves and two equations in the segregated loop. Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

NOTE = "not symmetric and were solved with GMRES"

MODEL = """\
schema_version: 1
name: square
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.05 m}}
materials: {{}}
physics:
{physics}{constraints}studies:
  main: {{steps: [{{{step}, solver: {{linear_solver: {solver}}}}}]}}
probes:
  low: {{line: {{from: [0 m, 0.12 m], to: [1 m, 0.41 m], points: 11}}}}
  high: {{line: {{from: [0 m, 0.83 m], to: [1 m, 0.57 m], points: 11}}}}
"""
STATIONARY = "type: stationary"
PERIODIC = (
    "constraints:\n"
    "  across: {type: periodic, source: bottom, target: top, translation: [0 m, 1 m]}\n"
)


def _equation(coefficients: str, name: str = "u", initial: bool = False) -> str:
    start = f"    initial: {{{name}: 0}}\n" if initial else ""
    return f"""\
  {name}:
    type: pde
{start}    equation:
      form: coefficient
      field: {name}
      unit: 1
      source_unit: 1/s
      coefficients: {{{coefficients}}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: left, {name}: 1}}
      - {{type: dirichlet, boundaries: right, {name}: 0}}
"""


SOURCE = 'source: {expression: "10[1/s]*sin(2*pi*y/1[m])"}'
CONVECTION = f"diffusion: 1 m^2/s, convection: [30 m/s, 10 m/s], {SOURCE}"
READER = (
    'diffusion: 1 m^2/s, convection: [5 m/s, 0 m/s], absorption: {expression: "10[1/s]*u"}, '
    'source: {expression: "10[1/s]*u"}'
)
CASES: dict[str, tuple[str, str, str]] = {  # physics, constraints, step
    "convection": (_equation(CONVECTION), "", STATIONARY),
    "conservative": (
        _equation(f"diffusion: 1 m^2/s, conservative_convection: [9 m/s, 3 m/s], {SOURCE}"),
        "",
        STATIONARY,
    ),
    "tensor": (
        _equation(f"diffusion: [[1 m^2/s, 0.9 m^2/s], [0 m^2/s, 1 m^2/s]], {SOURCE}"),
        "",
        STATIONARY,
    ),
    "jacobian": (
        _equation(f'diffusion: {{expression: "1[m^2/s]*(1 + 20*u^2)"}}, {SOURCE}'),
        "",
        STATIONARY,
    ),
    "periodic": (_equation(CONVECTION), PERIODIC, STATIONARY),
    "wave": (
        _equation(f"mass: 1 s, {CONVECTION}", initial=True),
        "",
        "type: transient, span: {end: 0.1 s, step: 0.02 s}",
    ),
    "segregated": (_equation(CONVECTION) + _equation(READER, "w"), "", STATIONARY),
}


def _columns(folder: Path) -> list[list[float]]:
    """The values of each field at the probes, on every process."""
    from mpi4py import MPI

    found = []
    if MPI.COMM_WORLD.rank == 0:
        for path in sorted(folder.glob("*_probes.csv")):
            with path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            [name] = [key for key in rows[0] if key.startswith(("u", "w"))]
            found.append([float(row[name]) for row in rows])
    given: list[list[float]] = MPI.COMM_WORLD.bcast(found, root=0)
    return given


@pytest.mark.parametrize("case", CASES)
def test_the_answer_is_that_of_the_direct_solver(
    case: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    if case == "periodic":
        pytest.importorskip("dolfinx_mpc")
    physics, constraints, step = CASES[case]
    fields = {}
    for solver in ("direct", "iterative"):
        name = f"{case}_{solver}"
        text = MODEL.format(physics=physics, constraints=constraints, step=step, solver=solver)
        report: Any = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        notes = report.manifest["engine"].get("notes", [])
        assert any(NOTE in note for note in notes) == (solver == "iterative"), notes
        fields[solver] = _columns(shared_dir / name)
    assert fields["direct"]
    for direct, iterative in zip(fields["direct"], fields["iterative"], strict=True):
        size = max(map(abs, direct))
        assert size > 0.0
        assert iterative == pytest.approx(direct, abs=1e-8 * size)
