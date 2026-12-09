"""Thermal stress with inertia: heat -> solid in a dynamic step (ADR 0018, ADR 0028).

An axial bar (plane stress, rollers on its long sides, ``nu = 0``: a 1D bar) fixed at
one end, at rest at the reference temperature, is heated at ``t = 0`` by ``dT`` at
once (an insulated heat physics started at ``T_ref + dT`` keeps that uniform
temperature). The thermal strain acts as a sudden load: the free end moves as a
triangle wave of period ``4 L / c`` between 0 and ``2 alpha dT L``, so its mean over
a period is the quasi-static expansion ``alpha dT L`` and it is back at rest after
one period, as for the suddenly loaded bar of the solid module. The solid is a
generalized-alpha member of the coupled loop; both coupling strategies. Also under
``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, RHO, ALPHA = 200e9, 7850.0, 12e-6  # Pa, kg/m^3, 1/K
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m
T_REF, DT = 293.15, 100.0  # K
PERIOD = 4 * L / C  # s

MODEL = f"""\
schema_version: 1
name: bar_thermal_shock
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
    properties:
      youngs_modulus: {E} Pa
      poissons_ratio: 0
      density: {RHO} kg/m^3
      thermal_expansion_coefficient: {ALPHA} 1/K
      thermal_conductivity: 50 W/(m*K)
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: {T_REF + DT} K}}
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {T_REF} K
studies:
  main:
    steps:
      - type: transient
        span: {{end: {PERIOD} s, step: {PERIOD / 100} s}}
        spectral_radius: 1
        coupling_strategy: @STRATEGY@
        solver: {{relative_tolerance: 1e-12}}
probes:
  tip: {{point: [{L} m, 5 mm]}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_suddenly_heated_bar_rings_about_the_free_expansion(
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"shock_{strategy}"
    report = run(write_model(name, MODEL.replace("@STRATEGY@", strategy)), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    times = [float(r["time [s]"]) for r in rows]
    tip = [float(r["displacement[0] [m]"]) for r in rows]
    free = ALPHA * DT * L
    mean = (
        sum(
            (a + b) / 2 * (t1 - t0)
            for a, b, t0, t1 in zip(tip, tip[1:], times, times[1:], strict=False)
        )
        / PERIOD
    )
    print(
        f"thermal shock {strategy}: mean {mean / free - 1:+.2e}, peak {max(tip) / free:.4f} "
        f"x free, end {tip[-1] / free:+.3f} x free"
    )
    assert tip[0] == 0.0
    assert mean == pytest.approx(free, rel=0.01)
    assert max(tip) == pytest.approx(2 * free, rel=0.05)
    assert abs(tip[-1]) < 0.1 * free
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["physics"] == "solid"
    assert entry["spectral_radius"] == 1.0
    assert len(entry["energies"]) == len(times)
    assert entry["energies"][0]["kinetic_J"] == 0.0
    assert any(Path(f).name == "main_solid_velocity.xdmf" for f in report.manifest["files"])
