"""``linear_solver: iterative`` for a species whose matrix is not symmetric (ADR 0084).

An advection and a partition through ``omphys run``: the field and the flows are those of the
direct solver, the manifest says that GMRES was used, and pure diffusion keeps conjugate
gradients. A system that the solver gives up stops the run, with the advice. Each check also
holds under ``mpirun -n 2``.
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
C = "concentration [mol/m**3]"
NOTE = "not symmetric and were solved with GMRES"

MODEL = """\
schema_version: 1
name: sheet
geometry:
  space: 2d
  regions: [a, b]
  boundaries: [left, right]
  interfaces:
    face: {between: [a, b]}
  source:
    shapes:
      p: {primitive: rectangle, size: [0.5 m, 1 m]}
      q: {primitive: rectangle, size: [0.5 m, 1 m], origin: [0.5 m, 0 m]}
    regions: {a: p, b: q}
    boundaries: {left: p.xmin, right: q.xmax}
mesh: {max_size: 0.05 m}
materials:
  a: {regions: a, properties: {diffusivity: 2e-9 m^2/s}}
  b: {regions: b, properties: {diffusivity: 5e-10 m^2/s}}
physics:
  species:
    type: species_transport
INITIAL
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 3 mol/m^3}
      - {type: concentration, boundaries: right, concentration: 0.5 mol/m^3}
PARTITION
    sources:
      - {type: species_source, production_rate: 1e-9 mol/(m^3*s)}
ADVECTION
studies:
  main: {steps: [{STEP, solver: {linear_solver: SOLVER}}]}
probes:
  a: {line: {from: [0 m, 0.31 m], to: [0.4999 m, 0.62 m], points: 9}}
  b: {line: {from: [0.5001 m, 0.31 m], to: [1 m, 0.62 m], points: 9}}
"""

PARTITION = "      - {type: partition, boundaries: face, partition_coefficient: 0.2}"
TRANSIENT = "type: transient, span: {end: 1e7 s, step: 2e6 s}"


def _advection(speed: str) -> str:
    return f"      - {{type: advection, velocity_x: {speed}, velocity_y: {speed}}}"


def _text(solver: str, partition: str = "", advection: str = "", step: str = "") -> str:
    initial = "    initial: {concentration: 0 mol/m^3}" if step else ""
    parts = {
        "INITIAL": initial,
        "PARTITION": partition,
        "ADVECTION": advection,
        "STEP": step or "type: stationary",
        "SOLVER": solver,
    }
    text = MODEL
    for name, part in parts.items():
        text = text.replace(name, part, 1)
    return text


CASES: dict[str, tuple[dict[str, str], bool]] = {
    "diffusion": ({}, False),
    "advection": ({"advection": _advection("1e-8 m/s")}, True),
    # thousands of times the diffusion in a cell: the second preconditioner
    "strong_advection": ({"advection": _advection("1e-4 m/s")}, True),
    "advection_in_time": ({"advection": _advection("1e-8 m/s"), "step": TRANSIENT}, True),
    "partition": ({"partition": PARTITION}, True),
    "partition_in_time": ({"partition": PARTITION, "step": TRANSIENT}, True),
}


@pytest.mark.parametrize("case", CASES)
def test_the_answer_is_that_of_the_direct_solver(
    case: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    parts, nonsymmetric = CASES[case]
    fields: dict[str, list[float]] = {}
    flows: dict[str, list[float]] = {}
    notes: list[str] = []
    for solver in ("direct", "iterative"):
        name = f"{case}_{solver}"
        report: Any = run(write_model(name, _text(solver, **parts)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        [table] = sorted((shared_dir / name).glob("*_probes.csv"))
        fields[solver] = [float(row[C]) for row in probe_rows(table)]
        flows[solver] = [e["value"] for e in report.manifest["boundary_quantities"]]
        notes = report.manifest["engine"].get("notes", [])
        if solver == "direct":
            assert not any(NOTE in note for note in notes)
    assert any(NOTE in note for note in notes) == nonsymmetric, notes
    tolerance = 1e-8 if nonsymmetric else 1e-5
    size = max(map(abs, fields["direct"]))
    assert fields["iterative"] == pytest.approx(fields["direct"], abs=tolerance * size)
    if nonsymmetric:
        most = max(map(abs, flows["direct"]))
        assert flows["iterative"] == pytest.approx(flows["direct"], abs=1e-6 * most)


def test_a_system_that_is_given_up_names_the_way_out(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.infrastructure.fenicsx import krylov

    monkeypatch.setattr(krylov, "MAX_ITERATIONS", 1)
    text = _text("iterative", partition=PARTITION)
    report = run(write_model("strong", text), shared_dir / "strong")
    assert not report.ok
    said = "; ".join(str(p) for p in report.problems)
    assert "matrix that is not symmetric" in said
    assert "use linear_solver: direct" in said
