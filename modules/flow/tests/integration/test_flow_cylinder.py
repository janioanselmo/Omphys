"""Steady flow past a cylinder in a channel at Re 20, case 2D-1 of the DFG benchmark.

M. Schaefer and S. Turek, "Benchmark computations of laminar flow around a cylinder", Notes on
Numerical Fluid Mechanics 52, 547-566, 1996, table 3, and the values of FeatFlow. The model is that
of ``benchmarks/validation/cylinder_vortex_shedding``, whose README has the sources, a study of the
mesh and the periodic flow at Re 100, too long for a test.

The check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = (
    Path(__file__).parents[4]
    / "benchmarks"
    / "validation"
    / "cylinder_vortex_shedding"
    / "steady.yaml"
)
DRAG, LIFT, DIFFERENCE = 5.57953523384, 0.010618948146, 0.11752016697
"""FeatFlow; the pressure difference in Pa."""
SIZES = {"near": "3 mm", "wake": "9 mm", "far": "20 mm"}
"""Half those of the model, with which the lift and the pressure difference are not converged:
0.01024 and 0.11687 Pa, outside the published intervals (the study of the README)."""


def test_the_forces_on_a_cylinder(shared_dir: Path) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    report = run(MODEL, shared_dir / "results", parameters=SIZES)
    assert report.ok and report.result is not None, [str(p) for p in report.problems]
    forces = {
        q.name: q.value for q in report.result.boundary_quantities if q.boundary == "cylinder"
    }
    dynamic = 0.2**2 * 0.1 / 2  # density 1 kg/m^3, mean velocity 0.2 m/s, diameter 0.1 m
    drag, lift = forces["force_x"] / dynamic, forces["force_y"] / dynamic
    difference = None
    if comm.rank == 0:
        file = shared_dir / "results" / "steady_flow_pressure_probes.csv"
        with file.open(encoding="utf-8", newline="") as stream:
            pressure = {r["probe"]: float(r["pressure [Pa]"]) for r in csv.DictReader(stream)}
        difference = pressure["front"] - pressure["back"]
    difference = comm.bcast(difference, root=0)
    assert difference is not None
    print(drag, lift, difference)
    # the published intervals
    assert 5.57 <= drag <= 5.59
    assert 0.0104 <= lift <= 0.0110
    assert 0.1172 <= difference <= 0.1176
    # and, more strictly, the converged values: 0.0005, 0.006 and 0.14 % away
    assert drag == pytest.approx(DRAG, rel=5e-5)
    assert lift == pytest.approx(LIFT, rel=2e-3)
    assert difference == pytest.approx(DIFFERENCE, rel=2e-3)
