"""The solves next to a floating conductor run out of the memory MUMPS estimated (ADR 0049).

Two plates of 1 m^2 with a floating plate between them, 2D: the superposition solves, and the
harmonic solves of the forces on the conductors and on a dielectric slab. These solvers have no
prefix in PETSc's options, so that the margin for their factors is set, below zero, by the plain
name; it does not reach the main solve. The same charges and forces as without the error, those
of the plates in closed form, and a note. The check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
OPTION = "mat_mumps_icntl_14"
MODEL = """\
schema_version: 1
name: plates
geometry:
  space: 2d
  regions: [air, slab, metal, above]
  boundaries: [hot, cold]
  interfaces:
    below_plate: {between: [slab, metal]}
    above_plate: {between: [metal, above]}
  source:
    shapes:
      a: {primitive: rectangle, size: [10 mm, 2 mm]}
      s: {primitive: rectangle, size: [10 mm, 2 mm], origin: [0 mm, 2 mm]}
      m: {primitive: rectangle, size: [10 mm, 1 mm], origin: [0 mm, 4 mm]}
      b: {primitive: rectangle, size: [10 mm, 2 mm], origin: [0 mm, 5 mm]}
    regions: {air: a, slab: s, metal: m, above: b}
    boundaries: {hot: a.ymin, cold: b.ymax}
mesh: {max_size: 0.25 mm}
materials:
  vacuum: {regions: [air, above], properties: {relative_permittivity: 1}}
  glass: {regions: slab, properties: {relative_permittivity: 4}}
physics:
  es:
    type: electrostatics
    regions: [air, slab, above]
    options: {maxwell_force: conductors}
    bodies: {slab: slab}
    boundary_conditions:
      - {type: electric_potential, boundaries: hot, electric_potential: 100 V}
      - {type: ground, boundaries: cold}
      - {type: floating_potential, boundaries: [below_plate, above_plate], charge: 0 C}
studies:
  main: {steps: [{type: stationary}]}
output: {formats: []}
"""


def test_the_factorisations_are_repeated(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from petsc4py import PETSc

    def solved(name: str) -> tuple[list[str], dict[tuple[str, str], float]]:
        report = run(write_model(name, MODEL), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        notes = [n for n in report.manifest["engine"].get("notes", []) if "MUMPS" in n]
        found = {(q.name, str(q.boundary)): q.value for q in report.result.boundary_quantities}
        found |= {(q.name, str(q.region)): q.value for q in report.result.region_quantities}
        return notes, found

    notes, expected = solved("plain")
    assert not notes
    database = PETSc.Options()
    database.setValue(OPTION, -80)
    try:
        [note], found = solved("small")
    finally:
        database.delValue(OPTION)
    print(note, found)
    assert "3 factorisation(s)" in note  # superposition, conductors, slab
    flux = EPS0 * 100 / (2e-3 + 2e-3 / 4 + 2e-3)  # C/m^2
    assert found["charge", "hot"] == pytest.approx(flux * 0.01, rel=1e-9)
    assert found["maxwell_force_y", "hot"] == pytest.approx(flux**2 / (2 * EPS0) * 0.01, rel=1e-9)
    largest = max(abs(v) for (n, _), v in expected.items() if n.startswith("maxwell_force"))
    for key, value in expected.items():
        assert found[key] == pytest.approx(value, rel=1e-9, abs=1e-9 * largest)
