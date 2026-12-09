"""Adaptive time steps in coupled groups (ADR 0023 on ADR 0018): order, a Joule wire, the steps.

The controller of ADR 0023 runs on the coupled step: each attempt solves the
group (segregated loop or monolithic Newton's method) with a step and with two
half-steps; the error is the largest of the members' relative errors, each
field on its own scale.

- Order: the coupled manufactured solution of ``test_joule_mms`` (1D, P2,
  sigma linear in T, V = b X^2, T = T0 + a sin(pi X) e^(t / tau)); with error
  per step the error at the end scales as tol^(p/(p+1)): 1/2 for backward
  Euler, 2/3 for Crank-Nicolson; the steps as tol^(-1/(p+1)).
- A copper wire heated by its own current (``examples/multiphysics/joule_wire``,
  transient from 293 K, Crank-Nicolson): the adaptive run follows a fixed
  step 40 times smaller than its output interval at every output instant,
  both strategies, in far fewer steps.
- The steps: small at the start (the source switched on), growing as the wire
  approaches its steady state, up to the output interval; no failed step,
  few rejected.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

T0, A, B, BETA, TAU = 300.0, 10.0, 1.0, 0.01, 0.5  # K, K, V, 1/K, s

X = "(x/1[m])"

MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [body]
  boundaries: [low, high]
  source: {{primitive: interval, size: [1 m], sides: {{low: xmin, high: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity:
        table: {{temperature: [250 K, 350 K], value: [0.5 S/m, 1.5 S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: ground, boundaries: low}}
      - {{type: electric_potential, boundaries: high, electric_potential: 1 V}}
    sources:
      - type: current_source
        regions: body
        current_source: {{expression: "{current}"}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [low, high], temperature: 300 K}}
    sources:
      - type: heat_source
        regions: body
        power_density: {{expression: "{heat}"}}
    initial: {{temperature: {{expression: "300[K] + 10[K]*sin(pi*x/1[m])"}}}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: {scheme}
        span: {{end: 0.4 s, step: 0.2 s}}
        adaptive: {{tolerance: {tolerance}}}
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-10, max_iterations: 50}}
        solver: {{relative_tolerance: 1e-10}}
probes:
{probes}
"""

LINE_POINTS = [0.13 + 0.1 * i for i in range(9)]


def _sources() -> tuple[str, str]:
    """Current source (A/m^3) and heat source (W/m^3) of the manufactured fields (1D)."""
    shape, slope, g = f"sin(pi*{X})", f"pi*{X}*cos(pi*{X})", "exp(t/0.5[s])"
    current = f"-2*(1 + {BETA * A}*{shape}*{g} + {BETA * A}*{slope}*{g})*1[A/m^3]"
    heat = (
        f"({A / TAU}*{shape}*{g} + {math.pi**2 * A!r}*{shape}*{g} "
        f"- 4*(1 + {BETA * A}*{shape}*{g})*{X}^2)*1[W/m^3]"
    )
    return current, heat


def _mms(
    name: str,
    scheme: str,
    strategy: str,
    tolerance: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[float, dict[str, Any]]:
    """Largest error of T at the probes at the end, and the adaptive counts."""
    current, heat = _sources()
    probes = "\n".join(f"  p{i}: {{point: [{p} m]}}" for i, p in enumerate(LINE_POINTS))
    text = MMS.format(
        name=name,
        scheme=scheme,
        strategy=strategy,
        tolerance=tolerance,
        current=current,
        heat=heat,
        probes=probes,
    )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = probe_rows(out / "main_heat_probes.csv")
    assert sorted({float(r["time [s]"]) for r in rows}) == [0.0, 0.2, 0.4]  # exact instants
    error = 0.0
    for row in rows:
        if float(row["time [s]"]) != 0.4:
            continue
        x = LINE_POINTS[int(row["probe"].removeprefix("p"))]
        exact = T0 + A * math.sin(math.pi * x) * math.exp(0.4 / TAU)
        error = max(error, abs(float(row["temperature [K]"]) - exact))
    entry: dict[str, Any] = report.result.info["coupling"][0]
    return error, entry["adaptive"]


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(
    ("scheme", "tolerances", "order"),
    [
        ("backward_euler", (1e-5, 1e-6, 1e-7), 1),
        ("crank_nicolson", (1e-6, 1e-7, 1e-8), 2),
    ],
)
def test_coupled_error_scales_with_the_tolerance(
    strategy: str,
    scheme: str,
    tolerances: tuple[float, ...],
    order: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    runs = [
        _mms(
            f"amms_{strategy}_{scheme}_{i}",
            scheme,
            strategy,
            tol,
            write_model,
            shared_dir,
            probe_rows,
        )
        for i, tol in enumerate(tolerances)
    ]
    errors = [error for error, _ in runs]
    accepted = [counts["accepted"] for _, counts in runs]
    rate = np.polyfit(np.log(tolerances), np.log(errors), 1)[0]
    work = np.polyfit(np.log(tolerances), np.log(accepted), 1)[0]
    print(
        f"coupled adaptive {strategy} {scheme}: error exponent {rate:.2f}, errors {errors}, "
        f"steps exponent {work:.2f}, steps {accepted}, "
        f"rejected {[c['rejected'] for _, c in runs]}, failed {[c['failed'] for _, c in runs]}"
    )
    assert rate == pytest.approx(order / (order + 1), abs=0.1), (rate, errors, accepted)
    assert work == pytest.approx(-1 / (order + 1), abs=0.12), (work, accepted)
    for _, counts in runs:
        assert counts["failed"] == 0
        assert sum(counts["steps_s"]) == pytest.approx(0.4, rel=1e-12)


WIRE = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [wire]
  boundaries: [terminal, ground_end, surface]
  source:
    primitive: rectangle
    size: [1 mm, 10 cm]
    sides: {{terminal: ymin, ground_end: ymax, surface: xmax}}
mesh: {{max_size: 0.5 mm}}
materials:
  copper:
    regions: wire
    properties:
      thermal_conductivity: 400 W/(m*K)
      density: 8960 kg/m^3
      heat_capacity: 385 J/(kg*K)
      electrical_conductivity:
        table:
          temperature: [293 K, 313 K, 333 K, 353 K]
          value: [5.96e7 S/m, 5.52e7 S/m, 5.14e7 S/m, 4.81e7 S/m]
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 10 mV}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 293 K}}
    boundary_conditions:
      - type: convection
        boundaries: surface
        heat_transfer_coefficient: 20 W/(m^2*K)
        external_temperature: 293 K
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: crank_nicolson
        span: {{end: 600 s, step: {step} s}}
        output_every: {every}
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-10}}
{adaptive}
probes:
  axis: {{point: [0 mm, 5 cm]}}
"""


def _wire(
    name: str,
    strategy: str,
    adaptive: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[dict[float, float], dict[str, Any]]:
    """T on the axis at each written instant, and the coupling report."""
    text = WIRE.format(
        name=name,
        strategy=strategy,
        step=60 if adaptive else 1.5,
        every=1 if adaptive else 40,
        adaptive="        adaptive: {tolerance: 1e-6}" if adaptive else "",
    )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = probe_rows(out / "main_heat_probes.csv")
    axis = {round(float(r["time [s]"]), 9): float(r["temperature [K]"]) for r in rows}
    entry: dict[str, Any] = report.result.info["coupling"][0]
    return axis, {**entry, "engine": dict(report.result.info)}


def test_joule_wire_follows_a_fine_fixed_step(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    reference, fixed = _wire(
        "wire_fixed", "segregated", False, write_model, shared_dir, probe_rows
    )
    instants = [60.0 * k for k in range(11)]
    assert sorted(reference) == instants
    rise = reference[600.0] - 293.0
    print(f"wire, fixed 1.5 s: rise {rise:.6f} K, {fixed['solves']} solves")
    assert 5 < rise < 20
    for strategy in ("segregated", "monolithic"):
        axis, entry = _wire(
            f"wire_adaptive_{strategy}", strategy, True, write_model, shared_dir, probe_rows
        )
        counts = entry["adaptive"]
        steps = counts["steps_s"]
        worst = max(abs(axis[t] - reference[t]) for t in instants)
        print(
            f"wire adaptive {strategy}: largest difference {worst:.3e} K over {rise:.3f} K, "
            f"{counts['accepted']} steps ({counts['rejected']} rejected, "
            f"{counts['failed']} failed), {counts['step_min_s']:.3g} to "
            f"{counts['step_max_s']:.3g} s; first steps {[round(s, 4) for s in steps[:6]]}, "
            f"last {[round(s, 2) for s in steps[-4:]]}"
        )
        assert sorted(axis) == instants  # every output instant, exactly
        assert worst < 3e-4 * rise
        # The step history: small at the start, growing to the output interval.
        assert counts["failed"] == 0
        assert counts["rejected"] <= 0.1 * counts["accepted"]
        assert sum(steps) == pytest.approx(600.0, rel=1e-12)
        assert steps[0] <= 1.0
        # The last output intervals are taken in two steps of 30 s (a step of ~32 s
        # would leave a sliver, ADR 0023 rule 5).
        assert counts["step_max_s"] >= 25.0
        assert max(steps[:3]) * 20 < min(steps[-3:])
        # Apart from the cuts at output instants the step never shrinks: no rejection.
        assert counts["rejected"] == 0
        assert counts["accepted"] < 400 / 4  # the fixed reference took 400 steps
        engine = entry["engine"]
        assert engine["time_steps"] == 2 * counts["accepted"]  # counted per physics
        assert engine["time_steps_rejected"] == 2 * counts["rejected"]
