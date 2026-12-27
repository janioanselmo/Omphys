r"""Forces and full-tensor permittivities next to a floating conductor, at each instant (ADR 0049).

A stack of anisotropic layers, 2D, with a metal plate that floats with the charge ``Q(t)``
between them and a potential ``U(t)`` on the first electrode. With full permittivity tensors
``D`` is not along ``E``: every layer is a parallelogram whose uncharged sides follow ``D``
(slope ``eps_xy / eps_yy``), so ``E`` is along ``y`` and uniform in each layer, and P1 is exact:

- ``V_f = (Q / w + C1 U) / (C1 + C2)``, ``C1`` and ``C2`` the capacitances per area of the
  layers in series on each side, with ``eps_yy`` only;
- the force on a face of a conductor is ``w D_y^2 / (2 eps_0 eps_yy)``, outwards (the plate has
  two), and none along it;
- on the layer named as a body, ``w D_y^2 (1 / eps_after - 1 / eps_before) / (2 eps_0)``.

The forces on the conductors are checked at every instant, that on the body, which a run gives
at the end of a step, there. The check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
WIDTH = 5e-3  # m
TURN = math.radians(30)
AXES = 5 * math.sin(TURN) ** 2 + 2 * math.cos(TURN) ** 2  # eps_yy of the layer `above`
LAYERS = {  # thickness (mm), eps_xy, eps_yy
    "first": (1.0, 1.0, 2.0),
    "middle": (2.0, -2.0, 5.0),
    "last": (1.5, 0.6, 3.0),
    "metal": (0.5, 0.0, 1.0),
    "above": (2.0, 3 * math.sin(TURN) * math.cos(TURN), AXES),
}


def _shapes() -> str:
    """The parallelograms, one on the other; ``side1`` is the bottom and ``side3`` the top."""
    lines, x, y = [], 0.0, 0.0
    for name, (height, xy, yy) in LAYERS.items():
        shift, top = x + height * xy / yy, y + height
        corners = [(x, y), (x + 5, y), (shift + 5, top), (shift, top)]
        points = ", ".join(f"[{a!r} mm, {b!r} mm]" for a, b in corners)
        lines.append(f"      s_{name}: {{primitive: polygon, points: [{points}]}}")
        x, y = shift, top
    return "\n".join(lines)


STACK = f"""\
schema_version: 1
name: stack
geometry:
  space: 2d
  regions: [first, middle, last, metal, above]
  boundaries: [hot, cold]
  interfaces:
    face_1: {{between: [last, metal]}}
    face_2: {{between: [metal, above]}}
  source:
    shapes:
{_shapes()}
    regions: {{first: s_first, middle: s_middle, last: s_last, metal: s_metal, above: s_above}}
    boundaries: {{hot: s_first.side1, cold: s_above.side3}}
mesh: {{max_size: 1 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: {{tensor: [[3, 1], [1, 2]]}}}}}}
  b: {{regions: middle, properties: {{relative_permittivity: {{tensor: [[6, -2], [-2, 5]]}}}}}}
  c: {{regions: last, properties: {{relative_permittivity: {{tensor: [[2, 0.6], [0.6, 3]]}}}}}}
  d:
    regions: above
    orientation: {{angle: 30 deg}}
    properties: {{relative_permittivity: {{principal: [5, 2]}}}}
physics:
  es:
    type: electrostatics
    regions: [first, middle, last, above]
    options: {{maxwell_force: conductors}}
    bodies: {{slab: middle}}
    boundary_conditions:
      - type: electric_potential
        boundaries: hot
        electric_potential: {{expression: "100[V] + 50[V/s]*t"}}
      - {{type: ground, boundaries: cold}}
      - type: floating_potential
        boundaries: [face_1, face_2]
        charge: {{expression: "2e-9[C]*cos(3*t/1[s])"}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 0.5 s}}}}]}}
output: {{boundary_series: true, formats: []}}
"""


def _exact(t: float) -> dict[tuple[str, str], float]:
    """Charges (C/m) and forces (N/m) by quantity and name at the instant ``t`` (s)."""
    charge, given = 2e-9 * math.cos(3 * t), 100 + 50 * t
    below = [LAYERS[name] for name in ("first", "middle", "last")]
    c_1 = EPS0 / sum(1e-3 * h / yy for h, _, yy in below)
    c_2 = EPS0 * AXES / 2e-3
    potential = (charge / WIDTH + c_1 * given) / (c_1 + c_2)
    d_1, d_2 = c_1 * (given - potential), c_2 * potential  # D_y below and above the plate

    def pull(d: float, relative: float) -> float:
        return WIDTH * d**2 / (2 * EPS0 * relative)

    return {
        ("charge", "hot"): WIDTH * d_1,
        ("charge", "face_1"): -WIDTH * d_1,
        ("charge", "face_2"): WIDTH * d_2,
        ("charge", "cold"): -WIDTH * d_2,
        ("maxwell_force_y", "hot"): pull(d_1, 2.0),
        ("maxwell_force_y", "face_1"): -pull(d_1, 3.0),
        ("maxwell_force_y", "face_2"): pull(d_2, AXES),
        ("maxwell_force_y", "cold"): -pull(d_2, AXES),
        ("maxwell_force_y", "slab"): pull(d_1, 3.0) - pull(d_1, 2.0),
    }


def test_the_forces_follow_the_charge_of_the_plate(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    report = run(write_model("stack", STACK), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    result: Any = report.result
    rows = None
    if MPI.COMM_WORLD.rank == 0:
        with (shared_dir / "out" / "main_es_boundaries.csv").open(encoding="utf-8") as stream:
            rows = [r for r in csv.DictReader(stream) if not r["from"]]
    found: dict[float, dict[tuple[str, str], float]] = {}
    for row in MPI.COMM_WORLD.bcast(rows, root=0):
        at = found.setdefault(float(row["time [s]"]), {})
        at[row["quantity"], row["boundary"]] = float(row["value"])
    for q in result.region_quantities:
        if q.name.startswith("maxwell_force"):
            found[1.0][q.name, q.region] = q.value
    assert sorted(found) == [0.0, 0.5, 1.0]
    assert {("maxwell_force_x", "slab"), ("maxwell_force_y", "slab")} <= set(found[1.0])
    worst = 0.0
    for t, values in found.items():
        exact = _exact(t)
        assert {key for key in exact if key[1] != "slab"} <= set(values)
        for (name, where), value in values.items():
            scale = max(abs(v) for (n, _), v in exact.items() if n[:6] == name[:6])
            error = abs(value - exact.get((name, where), 0.0)) / scale  # 0 along x
            worst = max(worst, error)
    print(f"stack: largest error {worst:.1e}")
    assert worst < 1e-10
