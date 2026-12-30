r"""Thermal damage between the nodes of elements of degree 2 (ADR 0038).

The damage rises by many orders of magnitude within a coarse cell, where the quadratic
interpolant of its nodal values is negative; :math:`e^{-\Omega}` was then above 1, without a
limit, and the perfusion cooled the tissue falsely. A slab of liver of 10 mm, its faces held at
37 degC and at a hot temperature:

- **lesion volume**, exact: the temperature is a line (no perfusion, started from it), so
  :math:`\Omega = 1` at :math:`T^* = E_a / (R \ln(A t))`;
- **temperature with the perfusion that the damage stops**, on four cells, against a mesh of
  160 cells with the same time steps; also with a layer that has no damage parameters, whose
  perfusion must stay whole;
- **order**: where the damage is of the order of 1 and smooth, the temperature converges at
  order 3 in L2, the order of the elements.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

A, E_A, R = 7.39e39, 2.577e5, 8.314462618  # 1/s, J/mol, J/(mol*K): bio/liver
BODY = 310.15  # K
POINTS = 401

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [plain, liver]
  boundaries: [cool, hot]
  source: {{primitive: interval, layers: {{plain: {plain} mm, liver: {liver} mm}}, \
sides: {{cool: xmin, hot: xmax}}}}
mesh: {{max_size: {size!r} mm}}
parameters: {{body: {body} K, slope: {slope!r} K/m}}
materials:
  plain:
    regions: plain
    properties:
{tissue}{plain_damage}  liver:
    regions: liver
    properties:
{tissue}{damage}physics:
  tissue:
    type: bioheat
    discretization: {{degree: 2}}
    options: {{thermal_damage: arrhenius, perfusion_damage: {feedback}}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: {body} K
    boundary_conditions:
      - {{type: temperature, boundaries: cool, temperature: {body} K}}
      - {{type: temperature, boundaries: hot, temperature: {hot} K}}
    initial: {{temperature: {{expression: "body + slope*x"}}}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {end!r} s, step: {step!r} s}}
        scheme: crank_nicolson
probes:
  across: {{line: {{from: [0 mm], to: [10 mm], points: 401}}}}
"""
TISSUE = """\
      thermal_conductivity: 0.469 W/(m*K)
      density: 1079 kg/m^3
      heat_capacity: 3540 J/(kg*K)
      blood_perfusion_rate: {perfusion} 1/s
"""
DAMAGE = """\
      damage_frequency_factor: 7.39e39 1/s
      damage_activation_energy: 2.577e5 J/mol
"""

Solve = Callable[..., tuple[dict[str | None, float], list[float]]]


@pytest.fixture
def solve(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> Solve:
    """Run the slab; return the lesion by region (m) and the temperature on the line (K)."""

    def slab(name: str, hot: float, **given: Any) -> tuple[dict[str | None, float], list[float]]:
        values: dict[str, Any] = {
            "size": 2.5,
            "plain": 5,
            "end": 60.0,
            "step": 5.0,
            "feedback": "exponential",
            "plain_damage": DAMAGE,
        }
        perfusion = given.pop("perfusion", 1.54657e-2)
        values.update(given)
        text = MODEL.format(
            name=name,
            hot=hot,
            body=BODY,
            slope=(hot - BODY) / 0.01,
            liver=10 - values["plain"],
            tissue=TISSUE.format(perfusion=perfusion),
            damage=DAMAGE,
            **values,
        )
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        lesion = {
            q["region"]: q["value"]
            for q in report.manifest["region_quantities"]
            if q["name"] == "lesion_volume"
        }
        rows = probe_rows(next(iter(sorted(out.rglob("*tissue_probes.csv")))))
        last = max(float(row["time [s]"]) for row in rows)
        line = [float(row["temperature [K]"]) for row in rows if float(row["time [s]"]) == last]
        assert len(line) == POINTS
        return lesion, line

    return slab


def _distance(one: list[float], other: list[float]) -> float:
    """Root mean square of the difference, in K."""
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(one, other, strict=True)) / len(one))


@pytest.mark.parametrize("hot", [348.15, 358.15, 368.15])
def test_the_lesion_of_a_steep_damage(hot: float, solve: Solve) -> None:
    lesion, _ = solve(f"line_{hot:.0f}", hot, perfusion=0, feedback="none")
    edge = E_A / (R * math.log(A * 60.0))
    exact = 0.01 * (hot - edge) / (hot - BODY)
    print(f"hot {hot} K: lesion {lesion[None]:.6g} m, exact {exact:.6g} m")
    assert lesion[None] == pytest.approx(exact, abs=0.3e-3)  # of cells of 2.5 mm


@pytest.mark.parametrize("plain", ["damaged", "undamaged"])
def test_the_perfusion_never_grows(plain: str, solve: Solve) -> None:
    given = {"plain_damage": DAMAGE if plain == "damaged" else ""}
    _, fine = solve(f"fine_{plain}", 368.15, size=0.0625, **given)
    _, coarse = solve(f"coarse_{plain}", 368.15, **given)
    error = _distance(coarse, fine)
    print(f"{plain}: rms error {error:.4g} K on four cells")
    assert error < 0.1


def test_the_order_of_a_smooth_damage(solve: Solve) -> None:
    hot = 330.15  # K: the damage is 0.35 at the hot face at the end
    _, fine = solve("smooth_fine", hot, size=0.0625, step=10.0)
    errors = [
        _distance(solve(f"smooth_{n}", hot, size=10 / n, step=10.0)[1], fine) for n in (4, 8, 16)
    ]
    orders = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"errors {errors} K, orders {orders}")
    assert orders[-1] == pytest.approx(3.0, abs=0.15)
