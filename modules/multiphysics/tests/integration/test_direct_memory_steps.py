"""Linear time steps whose direct solver runs out of the memory it estimated (``direct``).

The error is made with PETSc's option for the margin, below zero. Heat alone (theta method), a
solid alone and a heated solid with inertia (generalized-alpha), these with the mass matrix of
the first acceleration too: the same results as without the error, and a note. Each check holds
under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import RunReport, run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 0.04 m}
materials:
  steel:
    regions: plate
    properties:
      youngs_modulus: 200 GPa
      poissons_ratio: 0.3
      density: 7850 kg/m^3
      thermal_expansion_coefficient: 12e-6 1/K
      thermal_conductivity: 50 W/(m*K)
      heat_capacity: 500 J/(kg*K)
physics:
"""
HEAT = """\
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    initial: {temperature: 393.15 K}
    boundary_conditions: [{type: temperature, boundaries: left, temperature: 293.15 K}]
"""
SOLID = """\
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    dynamics: dynamic
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m, displacement_y: 0 m}
      - {type: traction, boundaries: right, traction_x: 1 MPa}
"""
COUPLING = """\
couplings:
  expansion: {type: thermal_expansion, physics: {heat: heat, solid: solid}, \
reference_temperature: 293.15 K}
"""
STUDY = """\
studies:
  main: {steps: [{type: transient, span: {end: 1e-4 s, step: 5e-5 s}}]}
"""
CASES = {"heat": HEAT, "solid": SOLID, "both": HEAT + SOLID + COUPLING}


@pytest.mark.parametrize("case", CASES)
def test_the_time_steps_are_repeated(
    case: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from petsc4py import PETSc

    def ranges(name: str) -> tuple[RunReport, list[float]]:
        report = run(write_model(name, MODEL + CASES[case] + STUDY), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        return report, [v for f in report.result.fields for v in (f.minimum, f.maximum)]

    plain, expected = ranges(f"{case}_plain")
    assert not [n for n in plain.manifest["engine"].get("notes", []) if "MUMPS" in n]
    database = PETSc.Options()
    labels = [name for name in ("heat", "solid") if name in case or case == "both"]
    names = [f"omphys_main_{label}_{start}" for label in labels for start in ("", "initial_")]
    options = [f"{name}mat_mumps_icntl_14" for name in names]
    for option in options:
        database.setValue(option, -80)
    try:
        report, found = ranges(f"{case}_small")
    finally:
        for option in options:
            database.delValue(option)
    [note] = [n for n in report.manifest["engine"]["notes"] if "MUMPS" in n]
    print(f"{case}: {note}")
    assert f"{ {'heat': 1, 'solid': 2, 'both': 3}[case] } factorisation(s)" in note
    assert found == pytest.approx(expected, rel=1e-9)
