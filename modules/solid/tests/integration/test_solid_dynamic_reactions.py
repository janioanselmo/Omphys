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

import importlib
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


# ------------------------------------------------------------ the work of the reactions

BALANCED = {"linear_elastic": 1e-9, "neo_hookean": 1e-6, "saint_venant_kirchhoff": 1e-9}
"""Bound of the gap. The energy-conserving stress of neo-Hookean is averaged with three points
(``PATH_POINTS``): with the large steps here that leaves up to 6e-7 of the work."""


def _balance(report: Any) -> tuple[list[dict[str, float]], float]:
    """The energies, and the largest gap of their balance relative to the largest work."""
    [entry] = report.manifest["engine"]["dynamics"]
    rows = entry["energies"]
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in rows]
    return rows, max(abs(t - totals[0]) for t in totals) / max(abs(e["work_J"]) for e in rows)


@pytest.mark.parametrize("march", ["fixed", "damped scheme", "adaptive"])
@pytest.mark.parametrize("material", ["linear_elastic", "neo_hookean", "saint_venant_kirchhoff"])
def test_work_of_a_support_that_moves(
    write_model: Write,
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    material: str,
    march: str,
) -> None:
    """Against the reaction of each step times what the end moved, and in the balance."""
    name = f"work_{material}_{march.replace(' ', '_')}"
    report = _run(
        write_model,
        shared_dir,
        name,
        MATERIAL=material,
        RADIUS={
            "fixed": "1",
            "damped scheme": "0.5",
            "adaptive": "1\n        adaptive: {tolerance: 1e-4, absolute_tolerance: 1 um}",
        }[march],
        END=1.5,
        STEP=0.3 if march == "adaptive" else 0.05,
        LEFT='{expression: "0.1[m]*sin(3[1/s]*t)^2"}',
        LOAD="- {type: traction, boundaries: right, "
        'traction_x: {expression: "if(t < 0.7[s], 0[Pa], 0.4[Pa])"}}',  # a step is rejected
        EXTRA="damping: {rayleigh: {mass: 0.4 1/s, stiffness: 0.02 s}}",
    )
    if march == "adaptive":
        assert report.manifest["engine"]["time_steps_rejected"] > 0
    times = [
        float(row["time [s]"])
        for row in probe_rows(shared_dir / name / "main_solid_regions.csv")
        if row["quantity"] == "moved" and not row["region"]
    ]
    series = _series(report, "left")
    assert len(times) == len(series.values) + 1
    ends = [0.1 * math.sin(3 * t) ** 2 for t in times]
    work = sum(
        force * (new - old)
        for force, (old, new) in zip(series.values, itertools.pairwise(ends), strict=True)
    )
    rows, gap = _balance(report)
    counted = rows[-1]["prescribed_work_J"]
    print(
        f"work, {material}, {march}: {len(series.values)} steps, prescribed {counted:.6e} of "
        f"{rows[-1]['work_J']:.6e} J/m, against force x motion {counted / work - 1:.1e}, "
        f"balance {gap:.1e}"
    )
    if march != "adaptive":  # the series has the instants written only
        assert abs(work) > 1e-4
        assert counted == pytest.approx(work, rel=1e-9)
    if march != "damped scheme":  # rho_inf 0.5 loses energy by itself
        assert gap < BALANCED[material]


def test_work_of_the_force_that_shakes_a_bar(write_model: Write, shared_dir: Path) -> None:
    """The steady wave of :func:`test_the_force_that_shakes_a_bar`: ``W = -F u / 2``.

    With ``rho_inf = 1``: below it the force is not that of the middle of the step, and the
    work, like that of the loads, is of first order in the step.
    """
    amplitude, k = 1e-3, 1.2
    omega = k * math.sqrt(E / RHO)
    shape = f"cos({k}[1/m]*({L}[m] - x))/{math.cos(k * L)!r}"
    exact = -0.5 * E * amplitude**2 * k * math.tan(k * L) * H * math.sin(omega * 2.0) ** 2
    errors = []
    for count in (20, 40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"shaking_work_{count}",
            END=2.0,
            STEP=2.0 / count,
            H=2.0 / count,
            LEFT=f'{{expression: "{amplitude!r}[m]*sin({omega!r}[1/s]*t)"}}',
            EXTRA=(
                f'initial: {{velocity_x: {{expression: "{amplitude * omega!r}[m/s]*{shape}"}}}}'
            ),
        )
        rows, _ = _balance(report)
        errors.append(abs(rows[-1]["work_J"] / exact - 1))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"work of the shaking force: errors {errors}, rates {rates}")
    assert errors[-1] < 5e-3
    assert rates[-1] == pytest.approx(2, abs=0.3)


SQUEEZED = """\
schema_version: 1
name: @NAME@
geometry:
  space: 2d
  regions: [block]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 0.5 m}
materials:
  m:
    regions: block
    properties: {youngs_modulus: 4 Pa, poissons_ratio: 0.3, density: 1 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    options: {material_model: @MATERIAL@}
    discretization: {degree: 2}
    dynamics: dynamic
    damping: {rayleigh: {mass: 0.2 1/s}}
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: bottom, displacement_y: @BOTTOM@}
      - {type: pressure, boundaries: [right, top], pressure: 0.6 Pa}
studies:
  main:
    steps:
      - type: transient
        span: {end: 1 s, step: @STEP@ s}
        spectral_radius: 1@ADAPTIVE@
        solver: {relative_tolerance: 1e-12}
output: {formats: []}
probes:
@PROBES@
"""
EDGE = [(1.0, i / 8) for i in range(9)] + [(1 - i / 8, 1.0) for i in range(1, 9)]
"""Points of the loaded sides, from the bottom right corner to the top left one, in m."""


@pytest.mark.parametrize("adaptive", [False, True])
@pytest.mark.parametrize("material", ["neo_hookean", "saint_venant_kirchhoff"])
def test_work_of_a_pressure_that_follows_the_surface(
    write_model: Write,
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    material: str,
    adaptive: bool,
) -> None:
    """A constant pressure works ``-p`` times the change of area between it and the axes.

    The area is a quadratic function of the displacement and the step takes the pressure at
    the midpoint, so this holds to round-off for each step.
    """
    text = SQUEEZED.replace("@MATERIAL@", material).replace("@BOTTOM@", "0 m")
    text = text.replace("@STEP@", "0.5" if adaptive else "0.05").replace(
        "@ADAPTIVE@",
        "\n        adaptive: {tolerance: 1e-3, absolute_tolerance: 1 mm}" if adaptive else "",
    )
    text = text.replace(
        "@PROBES@",
        "\n".join(f"  p{i:02}: {{point: [{x} m, {y} m]}}" for i, (x, y) in enumerate(EDGE)),
    )
    name = f"squeezed_{material}_{adaptive}"
    report = run(write_model(name, text.replace("@NAME@", name)), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    if adaptive:
        assert report.manifest["engine"]["time_steps_rejected"] > 0
    rows, gap = _balance(report)
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["work_of"] == ["loads", "follower loads", "prescribed values"]
    last = [
        row
        for row in probe_rows(shared_dir / name / "main_solid_probes.csv")
        if float(row["time [s]"]) == 1.0
    ]
    moved = {
        row["probe"]: (float(row["displacement[0] [m]"]), float(row["displacement[1] [m]"]))
        for row in last
    }
    now = [(x + moved[f"p{i:02}"][0], y + moved[f"p{i:02}"][1]) for i, (x, y) in enumerate(EDGE)]
    expected = -0.6 * (_area(now) - _area(EDGE))
    work = rows[-1]["work_J"]
    print(
        f"follower pressure, {material}, adaptive {adaptive}: work {work:.6e} J/m, "
        f"{work / expected - 1:.1e} from -p dA, balance {gap:.1e}"
    )
    assert work > 0.01
    assert work == pytest.approx(expected, rel=1e-9)
    assert rows[-1]["prescribed_work_J"] == 0.0
    assert gap < BALANCED[material]


def _area(points: list[tuple[float, float]]) -> float:
    """Area between the axes and an outline of quadratic arcs (start, middle, end)."""
    total = 0.0
    for i in range(0, len(points) - 2, 2):
        (x0, y0), (x1, y1), (x2, y2) = points[i : i + 3]
        # half the integral of x dy - y dx over the arc, exact for quadratics
        for a, b, c, d, e, f, sign in ((x0, x1, x2, y0, y1, y2, 1), (y0, y1, y2, x0, x1, x2, -1)):
            slope = (-3 * d + 4 * e - f, f - d, d - 4 * e + 3 * f)
            total += sign * (a * slope[0] + 4 * b * slope[1] + c * slope[2]) / 12
    return total


def test_a_pressure_on_a_block_whose_base_moves(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The follower pressure and the moving support work together.

    With eight points in the average of the stress, the balance is exact for neo-Hookean too.
    """
    import numpy as np

    solid = importlib.import_module("omphys_solid.infrastructure.fenicsx.formulation")
    points, weights = np.polynomial.legendre.leggauss(8)
    path = tuple(zip((points + 1) / 2, weights / 2, strict=True))
    finer = {**solid.PATH_POINTS, 3: tuple((float(p), float(w)) for p, w in path)}
    monkeypatch.setattr(solid, "PATH_POINTS", finer)
    text = SQUEEZED.replace("@MATERIAL@", "neo_hookean").replace("@STEP@", "0.05")
    text = text.replace("@ADAPTIVE@", "").replace(
        "@BOTTOM@", '{expression: "0.1[m]*sin(3[1/s]*t)^2"}'
    )
    text = text.replace("probes:\n@PROBES@\n", "").replace("@NAME@", "lifted")
    report = run(write_model("lifted", text), shared_dir / "lifted")
    assert report.ok, [str(p) for p in report.problems]
    rows, gap = _balance(report)
    end = rows[-1]
    print(f"lifted block: {end}, balance {gap:.1e}")
    assert abs(end["prescribed_work_J"]) > 1e-3
    assert abs(end["work_J"] - end["prescribed_work_J"]) > 1e-3
    assert gap < 1e-9
