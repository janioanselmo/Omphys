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
    import compare  # type: ignore[import-not-found]
    from mpi4py import MPI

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


def test_stress_near_zero_in_the_strip(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stress passes through zero near 3 mm above the cool face (ADR 0079).

    With the von Mises stress projected as a root, one probe there read -9.0 MPa.
    """
    monkeypatch.syspath_prepend(str(OPEN))
    monkeypatch.setattr(sys, "path", list(sys.path))
    import compare
    from mpi4py import MPI

    points = {"low": (20.0, 3.0), "bottom": (20.0, 0.0)}  # mm
    monkeypatch.setattr(compare.exact.two_steels, "STRIP_POINTS", points)
    exact = compare.exact.strip()
    text = compare.two_steels.VARIANTS["strip_h2"]("strip_h2")
    head, _ = text.split("probes:\n")
    probes = "  low: {point: [20 mm, 3 mm]}\n  bottom: {point: [20 mm, 0 mm]}\n"
    assert "stress_field: discontinuous" in head
    name = "strip_low"
    report = run(write_model(name, f"{head}probes:\n{probes}"), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    world = MPI.COMM_WORLD
    found = None
    if world.rank == 0:
        table = shared_dir / name / "main_solid_von_mises_stress_probes.csv"
        rows = [line.split(",") for line in table.read_text(encoding="utf-8").splitlines()[1:]]
        found = {row[1]: float(row[-1]) for row in rows}
    found = world.bcast(found, root=0)
    print(f"strip: {found}, exact {exact}")
    assert exact["vm_low"] == pytest.approx(33.9e6, rel=2e-3)
    assert found["low"] == pytest.approx(exact["vm_low"], rel=5e-2)
    [stress] = [f for f in report.manifest["fields"] if f["name"] == "von_mises_stress"]
    assert stress["min"] >= 0
