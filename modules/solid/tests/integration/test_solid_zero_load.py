"""A pressure given by an expression that is zero everywhere: the same as none.

The reaction forces failed with ``IndexError``: UFL simplifies the integral of the load to a
zero without the test function.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

MODEL = """\
schema_version: 1
name: zero_pressure
geometry:
  space: 2d_axisymmetric
  regions: [tube]
  boundaries: [base, top, bore]
  source:
    primitive: rectangle
    origin: [1 m, 0 m]
    size: [1 m, 1 m]
    sides: {base: ymin, top: ymax, bore: xmin}
mesh: {max_size: 0.5 m}
materials:
  steel: {regions: tube, properties: {youngs_modulus: 1 GPa, poissons_ratio: 0.3}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: base}
      - {type: pressure, boundaries: bore, pressure: {expression: "1[Pa]*(-0.0)"}}
      - {type: pressure, boundaries: top, pressure: 2 Pa}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_a_zero_pressure_is_no_pressure(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    forces = []
    for name, text in (
        ("zero", MODEL),
        ("none", "".join(x for x in MODEL.splitlines(True) if "-0.0" not in x)),
    ):
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, report.problems
        assert report.result is not None
        forces.append(
            {(str(q.boundary), q.name): q.value for q in report.result.boundary_quantities}
        )
    assert forces[0].keys() == forces[1].keys()
    assert max(abs(value) for value in forces[1].values()) > 1
    for key, value in forces[1].items():
        assert forces[0][key] == pytest.approx(value, rel=1e-9, abs=1e-6), key
