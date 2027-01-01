"""Runs of a closed flow in one Python process give back their MPI communicators.

MPICH has 2048 in all. A PETSc object that Python frees under MPI waits in a list that belongs to
its communicator, and keeps it: a process made some 700 runs and was then ended, without a word.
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
    ],
    ids=["linear", "newton", "picard", "steps"],
)
def test_a_closed_flow_gives_back_its_communicators(step: str, inertia: str, solve: Solve) -> None:
    text = CAVITY.replace("INERTIA", inertia).replace("STEP", step)
    free = []
    for _ in range(4):
        solve("cavity", text)
        free.append(_free_communicators())
    print(free)
    assert free[3] == free[1]  # the first run makes some that stay, once
