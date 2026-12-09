"""A ``pde`` physics on part of the regions, on a sub-mesh (ADR 0025; ADR 0026 test 8).

Three layers in 1D; the equation (diffusion, absorption and a source, with a
fed face) is solved in the middle layer only, between two one-sided
interfaces. The same equation is written on a model made of the middle layer
alone (the cropped mesh, with the same nodes): the field on the probes and the
boundary flows agree to round-off. Probes in the other layers get no value.
Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EQUATION = """\
physics:
  drug:
    type: pde
    {regions}
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: concentration
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        diffusion: 2e-6 m^2/s
        absorption: 1e-3 1/s
        source: {{expression: "1e-4[mol/(m^3*s)]*(1 + 50[1/m]*x)"}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: wall, concentration: 1 mol/m^3}}
      - {{type: flux, boundaries: coating, flux: 2e-6 mol/(m^2*s), absorption: 1e-4 m/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  across: {{line: {{from: [{start}], to: [{stop}], points: {points}}}}}
"""

LAYERS = """\
schema_version: 1
name: pde_sub
geometry:
  space: 1d
  regions: [left, gel, right]
  boundaries: [start, end]
  interfaces:
    coating: {between: [left, gel]}
    wall: {between: [gel, right]}
  source:
    primitive: interval
    layers: {left: 10 mm, gel: 20 mm, right: 30 mm}
    sides: {start: xmin, end: xmax}
mesh: {max_size: 1 mm}
materials: {}
"""

CROPPED = """\
schema_version: 1
name: pde_cropped
geometry:
  space: 1d
  regions: [gel]
  boundaries: [coating, wall]
  source:
    primitive: interval
    origin: [10 mm]
    size: [20 mm]
    sides: {coating: xmin, wall: xmax}
mesh: {max_size: 1 mm}
materials: {}
"""


def test_a_pde_on_the_middle_layer_equals_the_cropped_model(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    sub = LAYERS + EQUATION.format(regions="regions: [gel]", start="0 mm", stop="60 mm", points=31)
    cropped = CROPPED + EQUATION.format(regions="", start="10 mm", stop="30 mm", points=11)
    report = run(write_model("pde_sub", sub), shared_dir / "sub")
    alone = run(write_model("pde_cropped", cropped), shared_dir / "cropped")
    assert report.ok, [str(p) for p in report.problems]
    assert alone.ok, [str(p) for p in alone.problems]
    assert report.result is not None and alone.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    expected = {q.boundary: q.value for q in alone.result.boundary_quantities}
    print(f"pde on a sub-mesh: flows {flows}\n  cropped {expected}")
    assert flows.keys() == expected.keys() == {"coating", "wall"}
    for boundary, value in expected.items():
        assert flows[boundary] == pytest.approx(value, rel=1e-10, abs=1e-18)
    assert report.result.info["unknowns"] == alone.result.info["unknowns"]
    on_sub = probe_rows(shared_dir / "sub")
    on_cropped = {
        round(float(row["x [m]"]), 9): float(row["concentration [mol/m**3]"])
        for row in probe_rows(shared_dir / "cropped")
        if row["concentration [mol/m**3]"]
    }
    worst = 0.0
    for row in on_sub:
        x, value = float(row["x [m]"]), row["concentration [mol/m**3]"]
        if 0.010 - 1e-12 <= x <= 0.030 + 1e-12:
            worst = max(worst, abs(float(value) - on_cropped[round(x, 9)]))
        else:
            assert value == ""
    print(f"  worst probe difference {worst:.2e} mol/m^3")
    assert worst < 1e-12
