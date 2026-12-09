"""Elastodynamics through ``omphys run`` (ADR 0028, PRs 4 and 5: generalized-alpha, damping).

An axial bar fixed at one end, in plane stress with rollers on its long sides and
``nu = 0`` (a 1D bar), starts at rest and is pulled at its free end by a traction
``S`` applied suddenly at ``t = 0``. The 1D solution is a wave bouncing between
the ends: the tip moves as a triangle wave of period ``4 L / c`` between 0 and
``2 S L / E``, so its mean over a period is the static displacement ``S L / E``
and it comes back to rest at ``4 L / c``. With a constant load and rho_inf = 1
the scheme keeps ``kinetic + strain = work of the load`` (``S H u_tip`` per metre
of depth); Rayleigh damping takes energy out. The manifest's ``work_J`` and
``dissipated_J`` close the balance ``kinetic + strain + dissipated = work`` to
round-off with rho_inf = 1, damped or not; below 1 the scheme's own dissipation
keeps the left side under the work. Also under ``mpirun -n 2``.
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
    @DAMPING@
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
      - {{type: traction, boundaries: right, traction_x: {S} Pa}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {PERIOD} s, step: {PERIOD / 100} s}}
        spectral_radius: @RADIUS@
probes:
  tip: {{point: [{L} m, 5 mm]}}
"""


def _run(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    name: str,
    radius: float = 0.8,
    damping: str = "",
) -> Any:
    text = MODEL.replace("@RADIUS@", str(radius)).replace("@DAMPING@", damping)
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def _tip(
    probe_rows: Callable[[Path], list[dict[str, str]]], folder: Path
) -> tuple[list[float], list[float]]:
    rows = probe_rows(folder / "main_solid_probes.csv")
    return [float(r["time [s]"]) for r in rows], [float(r["displacement[0] [m]"]) for r in rows]


def _energies(report: Any) -> list[float]:
    """Kinetic plus strain energy, in J per metre of depth, at the output instants."""
    [entry] = report.manifest["engine"]["dynamics"]
    return [e["kinetic_J"] + e["strain_J"] for e in entry["energies"]]


def test_suddenly_loaded_bar_oscillates_about_the_static_displacement(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    report = _run(write_model, shared_dir, "bar")
    times, tip = _tip(probe_rows, shared_dir / "bar")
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
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["physics"] == "solid"
    assert entry["scheme"] == "generalized_alpha"
    assert entry["spectral_radius"] == 0.8
    assert len(entry["energies"]) == len(times)
    assert any(Path(f).name == "main_solid_velocity.xdmf" for f in report.manifest["files"])


def test_energy_balance_and_rayleigh_damping(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    undamped = _run(write_model, shared_dir, "conservative", radius=1.0)
    _, tip = _tip(probe_rows, shared_dir / "conservative")
    work = [S * H * u for u in tip]
    energies = _energies(undamped)
    peak = max(range(len(work)), key=lambda n: work[n])
    assert energies[peak] == pytest.approx(work[peak], rel=1e-3)
    f1 = C / (4 * L)
    damping = (
        "damping: {rayleigh: {ratios: "
        f"[{{frequency: {f1} Hz, ratio: 0.05}}, {{frequency: {3 * f1} Hz, ratio: 0.05}}]}}}}"
    )
    damped = _run(write_model, shared_dir, "damped", radius=1.0, damping=damping)
    _, tip = _tip(probe_rows, shared_dir / "damped")
    lost = 1 - _energies(damped)[peak] / (S * H * tip[peak])
    assert 0.05 < lost < 0.5, lost


def _balance(report: Any) -> tuple[list[float], list[float]]:
    """Work of the load, and kinetic + strain + dissipated energy, at the output instants."""
    [entry] = report.manifest["engine"]["dynamics"]
    rows = entry["energies"]
    return [e["work_J"] for e in rows], [
        e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] for e in rows
    ]


def test_manifest_closes_the_energy_balance(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    f1 = C / (4 * L)
    damping = f"damping: {{rayleigh: {{mass: {0.1 * f1} 1/s, stiffness: {0.02 / f1} s}}}}"
    gaps = {}
    for name, radius, extra in (
        ("balance", 1.0, ""),
        ("balance_damped", 1.0, damping),
        ("balance_dissipative", 0.8, ""),
    ):
        report = _run(write_model, shared_dir, name, radius=radius, damping=extra)
        work, held = _balance(report)
        top = max(work)
        gaps[name] = [(w - e) / top for w, e in zip(work, held, strict=True)]
        if name == "balance":
            _, tip = _tip(probe_rows, shared_dir / name)
            peak = max(range(len(work)), key=lambda n: work[n])
            assert work[peak] == pytest.approx(S * H * tip[peak], rel=1e-3)  # uniform pull
        if name == "balance_damped":
            [entry] = report.manifest["engine"]["dynamics"]
            assert entry["energies"][-1]["dissipated_J"] > 0.05 * top
    print({k: (min(v), max(v)) for k, v in gaps.items()})
    assert max(abs(g) for g in gaps["balance"]) < 1e-10
    assert max(abs(g) for g in gaps["balance_damped"]) < 1e-10
    assert min(gaps["balance_dissipative"]) > -1e-10  # numerical dissipation only takes
    assert max(gaps["balance_dissipative"]) > 1e-3
