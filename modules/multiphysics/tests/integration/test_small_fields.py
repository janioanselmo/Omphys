"""Fields of any size are solved to the same relative accuracy (ADR 0029).

A Krylov solver and the check of each physics of a coupled group had an absolute floor of
1e-10 in the units of the field, or of its residual: a steel beam under 10 Pa came out 30 %
off with ``linear_solver: iterative``, one under 0.01 Pa with no displacement at all, and a
monolithic group kept a potential of 1 nV unsolved even with the direct solver. Without an
``absolute_tolerance`` there is no floor now, so that

- the iterative solvers give the direct one's answer whatever the size of the load;
- a load 1e-9 times smaller gives a field 1e-9 times smaller in a linear problem;
- no load at all gives no field, and a start on the solution stays there.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]
Write = Callable[[str, str], Path]

HEAD = """\
schema_version: 1
name: small
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, top]
  source:
    primitive: rectangle
    size: [10 mm, 2 mm]
    sides: {left: xmin, right: xmax, top: ymax}
mesh: {max_size: 0.5 mm}
"""
TAIL = """\
studies: {main: {steps: [STEP]}}
probes:
  end: {point: [9.9 mm, 0.3 mm]}
  middle: {point: [4.1 mm, 1.7 mm]}
"""
STATIONARY = "{type: stationary, solver: {linear_solver: SOLVER}}"
TRANSIENT = "{type: transient, span: {end: 5 s, step: 1 s}, solver: {linear_solver: SOLVER}}"
MONOLITHIC = STATIONARY.replace("solver:", "coupling_strategy: monolithic, solver:", 1)

SOLID = """\
materials:
  steel: {regions: body, properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: left}
      - {type: pressure, boundaries: top, pressure: LOAD Pa}
"""
SPECIES = """\
materials:
  m: {regions: body, properties: {diffusivity: 1e-6 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: 2}
    initial: {concentration: 0 mol/m^3}
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: LOAD mol/m^3}
    sources:
      - {type: reaction, rate_constant: 0.05 1/s}
"""
# Two species that read each other: a coupled group, linear in the concentration fed.
PAIR = """\
materials:
  m: {regions: body, properties: {diffusivity: 1e-9 m^2/s}}
physics:
  a:
    type: species_transport
    field: c_a
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: LOAD mol/m^3}
    sources:
      - {type: species_source, production_rate: {expression: "2e-5[1/s]*(c_b - 3*c_a)"}}
  b:
    type: species_transport
    field: c_b
    boundary_conditions:
      - {type: concentration, boundaries: right, concentration: 0 mol/m^3}
    sources:
      - {type: species_source, production_rate: {expression: "2e-5[1/s]*(3*c_a - c_b)"}}
"""
# A heated body with a voltage so small that it does not heat it: linear in the voltage.
JOULE = """\
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 10 W/(m*K)
      electrical_conductivity:
        expression: "1e-3[S/m]*(1 + (temperature - 300[K])/50[K])"
physics:
  electric:
    type: electric_currents
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: right, electric_potential: LOAD V}
      - {type: ground, boundaries: left}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - {type: heat_flux, boundaries: top, heat_flux: 1e4 W/m^2}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
"""
# Nonlinear, started on its solution: every Newton step is round-off.
AT_REST = """\
materials:
  m:
    regions: body
    properties:
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
      thermal_conductivity:
        expression: "10[W/(m*K)]*(1 + ((temperature - 290[K])/50[K])^2)"
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - {type: radiation, boundaries: top, emissivity: 0.8, ambient_temperature: 300 K}
"""


@pytest.fixture
def solve(write_model: Write, shared_dir: Path, probe_rows: Rows) -> Callable[..., list[float]]:
    """Run a model and return one column of a probe file, every instant and point."""

    def solved(
        model: str, step: str, load: float, solver: str, physics: str, column: str
    ) -> list[float]:
        name = f"{physics}_{solver}_{load:g}"
        text = HEAD + model + TAIL.replace("STEP", step)
        path = write_model(name, text.replace("SOLVER", solver).replace("LOAD", repr(load)))
        report = run(path, shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return [float(r[column]) for r in probe_rows(shared_dir / name / f"main_{physics}.csv")]

    return solved


@pytest.mark.parametrize(
    ("model", "step", "load", "physics", "column"),
    [
        (SOLID, STATIONARY, 1e6, "solid_probes", "displacement[1] [m]"),
        (SPECIES, STATIONARY, 1.0, "species_probes", "concentration [mol/m**3]"),
        (SPECIES, TRANSIENT, 1.0, "species_probes", "concentration [mol/m**3]"),
        (PAIR, STATIONARY, 1.0, "b_probes", "c_b [mol/m**3]"),
        (PAIR, MONOLITHIC, 1.0, "b_probes", "c_b [mol/m**3]"),
    ],
    ids=["solid", "species", "transient", "segregated", "monolithic"],
)
def test_a_load_a_thousand_million_times_smaller(
    model: str,
    step: str,
    load: float,
    physics: str,
    column: str,
    solve: Callable[..., list[float]],
) -> None:
    """The same field times 1e-9, the direct solver's, and nothing without a load."""
    whole = solve(model, step, load, "iterative", physics, column)
    small = solve(model, step, load * 1e-9, "iterative", physics, column)
    direct = solve(model, step, load * 1e-9, "direct", physics, column)
    size = max(map(abs, direct))
    assert size > 0
    assert small == pytest.approx(direct, rel=0, abs=2e-6 * size)
    assert [1e-9 * v for v in whole] == pytest.approx(small, rel=0, abs=1e-6 * size)
    nothing = solve(model, step, 0.0, "iterative", physics, column)
    assert nothing == [0.0] * len(small)


@pytest.mark.parametrize("solver", ["direct", "iterative", "fieldsplit"])
def test_a_small_potential_in_a_monolithic_group(
    solver: str, solve: Callable[..., list[float]]
) -> None:
    """Newton's method stops by the heat's rows; the potential's are below 1e-10 A unsolved."""
    column = "electric_potential [V]"
    small = solve(JOULE, MONOLITHIC, 1e-9, solver, "electric_probes", column)
    expected = solve(JOULE, STATIONARY, 1e-3, "direct", "electric_probes", column)
    assert small == pytest.approx([1e-6 * v for v in expected], rel=1e-6)


@pytest.mark.parametrize("step", [STATIONARY, TRANSIENT], ids=["stationary", "transient"])
def test_a_start_on_the_solution_stays_there(step: str, solve: Callable[..., list[float]]) -> None:
    values = solve(AT_REST, step, 0.0, "iterative", "heat_probes", "temperature [K]")
    assert values == pytest.approx([300.0] * len(values), rel=1e-12)
