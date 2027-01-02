"""Runs of a closed flow in one Python process give back their MPI communicators.

MPICH has 2048 in all. A PETSc object that Python frees under MPI waits in a list that belongs to
its communicator, and keeps it: a process made some 700 runs and was then ended, without a word;
some 90 with the iterative solver.
For ``mpirun -n 2``; with one process PETSc frees the object at once.
"""

from __future__ import annotations

import gc
from collections.abc import Callable
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

ENOUGH = 5000
"""More communicators than MPICH has; an MPI that gives this many has no such limit."""

CAVITY = """\
schema_version: 1
name: cavity
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [lid, walls]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {lid: ymax, walls: [xmin, xmax, ymin]}
mesh: {max_size: 0.25 m}
materials:
  m: {regions: fluid, properties: {density: 1 kg/m^3, dynamic_viscosity: 1 Pa*s}}
physics:
  flow:
    type: laminar_flow
    options: {inertia: "INERTIA"}
    initial: {velocity: 0 m/s}
    boundary_conditions:
      - {type: wall, boundaries: walls}
      - {type: wall, boundaries: lid, wall_velocity_x: 1 m/s, wall_velocity_y: 0 m/s}
studies: {main: {steps: [{STEP}]}}
output: {formats: []}
"""
HEATED = """\
  heat:
    type: heat_transfer
    initial: {temperature: 0 K}
    sources:
      - type: advection
        velocity_x: {expression: velocity_x}
        velocity_y: {expression: velocity_y}
    boundary_conditions:
      - {type: temperature, boundaries: lid, temperature: 1 K}
      - {type: temperature, boundaries: walls, temperature: 0 K}
"""
LIFTED = """\
    sources:
      - {type: body_force, force_density_y: {expression: "10[N/m^3]*temperature/1[K]"}}
"""
STEADY = "type: stationary"
ITERATIVE = "solver: {linear_solver: iterative}"


def _free_communicators() -> int:
    """How many communicators this process can still make (local: no other process waits)."""
    from mpi4py import MPI

    gc.collect()
    held = []
    handler = MPI.COMM_SELF.Get_errhandler()
    MPI.COMM_SELF.Set_errhandler(MPI.ERRORS_RETURN)
    try:
        while len(held) < ENOUGH:
            held.append(MPI.COMM_SELF.Dup())
    except MPI.Exception:
        pass
    finally:
        MPI.COMM_SELF.Set_errhandler(handler)
    for one in held:
        one.Free()
    return len(held)


@pytest.mark.parametrize(
    ("step", "inertia"),
    [
        ("type: stationary", "false"),
        ("type: stationary", "true"),
        ("type: stationary, solver: {picard_iterations: 20}", "true"),
        ("type: transient, span: {end: 2 s, step: 1 s}", "true"),
        (f"{STEADY}, {ITERATIVE}", "false"),
        (f"{STEADY}, {ITERATIVE}", "true"),
        (f"type: transient, span: {{end: 2 s, step: 1 s}}, {ITERATIVE}", "true"),
    ],
    ids=["linear", "newton", "picard", "steps", "linear_it", "newton_it", "steps_it"],
)
def test_a_closed_flow_gives_back_its_communicators(step: str, inertia: str, solve: Solve) -> None:
    _give_back(CAVITY.replace("INERTIA", inertia).replace("STEP", step), solve)


@pytest.mark.parametrize("linear", ["direct", "iterative"])
def test_a_flow_with_the_heat_it_carries_gives_them_back(linear: str, solve: Solve) -> None:
    step = f"{STEADY}, coupling_strategy: monolithic, solver: {{linear_solver: {linear}}}"
    text = CAVITY.replace("INERTIA", "true").replace("STEP", step)
    text = text.replace("studies:", f"{HEATED}studies:")
    text = text.replace("    boundary_conditions:", f"{LIFTED}    boundary_conditions:", 1)
    text = text.replace(
        "dynamic_viscosity: 1 Pa*s",
        "dynamic_viscosity: 1 Pa*s, thermal_conductivity: 1 W/(m*K), heat_capacity: 1 J/(kg*K)",
    )
    _give_back(text, solve)


def _give_back(text: str, solve: Solve) -> None:
    """Run a model four times; the last two take no communicator for good."""
    free = []
    for _ in range(4):
        solve("cavity", text)
        free.append(_free_communicators())
    print(free)
    assert free[3] == free[1]  # the first run makes some that stay, once
