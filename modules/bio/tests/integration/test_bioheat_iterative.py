"""``linear_solver: iterative`` in living tissue: the temperature of the direct solver.

A warm piece of tissue with a tumour in it, whose perfusion is ten times that around it, heated by
a power deposited in the tumour. The perfusion is what bioheat adds to the matrix of the heat
equation: a term without derivatives, which changes from one tissue to the other, and with a table
in temperature also one from its slope, in Newton's Jacobian. Neither takes the symmetry away, so
conjugate gradients solve them; blood that flows through the tissue in a large vessel
(``advection``) does, and GMRES takes over (ADR 0084). Each check also holds under
``mpirun -n 2``.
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
T = "temperature [K]"
T_A = 310.15  # K, of the arterial blood
NOTE = "not symmetric and were solved with GMRES"

MODEL = """\
schema_version: 1
name: tumour
geometry:
  space: 2d
  regions: [healthy, tumour]
  boundaries: [skin, deep]
  source:
    shapes:
      all: {primitive: rectangle, size: [40 mm, 30 mm]}
      t: {primitive: rectangle, size: [10 mm, 8 mm], origin: [12 mm, 10 mm]}
    regions: {healthy: {difference: [all, t]}, tumour: t}
    boundaries: {skin: all.ymax, deep: all.ymin}
mesh: {max_size: 1 mm}
materials:
  healthy:
    regions: healthy
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: 1090 kg/m^3
      heat_capacity: 3421 J/(kg*K)
      metabolic_heat: 400 W/m^3
      blood_perfusion_rate: HEALTHY
  tumour:
    regions: tumour
    properties:
      thermal_conductivity: 0.6 W/(m*K)
      density: 1050 kg/m^3
      heat_capacity: 3700 J/(kg*K)
      metabolic_heat: 4000 W/m^3
      blood_perfusion_rate: TUMOUR
physics:
  tissue:
    type: bioheat
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 310.15 K
INITIAL
    boundary_conditions:
      - {type: temperature, boundaries: deep, temperature: 310.15 K}
      - {type: convection, boundaries: skin, heat_transfer_coefficient: 10 W/(m^2*K),
         external_temperature: 298.15 K}
    sources:
      - {type: heat_source, regions: tumour, power_density: 5e5 W/m^3}
ADVECTION
studies:
  main: {steps: [{STEP, solver: {linear_solver: SOLVER}}]}
probes:
  across: {line: {from: [1 mm, 14 mm], to: [39 mm, 14 mm], points: 9}}
  down: {line: {from: [17 mm, 1 mm], to: [17 mm, 29 mm], points: 9}}
"""


def _table(rate: float) -> str:
    """A perfusion that grows four times with the heat, then falls as the vessels close."""
    values = ", ".join(f"{rate * part!r} 1/s" for part in (1.0, 1.0, 4.0, 0.5))
    return f"{{table: {{temperature: [300 K, 310 K, 316 K, 330 K], value: [{values}]}}}}"


CONSTANT = {"HEALTHY": "1e-3 1/s", "TUMOUR": "1e-2 1/s"}
TABLE = {"HEALTHY": _table(1e-3), "TUMOUR": _table(1e-2)}
FLOWING = {"ADVECTION": "      - {type: advection, velocity_x: 1e-4 m/s, velocity_y: 5e-5 m/s}"}
IN_TIME = {
    "STEP": "type: transient, span: {end: 300 s, step: 60 s}",
    "INITIAL": "    initial: {temperature: 310.15 K}",
}
NOTHING = {"INITIAL": "", "ADVECTION": "", "STEP": "type: stationary"}

CASES: dict[str, tuple[dict[str, str], bool]] = {
    "perfusion": (CONSTANT, False),
    "perfusion_in_time": (CONSTANT | IN_TIME, False),
    "perfusion_table": (TABLE, False),
    "perfusion_table_in_time": (TABLE | IN_TIME, False),
    "perfusion_and_flowing_blood": (CONSTANT | FLOWING, True),
    "perfusion_table_and_flowing_blood": (TABLE | FLOWING, True),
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
def test_the_temperature_is_that_of_the_direct_solver(
    case: str,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
    conjugate_gradients: list[int],
) -> None:
    parts, nonsymmetric = CASES[case]
    fields: dict[str, list[float]] = {}
    flows: dict[str, list[float]] = {}
    notes: dict[str, bool] = {}
    for solver in ("direct", "iterative"):
        text = MODEL
        for name, part in {**NOTHING, **parts, "SOLVER": solver}.items():
            text = text.replace(name, part)
        name = f"{case}_{solver}"
        report: Any = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        [table] = sorted((shared_dir / name).glob("*_probes.csv"))
        fields[solver] = [float(row[T]) - T_A for row in probe_rows(table)]
        flows[solver] = [q.value for q in report.result.boundary_quantities]
        notes[solver] = any(NOTE in n for n in report.manifest["engine"].get("notes", []))
        if solver == "direct":
            assert conjugate_gradients == []

    assert notes == {"direct": False, "iterative": nonsymmetric}
    assert (conjugate_gradients == []) == nonsymmetric
    assert all(iterations > 1 for iterations in conjugate_gradients)
    rise = max(map(abs, fields["direct"]))
    most = max(map(abs, flows["direct"]))
    assert rise > 3.0  # K
    # Alone, conjugate gradients stop by their own residual, at 1e-8 of a right side that has the
    # 310 K of the blood: 6e-7 of the rise was measured, and 4e-6 of the largest flow. Newton's
    # residual and the rounds of GMRES go further: 5e-11 and 6e-13.
    alone = "table" not in case and not nonsymmetric
    field, flow = (1e-5, 5e-5) if alone else (1e-8, 1e-8)
    assert fields["iterative"] == pytest.approx(fields["direct"], abs=field * rise)
    assert flows["iterative"] == pytest.approx(flows["direct"], abs=flow * most)
