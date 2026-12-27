r"""Maxwell force on a dielectric body with ``mesh.adaptive`` (ADR 0049, ADR 0062).

A dielectric rod (radius ``a``, ``eps_r`` = 4) and a line charge ``lambda`` parallel to it, at
``d`` from its axis, in empty space. Outside the rod the potential is that of the charge, an
image ``-k lambda`` at ``a^2 / d`` and ``k lambda`` on the axis, ``k = (eps_r - 1) / (eps_r + 1)``,
and the rod is pulled to the charge with

``F = k lambda^2 a^2 / (2 pi eps_0 d (d^2 - a^2))`` per unit length.

The model is a box around the rod, with that potential on its sides. The charge is left just
outside, so the field is concentrated on one side of the box, and the refinement goes there.
Nothing else carries a force, so the one on the box (option ``maxwell_force``) is the opposite.
It also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
A, D, K = 1.0, 2.4, 0.6  # mm, mm, (eps_r - 1) / (eps_r + 1)
POTENTIAL = (  # lambda / (2 pi eps_0) = 1 V
    f"-0.5[V]*(log(((x - {D}[mm])^2 + y^2)/1[mm^2])"
    f" - {K}*log(((x - {A**2 / D!r}[mm])^2 + y^2)/1[mm^2])"
    f" + {K}*log((x^2 + y^2)/1[mm^2]))"
)
MODEL = f"""\
schema_version: 1
name: rod
geometry:
  space: 2d
  regions: [air, rod]
  boundaries: [box]
  source:
    shapes:
      box: {{primitive: rectangle, origin: [-2 mm, -2 mm], size: [4 mm, 4 mm]}}
      rod: {{primitive: disk, radius: {A} mm}}
    regions: {{air: {{difference: [box, rod]}}, rod: rod}}
    boundaries: {{box: [box.xmin, box.xmax, box.ymin, box.ymax]}}
mesh:
  max_size: 0.6 mm
  ADAPTIVE
materials:
  air: {{regions: air, properties: {{relative_permittivity: 1}}}}
  rod: {{regions: rod, properties: {{relative_permittivity: 4}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: DEGREE}}
    options: {{maxwell_force: conductors}}
    bodies: {{rod: rod}}
    boundary_conditions:
      - type: electric_potential
        boundaries: box
        electric_potential: {{expression: "{POTENTIAL}"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("degree", [1, 2])
def test_the_force_on_a_rod_near_a_line_charge(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    exact = K * 2 * math.pi * EPS0 * A**2 / (D * (D**2 - A**2)) / 1e-3  # N/m

    def solve(name: str, adaptive: str) -> tuple[dict[str, float], Any]:
        text = MODEL.replace("DEGREE", str(degree)).replace("ADAPTIVE", adaptive)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        result: Any = report.result
        forces = [q for q in result.region_quantities if q.name.startswith("maxwell_force_")]
        assert [(q.name[-1], q.region) for q in forces] == [("x", "rod"), ("y", "rod")]
        found = {q.name[-1]: q.value for q in forces}
        for q in result.boundary_quantities:
            if q.name.startswith("maxwell_force_"):
                assert q.value == pytest.approx(-found.pop(q.name[-1]), abs=1e-9 * exact)
                found[q.name[-1]] = -q.value
        return found, result.info

    first, _ = solve("first", "")
    target = 0.05 if degree == 1 else 0.005
    last, info = solve("last", f"adaptive: {{target_energy_error: {target}}}")
    rounds = info["adaptive"]["rounds"]
    errors = [force["x"] / exact - 1 for force in (first, last)]
    print(f"P{degree}: errors {errors}, y {last['y'] / exact:.1e}, cells", end=" ")
    print([r["cells"] for r in rounds], info.get("notes"))
    assert info["adaptive"]["target_reached"]
    assert len(rounds) > 2
    assert abs(errors[1]) < abs(errors[0]) / 5
    assert abs(errors[1]) < 1e-2
    assert abs(last["y"]) < 1e-2 * exact
