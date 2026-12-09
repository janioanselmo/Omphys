"""Energy balance of every time step of a coupled Joule transient (ADR 0018, verification plan).

A bar of length L (1D, per square metre of section), a voltage U between its
ends, sigma tabulated linearly in T (two-way coupling), convection to 300 K at
both ends (no Dirichlet condition on the temperature, so every watt goes through
the convection), heated from 300 K. P1 on a uniform mesh, with a line probe on
every node: the probes then hold the whole discrete fields, and each term of
the balance is integrated exactly from them, independently of the solver:

- stored energy E = rho c_p int T dx (trapezoid rule, exact for P1);
- Joule input P = int sigma(T) |dV/dx|^2 dx (sigma linear in T and |dV/dx|
  constant on each element: sigma at the element's mean T, exact);
- losses Q = h (T(0) - T_ext) + h (T(L) - T_ext).

The theta scheme, quasi-static potential included, must give

    (E^{n+1} - E^n) / dt = theta (P - Q)^{n+1} + (1 - theta) (P - Q)^n

at every step (backward Euler, theta = 1; Crank-Nicolson, theta = 1/2, after
its backward Euler start-up half-steps, whose middle instants are not written),
to the solver's tolerance, with both coupling strategies. The final Joule
power and heat flows of the manifest are checked against the same sums.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

L, N = 0.1, 50  # m, elements
RHO_C, H, T_EXT = 4.0e6, 500.0, 300.0  # J/(m^3 K), W/(m^2 K), K
SIGMA0, BETA = 1.0e6, 0.002  # S/m, 1/K: sigma = sigma0 (1 + beta (T - 300 K))
STARTUP = 2  # Crank-Nicolson steps replaced by two backward Euler half-steps

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: 2 mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      density: 8000 kg/m^3
      heat_capacity: 500 J/(kg*K)
      electrical_conductivity:
        table: {{temperature: [300 K, 400 K], value: [1e6 S/m, 1.2e6 S/m]}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 0.1 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: convection
        boundaries: [terminal, ground_end]
        heat_transfer_coefficient: 500 W/(m^2*K)
        external_temperature: 300 K
    initial: {{temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: {scheme}
        span: {{end: 20 s, step: 1 s}}
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-12, max_iterations: 50}}
        solver: {{relative_tolerance: 1e-13}}
probes:
  nodes: {{line: {{from: [0 m], to: [10 cm], points: {points}}}}}
"""


def _by_time(rows: list[dict[str, str]], column: str) -> dict[float, list[float]]:
    """Values of a line probe at each instant, ordered along the line."""
    instants: dict[float, dict[int, float]] = {}
    for row in rows:
        instants.setdefault(float(row["time [s]"]), {})[int(row["index"])] = float(row[column])
    return {t: [v[i] for i in sorted(v)] for t, v in sorted(instants.items())}


def _terms(potential: list[float], temperature: list[float]) -> tuple[float, float, float]:
    """Stored energy (J/m^2), Joule input and convection losses (W/m^2) of nodal P1 fields."""
    h = L / N
    stored = RHO_C * h * (sum(temperature) - (temperature[0] + temperature[-1]) / 2)
    joule = 0.0
    for i in range(N):
        mean = (temperature[i] + temperature[i + 1]) / 2
        sigma = SIGMA0 * (1 + BETA * (mean - T_EXT))
        joule += sigma * ((potential[i + 1] - potential[i]) / h) ** 2 * h
    losses = H * (temperature[0] - T_EXT) + H * (temperature[-1] - T_EXT)
    return stored, joule, losses


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(("scheme", "theta"), [("backward_euler", 1.0), ("crank_nicolson", 0.5)])
def test_energy_balance_at_every_step(
    scheme: str,
    theta: float,
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"energy_{scheme}_{strategy}"
    text = MODEL.format(name=name, scheme=scheme, strategy=strategy, points=N + 1)
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    potentials = _by_time(probe_rows(out / "main_electric_probes.csv"), "electric_potential [V]")
    temperatures = _by_time(probe_rows(out / "main_heat_probes.csv"), "temperature [K]")
    times = sorted(temperatures)
    assert len(times) == 21
    terms = [_terms(potentials[t], temperatures[t]) for t in times]
    worst = 0.0
    for number in range(1, len(times)):
        if theta != 1.0 and number <= STARTUP:
            continue
        dt = times[number] - times[number - 1]
        (e_old, p_old, q_old), (e_new, p_new, q_new) = terms[number - 1], terms[number]
        rate = (e_new - e_old) / dt
        net = theta * (p_new - q_new) + (1 - theta) * (p_old - q_old)
        worst = max(worst, abs(rate - net) / p_new)
    heating = temperatures[times[-1]]
    print(
        f"energy {scheme} {strategy}: largest imbalance {worst:.2e} of the Joule power; "
        f"T {min(heating):.4f}..{max(heating):.4f} K; P {terms[-1][1]:.6g} W/m^2, "
        f"Q {terms[-1][2]:.6g} W/m^2; coupling {report.result.info['coupling'][0]}"
    )
    assert max(heating) > T_EXT + 1.0  # the bar did heat up
    assert worst < 1e-9
    # The manifest's final Joule power and heat flows are the same sums.
    entry = report.result.info["coupling"][0]
    power = next(q["value"] for q in entry["quantities"] if q["region"] is None)
    assert power == pytest.approx(terms[-1][1], rel=1e-10)
    if theta == 1.0:  # the flows of backward Euler are those of the new instant
        flows = {
            q.boundary: q.value
            for q in report.result.boundary_quantities
            if q.physics == "heat" and q.name == "heat_flow"
        }
        assert sum(flows.values()) == pytest.approx(terms[-1][2], rel=1e-9)
