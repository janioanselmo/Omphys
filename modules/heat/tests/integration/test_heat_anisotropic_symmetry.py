r"""Cutting an anisotropic model along a plane of symmetry (``docs/theory/anisotropy.md``).

The plate ``[-1, 1] x [0, 1]`` m, its bottom at ``310 K + 10 K cos(pi x)``, its top at
300 K and its sides insulated, is symmetric about x = 0 in geometry and conditions.
The half ``[0, 1] x [0, 1]`` with the cut insulated is the same problem only if x = 0
is a principal plane of the material:

- principal axes along x and y (either way round): the half model matches the full
  one, and both match ``300 + 10 (1 - y) + 10 cos(pi x) sinh(pi s (1 - y)) / sinh(pi s)``
  with ``s = sqrt(K_xx/K_yy)``;
- principal axes at 30 degrees: the full temperature is not even in x and the half
  model gives another temperature and another heat flow.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [bottom, top]
  source:
    primitive: rectangle
    size: [{width} m, 1 m]
    origin: [{left} m, 0 m]
    sides: {{bottom: ymin, top: ymax}}
mesh: {{max_size: 0.05 m}}
materials:
  ply:
    regions: plate
    orientation: {{angle: {angle} deg}}
    properties:
      thermal_conductivity: {{principal: ["4 W/(m*K)", "1 W/(m*K)"]}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - type: temperature
        boundaries: bottom
        temperature: {{expression: "310[K] + 10[K]*cos(pi*x/1[m])"}}
      - {{type: temperature, boundaries: top, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  line: {{line: {{from: [{left} m, 0.25 m], to: [1 m, 0.25 m], points: {points}}}}}
"""

Solve = Callable[[int, bool], tuple[list[float], float]]


@pytest.fixture
def solve(shared_dir: Path, write_model: Callable[[str, str], Path]) -> Solve:
    """Temperatures at x = 0, 0.1, ..., 1 (full: from -1), y = 0.25; flow at the bottom."""

    def solve(angle: int, full: bool) -> tuple[list[float], float]:
        name = f"{'full' if full else 'half'}_{angle}"
        size = {"width": 2, "left": -1, "points": 21} if full else dict(width=1, left=0, points=11)
        path = write_model(name, MODEL.format(name=name, angle=angle, **size))
        out = shared_dir / name
        report = run(path, out)
        assert report.ok, [str(p) for p in report.problems]
        with (out / "main_heat_probes.csv").open(encoding="utf-8", newline="") as file:
            line = [float(row["temperature [K]"]) for row in csv.DictReader(file)]
        (flow,) = (
            e["value"]
            for e in report.manifest["boundary_quantities"]
            if e["name"] == "heat_flow" and e["boundary"] == "bottom"
        )
        return line, flow

    return solve


@pytest.mark.parametrize(("angle", "stretch", "k_yy"), [(0, 2.0, 1.0), (90, 0.5, 4.0)])
def test_half_model_is_exact_on_a_principal_plane(
    solve: Solve, angle: int, stretch: float, k_yy: float
) -> None:
    full, full_flow = solve(angle, True)
    half, half_flow = solve(angle, False)
    decay = math.sinh(0.75 * math.pi * stretch) / math.sinh(math.pi * stretch)
    exact = [307.5 + 10 * math.cos(math.pi * i / 10) * decay for i in range(11)]
    print(angle, max(abs(a - b) for a, b in zip(half, full[10:], strict=True)), full_flow)
    assert full[10:] == pytest.approx(exact, abs=2e-3)
    assert half == pytest.approx(exact, abs=2e-3)
    assert half == pytest.approx(full[10:], abs=2e-3)
    assert full[10::-1] == pytest.approx(full[10:], abs=2e-3)  # even in x
    assert abs(full_flow) == pytest.approx(k_yy * 10 * 2, rel=1e-4)  # W/m, the mean gradient
    assert 2 * half_flow == pytest.approx(full_flow, rel=1e-4)


def test_half_model_is_wrong_when_the_plane_is_not_principal(solve: Solve) -> None:
    full, full_flow = solve(30, True)
    half, half_flow = solve(30, False)
    uneven = max(abs(a - b) for a, b in zip(full[10::-1], full[10:], strict=True))
    wrong = max(abs(a - b) for a, b in zip(half, full[10:], strict=True))
    print(f"30 deg: uneven {uneven}, wrong {wrong}, flows {full_flow}, {2 * half_flow}")
    assert uneven > 1.0  # K, 500 times the tolerance of the principal case
    assert wrong > 0.5
    assert abs(2 * half_flow - full_flow) > 0.5
