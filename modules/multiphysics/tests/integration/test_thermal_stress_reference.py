"""Thermal stress of two steels against exact solutions and NGSolve (ADR 0054).

The coarse runs of ``benchmarks/validation/thermal_stress_reference``: conductivity, stiffness and
expansion follow the temperature in the strip and in the pipe. The tolerances are about three times
the differences measured on 2026-12-30 (README of the case), which fall as the mesh is refined.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OPEN = Path(__file__).parents[4] / "benchmarks/validation/thermal_stress_reference/reference_open"
# Relative, by the start of the quantity's name: temperature, displacement, von Mises stress,
# mean hoop stress and axial force.
TOLERANCES = {"T_": 2e-5, "u": 8e-5, "vm_": 3e-2, "hoop_": 4e-4, "reaction_": 1e-7}


@pytest.mark.parametrize("case", ["strip", "cylinder", "joint"])
def test_two_steels(
    case: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(OPEN))
    monkeypatch.setattr(sys, "path", list(sys.path))  # compare.py adds its folders
    from mpi4py import MPI

    import compare  # type: ignore[import-not-found]

    reference = compare.yardsticks(compare.tools.read_json(compare.NGSOLVE))[case]
    name = f"{case}_h2"
    out = shared_dir / name
    report = run(write_model(name, compare.two_steels.VARIANTS[name](name)), out)
    assert report.ok, [str(p) for p in report.problems]
    world = MPI.COMM_WORLD  # rank 0 writes the files
    summary = world.bcast(compare.tools.omphys_summary(out) if world.rank == 0 else None, root=0)
    found = compare.flat(compare.from_summary(case, summary))
    compared = 0
    for start, tolerance in TOLERANCES.items():
        for key in (k for k in reference if k.startswith(start) and k in found and reference[k]):
            assert found[key] == pytest.approx(reference[key], rel=tolerance), key
            compared += 1
    assert compared >= 13
