"""Elastodynamics through ``omphys run`` (ADR 0028, PR 4: generalized-alpha, fixed step).

An axial bar fixed at one end, in plane stress with rollers on its long sides and
``nu = 0`` (a 1D bar), starts at rest and is pulled at its free end by a traction
``S`` applied suddenly at ``t = 0``. The 1D solution is a wave bouncing between
the ends: the tip moves as a triangle wave of period ``4 L / c`` between 0 and
``2 S L / E``, so its mean over a period is the static displacement ``S L / E``
and it comes back to rest at ``4 L / c``. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
RHO = 7850.0  # kg/m^3
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m
S = 100e6  # Pa
PERIOD = 4 * L / C  # s, the first mode's

MODEL = f"""\
schema_version: 1
name: bar_dynamics
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{L} m, 10 mm]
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
      - {{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
      - {{type: traction, boundaries: right, traction_x: {S} Pa}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {PERIOD} s, step: {PERIOD / 100} s}}
probes:
  tip: {{point: [{L} m, 5 mm]}}
"""


def test_suddenly_loaded_bar_oscillates_about_the_static_displacement(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = run(write_model("bar_dynamics", MODEL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(shared_dir / "out" / "main_solid_probes.csv")
    times = [float(r["time [s]"]) for r in rows]
    tip = [float(r["displacement[0] [m]"]) for r in rows]
    static = S * L / E
    assert times[0] == 0.0
    assert tip[0] == 0.0  # at rest
    assert times[-1] == pytest.approx(PERIOD, rel=1e-12)
    mean = (
        sum(
            (a + b) / 2 * (t1 - t0)
            for a, b, t0, t1 in zip(tip, tip[1:], times, times[1:], strict=False)
        )
        / PERIOD
    )
    assert mean == pytest.approx(static, rel=0.01)
    assert max(tip) == pytest.approx(2 * static, rel=0.05)
    assert abs(tip[-1]) < 0.1 * static  # back near rest (6 % at T/100: the wave front)
