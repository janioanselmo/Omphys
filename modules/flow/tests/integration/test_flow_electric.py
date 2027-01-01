"""A flow and an electric current that act on each other, in a stationary step (ADR 0033).

- **Manufactured solution** of a flow, a temperature and an electric potential: the conductivity
  reads the temperature and the velocity, the current heats the fluid (``joule_heating``), and
  the heat lifts and is carried by it. L2 rates 3 (velocity, temperature and
  potential, P2) and 2 (pressure), in both strategies.
- **Pump and brake of a liquid conductor** in a magnetic field across the channel, against its
  closed form: the field drives a current through the fluid, whose force moves it, and the motion
  opposes the current. ``electric_currents`` has no term for the field of the motion, so the
  potential and the current density are written as two ``pde``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

CARRIED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
UNSTABILISED = "streamline_stabilization: 0"
"""That of the heat of a coupling has its own test, ``test_joule_streamline.py``."""


def _l2(function: Any, exact: Any, dx: Any) -> float:
    """L2 norm of ``function - exact`` over all the processes."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    e = function - exact
    comm = function.function_space.mesh.comm
    return math.sqrt(
        comm.allreduce(fem.assemble_scalar(fem.form(ufl.inner(e, e) * dx)), op=MPI.SUM)
    )


# -- manufactured solution -------------------------------------------------------------------
# u = (Sx Cy + y^2, -Cx Sy + x), p = Cx Cy, T = 2 + Sx Cy, V = x + Sx Sy / 2, with S, C the sine
# and cosine of pi x or pi y; sigma = COND (1 + (T - 2) / 2 + u_x / 5), buoyancy LIFT T along y.
RHO, MU, LIFT, K, COND = 2.0, 0.5, 10.0, 0.4, 0.6
SX, CX, SY, CY = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
X, Y = "(x/1[m])", "(y/1[m])"
UX, UY, TEMPERATURE = f"({SX}*{CY} + {Y}^2)", f"({X} - {CX}*{SY})", f"(2 + {SX}*{CY})"
TX, TY = f"(pi*{CX}*{CY})", f"(-pi*{SX}*{SY})"
VX, VY = f"(1 + 0.5*pi*{CX}*{SY})", f"(0.5*pi*{SX}*{CY})"
SIGMA = f"({COND}*(1 + 0.7*{SX}*{CY} + 0.2*{Y}^2))"
CURRENT = f"({SIGMA}*pi^2*{SX}*{SY} - {COND}*0.7*{TX}*{VX} - {COND}*(0.7*{TY} + 0.4*{Y})*{VY})"
FORCE_X = (
    f"({RHO}*({UX}*pi*{CX}*{CY} + {UY}*(2*{Y} - pi*{SX}*{SY})) - pi*{SX}*{CY} "
    f"- {MU}*(2 - 2*pi^2*{SX}*{CY}))"
)
FORCE_Y = (
    f"({RHO}*({UX}*(1 + pi*{SX}*{SY}) - {UY}*pi*{CX}*{CY}) - pi*{CX}*{SY} "
    f"- {MU}*2*pi^2*{CX}*{SY} - {LIFT}*{TEMPERATURE})"
)
HEAT = f"({RHO}*({UX}*{TX} + {UY}*{TY}) + {2 * K}*pi^2*{SX}*{CY} - {SIGMA}*({VX}^2 + {VY}^2))"

MANUFACTURED = f"""\
schema_version: 1
name: manufactured
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [all]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{all: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: MAX_SIZE m}}
materials:
  m:
    regions: fluid
    properties:
      density: {RHO} kg/m^3
      dynamic_viscosity: {MU} Pa*s
      thermal_conductivity: {K} W/(m*K)
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity:
        expression: "{COND}[S/m]*(1 + 0.5*(temperature/1[K] - 2) + 0.2*velocity_x/1[m/s])"
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    sources:
      - {{type: current_source, current_source: {{expression: "1[A/m^3]*{CURRENT}"}}}}
    boundary_conditions:
      - type: electric_potential
        boundaries: all
        electric_potential: {{expression: "1[V]*({X} + 0.5*{SX}*{SY})"}}
  flow:
    type: laminar_flow
    sources:
      - {{type: body_force, force_density_y: {{expression: "{LIFT}[N/m^3]*temperature/1[K]"}}}}
      - type: body_force
        force_density_x: {{expression: "1[N/m^3]*{FORCE_X}"}}
        force_density_y: {{expression: "1[N/m^3]*{FORCE_Y}"}}
    boundary_conditions:
      - type: wall
        boundaries: all
        wall_velocity_x: {{expression: "1[m/s]*{UX}"}}
        wall_velocity_y: {{expression: "1[m/s]*{UY}"}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 2 K}}
    sources:
      - {{type: advection, {CARRIED}, {UNSTABILISED}}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*{HEAT}"}}}}
    boundary_conditions:
      - type: temperature
        boundaries: all
        temperature: {{expression: "1[K]*{TEMPERATURE}"}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps: [{{type: stationary, SETTINGS}}]
"""
SETTINGS = {
    "segregated": "coupling: {tolerance: 1e-9, max_iterations: 60}",
    "monolithic": "coupling_strategy: monolithic, solver: {relative_tolerance: 1e-9}",
}


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_manufactured_solution(strategy: str, solve: Solve) -> None:
    import numpy as np
    import ufl

    sizes = (6, 12, 24)
    errors = []
    for n in sizes:
        text = MANUFACTURED.replace("MAX_SIZE", repr(1 / n))
        report, solved = solve(f"mms_{n}", text.replace("SETTINGS", SETTINGS[strategy]))
        mesh = solved["velocity"].function_space.mesh
        x, y = ufl.SpatialCoordinate(mesh)
        wave = ufl.sin(ufl.pi * x) * ufl.cos(ufl.pi * y)
        turn = ufl.cos(ufl.pi * x) * ufl.sin(ufl.pi * y)
        exact = {
            "velocity": ufl.as_vector([wave + y**2, x - turn]),
            "pressure": ufl.cos(ufl.pi * x) * ufl.cos(ufl.pi * y),
            "temperature": 2 + wave,
            "electric_potential": x + 0.5 * ufl.sin(ufl.pi * x) * ufl.sin(ufl.pi * y),
        }
        dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
        errors.append([_l2(solved[name], value, dx) for name, value in exact.items()])
    [entry] = report.manifest["engine"]["coupling"]
    assert entry["strategy"] == strategy
    assert sorted(entry["groups"][0]) == ["electric", "flow", "heat"]
    rates = np.polyfit(np.log(1 / np.array(sizes)), np.log(np.array(errors)), 1)[0]
    print(f"{strategy}: rates {rates}, errors {errors}, {entry['iterations']} iterations")
    velocity, pressure, temperature, potential = rates
    assert velocity == pytest.approx(3, abs=0.25)
    assert 1.75 <= pressure <= 3  # may converge faster, as in the flow on its own
    assert temperature == pytest.approx(3, abs=0.25)
    assert potential == pytest.approx(3, abs=0.25)


# -- a liquid conductor in a magnetic field --------------------------------------------------
# Channel of 1 m between two electrodes, 1 V on the lower one, 1 kg/m^3, 1 Pa s, 1 S/m, flux
# density B along z. J = -grad V + u x B has one component, J_y = -V' - u B, uniform because
# div J = 0; it pushes the fluid along x with J_y B, and the ends are at one pressure.
PUMP = """\
schema_version: 1
name: pump
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [ends, low, high]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {ends: [xmin, xmax], low: ymin, high: ymax}
mesh: {max_size: 0.25 m}
parameters: {flux_density: 1 T}
materials:
  m: {regions: fluid, properties: {density: 1 kg/m^3, dynamic_viscosity: 1 Pa*s}}
physics:
  electric:
    type: pde
    discretization: {degree: 3}
    equation:
      form: general
      field: potential
      unit: V
      source_unit: A/m^3
      coefficients:
        flux:
          - {expression: "-1[S/m]*(diff(potential, x) - flux_density*velocity_y)"}
          - {expression: "-1[S/m]*(diff(potential, y) + flux_density*velocity_x)"}
    boundary_conditions:
      - {type: dirichlet, boundaries: low, potential: 1 V}
      - {type: dirichlet, boundaries: high, potential: 0 V}
  current:
    type: pde
    discretization: {degree: 2}
    equation:
      form: general
      field: current_y
      unit: A/m^2
      source_unit: A/m^2
      coefficients:
        flux: [{expression: "0[m]*current_y"}, {expression: "0[m]*current_y"}]
        source:
          expression: "-current_y - 1[S/m]*(diff(potential, y) + flux_density*velocity_x)"
    boundary_conditions: []
  flow:
    type: laminar_flow
    sources:
      - {type: body_force, force_density_x: {expression: "current_y*flux_density"}}
    boundary_conditions:
      - {type: wall, boundaries: [low, high]}
      - {type: outlet, boundaries: ends}
studies:
  main:
    steps: [{type: stationary, SETTINGS}]
"""
AITKEN = "coupling: {tolerance: 1e-10, max_iterations: 60, acceleration: aitken}"


@pytest.mark.parametrize("settings", [AITKEN, SETTINGS["monolithic"]], ids=["aitken", "newton"])
@pytest.mark.parametrize("flux_density", [1, 10])
def test_pump_and_brake(flux_density: int, settings: str, solve: Solve) -> None:
    """The motion takes a part Ha^2 / 12 / (1 + Ha^2 / 12) of the current, Ha = B here.

    Plain sweeps do not converge at B = 10 T, where that part is nine tenths.
    """
    import ufl

    text = PUMP.replace("SETTINGS", settings)
    text = text.replace("flux_density: 1 T", f"flux_density: {flux_density} T")
    report, solved = solve("pump", text)
    current = 1 / (1 + flux_density**2 / 12)
    push = current * flux_density
    mesh = solved["velocity"].function_space.mesh
    y = ufl.SpatialCoordinate(mesh)[1]
    exact = {
        "velocity": ufl.as_vector([push * y * (1 - y) / 2, 0.0 * y]),
        "pressure": 0.0 * y,
        "current_y": current + 0.0 * y,
        "potential": 1 - current * y - flux_density * push * (y**2 / 4 - y**3 / 6),
    }
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
    errors = {name: _l2(solved[name], value, dx) for name, value in exact.items()}
    print(flux_density, errors, report.manifest["engine"]["coupling"][0]["iterations"])
    assert max(errors.values()) < 1e-8
