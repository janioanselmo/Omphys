"""Conduction in a wall built from a turned, mirrored and repeated shape (ADR 0066, stage 2).

A wall of thickness L and height H has a heat flux q in through ``wall.xmin`` and a fixed
temperature at ``wall.xmax``, the other sides insulated. The temperature is linear across it,
so P1 is nodally exact: T_max = T_c + q L / k, and q H flows out. That holds wherever the wall
is put, since the sides go with the shape: the same numbers must come out for the wall as
made, turned 30 degrees, mirrored (its ``xmin`` is then on the other end), and for the two
copies of a repeat.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: wall
geometry:
  space: 2d
  regions: [body]
  boundaries: [heated, cooled]
  source:
    shapes:
      wall: {{primitive: rectangle, size: [3 mm, 10 mm], origin: [1 mm, 2 mm]{moves}}}
    regions: {{body: wall}}
    boundaries: {{heated: wall.xmin, cooled: wall.xmax}}
mesh: {{max_size: 1 mm}}
materials:
  metal: {{regions: body, properties: {{thermal_conductivity: 0.5 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: heat_flux, boundaries: heated, heat_flux: 1000 W/m^2}}
      - {{type: temperature, boundaries: cooled, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

MOVES = {
    "as made": "",
    "turned": ", rotate: {angle: 30 deg, center: [5 mm, -1 mm]}",
    "mirrored": ", mirror: {normal: x}",
    "all": ", rotate: {angle: 0.3 rad}, mirror: {normal: [1, 2]}, move: [1 cm, -2 cm]",
    "repeated": ", repeat: {count: 2, step: [0 m, 2 cm]}",
}


@pytest.mark.parametrize("moves", list(MOVES))
def test_a_wall_conducts_the_same_wherever_it_is_put(
    moves: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("wall", MODEL.format(moves=MOVES[moves])), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    copies = 2 if moves == "repeated" else 1

    [field] = report.result.fields
    assert field.minimum == pytest.approx(300, rel=1e-12)
    assert field.maximum == pytest.approx(300 + 1000 * 0.003 / 0.5, rel=1e-9)
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "heat_flow"
    }
    assert flows["cooled"] == pytest.approx(copies * 1000 * 0.01, rel=1e-9)  # W/m

    geometry = report.manifest["geometry"]
    assert geometry["regions"]["body"]["area_m2"] == pytest.approx(copies * 3e-5, rel=1e-9)
    for boundary in ("heated", "cooled"):
        assert geometry["boundaries"][boundary]["edges"] == copies
        assert geometry["boundaries"][boundary]["length_m"] == pytest.approx(copies * 0.01)
    assert geometry["unselected_outer_edges"] == 2 * copies
