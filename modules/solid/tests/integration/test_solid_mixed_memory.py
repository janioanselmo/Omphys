"""The first acceleration of the mixed form runs out of the memory MUMPS estimated (``direct``).

The error is made with PETSc's option for the margin, below zero, which that solver shares with
the time steps: the same motion as without it, and a note. The check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OPTION = "omphys_main_solid_mat_mumps_icntl_14"
MODEL = """\
schema_version: 1
name: block
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 0.06 m}
materials:
  m:
    regions: body
    properties: {youngs_modulus: 3 Pa, poissons_ratio: 0.5, density: 1 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    options: {formulation: mixed}
    discretization: {degree: 2}
    dynamics: dynamic
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m, displacement_y: 0 m}
      - {type: traction, boundaries: right, traction_y: 0.01 Pa}
studies:
  main: {steps: [{type: transient, span: {end: 0.02 s, step: 0.01 s}}]}
output: {formats: []}
"""


def test_the_first_acceleration(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    from petsc4py import PETSc

    def solved(name: str) -> tuple[list[str], list[float]]:
        report = run(write_model(name, MODEL), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        notes = [n for n in report.manifest["engine"].get("notes", []) if "MUMPS" in n]
        return notes, [v for f in report.result.fields for v in (f.minimum, f.maximum)]

    notes, expected = solved("plain")
    assert not notes
    database = PETSc.Options()
    database.setValue(OPTION, -80)
    try:
        [note], found = solved("small")
    finally:
        database.delValue(OPTION)
    print(note)
    assert "2 factorisation(s)" in note  # the first acceleration and the step
    assert found == pytest.approx(expected, rel=1e-9)
