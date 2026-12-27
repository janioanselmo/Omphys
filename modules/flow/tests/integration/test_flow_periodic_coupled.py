"""A flow with periodic sides in a segregated group with what it carries (ADR 0052, ADR 0033).

- **Convection between two tall walls in a stable stratification**, periodic along the walls: the
  temperature is ``G y + theta(x)`` and the model solves ``theta``, with the heat ``-G v`` that the
  mean gradient gives. Buoyancy ``B theta`` and ``v`` depend on each other, and both have a closed
  form: J. W. Elder, "Laminar free convection in a vertical slot", J. Fluid Mech. 23, 77-98, 1965,
  https://doi.org/10.1017/S0022112065001246.
- **Rolls between a warm floor and a cold ceiling**, in transient steps: the heat that the two
  plates give is the heat stored, and the mass of a species that no condition holds stays, both to
  round-off; the same cell cut elsewhere gives the same heat.

The rolls against published Nusselt numbers: ``benchmarks/verification/periodic_convection``.
Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

MODEL = """\
schema_version: 1
name: cell
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [WIDTH m, HEIGHT m]
    origin: [ORIGIN m, 0 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: SIZE m}
constraints:
  cell: {type: periodic, TIES}
materials:
  m:
    regions: fluid
    properties: {density: 1 kg/m^3, dynamic_viscosity: 1 Pa*s, heat_capacity: 1 J/(kg*K),
      thermal_conductivity: 1 W/(m*K), diffusivity: 0.5 m^2/s}
physics:
  flow:
    type: laminar_flow
    discretization: {degree: FLOW_DEGREE}
    initial: {velocity: 0 m/s}
    sources:
      - {type: body_force, force_density_y: {expression: "LIFT[N/m^3/K]*temperature"}}
    boundary_conditions: [{type: wall, boundaries: WALLS}]
  heat:
    type: heat_transfer
    discretization: {degree: HEAT_DEGREE}
    initial: {temperature: START}
    sources:
      - {type: advection, CARRIED}
MORE
    boundary_conditions: [CONDITIONS]
SPECIES
studies:
  main: {steps: [{STEP}]}
output: {boundary_series: SERIES}
"""
CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"


def _model(**values: Any) -> str:
    text = MODEL
    for key, value in {
        "ORIGIN": 0.0,
        "HEIGHT": 1.0,
        "MORE": "",
        "SPECIES": "",
        "SERIES": "false",
    }.items():
        values.setdefault(key, value)
    for key, value in values.items():
        text = text.replace(key, str(value))
    return text.replace("CARRIED", CARRIED)


def _fixed(boundary: str, value: float) -> str:
    return f"{{type: temperature, boundaries: {boundary}, temperature: {value} K}}"


def _flows(report: RunReport, name: str) -> dict[str, float]:
    assert report.result is not None
    return {q.boundary: q.value for q in report.result.boundary_quantities if q.name == name}


def _total(form: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    compiled = fem.form(form)
    return float(compiled.mesh.comm.allreduce(fem.assemble_scalar(compiled), op=MPI.SUM))


def test_convection_in_a_stratified_slot(solve: Solve) -> None:
    import ufl

    lift, gradient, height = 400.0, 16.0, 0.25  # N/m^3/K, K/m, m
    m = (lift * gradient / 4) ** 0.25  # theta'''' = -4 m^4 theta, theta = 1 at the walls
    rate = (1 + 1j) * m
    c = 1 / cmath.sinh(rate / 2)
    errors = []
    for size in (0.125, 0.0625):
        text = _model(
            WIDTH=1.0,
            HEIGHT=height,
            ORIGIN=-0.5,
            SIZE=size,
            TIES=f"source: bottom, target: top, translation: [0 m, {height} m]",
            FLOW_DEGREE=3,
            HEAT_DEGREE=2,
            LIFT=lift,
            WALLS="[left, right]",
            START="0 K",
            MORE="      - {type: heat_source, regions: fluid, "
            f'power_density: {{expression: "-{gradient}[J/m^4]*velocity_y"}}}}',
            CONDITIONS=f"{_fixed('left', -1)}, {_fixed('right', 1)}",
            STEP="type: stationary, coupling: {acceleration: anderson, tolerance: 1e-9, "
            "max_iterations: 60}",
        )
        report, solved = solve(f"slot_{size}", text)
        mesh = solved["velocity"].function_space.mesh
        x = m * ufl.SpatialCoordinate(mesh)[0]
        even, odd = ufl.cosh(x) * ufl.sin(x), ufl.sinh(x) * ufl.cos(x)
        theta = c.real * odd - c.imag * even  # Re c sinh((1 + i) x)
        speed = -2 * m**2 * (c.real * even + c.imag * odd) / gradient  # theta'' / gradient
        dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 10})
        gap = solved["velocity"] - ufl.as_vector([0 * x, speed])
        found = [
            math.sqrt(_total(ufl.inner(gap, gap) * dx) / _total(speed**2 * dx)),
            math.sqrt(_total((solved["temperature"] - theta) ** 2 * dx) / _total(theta**2 * dx)),
        ]
        heat = _flows(report, "heat_flow")
        slope = (c * rate * cmath.cosh(rate / 2)).real
        found.append(abs(-heat["right"] / (height * slope) - 1))
        errors.append(found)
        assert set(heat) == {"left", "right"}
        assert report.result is not None
        tied = [entry["physics"] for entry in report.result.info["constraints"]]
        assert sorted(tied) == ["flow", "heat"]
        [entry] = report.manifest["engine"]["coupling"]
        assert sorted(entry["groups"][0]) == ["flow", "heat"]
    print(f"slot: errors of the velocity, the temperature and the heat {errors}")
    assert max(errors[1]) < 1e-3
    # the temperature reaches its rate, 3, on finer meshes: 2.9 from 16 to 32 cells across
    velocity, temperature = (math.log2(errors[0][i] / errors[1][i]) for i in (0, 1))
    assert velocity > 3 and temperature > 2.2


WIDTH = 2 * math.pi / 3.117


def test_rolls_that_start(solve: Solve) -> None:
    """Heat and mass balances of transient steps, and the cell cut elsewhere."""
    import ufl
    from dolfinx import fem

    dt, wave = 0.02, f"cos({2 * math.pi / WIDTH!r}*x/1[m])"
    start = f'{{expression: "1[K]*(1 - y/1[m] + 0.3*sin(pi*y/1[m])*{wave})"}}'
    species = f"""\
  species:
    type: species_transport
    initial: {{concentration: {{expression: "1[mol/m^3]*(1 + 0.5*{wave})"}}}}
    sources: [{{type: advection, CARRIED}}]
    boundary_conditions: []"""
    found = []
    for origin in (0.0, 0.3 * WIDTH):
        text = _model(
            WIDTH=repr(WIDTH),
            ORIGIN=repr(origin),
            SIZE=0.125,
            TIES=f"source: left, target: right, translation: [{WIDTH!r} m, 0 m]",
            FLOW_DEGREE=2,
            HEAT_DEGREE=1,
            LIFT=5000,
            WALLS="[bottom, top]",
            START=start,
            CONDITIONS=f"{_fixed('bottom', 1)}, {_fixed('top', 0)}",
            SPECIES=species,
            STEP=f"type: transient, scheme: backward_euler, span: {{end: {4 * dt} s, "
            f"step: {dt} s}}, coupling: {{acceleration: anderson, tolerance: 1e-9, "
            "max_iterations: 60}",
            SERIES="true",
        )
        report, solved = solve(f"rolls_{origin:.1f}", text)
        temperature, concentration = solved["temperature"], solved["concentration"]
        mesh = temperature.function_space.mesh
        dx = ufl.dx(domain=mesh)
        x, y = ufl.SpatialCoordinate(mesh)
        turn = ufl.cos(2 * ufl.pi / WIDTH * x)
        first = {}
        for name, field, value in (
            ("heat", temperature, 1 - y + 0.3 * ufl.sin(ufl.pi * y) * turn),
            ("mass", concentration, 1 + 0.5 * turn),
        ):
            given = fem.Function(field.function_space)
            points = field.function_space.element.interpolation_points
            given.interpolate(fem.Expression(value, points))
            first[name] = _total(given * dx)
        assert report.result is not None
        series = {
            h.boundary: h.values for h in report.result.boundary_series if h.name == "heat_flow"
        }
        assert set(series) == {"bottom", "top"}
        out = dt * sum(sum(values[-4:]) for values in series.values())
        stored = _total(temperature * dx) - first["heat"]
        mass = _total(concentration * dx)
        ranges = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
        print(f"rolls from x = {origin}: heat {stored} {-out}, mass {mass} {first}, {ranges}")
        assert stored == pytest.approx(-out, abs=1e-7 * WIDTH)
        assert mass == pytest.approx(first["mass"], rel=1e-9)
        assert ranges["velocity"][1] > 5  # the rolls carry more than conduction does
        flows = _flows(report, "heat_flow")
        found.append([flows["bottom"], flows["top"], ranges["concentration"][1]])
    print(f"rolls: heat of the floor and the ceiling, largest concentration {found}")
    assert found[0] == pytest.approx(found[1], rel=2e-2)
