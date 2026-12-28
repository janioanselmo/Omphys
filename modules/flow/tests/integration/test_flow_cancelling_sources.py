"""Sources that cancel, in whole or in part: when Newton's method stops, and where.

The residual of a flow is judged on the size of the terms of its momentum equations, each source
one of them. With the size of their sum, two that cancel leave nothing to compare a round-off
with, and a fluid at rest never converged: 196 iterations, by way of the continuation.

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
BOX = f"""\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, others: [ymin, ymax]}}
mesh: {{max_size: 0.0625 m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.71 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: DIFFUSIVITY m^2/s
physics:
  flow:
    type: laminar_flow
    sources:
      - {{type: body_force, force_density_y: {{expression: "WARM[N/m^3]*temperature/1[K]"}}}}
      - {{type: body_force,
         force_density_y: {{expression: "HEAVY[N/m^3]*concentration/1[mol/m^3]"}}}}
    boundary_conditions: [{{type: wall, boundaries: [left, right, others]}}]
  heat:
    type: heat_transfer
    initial: {{temperature: 0.5 K}}
    sources: [{{type: advection, {CARRIED}}}]
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 1 K}}
      - {{type: temperature, boundaries: right, temperature: 0 K}}
  species:
    type: species_transport
    initial: {{concentration: 0.5 mol/m^3}}
    sources: [{{type: advection, {CARRIED}}}]
    boundary_conditions:
      - {{type: concentration, boundaries: left, concentration: 1 mol/m^3}}
      - {{type: concentration, boundaries: right, concentration: 0 mol/m^3}}
studies: {{main: {{steps: [{{type: stationary, SETTINGS}}]}}}}
"""
"""Thermal Rayleigh number WARM / 0.71, Lewis number 1 / DIFFUSIVITY."""
MONOLITHIC = "coupling_strategy: monolithic"
SEGREGATED = "coupling: {acceleration: aitken, max_iterations: 60}"


def _box(warm: float, heavy: float, settings: str, diffusivity: float = 1.0) -> str:
    text = BOX.replace("WARM", repr(warm)).replace("HEAVY", repr(heavy))
    return text.replace("SETTINGS", settings).replace("DIFFUSIVITY", repr(diffusivity))


def _iterations(report: RunReport) -> int:
    [entry] = report.manifest["engine"]["coupling"]
    return int(entry["iterations"])


def _far(found: Any, exact: Any) -> float:
    """L2 distance of two fields of the same mesh, relative to the second (by coefficients)."""
    from mpi4py import MPI

    owned = exact.function_space.dofmap.index_map.size_local * exact.function_space.dofmap.bs
    a, b = found.x.array[:owned], exact.x.array[:owned]
    comm = MPI.COMM_WORLD
    apart, size = (comm.allreduce(float(v @ v), op=MPI.SUM) for v in (a - b, b))
    return math.sqrt(apart / size)


@pytest.mark.parametrize(("settings", "most"), [(MONOLITHIC, 3), (SEGREGATED, 6)])
@pytest.mark.parametrize("diffusivity", [1.0, 0.2])
def test_a_fluid_at_rest_between_opposite_buoyancies(
    diffusivity: float, settings: str, most: int, solve: Solve
) -> None:
    """Straight profiles, no flow: one Newton step gives them, the next finds nothing to do."""
    report, _ = solve("rest", _box(710.0, -710.0, settings, diffusivity))
    assert report.result is not None
    fastest = next(f.maximum for f in report.result.fields if f.name == "velocity")
    print(f"at rest, {settings}: {_iterations(report)} iterations, velocity {fastest}")
    assert _iterations(report) <= most
    assert fastest < 1e-9  # about 3.6 with either alone


@pytest.mark.parametrize("remainder", [0.1, 0.01, 0.001])
def test_what_is_left_of_two_sources_is_solved_as_well(remainder: float, solve: Solve) -> None:
    """The small difference drives the flow: its error is of the tolerance, not of the sources."""
    warm = 7100.0 / remainder  # what is left is a Rayleigh number of 1e4
    heavy = -warm * (1 - remainder)
    tight = f"{MONOLITHIC}, solver: {{relative_tolerance: 1e-11}}"
    report, solved = solve("tight", _box(warm, heavy, tight))
    exact = solved["velocity"].copy()
    errors = {}
    for name, settings in (("monolithic", MONOLITHIC), ("segregated", SEGREGATED)):
        report, solved = solve(name, _box(warm, heavy, settings))
        errors[name] = _far(solved["velocity"], exact), _iterations(report)
    print(f"left {remainder}: error and iterations {errors}")
    assert errors["monolithic"][0] < 1e-8  # the tolerances of the two strategies
    assert errors["segregated"][0] < 1e-6


def test_a_source_that_is_zero(solve: Solve) -> None:
    """``0*y`` is no term at all: UFL finds it to be zero, and the flow is that without it."""
    sources = "    sources:\n"
    text = BOX[: BOX.index("  heat:\n")] + BOX[BOX.index("studies:") :]
    text = text.replace("SETTINGS", "solver: {relative_tolerance: 1e-10}").replace("WARM", "0")
    text = text.replace("DIFFUSIVITY", "1").replace("temperature/1[K]", "y/1[m]")
    text = text.replace("HEAVY[N/m^3]*concentration/1[mol/m^3]", "100[N/m^3]*x/1[m]")
    assert sources in text and "0[N/m^3]*y/1[m]" in text
    report, _ = solve("zero", text)
    without, _ = solve("without", text.replace('"0[N/m^3]*y/1[m]"', '"100[N/m^3]*0*x/1[m]"'))
    speeds = []
    for one in (report, without):
        assert one.result is not None
        speeds.append(next(f.maximum for f in one.result.fields if f.name == "velocity"))
    assert speeds[0] > 0.1
    assert speeds[0] == pytest.approx(speeds[1], rel=1e-12)
