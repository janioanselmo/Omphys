"""Free vibration from initial values, and against the natural modes (ADR 0028).

- Axial bar fixed at both ends (plane stress, rollers on the long sides,
  ``nu = 0``: a 1D bar) started from ``displacement_x = A sin(pi x / L)`` and
  ``velocity_x = V sin(pi x / L)``, both expressions in space: the first mode
  alone, so ``u(L/2, t) = A cos(w t) + (V / w) sin(w t)`` with ``w = pi c / L``.
  The energies at the start are the closed forms ``rho H V^2 L / 4`` (kinetic) and
  ``E H (pi A)^2 / (4 L)`` (strain); with ``rho_inf = 1`` and no load their sum stays
  constant and the work of the loads stays zero. The acceleration is written on
  request (``output: {acceleration: true}``).
- Cantilever 1 m x 50 mm (plane stress, P2), clamped: an ``eigenfrequency`` step,
  then a dynamic step started from the Euler-Bernoulli first mode shape; the period
  of the tip, from its zero crossings, matches the first natural frequency of the
  same model to the period error of the time scheme, ``(w dt)^2 / 12``.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
RHO = 7850.0  # kg/m^3
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m
H = 0.01  # m, height of the bar; results are per metre of depth
A = 1e-5  # m
V = 0.1  # m/s
OMEGA = math.pi * C / L  # rad/s, first mode of the fixed-fixed bar
PERIOD = 2 * math.pi / OMEGA  # s

BAR = f"""\
schema_version: 1
name: bar_free_vibration
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{L} m, {H} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.025 m}}
materials:
  steel:
    regions: bar
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: 0, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [left, right], displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
    initial:
      displacement_x: {{expression: "{A}[m] * sin(pi * x / {L}[m])"}}
      velocity_x: {{expression: "{V}[m/s] * sin(pi * x / {L}[m])"}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {PERIOD} s, step: {PERIOD / 100} s}}
        spectral_radius: 1
probes:
  middle: {{point: [{L / 2} m, 5 mm]}}
output: {{acceleration: true}}
"""


def _check(report: Any) -> None:
    assert report.ok, [str(p) for p in report.problems]


def test_bar_started_from_its_first_mode_with_displacement_and_velocity(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = run(write_model("bar", BAR), shared_dir / "bar")
    _check(report)
    rows = probe_rows(shared_dir / "bar" / "main_solid_probes.csv")
    times = [float(r["time [s]"]) for r in rows]
    middle = [float(r["displacement[0] [m]"]) for r in rows]
    amplitude = math.hypot(A, V / OMEGA)
    exact = [A * math.cos(OMEGA * t) + V / OMEGA * math.sin(OMEGA * t) for t in times]
    error = max(abs(u - x) for u, x in zip(middle, exact, strict=True)) / amplitude
    [entry] = report.manifest["engine"]["dynamics"]
    first = entry["energies"][0]
    kinetic = RHO * H * V**2 * L / 4
    strain = E * H * (math.pi * A) ** 2 / (4 * L)
    totals = [e["kinetic_J"] + e["strain_J"] for e in entry["energies"]]
    drift = max(abs(t - totals[0]) for t in totals) / totals[0]
    print(
        f"bar from initial values: error {error:.2e}, "
        f"kinetic {first['kinetic_J'] / kinetic - 1:.2e}, "
        f"strain {first['strain_J'] / strain - 1:.2e}, drift {drift:.2e}"
    )
    assert middle[0] == pytest.approx(A, rel=1e-6)
    assert error < 5e-3  # the phase error of the scheme at dt = T/100 is 2e-3 after a period
    assert first["kinetic_J"] == pytest.approx(kinetic, rel=1e-6)
    assert first["strain_J"] == pytest.approx(strain, rel=1e-6)
    assert drift < 1e-10
    assert all(abs(e["work_J"]) < 1e-12 * totals[0] for e in entry["energies"])
    assert all(e["dissipated_J"] == 0.0 for e in entry["energies"])
    names = {Path(f).name for f in report.manifest["files"]}
    assert {"main_solid_velocity.xdmf", "main_solid_acceleration.xdmf"} <= names


BETA = 1.8751040687119611  # first root of cos(b) cosh(b) = -1
SIGMA = (math.cosh(BETA) + math.cos(BETA)) / (math.sinh(BETA) + math.sin(BETA))
DEPTH = 0.05  # m
TIP = 1e-3  # m, initial tip deflection


def _cantilever(steps_per_period: int) -> str:
    """The cantilever, with the Euler-Bernoulli first mode as initial displacement."""
    b = f"{BETA / L}/1[m]*x"
    ch, sh = f"(exp({b}) + exp(-{b}))/2", f"(exp({b}) - exp(-{b}))/2"
    scale = TIP / (math.cosh(BETA) - math.cos(BETA) - SIGMA * (math.sinh(BETA) - math.sin(BETA)))
    shape = f"{ch} - cos({b}) - {SIGMA}*({sh} - sin({b}))"
    slope = f"{BETA / L}*({sh} + sin({b}) - {SIGMA}*({ch} - cos({b})))"  # 1/m
    f_eb = BETA**2 / (2 * math.pi * L**2) * math.sqrt(E * DEPTH**2 / (12 * RHO))
    period = 1 / f_eb
    return f"""\
schema_version: 1
name: cantilever_free_vibration
geometry:
  space: 2d
  regions: [beam]
  boundaries: [left, right]
  source:
    primitive: rectangle
    size: [{L} m, {DEPTH} m]
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 12.5 mm}}
materials:
  steel:
    regions: beam
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: 0.3, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: fixed, boundaries: left}}
    initial:
      displacement_y: {{expression: "{scale}[m] * ({shape})"}}
      displacement_x: {{expression: "-{scale} * (y - {DEPTH / 2}[m]) * ({slope})"}}
studies:
  main:
    steps:
      - {{type: eigenfrequency, modes: 1}}
      - type: transient
        span: {{end: {5 * period} s, step: {period / steps_per_period} s}}
        spectral_radius: 1
probes:
  tip: {{point: [{L} m, {DEPTH / 2} m]}}
"""


def _period(times: list[float], values: list[float]) -> float:
    """Mean period from the zero crossings (linear interpolation), in s."""
    crossings = [
        t0 - v0 * (t1 - t0) / (v1 - v0)
        for t0, t1, v0, v1 in zip(times, times[1:], values, values[1:], strict=False)
        if v0 != 0 and (v0 > 0) != (v1 > 0)
    ]
    return 2 * (crossings[-1] - crossings[0]) / (len(crossings) - 1)


def test_cantilever_vibrates_at_its_first_natural_frequency(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    errors = []
    for steps in (50, 100):
        name = f"cantilever_{steps}"
        report = run(write_model(name, _cantilever(steps)), shared_dir / name)
        _check(report)
        assert report.result is not None
        [mode] = report.result.modes
        rows = probe_rows(shared_dir / name / "main_step2_solid_probes.csv")
        times = [float(r["time [s]"]) for r in rows]
        tip = [float(r["displacement[1] [m]"]) for r in rows]
        expected = 1 / mode.frequency
        error = _period(times, tip) / expected - 1
        theory = (2 * math.pi / steps) ** 2 / 12  # Newmark's period elongation
        print(
            f"cantilever, T/{steps}: f1 = {mode.frequency:.4f} Hz, period error {error:.3e} "
            f"(scheme {theory:.3e}), tip {tip[0]:.4e} -> min {min(tip):.4e}"
        )
        assert tip[0] == pytest.approx(TIP, rel=2e-3)
        assert min(tip) == pytest.approx(-TIP, rel=2e-2)
        errors.append(error)
        assert error == pytest.approx(theory, rel=0.1)
    assert errors[0] / errors[1] == pytest.approx(4, rel=0.2)
