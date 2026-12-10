"""Adaptive time steps for a solid with inertia in a coupled group (ADR 0023, ADR 0028).

The bar of ``test_thermal_expansion_dynamic.py`` (plane stress, ``nu = 0``, rollers on
its long sides, fixed at one end: a 1D bar of period ``T = 4 L / c``), its solid a
generalized-alpha member of the coupled loop (``rho_inf = 1``), marched by the
coupled adaptive loop with the Zienkiewicz-Xie estimate:

- **only inertia:** the heat physics is solved first (stationary, at the reference
  temperature) and the solid alone in the transient step, started from its first mode
  shape ``A sin(pi x / 2L)``: one solve per attempt. At ``t = 2.25 T`` (a zero
  crossing of ``A cos(omega t)``) the error goes as ``tol^(2/3)`` (ADR 0023, ``p = 2``).
- **mixed:** the heat physics, transient (Crank-Nicolson, step doubling), heats the bar
  smoothly (a source ``sin^2(pi t / T)``) while the solid rings; the error against a
  fixed step of ``T/400`` goes as ``tol^(2/3)``; the ``absolute_tolerance`` in metres
  bounds the displacement only (the temperature is measured relative to its size).

Also under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, RHO, ALPHA = 200e9, 7850.0, 12e-6  # Pa, kg/m^3, 1/K
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m
T_REF, DT = 293.15, 100.0  # K
PERIOD = 4 * L / C  # s
END = 2.25 * PERIOD  # s
AMPLITUDE = 1e-4  # m
Q = RHO * 500.0 * DT / PERIOD  # W/m^3: heats by dT over a period on average

PURE_HEAT = (
    "    boundary_conditions:\n"
    f"      - {{type: temperature, boundaries: [left, right, bottom, top], "
    f"temperature: {T_REF} K}}\n"
)
PURE_INITIAL = (
    f'    initial: {{displacement_x: {{expression: "{AMPLITUDE}[m]*sin(pi*x/{2 * L}[m])"}}}}\n'
)
MIXED_HEAT = (
    f"    initial: {{temperature: {T_REF} K}}\n"
    "    sources:\n"
    "      - type: heat_source\n"
    "        regions: bar\n"
    f'        power_density: {{expression: "{2 * Q}[W/m^3]*sin(pi*t/{PERIOD}[s])^2"}}\n'
)


def _model(name: str, mixed: bool, stepping: str) -> str:
    """The bar's model file; ``stepping`` ends the transient step's mapping."""
    common = f"span: {{end: {END} s, step: {END / 3} s}}, spectral_radius: 1, "
    common += "solver: {relative_tolerance: 1e-12}" + stepping
    if mixed:
        steps = f"      - {{type: transient, scheme: crank_nicolson, {common}}}\n"
    else:
        steps = (
            "      - {type: stationary, physics: [heat]}\n"
            f"      - {{type: transient, physics: [solid], {common}}}\n"
        )
    return f"""\
schema_version: 1
name: {name}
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
{MIXED_HEAT if mixed else PURE_HEAT}  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    dynamics: dynamic
{"" if mixed else PURE_INITIAL}    boundary_conditions:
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
{steps}probes:
  tip: {{point: [{L} m, 5 mm]}}
"""


def _tip(
    name: str,
    text: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[float, list[float], dict[str, Any]]:
    """Run a model; return the tip displacement at the end, the probe times and the manifest."""
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    [probes] = sorted((shared_dir / name).glob("*solid_probes.csv"))
    rows = probe_rows(probes)
    times = [float(r["time [s]"]) for r in rows]
    return float(rows[-1]["displacement[0] [m]"]), times, report.manifest


def _adaptive(manifest: dict[str, Any]) -> dict[str, Any]:
    [entry] = [e for e in manifest["engine"]["coupling"] if "adaptive" in e]
    adaptive: dict[str, Any] = entry["adaptive"]
    return adaptive


def test_only_inertia_follows_the_tolerance_law(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    errors, counts = [], []
    for tol in (1e-3, 1e-4):
        name = f"pure_{tol:g}"
        text = _model(name, False, f", adaptive: {{tolerance: {tol}}}")
        tip, times, manifest = _tip(name, text, write_model, shared_dir, probe_rows)
        errors.append(abs(tip) / AMPLITUDE)  # A cos(omega t) = 0 at 2.25 T
        counts.append(_adaptive(manifest)["accepted"])
        assert times[-1] == pytest.approx(END, rel=1e-12)  # output instants hit exactly
        # rho_inf = 1, no load, constant temperature: rejected attempts restored the
        # velocity and the work, so the energy stays at its start value.
        [entry] = manifest["engine"]["dynamics"]
        totals = [e["kinetic_J"] + e["strain_J"] - e["work_J"] for e in entry["energies"]]
        assert max(abs(t - totals[0]) for t in totals) < 1e-9 * totals[0]
    slope = math.log10(errors[0] / errors[1])
    print(f"coupled inertia, adaptive: errors {errors}, steps {counts}, slope {slope:.2f}")
    assert 0.5 < slope < 1.0  # tol^(2/3)
    assert counts[1] > counts[0]


def test_mixed_group_follows_the_tolerance_law(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    reference, _, _ = _tip(
        "mixed_fixed",
        _model("mixed_fixed", True, "").replace(f"step: {END / 3} s", f"step: {PERIOD / 400} s"),
        write_model,
        shared_dir,
        probe_rows,
    )
    free = ALPHA * DT * L
    errors, counts = [], []
    for tol in (1e-3, 1e-4):
        name = f"mixed_{tol:g}"
        bound = f", adaptive: {{tolerance: {tol}, absolute_tolerance: {tol * 1e-3} m}}"
        tip, _, manifest = _tip(
            name, _model(name, True, bound), write_model, shared_dir, probe_rows
        )
        errors.append(abs(tip - reference) / free)
        counts.append(_adaptive(manifest)["accepted"])
    slope = math.log10(errors[0] / errors[1])
    print(f"coupled heat + inertia, adaptive: errors {errors}, steps {counts}, slope {slope:.2f}")
    assert 0.5 < slope < 1.0  # tol^(2/3)
    assert counts[1] > counts[0]
