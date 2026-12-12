r"""Joule heating with an electroquasistatic potential (ADR 0044): conduction heats, not D.

The two-layer lossy capacitor of the electric module's test
(``test_electric_eqs_capacitor.py``) under a step voltage, now coupled to heat
transfer: the Joule source is :math:`\sigma |\nabla V|^2`, from the conduction current
only (the displacement current stores energy in the field, it does not heat). At
the end of the step the coupling's ``joule_power`` must be
:math:`\sigma_1 E_1^2 d_1 + \sigma_2 E_2^2 d_2` with the exact fields of the
relaxing capacitor (backward Euler, small step), with both coupling strategies;
the electric physics is integrated in time inside the coupled group. Holds under
``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
D1, D2 = 1e-3, 2e-3  # m
SIGMA1, SIGMA2 = 2e-11, 1e-11  # S/m
EPS1, EPS2 = 2 * EPS0, 10 * EPS0
U, END = 10.0, 2.0  # V, s
TAU = (EPS1 * D2 + EPS2 * D1) / (SIGMA1 * D2 + SIGMA2 * D1)

MODEL = """\
schema_version: 1
name: capacitor_joule
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [high, low]
  source:
    primitive: interval
    layers: {{first: 1 mm, second: 2 mm}}
    sides: {{high: xmin, low: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a:
    regions: first
    properties:
      electrical_conductivity: 2e-11 S/m
      relative_permittivity: 2
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
  b:
    regions: second
    properties:
      electrical_conductivity: 1e-11 S/m
      relative_permittivity: 10
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  electric:
    type: electric_currents
    options: {{formulation: electroquasistatic}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 10 V}}
      - {{type: ground, boundaries: low}}
    initial: {{electric_potential: 0 V}}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [high, low], temperature: 300 K}}
    initial: {{temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: backward_euler
        span: {{end: 2 s, step: 0.005 s}}
        coupling_strategy: {strategy}
"""


def _field_1(t: float) -> float:
    """Exact field in the first layer (V/m), see the electric module's capacitor test."""
    start = EPS2 * U / (EPS1 * D2 + EPS2 * D1)
    final = SIGMA2 * U / (SIGMA1 * D2 + SIGMA2 * D1)
    return final + (start - final) * math.exp(-t / TAU)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_joule_power_is_that_of_the_conduction_current(
    strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / strategy
    report = run(write_model(f"joule_eqs_{strategy}", MODEL.format(strategy=strategy)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [entry] = report.result.info["coupling"]
    power = {q["region"]: q["value"] for q in entry["quantities"] if q["name"] == "joule_power"}
    e1 = _field_1(END)
    e2 = (U - e1 * D1) / D2
    exact = SIGMA1 * e1**2 * D1 + SIGMA2 * e2**2 * D2  # W/m^2
    print(f"EQS Joule {strategy}: {power[None]:.6e} W/m^2, exact {exact:.6e}")
    assert power[None] == pytest.approx(exact, rel=5e-3)
    # The quasi-static division (sigma only) would give another value by far.
    final = SIGMA2 * U / (SIGMA1 * D2 + SIGMA2 * D1)
    resistive = SIGMA1 * final**2 * D1 + SIGMA2 * ((U - final * D1) / D2) ** 2 * D2
    assert abs(resistive - exact) > 0.05 * exact
