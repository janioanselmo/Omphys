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
    # Energy (ADR 0028): the stored energy is that of the strain left after the thermal one,
    # E s^2 per unit volume at rest (plane stress, nu = 0: s = alpha dT along x and along y;
    # the rollers keep the y part for ever). Constant temperature: no work, so kinetic +
    # stored keeps its start value (rho_inf = 1); the x part, half of it, becomes kinetic
    # energy when the release wave reaches the fixed end (t = T/4, the bar moving as a whole).
    energies = entry["energies"]
    rest = E * (ALPHA * DT) ** 2 * L * 0.01  # J/m
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in energies]
    drift = max(abs(t - totals[0]) for t in totals) / rest
    largest = max(e["kinetic_J"] for e in energies) / rest
    print(
        f"thermal shock {strategy}: stored at rest {energies[0]['strain_J'] / rest - 1:+.2e}, "
        f"balance drift {drift:.2e}, largest kinetic {largest:.4f} x rest"
    )
    assert energies[0]["strain_J"] == pytest.approx(rest, rel=1e-9)
    assert drift < 1e-9
    assert largest == pytest.approx(0.5, rel=0.05)  # sampled every T/100, as the peak
    assert all(abs(e["work_J"]) < 1e-9 * rest for e in energies)


HEATED = (
    MODEL.replace("@STRATEGY@", "segregated")
    .replace("name: bar_thermal_shock", "name: bar_heated")
    .replace(
        f"    initial: {{temperature: {T_REF + DT} K}}",
        f"    initial: {{temperature: {T_REF} K}}\n"
        "    sources:\n"
        "      - type: heat_source\n"
        "        regions: bar\n"
        f"        power_density: {RHO * 500.0 * DT / PERIOD} W/m^3",
    )
)


TRACTION = 10e6  # Pa
DAMPED = HEATED.replace(
    "    dynamics: dynamic\n",
    "    dynamics: dynamic\n"
    f"    damping: {{rayleigh: {{stiffness: {0.1 * PERIOD / math.pi} s}}}}\n",  # 10 % on mode 1
).replace(
    "      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}\n",
    "      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}\n"
    f"      - {{type: traction, boundaries: right, traction_x: {TRACTION} Pa}}\n",
)


def test_work_of_a_heating_closes_the_energy_balance(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # The same bar heated uniformly from T_ref by dT over one period (an insulated slab with
    # a uniform source: T linear in t, exact): the thermal strain grows, so the coupling
    # works on the solid. Stored + kinetic - work stays at its start value (rho_inf = 1).
    report = run(write_model("heated", HEATED), shared_dir / "heated")
    assert report.ok, [str(p) for p in report.problems]
    [entry] = report.manifest["engine"]["dynamics"]
    energies = entry["energies"]
    rest = E * (ALPHA * DT) ** 2 * L * 0.01  # J/m
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in energies]
    drift = max(abs(t - totals[0]) for t in totals) / rest
    end = energies[-1]
    print(
        f"heated bar: balance drift {drift:.2e}, work {end['work_J'] / rest:.6f} x rest, "
        f"stored {end['strain_J'] / rest:.6f}, kinetic {end['kinetic_J'] / rest:.2e}"
    )
    assert abs(energies[0]["strain_J"]) < 1e-12 * rest
    assert drift < 1e-9
    assert end["work_J"] == pytest.approx(end["strain_J"] + end["kinetic_J"], rel=1e-9)
    # A ramp lasting exactly one period leaves the bar at rest at the free expansion along x;
    # only the y part, held by the rollers, stores energy: 1/2 E s^2 per unit volume.
    assert end["work_J"] == pytest.approx(0.5 * rest, rel=1e-2)
    assert end["kinetic_J"] < 1e-2 * rest


def test_balance_with_damping_and_a_traction(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # Heated as above, with Rayleigh damping and a sudden end traction (a load of L): the
    # work now holds the traction's and the heating's, and kinetic + stored + dissipated -
    # work still keeps its start value (rho_inf = 1).
    report = run(write_model("damped", DAMPED), shared_dir / "damped")
    assert report.ok, [str(p) for p in report.problems]
    [entry] = report.manifest["engine"]["dynamics"]
    energies = entry["energies"]
    largest = max(abs(e["work_J"]) for e in energies)
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in energies]
    drift = max(abs(t - totals[0]) for t in totals) / largest
    end = energies[-1]
    print(
        f"damped bar: balance drift {drift:.2e}, work {end['work_J']:.6g} J/m, "
        f"dissipated {end['dissipated_J'] / end['work_J']:.4f} of it"
    )
    assert drift < 1e-9
    assert end["dissipated_J"] > 0.01 * end["work_J"] > 0.0


@pytest.mark.parametrize("radius", [1, 0.5])
@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_the_support_holds_the_rate_of_momentum(
    strategy: str,
    radius: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Heated at a steady rate from ``T_ref``, the bar pushes itself off its support.

    The only force along ``x`` is that of the support; the momentum is integrated here from the
    displacement, which never turns back, by Newmark's updates (from rest without load).
    """
    step = PERIOD / 100
    text = MODEL.replace("@STRATEGY@", strategy).replace(
        "spectral_radius: 1", f"spectral_radius: {radius}"
    )
    text = text.replace(
        f"initial: {{temperature: {T_REF + DT} K}}",
        f"initial: {{temperature: {T_REF} K}}\n"
        f"    sources: [{{type: heat_source, power_density: {RHO * 500 * DT / PERIOD} W/m^3}}]",
    )
    text += """\
output:
  formats: []
  boundary_series: true
  region_integrals:
    moved: {expression: "norm(displacement)", physics: solid}
"""
    name = f"support_{strategy}_{radius}"
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [series] = [
        s
        for s in report.result.boundary_series
        if (s.name, s.boundary) == ("reaction_force_x", "left")
    ]
    moved = [
        float(row["value"])
        for row in probe_rows(shared_dir / name / "main_solid_regions.csv")
        if row["quantity"] == "moved" and not row["region"]
    ]
    alpha_m, alpha_f = (2 * radius - 1) / (radius + 1), radius / (radius + 1)
    gamma, beta = 0.5 - alpha_m + alpha_f, (1 - alpha_m + alpha_f) ** 2 / 4
    speed = change = 0.0
    gaps = []
    for old, new, force in zip(moved, moved[1:], series.values, strict=False):
        after = (new - old - step * speed) / (beta * step**2) - (1 / (2 * beta) - 1) * change
        gaps.append(abs(force - RHO * ((1 - alpha_m) * after + alpha_m * change)))
        speed += step * ((1 - gamma) * change + gamma * after)
        change = after
    assert len(gaps) == len(series.values) == 100
    gap = max(gaps) / max(map(abs, series.values))
    print(f"support, {strategy}, rho {radius}: largest gap {gap:.1e} of the largest force")
    assert gap < 1e-7
    assert series.times[-1] == pytest.approx(PERIOD - alpha_f * step)
