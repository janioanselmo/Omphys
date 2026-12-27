"""Reaction forces of a solid with inertia (ADR 0028): they balance the step.

A bar in plane stress with rollers on its long sides and ``nu = 0`` (one-dimensional):

- One end shaken as ``A sin(w t)``, the other free: ``u = A sin(w t) cos(k (L - x)) / cos(k L)``,
  and the force on the shaken end is ``-E A k tan(k L) sin(w t)`` per unit of area. Its
  reaction, at the instant it is given for, converges with order 2; linear and hyperelastic.
- The forces on every boundary add up to the rate of momentum plus the mass damping, to
  round-off, for each step: linear, neo-Hookean and Saint Venant-Kirchhoff, ``rho_inf`` 1 and
  0.5. The momentum is integrated here, from the displacement and Newmark's updates.

Also under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
E, RHO, L, H = 4.0, 1.0, 1.0, 0.1  # Pa, kg/m^3, m, m: waves at 2 m/s
MODEL = f"""\
schema_version: 1
name: @NAME@
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{L} m, {H} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: @H@ m}}
materials:
  m:
    regions: bar
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: 0, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    options: {{material_model: @MATERIAL@}}
    discretization: {{degree: 2}}
    dynamics: dynamic
    @EXTRA@
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
      - {{type: prescribed_displacement, boundaries: left, displacement_x: @LEFT@}}
      @LOAD@
studies:
  main:
    steps:
      - type: transient
        span: {{end: @END@ s, step: @STEP@ s}}
        spectral_radius: @RADIUS@
        solver: {{relative_tolerance: 1e-11}}
output:
  formats: []
  boundary_series: true
  region_integrals:
    moved: {{expression: "norm(displacement)", physics: solid}}
"""


def _run(write: Write, out: Path, name: str, **given: Any) -> Any:
    values = {"EXTRA": "", "LOAD": "", "MATERIAL": "linear_elastic", "RADIUS": 1, "H": 0.1}
    text = MODEL.replace("@NAME@", name)
    for key, value in {**values, **given}.items():
        text = text.replace(f"@{key}@", str(value))
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def _series(report: Any, boundary: str) -> Any:
    """The series of the axial force on a boundary, in N/m."""
    [found] = [
        s
        for s in report.result.boundary_series
        if (s.name, s.boundary) == ("reaction_force_x", boundary)
    ]
    return found


@pytest.mark.parametrize("radius", [1, 0.5])
@pytest.mark.parametrize("material", ["linear_elastic", "neo_hookean"])
def test_the_force_that_shakes_a_bar(
    write_model: Write, shared_dir: Path, material: str, radius: float
) -> None:
    amplitude, k = 1e-6, 1.2  # m, 1/m: small enough for the hyperelastic bar to be linear
    omega = k * math.sqrt(E / RHO)
    shape = f"cos({k}[1/m]*({L}[m] - x))/{math.cos(k * L)!r}"
    peak = E * amplitude * k * math.tan(k * L) * H
    errors = []
    for count in (20, 40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"shaken_{material}_{radius}_{count}",
            MATERIAL=material,
            RADIUS=radius,
            END=2.0,
            STEP=2.0 / count,
            H=2.0 / count,
            LEFT=f'{{expression: "{amplitude!r}[m]*sin({omega!r}[1/s]*t)"}}',
            EXTRA=(
                f'initial: {{velocity_x: {{expression: "{amplitude * omega!r}[m/s]*{shape}"}}}}'
            ),
        )
        series = _series(report, "left")
        gaps = [
            abs(v + peak * math.sin(omega * t)) / peak
            for t, v in zip(series.times, series.values, strict=True)
        ]
        errors.append(math.sqrt(sum(g * g for g in gaps) / len(gaps)))
        [last] = [
            q
            for q in report.result.boundary_quantities
            if (q.name, q.boundary) == ("reaction_force_x", "left")
        ]
        assert (last.time, last.value) == pytest.approx((series.times[-1], series.values[-1]))
        old = radius / (1 + radius)
        assert last.time == pytest.approx(2.0 - old * 2.0 / count)
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"shaken {material}, rho {radius}: errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(2, abs=0.25)


@pytest.mark.parametrize("radius", [1, 0.5])
@pytest.mark.parametrize("material", ["linear_elastic", "neo_hookean", "saint_venant_kirchhoff"])
def test_the_forces_add_up_to_the_rate_of_momentum(
    write_model: Write,
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    material: str,
    radius: float,
) -> None:
    """Pulled at one end to a stretch of about 1.2, the other moving; damped both ways."""
    damping, step = 0.4, 0.05
    report = _run(
        write_model,
        shared_dir,
        f"momentum_{material}_{radius}",
        MATERIAL=material,
        RADIUS=radius,
        END=1.5,
        STEP=step,
        LEFT='{expression: "0.02[m]*(t/1[s])^4"}',
        LOAD="- {type: traction, boundaries: right, "
        'traction_x: {expression: "0.8[Pa]*(t/1[s])^2"}}',
        EXTRA=f"damping: {{rayleigh: {{mass: {damping} 1/s, stiffness: 0.02 s}}}}",
    )
    table = shared_dir / f"momentum_{material}_{radius}" / "main_solid_regions.csv"
    moved = [
        float(row["value"])
        for row in probe_rows(table)
        if row["quantity"] == "moved" and not row["region"]
    ]
    gap = _momentum_gap(report, moved, step, radius, damping)
    print(f"momentum, {material}, rho {radius}: largest gap {gap:.1e} of the largest force")
    assert gap < 1e-9


def _momentum_gap(
    report: Any, moved: list[float], step: float, radius: float, damping: float
) -> float:
    """Largest difference between the forces and the rate of momentum, of the largest force.

    The motion is along ``x`` and never backwards, so the norm is the displacement; it starts
    at rest without load, so without acceleration.
    """
    sides = ("left", "right", "bottom", "top")
    forces = [_series(report, side).values for side in sides]
    alpha_m, alpha_f = (2 * radius - 1) / (radius + 1), radius / (radius + 1)
    gamma = 0.5 - alpha_m + alpha_f
    beta = (1 - alpha_m + alpha_f) ** 2 / 4
    speed = change = 0.0
    gaps = []
    assert len(moved) == len(forces[0]) + 1
    for (old, new), *acting in zip(itertools.pairwise(moved), *forces, strict=True):
        after = (new - old - step * speed) / (beta * step**2) - (1 / (2 * beta) - 1) * change
        later = speed + step * ((1 - gamma) * change + gamma * after)
        rate = (1 - alpha_m) * after + alpha_m * change
        lost = damping * ((1 - alpha_f) * later + alpha_f * speed)
        gaps.append(abs(sum(acting) - RHO * (rate + lost)))
        speed, change = later, after
    return max(gaps) / max(abs(v) for values in forces for v in values)
