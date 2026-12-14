r"""Largest and smallest values of an expression over regions (ADR 0041, ``max``/``min``).

Two planar layers in series under a voltage :math:`U`, thicknesses :math:`d_1`,
:math:`d_2` and conductivities :math:`\sigma_1`, :math:`\sigma_2`: the field is
uniform in each layer, :math:`E_1 = \sigma_2 U / (\sigma_1 d_2 + \sigma_2 d_1)` and
:math:`E_2 = \sigma_1 E_1 / \sigma_2`, and the potential is piecewise linear, so P1
and P2 are exact. The gradient jumps at the interface:

* the largest and the smallest :math:`|\nabla V|` over each layer are its own field,
  exactly: the values are taken in the cells of the layer only (a value averaged at
  the interface node would give :math:`(E_1 + E_2)/2` in both);
* over both layers they are :math:`\max(E_1, E_2)` and :math:`\min(E_1, E_2)`;
* the largest :math:`x` in the first layer is its end with the vertices
  (``points_degree: 1``) and the centroid of its last cell with ``points_degree: 0``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

D1, D2 = 1e-3, 2e-3  # m
SIGMA1, SIGMA2 = 2.0, 1.0  # S/m
U = 10.0  # V
E1 = SIGMA2 * U / (SIGMA1 * D2 + SIGMA2 * D1)  # 2000 V/m
E2 = SIGMA1 * E1 / SIGMA2  # 4000 V/m
CELL = 0.25e-3  # m

MODEL = """\
schema_version: 1
name: layers
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [high, low]
  source:
    primitive: interval
    layers: {{first: 1 mm, second: 2 mm}}
    sides: {{high: xmin, low: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a: {{regions: first, properties: {{electrical_conductivity: 2 S/m}}}}
  b: {{regions: second, properties: {{electrical_conductivity: 1 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 10 V}}
      - {{type: ground, boundaries: low}}
studies:
  main:
    steps: [{{type: stationary}}]
output:
  formats: []
  region_integrals:
    field_max: {{expression: "norm(grad(electric_potential))", operation: max}}
    field_min: {{expression: "norm(grad(electric_potential))", operation: min}}
    end_vertex:
      expression: "x"
      operation: max
      regions: first
      points_degree: 1
      physics: electric
    end_centroid:
      expression: "x"
      operation: max
      regions: first
      points_degree: 0
      physics: electric
"""


def _quantities(report: Any) -> dict[tuple[str, str | None], Any]:
    assert report.result is not None
    return {(q.name, q.region): q for q in report.result.region_quantities}


@pytest.mark.parametrize("degree", [1, 2])
def test_extremes_over_regions_are_one_sided(
    write_model: Callable[[str, str], Path], shared_dir: Path, degree: int
) -> None:
    out = shared_dir / f"layers_p{degree}"
    report = run(write_model(f"layers_p{degree}", MODEL.format(degree=degree)), out)
    assert report.ok, [str(p) for p in report.problems]
    found = _quantities(report)
    expected = {
        ("field_max", "first"): E1,
        ("field_max", "second"): E2,
        ("field_max", None): E2,
        ("field_min", "first"): E1,
        ("field_min", "second"): E2,
        ("field_min", None): E1,
        ("end_vertex", "first"): D1,
        ("end_vertex", None): D1,
    }
    for key, value in expected.items():
        assert found[key].value == pytest.approx(value, rel=1e-9), key
    assert found["field_max", "first"].unit == "V/m"
    assert found["end_vertex", "first"].unit == "m"
    centroid = found["end_centroid", "first"].value
    assert D1 - CELL < centroid < D1
    assert centroid == pytest.approx(D1 - CELL / 2, rel=0.2)
