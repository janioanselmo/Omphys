r"""Coupled transient steps that come to rest, with rates that have no value at 0 K.

``A <-> B`` in a closed, insulated box, with the heat of the reaction and rates written by
hand in the model file, ``r = k exp(-E/T) (c_a - c_b exp(H/T - s))``: at the zero field the
last exponential overflows, so the residual there is not finite and cannot be the scale of
the convergence test. The residual at the start of the step cannot be either: near rest it is
round-off. A second case adds a stationary field with no data of its own (its residual at
the zero field is zero), fed by ``c_a``.

The state at rest is known: :math:`c_a = c_b \exp(H/T - s)`, with ``c_a + c_b`` and the
enthalpy :math:`\rho c_p T + H R c_b` as at the start. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

TOTAL, START = 1000.0, 350.0  # mol/m^3, K
ENTHALPY, HEAT, SHIFT = 4000.0, 33257.0, 11.0  # H in K, H R in J/mol, s
RHO_C = 2e6  # J/(m^3 K)

RATE = "1e6[1/s]*exp(-6000[K]/temperature)*(c_a*FEEDBACK - c_b*exp(4000[K]/temperature - 11))"
MODEL = """\
schema_version: 1
name: rest
geometry:
  space: 1d
  regions: [box]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: box
    properties:
      diffusivity: 1e-7 m^2/s
      thermal_conductivity: 0.6 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 2000 J/(kg*K)
physics:
  a:
    type: species_transport
    field: c_a
    initial: {c_a: CA mol/m^3}
    sources: [{type: species_source, production_rate: {expression: "-RATE"}}]
  b:
    type: species_transport
    field: c_b
    initial: {c_b: CB mol/m^3}
    sources: [{type: species_source, production_rate: {expression: "RATE"}}]
  heat:
    type: heat_transfer
    initial: {temperature: T0 K}
    sources: [{type: heat_source, power_density: {expression: "-33257[J/mol]*RATE"}}]
EXTRA
studies:
  main:
    coupling_strategy: STRATEGY
    steps: [{type: transient, STEP}]
probes: {p0: {point: [0.4 m]}}
output: {formats: []}
"""
FED = """\
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients: {diffusion: 1, source: {expression: "c_a*1e4[m/mol]"}}
    boundary_conditions: [{type: dirichlet, boundaries: [left, right], w: 0}]
"""
JOINED = """\
constraints:
  loop: {type: periodic, source: left, target: right, translation: [1 m]}
"""
LONG = "span: {end: 1200 s, step: 20 s}"


def _rest() -> tuple[float, float, float]:
    """Concentrations (mol/m^3) and temperature (K) at rest, by bisection on ``c_b``."""
    low, high = 0.0, TOTAL
    for _ in range(200):
        b = (low + high) / 2
        t = START - HEAT * b / RHO_C
        low, high = (b, high) if TOTAL - b > b * math.exp(ENTHALPY / t - SHIFT) else (low, b)
    return TOTAL - b, b, t


def _model(
    strategy: str,
    step: str,
    start: tuple[float, float, float] = (TOTAL, 0.0, START),
    extra: str = "",
) -> str:
    feedback = "(1 + 1e-15*w)" if extra == FED else "1"
    text = MODEL.replace("STRATEGY", strategy).replace("STEP", step).replace("EXTRA\n", extra)
    text = text.replace("RATE", RATE).replace("FEEDBACK", feedback)
    for name, value in zip(("CA", "CB", "T0"), start, strict=True):
        text = text.replace(name, repr(value))
    return text


@pytest.mark.parametrize(
    ("strategy", "step", "from_rest", "extra"),
    [
        ("monolithic", LONG, False, ""),
        ("monolithic", f"scheme: crank_nicolson, {LONG}", False, ""),
        ("monolithic", f"{LONG}, adaptive: {{tolerance: 1e-2}}", False, ""),
        ("monolithic", LONG, False, FED),
        ("segregated", LONG, False, ""),
        ("segregated", "span: {end: 200 s, step: 20 s}", True, ""),
        ("segregated", LONG, False, JOINED),
    ],
    ids=["monolithic", "crank_nicolson", "adaptive", "fed", "segregated", "restart", "periodic"],
)
def test_reaches_the_state_at_rest(
    strategy: str,
    step: str,
    from_rest: bool,
    extra: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    exact = _rest()
    a, b, t = (round(value, 6) for value in exact)
    start = (a, b, t) if from_rest else (TOTAL, 0.0, START)
    report = run(write_model("rest", _model(strategy, step, start, extra)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    fields = {f.name: f for f in report.result.fields}
    # the segregated loop stops at 1e-6 of each field per step (coupling.tolerance)
    accuracy = 1e-9 if strategy == "monolithic" else 1e-5
    for name, value in zip(("c_a", "c_b", "temperature"), exact, strict=True):
        assert fields[name].minimum == pytest.approx(value, rel=accuracy), name
        assert fields[name].maximum == pytest.approx(value, rel=accuracy), name
